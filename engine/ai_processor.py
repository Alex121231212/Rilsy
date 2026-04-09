# ai_processor.py
# Анализ транскрипта крупными окнами (по умолчанию 30 минут) через DeepInfra/Claude.
# Требует .env:
#   DEEPINFRA_KEY=...
#   ANALYSIS_MINUTES=30                # размер окна анализа
#   CLAUDE_PROMPT_FILE=prompts/ru_reels_prompt.md   # опционально — файл с инструкцией
#
# ВАЖНО: включаем Anthropic Prompt Caching.
#   - ставим заголовок: anthropic-beta: prompt-caching-2024-07-31
#   - в system-контенте ставим cache_control={"type": "ephemeral"}
#
# Входной транскрипт: строки вида
#   [HH:MM:SS - HH:MM:SS] текст...
#
# Выход (единый JSON), например:
# {
#   "episodes": [
#     {"start_hms":"00:12:05","end_hms":"00:12:53","title":"...", "summary":"..."},
#     ...
#   ],
#   "overall_summary":"..."
# }

from __future__ import annotations
import os
import re
import json
import math
import time
import argparse
from pathlib import Path
from typing import List, Dict, Any, Tuple, Optional

import requests

# .env (если есть)
try:
    from dotenv import load_dotenv, find_dotenv  # type: ignore
    load_dotenv(find_dotenv(usecwd=True))
except Exception:
    pass

COMETA_URL = "https://api.cometapi.com/v1/chat/completions"
MODEL = os.getenv("CLAUDE_MODEL", "grok-4-1-fast-non-reasoning")

# ---------- utils ----------

LINE_RE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})\s*-\s*(\d{2}):(\d{2}):(\d{2})\]\s*(.+)$")

def hms_to_sec(h: str, m: str, s: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s)

def sec_to_hms(sec: float) -> str:
    s = int(round(sec))
    hh = s // 3600
    mm = (s % 3600) // 60
    ss = s % 60
    return f"{hh:02d}:{mm:02d}:{ss:02d}"

def read_transcript(path: str) -> List[Dict[str, Any]]:
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            m = LINE_RE.match(ln)
            if not m:
                continue
            s = hms_to_sec(*m.groups()[:3])
            e = hms_to_sec(*m.groups()[3:6])
            txt = m.group(7).strip()
            rows.append({"start": s, "end": e, "text": txt})
    return rows

def group_windows(rows: List[Dict[str, Any]], minutes: int) -> List[Tuple[float, float, List[Dict[str, Any]]]]:
    if not rows:
        return []
    total_end = max(r["end"] for r in rows)
    win = minutes * 60.0
    windows = []
    t = 0.0
    while t < total_end:
        w_start, w_end = t, min(t + win, total_end)
        part = [r for r in rows if r["start"] < w_end and r["end"] > w_start]
        windows.append((w_start, w_end, part))
        t += win
    return windows

def load_prompt_file(path: Optional[str]) -> str:
    # Если путь не указан или пустой, используем дефолтный файл
    if not path:
        path = "prompts/ru_reels_prompt.md"
    
    if Path(path).exists():
        return Path(path).read_text(encoding="utf-8")
    
    # Критическая ошибка: файл с промптом не найден
    raise FileNotFoundError(
        f"❌ Файл с промптом не найден: {path}\n"
        f"Убедитесь что файл prompts/ru_reels_prompt.md существует в проекте.\n"
        f"Или укажите путь через переменную CLAUDE_PROMPT_FILE в .env"
    )

def json_from_text(txt: str) -> Dict[str, Any]:
    # убираем мусор вроде ```json, ``` , префиксы 'json', 'josn""', и т.п.
    t = txt.strip()
    t = re.sub(r"^```(?:json)?", "", t, flags=re.IGNORECASE).strip()
    t = re.sub(r"```$", "", t).strip()
    t = re.sub(r"^(json|josn|jsonp)\s*[:=]*\s*", "", t, flags=re.IGNORECASE).strip()

    # находим самый длинный JSON-объект
    first = t.find("{")
    last = t.rfind("}")
    if first != -1 and last != -1 and last > first:
        cand = t[first:last+1]
        try:
            return json.loads(cand)
        except Exception:
            pass

    # fallback: попытка выловить {"episodes": ...}
    m = re.search(r"\{[^{}]*\"episodes\"\s*:\s*\[.*\}\s*$", t, flags=re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass

    # крайний случай
    raise ValueError(f"Не удалось распарсить JSON из ответа Claude:\n{txt[:500]}")

def merge_episodes(all_eps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    # нормализуем, убираем дубликаты/пересечения по старту/концу
    # ВАЖНО: фильтруем по integrity_score >= 7
    norm = []
    seen = set()
    filtered_count = 0
    
    for ep in all_eps:
        # Проверяем integrity_score (если есть)
        integrity = ep.get("integrity_score", 10)  # по умолчанию 10 если не указан
        if integrity < 7:
            filtered_count += 1
            print(f"🚫 Отфильтрован эпизод с integrity_score={integrity}: {ep.get('title', 'без названия')[:50]}")
            continue
        
        # поддержка и сек, и hms
        if "start_hms" in ep:
            st = ep["start_hms"]
            en = ep["end_hms"]
            s = hms_to_sec(*st.split(":"))
            e = hms_to_sec(*en.split(":"))
        else:
            s = ep.get("start")
            e = ep.get("end")
            if isinstance(s, str) and ":" in s: s = hms_to_sec(*s.split(":"))
            if isinstance(e, str) and ":" in e: e = hms_to_sec(*e.split(":"))
        s = float(s); e = float(e)
        if e <= s: continue
        key = (int(s), int(e))
        if key in seen: continue
        seen.add(key)
        norm.append({
            "start_hms": sec_to_hms(s),
            "end_hms": sec_to_hms(e),
            "title": (ep.get("title") or "").strip(),
            "summary": (ep.get("summary") or "").strip(),
            "integrity_score": integrity,  # сохраняем для отладки
        })
    
    if filtered_count > 0:
        print(f"✂️ Отфильтровано эпизодов с низкой целостностью (integrity_score < 7): {filtered_count}")
    
    norm.sort(key=lambda x: x["start_hms"])
    return norm

def call_claude_cached(prompt_text: str, chunk_text: str, prev_chunk_summary: Optional[str], timeout: int = 180) -> Dict[str, Any]:
    """
    Вызываем DeepInfra OpenAI-совместимый endpoint, включая Prompt Caching.
    - Ставим заголовок anthropic-beta: prompt-caching-2024-07-31
    - В system-контенте ставим cache_control={"type":"ephemeral"}
    - Передаём краткий summary прошлого блока как контекст (assistant-сообщение)
    """
    key = os.getenv("COMETA_API_KEY", "").strip()
    if not key:
        raise RuntimeError("COMETA_API_KEY пуст")

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": prompt_text},
    ]

    if prev_chunk_summary:
        messages.append({
            "role": "assistant",
            "content": [
                {"type": "text", "text": f"Суммарный контекст предыдущего блока:\n{prev_chunk_summary}\n(используй как контекст, не повторяй в ответе)."}
            ]
        })

    # Текст текущего окна. Просим СТРОГИЙ JSON без обвязки.
    user_text = (
        "Ниже транскрипт фрагмента (с абсолютными таймкодами). "
        "Верни СТРОГО JSON без кода, без ``` и префиксов. "
        "Ключи: episodes (список) и chunk_summary (строка, 1–3 предложения). "
        "ОБЯЗАТЕЛЬНО: для каждого эпизода добавь поле integrity_score от 1 до 10. "
        "ВАЖНО: возвращай ТОЛЬКО эпизоды с integrity_score ≥ 7! "
        "В episodes отбирай короткие моменты 30–60 секунд с чётким тезисом/хитом. "
        "ЦЕЛОСТНОСТЬ МЫСЛИ: каждый эпизод = самодостаточная история с началом, серединой, концом. "
        "КАЧЕСТВО > КОЛИЧЕСТВО: лучше меньше, но целостных эпизодов с высоким integrity_score. "
        "ПРОВЕРЬ ДЛИТЕЛЬНОСТЬ каждого эпизода: должно быть 30-60 секунд! "
        "Структура элемента: {\"start_hms\":\"HH:MM:SS\",\"end_hms\":\"HH:MM:SS\",\"title\":\"...\",\"summary\":\"...\",\"integrity_score\":8}.\n\n"
        f"{chunk_text}"
    )

    messages.append({
        "role": "user",
        "content": [{"type": "text", "text": user_text}]
    })

    body = {
        "model": MODEL,
        "messages": messages,
        # просим JSON-режим, если провайдер поддерживает
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
        "max_tokens": 4096,  # увеличено для длинных транскриптов с многими эпизодами
    }

    # простые ретраи на 429/5xx и ошибки парсинга JSON
    for attempt in range(1, 6):
        try:
            r = requests.post(COMETA_URL, headers=headers, json=body, timeout=timeout)
            if r.status_code in (429,) or 500 <= r.status_code < 600:
                wait = min(20, attempt * 3)
                time.sleep(wait)
                continue
            r.raise_for_status()
            j = r.json()
            text = j["choices"][0]["message"]["content"]
            
            # Пытаемся распарсить JSON
            try:
                result = json_from_text(text)
                # Проверяем что JSON содержит нужные поля
                if "episodes" not in result:
                    raise ValueError("JSON не содержит поле 'episodes'")
                return result
            except (ValueError, json.JSONDecodeError) as parse_err:
                # Если это последняя попытка - падаем с ошибкой
                if attempt == 5:
                    print(f"❌ Не удалось распарсить JSON после {attempt} попыток")
                    print(f"💥 Ошибка: {parse_err}")
                    print(f"📄 Ответ Claude (первые 1000 символов):\n{text[:1000]}")
                    raise
                # Иначе - пробуем ещё раз
                print(f"⚠️ Попытка {attempt}/5: JSON невалиден, повторяю запрос через {2 * attempt}с...")
                time.sleep(2 * attempt)
                continue
                
        except requests.RequestException as e:
            if attempt == 5:
                raise
            time.sleep(2 * attempt)

    raise RuntimeError("Claude call failed after retries")

def refine_episodes(
    rows: List[Dict[str, Any]],
    episodes: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Второй проход: уточняет границы эпизодов по окружающему контексту.
    Для каждого батча эпизодов берём ±90 сек транскрипта и просим AI
    проверить/подвинуть start_hms/end_hms к границам предложений.
    """
    if not episodes:
        return episodes

    print(f"🔍 Уточняю границы {len(episodes)} эпизодов (2-й проход)...")

    refine_system = (
        "Ты уточняешь границы эпизодов для рилсов.\n"
        "Для каждого эпизода:\n"
        "1. Проверь по транскрипту — начинается ли с НАЧАЛА мысли (не с середины фразы)\n"
        "2. Заканчивается ли на ЗАВЕРШЕНИИ мысли (не обрывается)\n"
        "3. Длительность 30–60 секунд\n"
        "Если границы неточные — сдвинь start_hms/end_hms к ближайшей границе предложения.\n"
        "Верни СТРОГО JSON: {\"episodes\": [...]}.\n"
        "Сохрани ВСЕ поля (title, summary, integrity_score), меняй только start_hms/end_hms."
    )

    refined: List[Dict[str, Any]] = []
    batch_size = 4

    for i in range(0, len(episodes), batch_size):
        batch = episodes[i : i + batch_size]

        # Контекст: ±90 сек вокруг крайних эпизодов батча
        min_s = min(hms_to_sec(*ep["start_hms"].split(":")) for ep in batch) - 90
        max_e = max(hms_to_sec(*ep["end_hms"].split(":")) for ep in batch) + 90
        min_s = max(0, min_s)

        ctx_rows = [r for r in rows if r["end"] > min_s and r["start"] < max_e]
        ctx_text = "\n".join(
            f"[{sec_to_hms(r['start'])} - {sec_to_hms(r['end'])}] {r['text']}"
            for r in ctx_rows
        )

        eps_json = json.dumps(batch, ensure_ascii=False, indent=2)
        user_text = (
            f"ЭПИЗОДЫ ДЛЯ УТОЧНЕНИЯ:\n{eps_json}\n\n"
            f"ТРАНСКРИПТ (контекст):\n{ctx_text}"
        )

        try:
            resp = call_claude_cached(refine_system, user_text, None)
            refined_eps = resp.get("episodes", batch)
            if isinstance(refined_eps, list) and len(refined_eps) > 0:
                refined.extend(refined_eps)
                adj = sum(
                    1
                    for old, new in zip(batch, refined_eps)
                    if old.get("start_hms") != new.get("start_hms")
                    or old.get("end_hms") != new.get("end_hms")
                )
                if adj:
                    print(f"  ✏️  Батч {i // batch_size + 1}: скорректировано {adj}/{len(batch)} эпизодов")
            else:
                refined.extend(batch)
        except Exception as e:
            print(f"⚠️ Ошибка уточнения батча {i // batch_size + 1}: {e}")
            refined.extend(batch)

    print(f"✅ Уточнение завершено: {len(refined)} эпизодов")
    return refined


def build_chunk_text(rows: List[Dict[str, Any]]) -> str:
    # склеиваем в компактный текст (каждая строка — как в исходном транскрипте)
    parts = []
    for r in rows:
        parts.append(f"[{sec_to_hms(r['start'])} - {sec_to_hms(r['end'])}] {r['text']}")
    return "\n".join(parts)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--transcript", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--minutes", type=int, default=int(os.getenv("ANALYSIS_MINUTES", "30")),
                   help="размер окна анализа в минутах (по умолчанию .env ANALYSIS_MINUTES или 30)")
    ap.add_argument("--prompt-file", default=os.getenv("CLAUDE_PROMPT_FILE", "prompts/ru_reels_prompt.md"),
                    help="файл с инструкцией (по умолчанию prompts/ru_reels_prompt.md)")
    args = ap.parse_args()

    rows = read_transcript(args.transcript)
    if not rows:
        raise SystemExit("Пустой транскрипт")

    prompt_text = load_prompt_file(args.prompt_file)
    windows = group_windows(rows, args.minutes)
    print(f"🧮 Окон анализа: {len(windows)} по {args.minutes} мин")

    all_eps: List[Dict[str, Any]] = []
    chunk_summaries: List[str] = []
    prev_sum: Optional[str] = None

    for i, (ws, we, part) in enumerate(windows, 1):
        print(f"▶️  Блок {i}/{len(windows)} [{sec_to_hms(ws)} - {sec_to_hms(we)}] → Claude …")
        chunk_text = build_chunk_text(part)
        resp = call_claude_cached(prompt_text, chunk_text, prev_sum)
        eps = resp.get("episodes") or []
        chunk_summary = (resp.get("chunk_summary") or "").strip()
        if chunk_summary:
            chunk_summaries.append(chunk_summary)
            prev_sum = chunk_summary  # тянем контекст на следующий шаг
        # аккумулируем рилсы
        if isinstance(eps, list):
            all_eps.extend(eps)

    merged = merge_episodes(all_eps)

    # --- Второй проход: уточняем границы ---
    if merged:
        merged = refine_episodes(rows, merged)
        merged = merge_episodes(merged)

    # финальный общий summary (опциональный шаг, дёшево: суммаризируем только summaries)
    overall_summary = ""
    if chunk_summaries:
        try:
            overall_prompt = (
                "Суммаризируй коротко (3–6 предложений) всё видео по выжимкам блоков ниже. "
                "Говори по-делу, без вводных фраз:\n\n" + "\n\n".join(f"- {s}" for s in chunk_summaries)
            )
            resp2 = call_claude_cached(
                prompt_text="Ты делаешь короткое итоговое резюме. Отвечай кратко, ёмко.",
                chunk_text=overall_prompt,
                prev_chunk_summary=None,
            )
            # здесь ответ может прийти и просто строкой; обработаем мягко
            if isinstance(resp2, dict) and "chunk_summary" in resp2 and isinstance(resp2["chunk_summary"], str):
                overall_summary = resp2["chunk_summary"].strip()
            else:
                # попробуем вытащить content raw, если это был не-JSON
                overall_summary = overall_prompt[:0]  # пустая строка по умолчанию
        except Exception:
            pass

    out_obj = {
        "episodes": merged,
        "overall_summary": overall_summary,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out_obj, f, ensure_ascii=False, indent=2)

    print(f"🎉  Итоговый файл сохранён → {args.out}  (эпизодов: {len(merged)})")

def run_ai_processor(transcript_path: str, output_path: str, minutes: int = 30) -> None:
    """
    Программный интерфейс для main.py
    Анализирует транскрипт и сохраняет эпизоды в JSON
    """
    
    rows = read_transcript(transcript_path)
    if not rows:
        raise SystemExit("Пустой транскрипт")

    prompt_file = os.getenv("CLAUDE_PROMPT_FILE", "prompts/ru_reels_prompt.md")
    prompt_text = load_prompt_file(prompt_file)
    windows = group_windows(rows, minutes)
    
    print(f"🧮 Окон анализа: {len(windows)} по {minutes} мин")

    all_eps: List[Dict[str, Any]] = []
    chunk_summaries: List[str] = []
    prev_sum: Optional[str] = None

    for i, (ws, we, part) in enumerate(windows, 1):
        print(f"▶️  Блок {i}/{len(windows)} [{sec_to_hms(ws)} - {sec_to_hms(we)}] → Claude …")
        chunk_text = build_chunk_text(part)
        resp = call_claude_cached(prompt_text, chunk_text, prev_sum)
        eps = resp.get("episodes") or []
        chunk_summary = (resp.get("chunk_summary") or "").strip()
        if chunk_summary:
            chunk_summaries.append(chunk_summary)
            prev_sum = chunk_summary  # тянем контекст на следующий шаг
        # аккумулируем рилсы
        if isinstance(eps, list):
            all_eps.extend(eps)

    merged = merge_episodes(all_eps)

    # --- Второй проход: уточняем границы ---
    if merged:
        merged = refine_episodes(rows, merged)
        # Повторный merge на случай если refinement сдвинул границы
        merged = merge_episodes(merged)

    # финальный общий summary (опциональный шаг)
    overall_summary = ""
    if chunk_summaries:
        try:
            overall_prompt = (
                "Суммаризируй коротко (3–6 предложений) всё видео по выжимкам блоков ниже. "
                "Говори по-делу, без вводных фраз:\n\n" + "\n\n".join(f"- {s}" for s in chunk_summaries)
            )
            resp2 = call_claude_cached(
                prompt_text="Ты делаешь короткое итоговое резюме. Отвечай кратко, ёмко.",
                chunk_text=overall_prompt,
                prev_chunk_summary=None,
            )
            if isinstance(resp2, dict) and "chunk_summary" in resp2 and isinstance(resp2["chunk_summary"], str):
                overall_summary = resp2["chunk_summary"].strip()
        except Exception:
            pass

    out_obj = {
        "episodes": merged,
        "overall_summary": overall_summary,
    }

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(out_obj, f, ensure_ascii=False, indent=2)

    print(f"🎉 Итоговый файл сохранён → {output_path} (эпизодов: {len(merged)})")

if __name__ == "__main__":
    main()
