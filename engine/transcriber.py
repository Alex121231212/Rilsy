# transcriber.py
# OpenAI Whisper (CPU/без GPU). Настройки из .env:
#   TRANSCRIBE_MODEL=base|small|medium|large-v3   (по умолчанию base)
#   TRANSCRIBE_DEVICE=cpu|cuda                    (по умолчанию cpu)
#   WHISPER_CACHE_DIR=./models/whisper           (куда качать модель)
#   TRANSCRIBE_WINDOW_SEC=5                      (длина окна таймкодов; по умолчанию 5)
#
# Пример:
#   python transcriber.py --chunks data/cuts --cuts_json data/cuts.json --out data/full_transcript.txt --window-sec 5

import os
import re
import json
import argparse
from pathlib import Path

# ffmpeg используется как системная зависимость (для whisper)

# подхватим .env, если python-dotenv установлен (не обязательно)
try:
    from dotenv import load_dotenv  # type: ignore
    load_dotenv()
except Exception:
    pass

import whisper  # type: ignore

TIME_LINE_RE = re.compile(
    r"^\[(\d{2}):(\d{2}):(\d{2})\s*-\s*(\d{2}):(\d{2}):(\d{2})\]\s*(.*)$"
)

def seconds_to_time_str(seconds: float) -> str:
    s = int(round(seconds))
    h = s // 3600
    m = (s % 3600) // 60
    s = s % 60
    return f"{h:02d}:{m:02d}:{s:02d}"

def load_cuts(cuts_json: str) -> list[dict]:
    with open(cuts_json, "r", encoding="utf-8") as f:
        return json.load(f)

def transcribe_chunks_by_30s(
    chunks_folder: str,
    cuts_json: str,
    output_file: str,
    model_size: str | None = None,
    device: str | None = None,
    window_sec: int | None = None,
):
    """
    ВАЖНО: window_sec — длина окна агрегации для строк транскрипта (по умолчанию 5 секунд).
    """
    # читаем настройки из .env, если не передали явно
    model_size = model_size or os.getenv("TRANSCRIBE_MODEL", "base")
    device = device or os.getenv("TRANSCRIBE_DEVICE", "cpu")
    cache_dir = os.getenv("WHISPER_CACHE_DIR", os.path.expanduser("~/.cache/whisper"))
    if window_sec is None:
        try:
            window_sec = int(os.getenv("TRANSCRIBE_WINDOW_SEC", "5"))
        except ValueError:
            window_sec = 5

    Path(output_file).parent.mkdir(parents=True, exist_ok=True)
    Path(cache_dir).mkdir(parents=True, exist_ok=True)

    cuts = load_cuts(cuts_json)
    files = sorted([p for p in Path(chunks_folder).glob("*.mp4")])

    print(f"🎤 whisper model='{model_size}' device='{device}' cache='{cache_dir}'  WINDOW_SEC={window_sec}")

    # Скачиваем/грузим модель в локальный кэш
    model = whisper.load_model(name=model_size, device=device, download_root=cache_dir)

    transcript_lines: list[str] = []
    window_start_abs: float | None = None
    window_text: list[str] = []

    def flush_window(until_abs: float):
        nonlocal window_start_abs, window_text
        if window_start_abs is None:
            return
        merged = " ".join(window_text).strip()
        if merged:
            line = f"[{seconds_to_time_str(window_start_abs)} - {seconds_to_time_str(until_abs)}] {merged}"
            transcript_lines.append(line)
        window_start_abs = None
        window_text = []

    for idx, path in enumerate(files, start=1):
        # абсолютный оффсет начала клипа из cuts.json по индексу
        start_abs = 0.0
        if idx - 1 < len(cuts):
            h, m, s = cuts[idx - 1]["start"].split(":")
            start_abs = int(h) * 3600 + int(m) * 60 + float(s)

        print(f"▶️  [{idx:03d}/{len(files)}] {path.name}  (offset={seconds_to_time_str(start_abs)})")

        # Без прогресса, но стабильно
        result = model.transcribe(str(path), verbose=False, condition_on_previous_text=False)

        last_abs = start_abs
        for seg in result.get("segments", []):
            s_start = float(seg.get("start", 0.0))
            s_end   = float(seg.get("end", 0.0))
            text    = str(seg.get("text", "")).strip()
            abs_s = start_abs + s_start
            abs_e = start_abs + s_end
            last_abs = abs_e

            if window_start_abs is None:
                window_start_abs = abs_s

            # если окно переполнено — сбрасываем
            if abs_e - window_start_abs >= window_sec:
                if text:
                    window_text.append(text)
                flush_window(abs_e)
            else:
                if text:
                    window_text.append(text)

        # если это последний клип — сбросим то, что осталось
        if idx == len(files) and window_start_abs is not None:
            flush_window(last_abs)

    with open(output_file, "w", encoding="utf-8") as f:
        for line in transcript_lines:
            f.write(line + "\n")

    print(f"✅ Итоговая транскрипция сохранена → {output_file} (строк: {len(transcript_lines)})")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunks", default="data/cuts", help="папка с клипами")
    ap.add_argument("--cuts_json", default="data/cuts.json", help="cuts.json для оффсетов")
    ap.add_argument("--out", default="data/full_transcript.txt", help="итоговый файл")
    ap.add_argument("--model", default=None, help="override модели (base/small/medium/large-v3)")
    ap.add_argument("--device", default=None, help="cpu/cuda")
    ap.add_argument("--window-sec", type=int, default=None, help="длина окна таймкодов в секундах (по умолчанию 5)")
    args = ap.parse_args()
    transcribe_chunks_by_30s(
        args.chunks,
        args.cuts_json,
        args.out,
        model_size=args.model,
        device=args.device,
        window_sec=args.window_sec,
    )


def transcribe_chunks_by_5s(chunks_dir: str, cuts_json: str, out_txt: str, model_size: str = "small"):
    """
    Транскрибирует видео-чанки из каталога chunks_dir.
    Делает таймкоды каждые 5 секунд, собирает общий транскрипт.
    """
    import whisper
    from pathlib import Path
    import json

    device = "cpu"  # можно "cuda", если есть GPU
    model = whisper.load_model(model_size, device=device)

    cuts = json.loads(Path(cuts_json).read_text(encoding="utf-8"))
    out = Path(out_txt)
    out.parent.mkdir(parents=True, exist_ok=True)

    with open(out, "w", encoding="utf-8") as fout:
        for i, cut in enumerate(cuts):
            mp4 = Path(chunks_dir) / f"{i:03d}_chunk_{i}.mp4"
            if not mp4.exists():
                continue
            print(f"▶️  [{i+1:03d}/{len(cuts)}] {mp4.name} (offset={cut['start']})")
            result = model.transcribe(str(mp4), verbose=False, word_timestamps=False, condition_on_previous_text=False)
            # таймкоды каждые 5с
            for seg in result["segments"]:
                start = seg["start"] + cut["start"]
                end = seg["end"] + cut["start"]
                text = seg["text"].strip()
                fout.write(f"{start:.1f}–{end:.1f}\t{text}\n")

    print(f"✅ Итоговая транскрипция сохранена → {out}")


if __name__ == "__main__":
    main()
