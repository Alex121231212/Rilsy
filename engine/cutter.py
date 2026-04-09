# cutter.py
# Режем исходник по таймкодам из cuts.json на клипы для транскрибации.
# По умолчанию быстрый режим (-c copy). Для точной резки можно поставить precise=True.
#
# Пример:
#   python cutter.py --video data/video.mp4 --cuts data/cuts.json --out data/cuts

import os
import re
import json
import argparse
import subprocess
from pathlib import Path

# ffmpeg используется как системная зависимость
FFMPEG = "ffmpeg"

def safe_name(s: str) -> str:
    s = s.strip().replace(" ", "_")
    return re.sub(r"[^A-Za-z0-9_\-\.]+", "", s)

def t2s(t: str) -> float:
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)

def run_ffmpeg_fast(src: str, start: str, end: str, out_path: str):
    """
    Быстрая резка (может чуть сместиться к ближайшему кейфрейму). Очень быстрая.
    Аргументы -ss/-to ДО -i.
    """
    cmd = [
        FFMPEG, "-y",
        "-ss", start,
        "-to", end,
        "-i", src,
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        out_path
    ]
    subprocess.run(cmd, check=True)

def run_ffmpeg_precise(src: str, start: str, end: str, out_path: str):
    """
    Точная резка с перекодированием — медленнее, зато ровно по таймкодам.
    Используй для финальных рилсов, НЕ для транскрипции.
    """
    cmd = [
        FFMPEG, "-y",
        "-ss", start,
        "-to", end,
        "-i", src,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        "-avoid_negative_ts", "make_zero",
        out_path
    ]
    subprocess.run(cmd, check=True)

def cut_video_by_timestamps(video_path: str, cuts_json: str, output_folder: str, precise: bool = False):
    Path(output_folder).mkdir(parents=True, exist_ok=True)

    with open(cuts_json, "r", encoding="utf-8") as f:
        cuts = json.load(f)

    for idx, cut in enumerate(cuts, start=1):
        start = cut["start"]
        end = cut["end"]
        title = cut.get("title", f"clip_{idx}")
        out_name = f"{idx:03d}_{safe_name(title)}.mp4"
        out_path = str(Path(output_folder) / out_name)
        print(f"✂️  [{idx:03d}] {start} → {end}  ⇒  {out_name}  ({'precise' if precise else 'fast'})")
        if precise:
            run_ffmpeg_precise(video_path, start, end, out_path)
        else:
            run_ffmpeg_fast(video_path, start, end, out_path)

    print(f"✅ Готово. Нарезанные клипы → {output_folder}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True, help="исходное видео")
    ap.add_argument("--cuts", required=True, help="cuts.json из generate_cuts.py")
    ap.add_argument("--out", default="data/cuts", help="куда складывать клипы")
    ap.add_argument("--precise", action="store_true", help="точная резка (перекодирование)")
    args = ap.parse_args()
    cut_video_by_timestamps(args.video, args.cuts, args.out, precise=args.precise)

if __name__ == "__main__":
    main()
