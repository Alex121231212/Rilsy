# bot.py
# Телеграм-бот (aiogram v3), который принимает ссылку на YouTube,
# запускает пайплайн и присылает ссылки на готовые ролики.
#
# Установка:
#   pip install aiogram==3.* yt-dlp httpx (для Яндекс.Диска)
#
# Переменные окружения (.env):
#   TG_BOT_TOKEN=xxxx:yyyy
#   DEEPINFRA_KEY=...                     # для ai_processor.py
#   CHUNK_MINUTES=30
#   DELETE_SOURCE_AFTER_UPLOAD=true
#   OUTRO_PNG=assets/outro.png            # опционально
#   VERTICAL_MODE=crop                    # crop|blur
#   YANDEX_ACCESS_TOKEN=...               # для Яндекс.Диска
#   YANDEX_REFRESH_TOKEN=...              # для Яндекс.Диска
#
# Запуск:
#   python bot.py

import os
import re
import uuid
import asyncio
import subprocess
import shutil
from pathlib import Path
from typing import List

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart, Command

from downloader import download_youtube
import generate_cuts, cutter, transcriber, splitter, verticalizer
from yadisk_uploader import upload_reels_from_folder, YaDiskNoSpaceError, YaDiskAuthError, YaDiskError
# ffmpeg используется как системная зависимость
import os


# Опционально подтянуть .env (если установлен python-dotenv)
try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv()
except Exception:
    pass

TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN", "").strip()
if not TG_BOT_TOKEN:
    raise RuntimeError("TG_BOT_TOKEN не задан в окружении")

DEEPINFRA_KEY = os.getenv("DEEPINFRA_KEY", "").strip()
CHUNK_MINUTES = int(os.getenv("CHUNK_MINUTES", "30"))
DELETE_SOURCE = os.getenv("DELETE_SOURCE_AFTER_UPLOAD", "true").lower() in ("1", "true", "yes")
OUTRO_PNG = os.getenv("OUTRO_PNG", "").strip() or None
VERTICAL_MODE = os.getenv("VERTICAL_MODE", "crop").lower()  # crop|blur

YOUTUBE_RE = re.compile(r"https?://(www\.)?(youtube\.com|youtu\.be)/", re.IGNORECASE)

bot = Bot(TG_BOT_TOKEN, parse_mode="HTML")
dp = Dispatcher()

def _py() -> str:
    # Определяем исполняемый Python для подпроцессов (ai_processor.py)
    import sys
    return sys.executable or "python3"

async def run_ai_processor(transcript_path: str, out_json: str, minutes: int = 30):
    """
    Запускаем ai_processor.py отдельным процессом, чтобы не трогать код внутри.
    """
    env = os.environ.copy()
    if DEEPINFRA_KEY:
        env["DEEPINFRA_KEY"] = DEEPINFRA_KEY
    cmd = [_py(), "ai_processor.py", "--transcript", transcript_path, "--out", out_json, "--minutes", str(minutes)]
    # В отдельном потоке, чтобы не блокировать event loop
    loop = asyncio.get_running_loop()
    def _run():
        subprocess.run(cmd, check=True, env=env)
    await loop.run_in_executor(None, _run)

async def process_job(chat_id: int, url: str):
    job_id = uuid.uuid4().hex[:8]
    job_dir = Path(f"data/jobs/{job_id}")
    job_dir.mkdir(parents=True, exist_ok=True)

    try:
        await bot.send_message(chat_id, f"✅ Принял ссылку. Задача <code>#{job_id}</code> стартовала.")

        # 1) Скачать видео
        src_path, meta = download_youtube(url, str(job_dir))
        await bot.send_message(chat_id, "📥 Видео скачано. Режу на чанки…")

        # 2) Разметить таймкоды и порезать
        cuts_json = str(job_dir / "cuts.json")
        generate_cuts.generate_cuts_json(src_path, chunk_minutes=CHUNK_MINUTES, output_json=cuts_json, title_prefix="chunk")
        cutter.cut_video_by_timestamps(video_path=src_path, cuts_json=cuts_json, output_folder=str(job_dir / "cuts"), precise=False)

        # 3) Транскрибация
        await bot.send_message(chat_id, "🗣️ Транскрибирую аудио…")
        transcriber.transcribe_chunks_by_30s(chunks_folder=str(job_dir / "cuts"), cuts_json=cuts_json, output_file=str(job_dir / "full_transcript.txt"))

        # 4) Аналитика Клодом
        await bot.send_message(chat_id, "🧠 Отправляю в Claude для поиска лучших отрывков…")
        episodes_json = str(job_dir / "all_claude_results.json")
        await run_ai_processor(str(job_dir / "full_transcript.txt"), episodes_json, minutes=CHUNK_MINUTES)

        # 5) Финальная точная нарезка
        await bot.send_message(chat_id, "✂️ Делаю точную нарезку эпизодов…")
        reels_raw = job_dir / "reels_raw"
        splitter.cut_reels(video_path=src_path, episodes_json=episodes_json, output_dir=str(reels_raw))

        # 6) Вертикаль + (опц.) сабы + (опц.) аутро
        await bot.send_message(chat_id, "📱 Конвертирую в вертикаль…")
        reels_dir = job_dir / "reels"
        reels_dir.mkdir(parents=True, exist_ok=True)

        for mp4 in sorted(reels_raw.glob("*.mp4")):
            out_mp4 = reels_dir / mp4.name
            verticalizer.make_vertical(str(mp4), str(out_mp4), srt_path=None, outro_png=OUTRO_PNG, mode=VERTICAL_MODE)

        # 7) Загрузка на Яндекс.Диск
        await bot.send_message(chat_id, "☁️ Загружаю рилсы на Яндекс.Диск…")
        links: List[str] = []
        try:
            uploaded_reels = upload_reels_from_folder(
                reels_dir=str(reels_dir),
                job_id=job_id,
                video_title=meta.get("title", "Unknown Video"),
                delete_after_upload=DELETE_SOURCE,
                make_public=True
            )
            for reel in uploaded_reels:
                if reel.get("public_url"):
                    links.append(reel["public_url"])
            
            await bot.send_message(chat_id, f"✅ Загружено {len(uploaded_reels)} рилсов на Яндекс.Диск")
        
        except YaDiskNoSpaceError as e:
            error_msg = f"❌ НЕДОСТАТОЧНО МЕСТА НА ЯНДЕКС.ДИСКЕ\n\n{str(e)}"
            await bot.send_message(chat_id, error_msg)
            print(error_msg)
            raise SystemExit("❌ Остановка: недостаточно места на Яндекс.Диске")
        
        except YaDiskAuthError as e:
            error_msg = f"❌ Ошибка авторизации Яндекс.Диска: {str(e)}"
            await bot.send_message(chat_id, error_msg)
            print(error_msg)
        
        except Exception as e:
            error_msg = f"❌ Ошибка при загрузке на Яндекс.Диск: {str(e)}"
            await bot.send_message(chat_id, error_msg)
            print(error_msg)

        if DELETE_SOURCE:
            try:
                Path(src_path).unlink(missing_ok=True)
            except Exception:
                pass
            # Удаляем промежуточные чанки:
            for f in (job_dir / "cuts").glob("*.mp4"):
                try: f.unlink()
                except: pass
            # Удаляем сырые рилсы (до вертикализации):
            try:
                if reels_raw.exists():
                    shutil.rmtree(reels_raw)
            except Exception:
                pass

        # 8) Ответ пользователю
        if links:
            # Делим список на блоки по 10 ссылок, чтобы не упереться в лимиты Telegram
            chunk = []
            for i, link in enumerate(links, 1):
                chunk.append(f"{i}. {link}")
                if len(chunk) == 10:
                    await bot.send_message(chat_id, "🔗 Ссылки на рилсы:\n" + "\n".join(chunk))
                    chunk = []
            if chunk:
                await bot.send_message(chat_id, "🔗 Ссылки на рилсы:\n" + "\n".join(chunk))
        else:
            await bot.send_message(chat_id, "⚠️ Не удалось получить ни одного рилса. Проверь результаты анализа.")

        await bot.send_message(chat_id, f"🎉 Готово! Задача <code>#{job_id}</code> завершена.")
    except subprocess.CalledProcessError as e:
        await bot.send_message(chat_id, f"❌ Ошибка подпроцесса: {e}")
    except Exception as e:
        await bot.send_message(chat_id, f"❌ Ошибка: {e}")

@dp.message(CommandStart())
async def cmd_start(msg: types.Message):
    await msg.answer(
        "Привет! Пришли ссылку на <b>YouTube</b>-видео (до 2–3 часов).\n"
        "Я нарежу его на рилсы и дам ссылки на скачивание.\n\n"
        "⚙️ По умолчанию: 30-мин чанки анализа, вертикаль 9:16, аутро — если указан OUTRO_PNG."
    )

@dp.message(Command("help"))
async def cmd_help(msg: types.Message):
    await msg.answer(
        "Просто пришли ссылку на YouTube. Я выполню весь процесс автоматически.\n"
        "Переменные окружения смотри в исходнике (bot.py)."
    )

@dp.message(F.text.regexp(YOUTUBE_RE.pattern))
async def handle_youtube_link(msg: types.Message):
    url = msg.text.strip()
    await msg.answer("⏳ Принял ссылку. Начинаю работу…")
    asyncio.create_task(process_job(msg.chat.id, url))

@dp.message()
async def fallback(msg: types.Message):
    await msg.answer("Пришли ссылку на YouTube. Команды: /start, /help")

def main():
    import asyncio
    asyncio.run(dp.start_polling(bot))

if __name__ == "__main__":
    main()
