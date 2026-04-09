#!/usr/bin/env bash
set -euo pipefail

job_dir="$(ls -td "data/jobs"/* 2>/dev/null | head -n 1 || true)"
if [[ -z "${job_dir:-}" || ! -d "$job_dir" ]]; then
  echo "Нет job в data/jobs/*"; exit 1
fi
echo "JOB: $job_dir"

python srt_builder.py \
  --transcript "$job_dir/full_transcript.txt" \
  --episodes   "$job_dir/all_claude_results.json" \
  --out        "$job_dir/subs"

mkdir -p "$job_dir/reels"

find "$job_dir/reels_raw" -type f -name '*.mp4' -print0 | while IFS= read -r -d '' mp4; do
  base="$(basename "$mp4")"
  srt="$job_dir/subs/${base%.mp4}.srt"
  if [[ -f "$srt" ]]; then
    echo "Subs ON: $base"
    python verticalizer.py --src "$mp4" --out "$job_dir/reels/$base" --srt "$srt" --mode crop
  else
    echo "Subs OFF: $base"
    python verticalizer.py --src "$mp4" --out "$job_dir/reels/$base" --mode crop
  fi
done

echo "✅ Готово: $job_dir/reels"

