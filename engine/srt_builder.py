# srt_builder.py
# Делает SRT для КАЖДОГО финального эпизода из all_claude_results.json,
# используя полный транскрипт (строки по 5с с АБСОЛЮТНЫМИ таймкодами).
# Время в .srt будет РЕЛЯТИВНЫМ (от 00:00:00 для каждого клипа).
#
# Запуск:
#   python srt_builder.py --transcript data/jobs/<job_id>/full_transcript.txt \
#                         --episodes   data/jobs/<job_id>/all_claude_results.json \
#                         --out        data/jobs/<job_id>/subs
#
# На выходе: data/jobs/<job_id>/subs/01_<slug>.srt, 02_<slug>.srt, ...

from __future__ import annotations
import re
import json
import argparse
from pathlib import Path
from typing import List, Dict, Any, Tuple

TIME_RE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})\s*-\s*(\d{2}):(\d{2}):(\d{2})\]\s*(.+)$")

def _hms_to_sec(hms: str) -> float:
    h, m, s = hms.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)

def _sec_to_hms_ms(sec: float) -> str:
    # SRT: HH:MM:SS,mmm
    ms = int(round((sec - int(sec)) * 1000))
    s = int(sec)
    h = s // 3600
    m = (s % 3600) // 60
    s = s % 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def _safe_slug(s: str, max_len: int = 60) -> str:
    import re as _re
    s = (s or "").strip()
    s = _re.sub(r"\s+", "_", s)
    s = _re.sub(r"[^\w\-.]+", "", s, flags=_re.UNICODE)
    return (s[:max_len] or "clip")

def _read_transcript_lines(path: str) -> List[Tuple[float, float, str]]:
    lines: List[Tuple[float, float, str]] = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        m = TIME_RE.match(raw.strip())
        if not m:
            continue
        s = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        e = int(m.group(4)) * 3600 + int(m.group(5)) * 60 + int(m.group(6))
        txt = m.group(7).strip()
        if e > s and txt:
            lines.append((float(s), float(e), txt))
    return lines

def _load_episodes(path: str) -> List[Dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    eps = data.get("episodes") if isinstance(data, dict) else data
    if not isinstance(eps, list):
        raise ValueError("episodes json должен быть массивом объектов или объектом с ключом 'episodes'")
    return eps

def _episode_times(ep: Dict[str, Any]) -> Tuple[float, float]:
    if "start_hms" in ep and "end_hms" in ep:
        return _hms_to_sec(ep["start_hms"]), _hms_to_sec(ep["end_hms"])
    s = ep.get("start"); e = ep.get("end")
    s = _hms_to_sec(s) if isinstance(s, str) and ":" in s else float(s)
    e = _hms_to_sec(e) if isinstance(e, str) and ":" in e else float(e)
    return float(s), float(e)

def _build_srt_for_episode(ep_idx: int, title: str, start_abs: float, end_abs: float,
                           transcript: List[Tuple[float, float, str]], out_dir: Path) -> str:
    rel_blocks: List[Tuple[float, float, str]] = []
    for s, e, txt in transcript:
        # пересечение окна эпизода и 5-сек фраз
        if e <= start_abs or s >= end_abs:
            continue
        rs = max(s, start_abs) - start_abs
        re = min(e, end_abs) - start_abs
        if re - rs <= 0.05:
            continue
        rel_blocks.append((rs, re, txt))

    # сшиваем соседние блоки, если большие паузы отсутствуют (необязательно — можно убрать)
    merged: List[Tuple[float, float, str]] = []
    for b in rel_blocks:
        if not merged:
            merged.append(b); continue
        ps, pe, pt = merged[-1]
        cs, ce, ct = b
        # если «стык» — сольём
        if abs(cs - pe) < 0.01:
            merged[-1] = (ps, ce, (pt + " " + ct).strip())
        else:
            merged.append(b)

    # пишем .srt
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{ep_idx:02d}_{_safe_slug(title) if title else 'clip'}.srt"
    out_path = out_dir / name
    with out_path.open("w", encoding="utf-8") as f:
        for i, (s, e, txt) in enumerate(merged, 1):
            f.write(f"{i}\n{_sec_to_hms_ms(s)} --> {_sec_to_hms_ms(e)}\n{txt}\n\n")
    return str(out_path)

def build_srts(transcript: str, episodes_json: str, out_dir: str) -> None:
    tr = _read_transcript_lines(transcript)
    eps = _load_episodes(episodes_json)
    out = Path(out_dir)
    created = 0
    for i, ep in enumerate(eps, 1):
        s, e = _episode_times(ep)
        if e <= s:
            continue
        title = (ep.get("title") or ep.get("summary") or "").strip()
        path = _build_srt_for_episode(i, title, s, e, tr, out)
        print(f"📝 SRT #{i:02d}: {path}")
        created += 1
    print(f"✅ Всего SRT: {created} → {out}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--transcript", required=True)
    ap.add_argument("--episodes", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    build_srts(args.transcript, args.episodes, args.out)

if __name__ == "__main__":
    main()
