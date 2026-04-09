# generate_cuts.py
# Минимальный модуль: узнаём длительность через ./ffmpeg и режем на равные куски.
# Выход: cuts.json со списком {"start","end","title"}.
#
# Пример:
#   python generate_cuts.py data/video.mp4 --minutes 10 --out data/cuts.json

import subprocess
import json
import math
import re
import argparse
from pathlib import Path

# ffmpeg используется как системная зависимость
FFMPEG = "ffmpeg"

DUR_RE = re.compile(r"Duration:\s*(\d{2}):(\d{2}):(\d{2})\.(\d+)")

def seconds_to_timecode(sec: float) -> str:
    s = int(round(sec))
    h = s // 3600
    m = (s % 3600) // 60
    s = s % 60
    return f"{h:02d}:{m:02d}:{s:02d}"

def get_video_duration(video_path: str) -> float:
    """
    Парсим stderr от `ffmpeg -i` и вытаскиваем Duration: HH:MM:SS.xx
    Это надёжно работает без ffprobe.
    """
    cmd = [FFMPEG, "-i", video_path, "-hide_banner"]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out = r.stderr or r.stdout
    m = DUR_RE.search(out)
    if not m:
        raise RuntimeError(f"Не удалось разобрать длительность из ffmpeg вывода.\n{out[:500]}")
    hh, mm, ss, frac = m.groups()
    total = int(hh) * 3600 + int(mm) * 60 + int(ss) + (int(frac) / (10 ** len(frac)))
    return float(total)

def generate_cuts_json(video_path: str, chunk_minutes: int = 10, output_json: str = "data/cuts.json", title_prefix: str = "clip") -> list:
    Path(output_json).parent.mkdir(parents=True, exist_ok=True)
    duration = get_video_duration(video_path)
    chunk_seconds = chunk_minutes * 60
    n = max(1, math.ceil(duration / chunk_seconds))
    cuts = []
    for i in range(n):
        start_sec = i * chunk_seconds
        end_sec = min((i + 1) * chunk_seconds, duration)
        cuts.append({
            "start": seconds_to_timecode(start_sec),
            "end":   seconds_to_timecode(end_sec),
            "title": f"{title_prefix}_{i+1}"
        })
    with open(output_json, "w", encoding="utf-8") as f:
        json.dump(cuts, f, indent=2, ensure_ascii=False)
    print(f"✅ Сгенерирован {output_json} ({len(cuts)} клипов). Длительность видео ~ {seconds_to_timecode(duration)}")
    return cuts

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", help="путь к исходному видео")
    ap.add_argument("--minutes", type=int, default=10, help="длина куска в минутах")
    ap.add_argument("--out", default="data/cuts.json", help="путь к cuts.json")
    args = ap.parse_args()
    generate_cuts_json(args.video, chunk_minutes=args.minutes, output_json=args.out)

if __name__ == "__main__":
    main()
