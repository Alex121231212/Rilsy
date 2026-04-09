# splitter.py
# Точная нарезка финальных рилсов по таймкодам из episodes.json
# Формат episodes.json (единый файл из ai_processor.py):
# {
#   "episodes": [
#     {"start_hms": "00:12:05", "end_hms": "00:12:53", "title": "Почему важно ...", "summary": "Короткая выжимка ..."},
#     ...
#   ],
#   "overall_summary": "Краткое резюме всего видео"
# }
#
# Если start/end приходят в секундах — тоже поддержим. Выход: 01_..., 02_... .mp4
#
# ЗАМЕТКА: Используем локальный ./ffmpeg

from __future__ import annotations
import os
import json
import re
import shlex
import subprocess
from pathlib import Path
from typing import List, Dict, Any, Tuple

# ffmpeg используется как системная зависимость
FFMPEG_BIN = "ffmpeg"

def _hms_to_seconds(hms: str) -> float:
    h, m, s = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)

def _sec_to_hms(sec: float) -> str:
    s = int(round(sec))
    h = s // 3600
    m = (s % 3600) // 60
    s = s % 60
    return f"{h:02d}:{m:02d}:{s:02d}"

def _safe_slug(s: str, max_len: int = 60) -> str:
    s = re.sub(r"\s+", "_", s.strip())
    s = re.sub(r"[^\w\-\.]+", "", s, flags=re.UNICODE)
    if len(s) > max_len:
        s = s[:max_len]
    return s or "clip"

def _parse_episode(ep: Dict[str, Any]) -> Tuple[float, float, str]:
    # Принимаем разные ключи
    if "start_hms" in ep and "end_hms" in ep:
        start = _hms_to_seconds(str(ep["start_hms"]))
        end = _hms_to_seconds(str(ep["end_hms"]))
    elif "start" in ep and "end" in ep:
        # могут быть секунды или hms-строки
        st = ep["start"]
        en = ep["end"]
        start = _hms_to_seconds(st) if isinstance(st, str) and ":" in st else float(st)
        end = _hms_to_seconds(en) if isinstance(en, str) and ":" in en else float(en)
    else:
        raise ValueError(f"Bad episode item (no start/end): {ep}")

    title = str(ep.get("title") or ep.get("name") or "").strip()
    return float(start), float(end), title

def _ffmpeg_cut(src: str, out_path: str, start: float, end: float):
    dur = max(0.01, end - start)
    # точная нарезка с перекодированием (audio+video), совместимое mp4
    cmd = [
        FFMPEG_BIN,
        "-hide_banner", "-y",
        "-ss", f"{start:.3f}",
        "-i", src,
        "-t", f"{dur:.3f}",
        "-map", "0:v:0", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart",
        out_path,
    ]
    subprocess.run(cmd, check=True)

def cut_reels(video_path: str, episodes_json: str, output_dir: str) -> List[str]:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    with open(episodes_json, "r", encoding="utf-8") as f:
        data = json.load(f)

    episodes = data.get("episodes") or data
    if not isinstance(episodes, list):
        raise ValueError("episodes_json: root must have 'episodes' list or be a list")

    links = []
    for i, ep in enumerate(episodes, 1):
        start, end, title = _parse_episode(ep)
        if end <= start:
            continue
        name = f"{i:02d}_{_safe_slug(title) if title else _sec_to_hms(start)}.mp4"
        out_mp4 = str(out / name)
        _ffmpeg_cut(video_path, out_mp4, start, end)
        links.append(out_mp4)

    return links

# CLI для ручной проверки
if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--episodes", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    cut_reels(args.video, args.episodes, args.out)
    print("✅ done")
