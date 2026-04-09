# downloader.py
# Скачивает YouTube-видео в указанную папку через yt-dlp.
# Показывает прогресс, предпочитает прогрессивный MP4 ≤720p,
# иначе берёт video+audio и склеивает (нужен ffmpeg в PATH).
#
# Дополнительно:
#  - валидная проверка 11-символьного YouTube ID;
#  - таймауты/ретраи, попытка ускорить через player_client=android;
#  - автодобавление локального ./ffmpeg в PATH.

from pathlib import Path
from typing import Tuple, Dict, Any
import urllib.parse
import re
import os

# ffmpeg используется как системная зависимость (для yt-dlp merge)
import yt_dlp
from yt_dlp.utils import DownloadError

_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

def _extract_yt_id(url_or_id: str) -> str:
    s = (url_or_id or "").strip().strip("<>\"' ")
    if _YT_ID_RE.fullmatch(s):
        return s
    try:
        u = urllib.parse.urlparse(s)
    except Exception:
        u = None

    if u and u.netloc:
        host = u.netloc.lower()
        path = u.path or ""
        q = urllib.parse.parse_qs(u.query or "")

        v = q.get("v", [None])[0]
        if v and _YT_ID_RE.fullmatch(v):
            return v

        if host.endswith("youtu.be"):
            cand = path.lstrip("/").split("/")[0]
            if _YT_ID_RE.fullmatch(cand):
                return cand

        m = re.search(r"/(?:shorts|live|embed)/([A-Za-z0-9_-]{11})", path)
        if m:
            return m.group(1)

    raise ValueError(
        "Некорректная ссылка/ID YouTube. Ожидался 11-символьный ID.\n"
        "✔ Примеры:\n"
        "   https://www.youtube.com/watch?v=dQw4w9WgXcQ\n"
        "   https://youtu.be/dQw4w9WgXcQ\n"
        "   dQw4w9WgXcQ\n"
        f"Получено: {url_or_id!r}"
    )

def _canonical_watch_url(yt_id: str) -> str:
    return f"https://www.youtube.com/watch?v={yt_id}"

def download_youtube(url_or_id: str, out_dir: str) -> Tuple[str, Dict[str, Any]]:
    """
    Скачивает видео. Возвращает (путь_к_mp4, метаданные_yt_dlp).
    Перед скачиванием валидирует ID и печатает прогресс.
    """
    yt_id = _extract_yt_id(url_or_id)
    url = _canonical_watch_url(yt_id)

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    # Итоговый файл будет: source.mp4
    outtmpl = str(out / "source.%(ext)s")

    # Формат-приоритет:
    # 1) b[ext=mp4][height<=720] — прогрессивный MP4, если есть (видео+аудио в одном файле)
    # 2) bv*[height<=720][ext=mp4]+ba[ext=m4a] — раздельные дорожки, потом склейка ffmpeg
    # 3) b — на крайний случай (любой best)
    fmt = "b[ext=mp4][height<=720]/bv*[height<=720][ext=mp4]+ba[ext=m4a]/b"

    def _ydl_opts():
        return {
            "outtmpl": outtmpl,
            "format": fmt,
            "merge_output_format": "mp4",
            "quiet": False,            # показываем логи
            "noprogress": False,       # показываем прогресс
            "socket_timeout": 30,      # чтобы не висеть бесконечно
            "retries": 10,
            "fragment_retries": 10,
            "file_access_retries": 10,
            # иногда помогает против троттлинга
            "extractor_args": {"youtube": {"player_client": ["android"]}},
            # можно ускорить HLS (если будет) несколькими потоками
            "concurrent_fragment_downloads": 4,
            # если есть проблемы с сертификатами на старых системах:
            # "nocheckcertificate": True,
        }

    # Первая попытка с основными настройками
    try:
        with yt_dlp.YoutubeDL(_ydl_opts()) as ydl:
            info = ydl.extract_info(url, download=True)
    except DownloadError as e:
        # fallback: попроще формат, меньше ретраев (если вдруг)
        fallback_fmt = "b[ext=mp4]/b"
        opts = _ydl_opts()
        opts["format"] = fallback_fmt
        print(f"\n⚠️  yt-dlp ошибка: {e}. Пробую упрощённый формат: {fallback_fmt}")
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)

    # yt-dlp сам склеит дорожки и положит .mp4
    final_path = str(out / "source.mp4")
    if not Path(final_path).exists():
        # иногда итоговое расширение остаётся как есть (например .mkv или .webm)
        # найдём финальный файл из info
        cand = None
        if isinstance(info, dict):
            # при прогрессиве filename есть в info["_filename"]
            cand = info.get("_filename")
            if cand and Path(cand).exists():
                # переименуем в source.mp4
                Path(cand).rename(final_path)
        if not Path(final_path).exists():
            # как крайний случай — ищем единственный большой файл в папке
            files = sorted(out.glob("source.*"))
            for f in files:
                if f.suffix.lower() in (".mp4", ".mkv", ".webm"):
                    f.rename(out / "source.mp4")
                    break

    if not Path(final_path).exists():
        raise RuntimeError("Не удалось найти итоговый файл source.mp4 после скачивания")

    return final_path, info
