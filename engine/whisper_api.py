# whisper_api.py
# Транскрибация через DeepInfra API с моделью openai/whisper-large-v3-turbo
# Возвращает таймкоды каждые 5 секунд в формате [HH:MM:SS - HH:MM:SS] текст

import os
import re
import json
import time
import argparse
from pathlib import Path
from typing import List, Dict, Any, Optional

import requests
import transcript_backup

# подхватим .env, если python-dotenv установлен
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

DEEPINFRA_URL = "https://api.deepinfra.com/v1/openai/audio/transcriptions"
MODEL = "openai/whisper-large-v3-turbo"

def seconds_to_time_str(seconds: float) -> str:
    """Конвертация секунд в HH:MM:SS"""
    s = int(round(seconds))
    h = s // 3600
    m = (s % 3600) // 60
    s = s % 60
    return f"{h:02d}:{m:02d}:{s:02d}"

def load_cuts(cuts_json: str) -> List[Dict[str, Any]]:
    """Загрузка cuts.json"""
    with open(cuts_json, "r", encoding="utf-8") as f:
        return json.load(f)

def time_str_to_seconds(time_str: str) -> float:
    """Конвертация HH:MM:SS в секунды"""
    h, m, s = time_str.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)

def transcribe_with_deepinfra_api(
    audio_path: str, 
    language: str = "ru",
    timeout: int = 300
) -> Dict[str, Any]:
    """
    Транскрибация одного аудио файла через DeepInfra API
    Возвращает результат с сегментами и таймкодами
    """
    
    key = os.getenv("DEEPINFRA_KEY", "").strip()
    if not key:
        raise RuntimeError("DEEPINFRA_KEY пуст в переменных окружения")
    
    headers = {"Authorization": f"Bearer {key}"}
    
    # Проверяем существование файла
    if not Path(audio_path).exists():
        raise FileNotFoundError(f"Аудио файл не найден: {audio_path}")
    
    print(f"🎤 Отправляю {Path(audio_path).name} в DeepInfra API...")
    
    # Ретраи для стабильности
    for attempt in range(1, 4):
        try:
            with open(audio_path, "rb") as audio_file:
                files = {"file": audio_file}
                data = {
                    "model": MODEL,
                    "language": language,
                    "response_format": "verbose_json",
                    "timestamp_granularities": "segment"
                }
                
                response = requests.post(
                    DEEPINFRA_URL, 
                    headers=headers, 
                    files=files, 
                    data=data,
                    timeout=timeout
                )
                
                if response.status_code == 429:
                    wait_time = min(30, attempt * 10)
                    print(f"⏳ Rate limit, ждем {wait_time}с...")
                    time.sleep(wait_time)
                    continue
                
                response.raise_for_status()
                result = response.json()
                
                print(f"✅ Транскрибация завершена: {len(result.get('segments', []))} сегментов")
                return result
                
        except requests.RequestException as e:
            if attempt == 3:
                raise RuntimeError(f"Ошибка API после {attempt} попыток: {e}")
            print(f"⚠️  Попытка {attempt} неудачна, повторяю...")
            time.sleep(attempt * 2)
    
    raise RuntimeError("Не удалось выполнить транскрибацию")

def split_segments_by_window(
    segments: List[Dict[str, Any]], 
    start_offset: float, 
    window_sec: int = 5
) -> List[str]:
    """
    УЛУЧШЕННАЯ постобработка: разбивает сегменты Whisper на фиксированные окна по window_sec секунд
    Whisper API возвращает сегменты по фразам, а нам нужны ровные 5-сек окна для Claude
    """
    
    if not segments:
        return []
    
    # Собираем все слова с абсолютными таймкодами
    all_words = []
    for seg in segments:
        seg_start = float(seg.get("start", 0.0)) + start_offset
        seg_end = float(seg.get("end", 0.0)) + start_offset
        text = str(seg.get("text", "")).strip()
        
        if text:
            all_words.append({
                "start": seg_start,
                "end": seg_end,
                "text": text
            })
    
    if not all_words:
        return []
    
    # Определяем границы
    total_start = all_words[0]["start"]
    total_end = all_words[-1]["end"]
    
    # Создаем фиксированные 5-секундные окна
    lines = []
    current_time = total_start
    
    while current_time < total_end:
        window_start = current_time
        window_end = min(current_time + window_sec, total_end)
        
        # Собираем все слова, которые попадают в это окно
        window_texts = []
        for word in all_words:
            # Слово попадает в окно, если его начало или середина в диапазоне
            word_center = (word["start"] + word["end"]) / 2
            if window_start <= word_center < window_end:
                window_texts.append(word["text"])
        
        # Создаем строку для этого окна
        if window_texts:
            merged_text = " ".join(window_texts).strip()
            if merged_text:
                start_str = seconds_to_time_str(window_start)
                end_str = seconds_to_time_str(window_end)
                lines.append(f"[{start_str} - {end_str}] {merged_text}")
        
        current_time += window_sec
    
    return lines

def transcribe_chunks_with_api(
    chunks_folder: str,
    cuts_json: str, 
    output_file: str,
    window_sec: int = 5,
    language: str = "ru",
    video_title: str = "Unknown Video",
    video_url: Optional[str] = None,
    job_id: Optional[str] = None
) -> None:
    """
    Основная функция транскрибации чанков через API
    Замена для transcriber.transcribe_chunks_by_5s
    """
    
    print(f"🎤 Начинаю транскрибацию через DeepInfra API")
    print(f"📁 Папка чанков: {chunks_folder}")
    print(f"📄 Cuts JSON: {cuts_json}")
    print(f"⏰ Размер окна: {window_sec} секунд")
    
    # Создаем выходную папку
    Path(output_file).parent.mkdir(parents=True, exist_ok=True)
    
    # Загружаем информацию о чанках
    cuts = load_cuts(cuts_json)
    
    # Находим все MP4 файлы в папке чанков
    chunks_dir = Path(chunks_folder)
    mp4_files = sorted(chunks_dir.glob("*.mp4"))
    
    if not mp4_files:
        raise FileNotFoundError(f"Не найдено MP4 файлов в {chunks_folder}")
    
    print(f"📦 Найдено {len(mp4_files)} чанков для обработки")
    
    all_transcript_lines = []
    all_original_responses = []  # Для сохранения оригинальных ответов Whisper
    
    for idx, mp4_path in enumerate(mp4_files):
        # Определяем временной оффсет для этого чанка
        start_offset = 0.0
        if idx < len(cuts):
            start_time_str = cuts[idx]["start"]
            start_offset = time_str_to_seconds(start_time_str)
        
        print(f"▶️  [{idx+1:03d}/{len(mp4_files)}] {mp4_path.name} (offset={seconds_to_time_str(start_offset)})")
        
        try:
            # Транскрибируем чанк через API
            result = transcribe_with_deepinfra_api(str(mp4_path), language=language)
            segments = result.get("segments", [])
            
            # Сохраняем оригинальный ответ для backup
            chunk_response = {
                "chunk_index": idx,
                "chunk_file": mp4_path.name,
                "start_offset": start_offset,
                "whisper_result": result
            }
            all_original_responses.append(chunk_response)
            
            # Разбиваем на окна и добавляем к общему транскрипту
            chunk_lines = split_segments_by_window(segments, start_offset, window_sec)
            all_transcript_lines.extend(chunk_lines)
            
            print(f"✅ Обработано: {len(chunk_lines)} строк транскрипта")
            
        except Exception as e:
            print(f"❌ Ошибка при обработке {mp4_path.name}: {e}")
            # Продолжаем с следующим файлом
            continue
    
    # Сохраняем оригинальные ответы Whisper в backup
    if job_id and all_original_responses:
        try:
            combined_response = {
                "chunks": all_original_responses,
                "total_chunks": len(all_original_responses),
                "window_sec": window_sec,
                "language": language
            }
            
            transcript_backup.save_original_transcript(
                whisper_response=combined_response,
                video_title=video_title,
                job_id=job_id,
                video_url=video_url
            )
        except Exception as e:
            print(f"⚠️ Не удалось сохранить backup транскрипта: {e}")
    
    # Сохраняем итоговый обработанный транскрипт
    with open(output_file, "w", encoding="utf-8") as f:
        for line in all_transcript_lines:
            f.write(line + "\n")
    
    # Сохраняем также обработанный транскрипт в backup (5-сек окна)
    if job_id:
        try:
            transcript_backup.save_processed_transcript(
                processed_lines=all_transcript_lines,
                video_title=video_title,
                job_id=job_id,
                video_url=video_url
            )
        except Exception as e:
            print(f"⚠️ Не удалось сохранить обработанный backup: {e}")
    
    # ДОПОЛНИТЕЛЬНО: сохраняем оригинальные сегменты Whisper (до постобработки)
    if job_id and all_original_responses:
        try:
            # Создаем файл с оригинальными сегментами в читаемом виде
            original_segments = []
            for chunk_response in all_original_responses:
                segments = chunk_response['whisper_result'].get('segments', [])
                start_offset = chunk_response['start_offset']
                
                for seg in segments:
                    seg_start = float(seg.get('start', 0.0)) + start_offset
                    seg_end = float(seg.get('end', 0.0)) + start_offset
                    text = str(seg.get('text', '')).strip()
                    
                    if text:
                        start_str = seconds_to_time_str(seg_start)
                        end_str = seconds_to_time_str(seg_end)
                        original_segments.append(f"[{start_str} - {end_str}] {text}")
            
            transcript_backup.save_original_segments_readable(
                segments_lines=original_segments,
                video_title=video_title,
                job_id=job_id,
                video_url=video_url
            )
        except Exception as e:
            print(f"⚠️ Не удалось сохранить оригинальные сегменты: {e}")
    
    print(f"🎉 Транскрипция завершена!")
    print(f"📄 Сохранено в: {output_file}")
    print(f"📊 Всего строк: {len(all_transcript_lines)}")
    print(f"💾 Backup сохранен в: data/transcripts_backup/")

def main():
    """CLI интерфейс для тестирования"""
    ap = argparse.ArgumentParser(description="Транскрибация через DeepInfra API")
    ap.add_argument("--chunks", required=True, help="Папка с MP4 чанками")
    ap.add_argument("--cuts-json", required=True, help="Файл cuts.json")
    ap.add_argument("--output", required=True, help="Выходной файл транскрипта")
    ap.add_argument("--window-sec", type=int, default=5, help="Размер окна в секундах")
    ap.add_argument("--language", default="ru", help="Язык транскрибации")
    
    args = ap.parse_args()
    
    transcribe_chunks_with_api(
        chunks_folder=args.chunks,
        cuts_json=args.cuts_json,
        output_file=args.output,
        window_sec=args.window_sec,
        language=args.language
    )

if __name__ == "__main__":
    main()
