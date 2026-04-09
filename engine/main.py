# main.py — единый конвейер: YouTube → нарезка → транскрипт → Claude → точные эпизоды → вертикализация
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys, time, uuid, logging, zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple
from datetime import datetime

# project imports
import downloader
import generate_cuts
import cutter
import whisper_api  # Новый модуль вместо transcriber
import ai_processor
import splitter
import smart_cleanup

BASE = Path(__file__).resolve().parent
DATA = BASE / "data" / "jobs"
PUBLIC_DOWNLOADS = BASE / "public_downloads"

# ffmpeg используется как системная зависимость
FFMPEG = "ffmpeg"

# Сервер отдаёт файлы через /downloads/{filename}
# Формируем относительный URL, фронтенд работает на том же хосте

def run(cmd: list[str], cwd: Optional[str]=None):
    subprocess.run(cmd, check=True, cwd=cwd, stdin=subprocess.DEVNULL)

def job_dir_new() -> Path:
    jid = uuid.uuid4().hex[:8]
    d = DATA / jid
    d.mkdir(parents=True, exist_ok=True)
    return d

def check_disk_space(min_gb: float = 2.0) -> tuple[bool, float]:
    """
    Проверяет свободное место на диске
    
    Args:
        min_gb: Минимальное требуемое свободное место в ГБ
        
    Returns:
        tuple[bool, float]: (достаточно_места, свободно_в_GB)
    """
    stat = shutil.disk_usage(BASE)
    free_gb = stat.free / (1024 ** 3)
    return (free_gb >= min_gb, free_gb)


def create_download_archive(reels_dir: Path, job_id: str, video_title: str, delete_reels_after: bool = True) -> Tuple[Optional[str], Optional[Path]]:
    """
    Создаёт ZIP архив с рилсами и копирует в public_downloads
    
    Args:
        reels_dir: Папка с финальными рилсами
        job_id: ID джобы
        video_title: Название видео
        delete_reels_after: Удалить папку reels/ после создания архива (экономия места)
    
    Returns:
        Tuple[download_url, archive_path]: Ссылка для скачивания и путь к архиву
    """
    try:
        # Создаём папку для публичных файлов если её нет
        PUBLIC_DOWNLOADS.mkdir(parents=True, exist_ok=True)
        
        # Имя архива: job_id + первые слова названия
        safe_title = re.sub(r'[^\w\s-]', '', video_title)[:30].strip().replace(' ', '_')
        archive_name = f"{job_id}_{safe_title}.zip"
        archive_path = PUBLIC_DOWNLOADS / archive_name
        
        # Создаём архив
        logging.info(f"📦 Создаю архив: {archive_name}")
        
        with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
            reel_files = sorted(reels_dir.glob("*.mp4"))
            for reel_file in reel_files:
                zipf.write(reel_file, arcname=reel_file.name)
                logging.info(f"   ✅ {reel_file.name}")
        
        # Размер архива
        archive_size_mb = archive_path.stat().st_size / (1024 * 1024)
        logging.info(f"✅ Архив создан: {archive_size_mb:.1f} МБ")
        
        # Удаляем исходные файлы рилсов если требуется (экономия места)
        if delete_reels_after and reels_dir.exists():
            reels_size_mb = sum(f.stat().st_size for f in reels_dir.glob("*.mp4")) / (1024 * 1024)
            shutil.rmtree(reels_dir)
            logging.info(f"🗑️  Удалена папка reels/ ({reels_size_mb:.1f} МБ) - есть архив")
        
        # Генерируем относительную ссылку для скачивания (сервер на том же хосте)
        download_url = f"/downloads/{archive_name}"
        
        return download_url, archive_path
        
    except Exception as e:
        logging.error(f"❌ Ошибка при создании архива: {e}")
        return None, None


def save_job_meta(job_dir: Path, meta: dict, url: str, video_title: str, src_path: str) -> None:
    """Сохраняет метаданные джобы для веб-интерфейса."""
    payload = {
        "url": url,
        "title": video_title,
        "source_path": src_path,
        "duration_sec": meta.get("duration"),
        "uploader": meta.get("uploader"),
        "upload_date": meta.get("upload_date"),
        "id": meta.get("id"),
    }
    meta_path = job_dir / "meta.json"
    meta_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def setup_logging():
    """Настройка логирования в файл и консоль"""
    log_file = BASE / "process.log"
    
    # Создаём форматтер
    formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # Хендлер для файла
    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setFormatter(formatter)
    
    # Хендлер для консоли
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    
    # Настраиваем root logger
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    
    return logger

def verticalize_batch(src_dir: Path, out_dir: Path, mode: str, target_face: float, safety_gain: float, static_zoom: float|None):
    out_dir.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    script = str(BASE / "verticalizer.py")
    for mp4 in sorted(src_dir.glob("*.mp4")):
        out = out_dir / mp4.name
        if mode == "smart":
            run([py, script, "--src", str(mp4), "--out", str(out),
                 "--smart", "--target-face", str(target_face), "--safety-gain", str(safety_gain)])
        else:
            z = str(static_zoom if static_zoom is not None else 0.90)
            run([py, script, "--src", str(mp4), "--out", str(out),
                 "--static-zoom", z])

def load_processed_urls() -> set:
    """Загружает список уже обработанных URL"""
    processed_file = BASE / "processed_urls.txt"
    if processed_file.exists():
        return set(processed_file.read_text(encoding='utf-8').strip().split('\n'))
    return set()

def mark_url_processed(url: str):
    """Отмечает URL как обработанный"""
    processed_file = BASE / "processed_urls.txt"
    with open(processed_file, 'a', encoding='utf-8') as f:
        f.write(f"{url}\n")

def process_single_url(url: str, args) -> bool:
    """
    Обрабатывает одну ссылку YouTube.
    Возвращает True при успешной обработке, False при ошибке.
    """
    job = None
    video_title = "Unknown Video"
    
    try:
        # Проверяем свободное место на диске (минимум 2 ГБ)
        enough_space, free_gb = check_disk_space(min_gb=2.0)
        if not enough_space:
            error_msg = f"❌ НЕДОСТАТОЧНО МЕСТА НА СЕРВЕРЕ!\n\n💾 Свободно: {free_gb:.2f} ГБ (требуется минимум 2 ГБ)"
            logging.error(f"\n{error_msg}")
            logging.error("🛑 Обработка остановлена. Освободите место на диске.")
            raise SystemExit("Недостаточно места на сервере")
        
        logging.info(f"💾 Свободно на диске: {free_gb:.1f} ГБ")
        
        job = job_dir_new()
        logging.info(f"🆕 JOB: {job.name} | URL: {url}")

        # 1) источник
        logging.info(f"📥 Скачиваю {url} …")
        src_path, meta = downloader.download_youtube(url, str(job))
        video_title = meta.get("title", "Unknown Video")
        logging.info(f"✅ Источник: {src_path}")

        # Сохраняем метаданные для веб-интерфейса
        try:
            save_job_meta(job, meta, url, video_title, src_path)
        except Exception as meta_err:
            logging.warning(f"⚠️ Не удалось сохранить meta.json: {meta_err}")
        
        # 2) грубая нарезка на 10-мин чанки
        cuts_json = job / "cuts.json"
        cuts_dir  = job / "cuts"
        logging.info(f"✂️  Режу на чанки по {args.cut_min} мин …")
        generate_cuts.generate_cuts_json(src_path, args.cut_min, str(cuts_json))
        cutter.cut_video_by_timestamps(src_path, str(cuts_json), str(cuts_dir))
        logging.info(f"✅ Готово: {cuts_dir}")

        # 3) транскрипция чанков через API с 5-сек таймкодами
        transcript = job / "full_transcript.txt"
        logging.info("🎙️  Транскрибирую через DeepInfra API …")
        whisper_api.transcribe_chunks_with_api(
            chunks_folder=str(cuts_dir),
            cuts_json=str(cuts_json),
            output_file=str(transcript),
            window_sec=5,
            video_title=meta.get("title", "Unknown Video"),
            video_url=url,
            job_id=job.name
        )
        logging.info(f"✅ Итоговая транскрипция: {transcript}")

        # 4) Claude-анализ по 30 минут текста
        episodes_json = job / "all_claude_results.json"
        logging.info("🧠 Анализ у Claude …")
        ai_processor.run_ai_processor(str(transcript), str(episodes_json), minutes=args.analysis_min)
        logging.info(f"✅ Эпизоды: {episodes_json}")

        # 5) точные эпизоды
        reels_raw = job / "reels_raw"
        logging.info("🎞️  Вырезаю эпизоды …")
        splitter.cut_reels(video_path=src_path, episodes_json=str(episodes_json), output_dir=str(reels_raw))
        logging.info(f"✅ Рилсы (raw): {reels_raw}")

        # 6) вертикализация (без сабов)
        if args.vertical != "off":
            reels_final = job / "reels"
            logging.info(f"📐 Вертикализирую ({args.vertical}) …")
            if args.vertical == "smart":
                verticalize_batch(reels_raw, reels_final, "smart", args.target_face, args.safety_gain, None)
            else:
                verticalize_batch(reels_raw, reels_final, "static", args.target_face, args.safety_gain, args.static_zoom)
            logging.info(f"✅ Готовые вертикальные рилсы: {reels_final}")
            
            # 6.1) Подсчитываем готовые рилсы
            reel_files = list(reels_final.glob("*.mp4")) if reels_final.exists() else []
            reel_paths = [str(f.relative_to(BASE)) for f in reel_files]
            
            logging.info(f"🎬 Готовые рилсы ({len(reel_files)} шт):")
            for reel_path in reel_paths:
                logging.info(f"   📁 {reel_path}")
            
            # 6.2) Простая очистка промежуточных файлов (перед созданием архива)
            if not args.keep_source:
                logging.info("🧹 Удаляю промежуточные файлы...")
                files_to_delete = [
                    (job / "source.mp4", "source.mp4"),
                    (job / "cuts", "cuts/"),
                    (job / "reels_raw", "reels_raw/")
                ]
                
                total_freed_mb = 0
                for file_path, name in files_to_delete:
                    if file_path.exists():
                        if file_path.is_file():
                            size_mb = file_path.stat().st_size / (1024 * 1024)
                            file_path.unlink()
                            total_freed_mb += size_mb
                            logging.info(f"  🗑️  Удален: {name} ({size_mb:.1f} МБ)")
                        elif file_path.is_dir():
                            size_mb = sum(f.stat().st_size for f in file_path.rglob('*') if f.is_file()) / (1024 * 1024)
                            shutil.rmtree(file_path)
                            total_freed_mb += size_mb
                            logging.info(f"  🗑️  Удалена: {name} ({size_mb:.1f} МБ)")
                
                if total_freed_mb > 0:
                    logging.info(f"✅ Очистка завершена: освобождено {total_freed_mb:.1f} МБ")
            
            # 6.3) Создаём архив для скачивания (и удаляем reels/ для экономии места)
            keep_reels = os.getenv("KEEP_REELS", "0") == "1"
            download_url, archive_path = create_download_archive(
                reels_final, job.name, video_title, delete_reels_after=not keep_reels
            )
            
            if download_url:
                logging.info(f"🌐 Ссылка для скачивания: {download_url}")
        else:
            logging.info("↪️  Пропускаю вертикализацию (--vertical off)")
            reels_final = None

        logging.info("🎉 ПАЙПЛАЙН ГОТОВ.")
        return True
        
    except Exception as e:
        error_msg = str(e)
        logging.error(f"💥 Критическая ошибка: {error_msg}")
        
        # Определяем этап ошибки более точно
        stage = "unknown"
        if "downloader" in error_msg or "YouTube" in error_msg or "download" in error_msg.lower():
            stage = "download"
        elif "cuts" in error_msg or "ffmpeg" in error_msg or "cut_video" in error_msg:
            stage = "cutting"
        elif "whisper" in error_msg or "transcrib" in error_msg or "DeepInfra" in error_msg:
            stage = "transcription"
        elif "claude" in error_msg or "ai_processor" in error_msg or "OpenAI" in error_msg:
            stage = "ai_analysis"
        elif "splitter" in error_msg or "cut_reels" in error_msg:
            stage = "episode_cutting"
        elif "vertical" in error_msg or "verticalize" in error_msg:
            stage = "verticalization"
        elif "storage" in error_msg:
            stage = "storage"
        
        logging.error(f"🚨 Этап ошибки определен как: {stage}")
        
        return False

def process_batch_from_file(batch_file: Path, args):
    """Обрабатывает пакет URL из файла"""
    if not batch_file.exists():
        logging.error(f"❌ Файл {batch_file} не найден!")
        return
    
    # Читаем все URL
    urls = []
    with open(batch_file, 'r', encoding='utf-8') as f:
        for line in f:
            url = line.strip()
            if url and url.startswith('http'):
                urls.append(url)
    
    if not urls:
        logging.error("❌ В файле нет валидных URL!")
        return
    
    # Загружаем уже обработанные
    processed = load_processed_urls()
    
    # Фильтруем необработанные
    to_process = [url for url in urls if url not in processed]
    
    total = len(urls)
    already_done = len(urls) - len(to_process)
    
    logging.info("="*60)
    logging.info(f"📋 BATCH РЕЖИМ: найдено {total} ссылок")
    logging.info(f"✅ Уже обработано: {already_done}")
    logging.info(f"⏳ К обработке: {len(to_process)}")
    logging.info("="*60)
    
    if not to_process:
        logging.info("🎉 Все ссылки уже обработаны!")
        return
    
    # Обрабатываем по одной
    success_count = 0
    failed_count = 0
    
    for idx, url in enumerate(to_process, 1):
        logging.info("")
        logging.info("="*60)
        logging.info(f"📌 [{idx}/{len(to_process)}] Обрабатываю: {url}")
        logging.info("="*60)
        
        try:
            success = process_single_url(url, args)
            if success:
                mark_url_processed(url)
                success_count += 1
                logging.info(f"✅ [{idx}/{len(to_process)}] Успешно обработано")
            else:
                failed_count += 1
                logging.error(f"❌ [{idx}/{len(to_process)}] Ошибка обработки")
                
        except SystemExit as e:
            # Критическая ошибка (например, недостаточно места на диске)
            logging.error(f"🛑 Критическая ошибка: {e}")
            logging.error(f"Остановка на ссылке {idx}/{len(to_process)}")
            raise
        except Exception as e:
            failed_count += 1
            logging.error(f"💥 Неожиданная ошибка при обработке {url}: {e}")
            # Продолжаем со следующей ссылкой
            continue
    
    # Финальный отчёт
    logging.info("")
    logging.info("="*60)
    logging.info(f"🏁 BATCH ЗАВЕРШЁН")
    logging.info(f"✅ Успешно: {success_count}")
    logging.info(f"❌ Ошибок: {failed_count}")
    logging.info("="*60)
    
def main():
    # Настройка логирования в файл и консоль
    setup_logging()
    
    ap = argparse.ArgumentParser(description="YouTube → Рилсы пайплайн. Создайте Сатсанги.txt в корне для batch-обработки.")
    ap.add_argument("--url", help="YouTube url (для обработки одной ссылки)")
    ap.add_argument("--cut-min", type=int, default=int(os.getenv("CUT_MINUTES", "10")))
    ap.add_argument("--analysis-min", type=int, default=int(os.getenv("ANALYSIS_MINUTES", "30")))
    ap.add_argument("--vertical", choices=["smart","static","off"], default=os.getenv("VERT_MODE","smart"))
    ap.add_argument("--static-zoom", type=float, default=float(os.getenv("VERT_STATIC_ZOOM","0.75")))
    ap.add_argument("--target-face", type=float, default=float(os.getenv("VERT_TARGET_FACE","0.25")))
    ap.add_argument("--safety-gain", type=float, default=float(os.getenv("VERT_SAFETY_GAIN","1.4")))
    ap.add_argument("--keep-source", action="store_true", help="не удалять исходник для экономии места")
    args = ap.parse_args()

    # Проверяем наличие файла Сатсанги.txt для batch-обработки
    batch_file = BASE / "Сатсанги.txt"
    
    if batch_file.exists():
        logging.info("📋 Найден файл Сатсанги.txt - запускаю BATCH режим")
        process_batch_from_file(batch_file, args)
        return
    
    # Обычный режим - одна ссылка
    if not args.url:
        ap.error("нужен --url (или создайте файл Сатсанги.txt в корне проекта для batch-обработки)")
    
    # Обрабатываем одну ссылку
    logging.info(f"🔗 Обрабатываю одну ссылку: {args.url}")
    success = process_single_url(args.url, args)
    if success:
        logging.info("✅ Обработка завершена успешно")
        mark_url_processed(args.url)
    else:
        logging.error("❌ Обработка завершена с ошибками")
        sys.exit(1)

if __name__ == "__main__":
    main()
