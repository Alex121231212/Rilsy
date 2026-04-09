# -*- coding: utf-8 -*-
# batch_processor.py
# Автономная обработка ссылок из файла для работы на сервере
# Поддерживает CSV и TXT форматы, логирование прогресса

import csv
import sys
import time
import json
import logging
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional
import telegram_logger

# Настройка логирования
def setup_logging(log_file="batch_processing.log"):
    """Настройка логирования для батч-обработки"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_file, encoding='utf-8'),
            logging.StreamHandler(sys.stdout)
        ]
    )
    return logging.getLogger(__name__)

def load_urls_from_csv(csv_path):
    """
    Загрузка ссылок из CSV файла
    Ожидаемый формат: url,title,priority (priority опционально)
    """
    urls = []
    try:
        with open(csv_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader, 1):
                url = row.get('url', '').strip()
                title = row.get('title', 'Video_{}'.format(i)).strip()
                priority = row.get('priority', 'normal').strip().lower()
                
                if url:
                    urls.append({
                        'url': url,
                        'title': title,
                        'priority': priority,
                        'line_number': i
                    })
    except Exception as e:
        raise RuntimeError("Ошибка при чтении CSV файла {}: {}".format(csv_path, e))
    
    return urls

def load_urls_from_txt(txt_path):
    """
    Загрузка ссылок из TXT файла (одна ссылка на строку)
    Поддерживает пометки: ✅ - обработано, ❌ - ошибка, 🔄 - в процессе
    """
    urls = []
    try:
        with open(txt_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
            
        for i, line in enumerate(lines, 1):
            original_line = line
            line = line.strip()
            
            if not line or line.startswith('#'):  # Пропускаем пустые строки и комментарии
                continue
            
            # Проверяем статус (пометки в начале строки)
            status = 'pending'
            if line.startswith('✅'):
                status = 'completed'
                line = line[1:].strip()  # Убираем пометку
            elif line.startswith('❌'):
                status = 'failed'
                line = line[1:].strip()
            elif line.startswith('🔄'):
                status = 'processing'
                line = line[1:].strip()
            
            # Извлекаем URL
            if line.startswith('http'):
                # Извлекаем video_id из YouTube URL для названия
                video_id = 'unknown'
                if 'youtube.com/watch?v=' in line:
                    video_id = line.split('?v=')[1].split('&')[0]
                elif 'youtu.be/' in line:
                    video_id = line.split('youtu.be/')[1].split('?')[0]
                
                urls.append({
                    'url': line,
                    'title': f'Video_{video_id}',
                    'priority': 'normal',
                    'line_number': i,
                    'status': status,
                    'video_id': video_id,
                    'original_line': original_line.rstrip()
                })
                
    except Exception as e:
        raise RuntimeError(f"Ошибка при чтении TXT файла {txt_path}: {e}")
    
    return urls

def save_progress(progress_file, completed_urls, failed_urls):
    """Сохранение прогресса обработки"""
    progress = {
        'timestamp': datetime.now().isoformat(),
        'completed_count': len(completed_urls),
        'failed_count': len(failed_urls),
        'completed_urls': completed_urls,
        'failed_urls': failed_urls
    }
    
    with open(progress_file, 'w', encoding='utf-8') as f:
        json.dump(progress, f, ensure_ascii=False, indent=2)

def load_progress(progress_file):
    """Загрузка прогресса для продолжения обработки"""
    if not Path(progress_file).exists():
        return [], []
    
    try:
        with open(progress_file, 'r', encoding='utf-8') as f:
            progress = json.load(f)
            return progress.get('completed_urls', []), progress.get('failed_urls', [])
    except Exception:
        return [], []

def update_file_status(file_path, url, status, line_number):
    """
    Обновление статуса URL в исходном файле
    status: 'processing' (🔄), 'completed' (✅), 'failed' (❌)
    """
    try:
        # Читаем файл
        with open(file_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        
        # Находим нужную строку и обновляем
        if line_number <= len(lines):
            line = lines[line_number - 1].strip()
            
            # Убираем старые пометки
            clean_line = line
            for mark in ['✅', '❌', '🔄']:
                if clean_line.startswith(mark):
                    clean_line = clean_line[1:].strip()
                    break
            
            # Добавляем новую пометку
            status_marks = {
                'processing': '🔄',
                'completed': '✅',
                'failed': '❌'
            }
            
            if status in status_marks:
                new_line = f"{status_marks[status]} {clean_line}\n"
                lines[line_number - 1] = new_line
                
                # Записываем обратно в файл
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.writelines(lines)
                
                print(f"📝 Обновлен статус в файле: {status_marks[status]} {clean_line}")
            
    except Exception as e:
        print(f"⚠️ Ошибка при обновлении файла: {e}")

def process_single_video(url, title, logger):
    """
    Обработка одного видео через main.py
    Возвращает True если успешно, False если ошибка
    """
    import subprocess
    
    try:
        # Запуск основного пайплайна
        cmd = [
            sys.executable, 'main.py',
            '--url', url,
            '--keep-source'  # Для отладки, потом можно убрать
        ]
        
        logger.info(f"🎬 Запускаю обработку: {title}")
        logger.info(f"🔗 URL: {url}")
        
        # Запуск с таймаутом
        result = subprocess.run(
            cmd, 
            check=True, 
            capture_output=True, 
            text=True, 
            timeout=3600  # 1 час максимум на видео
        )
        
        logger.info(f"✅ Успешно обработано: {title}")
        return True
        
    except subprocess.TimeoutExpired:
        logger.error(f"⏰ Таймаут при обработке: {title}")
        return False
    except subprocess.CalledProcessError as e:
        logger.error(f"❌ Ошибка при обработке {title}: {e}")
        if e.stdout:
            logger.error(f"STDOUT: {e.stdout}")
        if e.stderr:
            logger.error(f"STDERR: {e.stderr}")
        return False
    except Exception as e:
        logger.error(f"💥 Неожиданная ошибка при обработке {title}: {e}")
        return False

def process_batch(input_file, resume=True, max_retries=2, delay_between_videos=10):
    """
    Основная функция батч-обработки
    """
    logger = setup_logging()
    
    # Определяем формат файла и загружаем URLs
    if input_file.endswith('.csv'):
        urls = load_urls_from_csv(input_file)
        logger.info(f"📄 Загружено {len(urls)} ссылок из CSV файла")
    else:
        urls = load_urls_from_txt(input_file)
        logger.info(f"📄 Загружено {len(urls)} ссылок из TXT файла")
    
    if not urls:
        logger.error("❌ Не найдено ни одной ссылки для обработки")
        return
    
    # Файл прогресса
    progress_file = f"progress_{Path(input_file).stem}.json"
    
    # Загрузка прогресса если нужно продолжить
    completed_urls, failed_urls = load_progress(progress_file) if resume else ([], [])
    
    logger.info(f"📊 Статистика:")
    logger.info(f"   Всего ссылок: {len(urls)}")
    logger.info(f"   Уже обработано: {len(completed_urls)}")
    logger.info(f"   Ошибок: {len(failed_urls)}")
    logger.info(f"   Осталось: {len(urls) - len(completed_urls)}")
    
    # Уведомление о начале батч-обработки
    telegram_logger.log_batch_started(len(urls), input_file)
    
    # Сортировка по приоритету (high -> normal -> low)
    priority_order = {'high': 0, 'normal': 1, 'low': 2}
    urls.sort(key=lambda x: priority_order.get(x['priority'], 1))
    
    # Фильтруем уже обработанные URLs
    pending_urls = [v for v in urls if v.get('status') != 'completed' and v['url'] not in completed_urls]
    
    logger.info(f"📊 После фильтрации:")
    logger.info(f"   К обработке: {len(pending_urls)}")
    logger.info(f"   Уже обработано: {len(urls) - len(pending_urls)}")

    # Обработка каждого видео
    for i, video in enumerate(pending_urls, 1):
        url = video['url']
        title = video['title']
        line_number = video['line_number']
        
        logger.info(f"\n{'='*60}")
        logger.info(f"📹 [{i}/{len(pending_urls)}] Обрабатываю: {title}")
        logger.info(f"🔗 URL: {url}")
        logger.info(f"⭐ Приоритет: {video['priority']}")
        logger.info(f"📍 Строка в файле: {line_number}")
        logger.info(f"{'='*60}")
        
        # Помечаем как "в процессе"
        update_file_status(input_file, url, 'processing', line_number)
        
        # Попытки обработки с ретраями
        success = False
        for attempt in range(1, max_retries + 1):
            if attempt > 1:
                logger.info(f"🔄 Попытка {attempt}/{max_retries}")
            
            success = process_single_video(url, title, logger)
            
            if success:
                completed_urls.append(url)
                # Помечаем как "завершено"
                update_file_status(input_file, url, 'completed', line_number)
                break
            else:
                if attempt < max_retries:
                    logger.info(f"⏳ Жду {delay_between_videos * attempt} сек перед повтором...")
                    time.sleep(delay_between_videos * attempt)
        
        # Если все попытки неудачны
        if not success:
            failed_urls.append({
                'url': url,
                'title': title,
                'line_number': line_number,
                'timestamp': datetime.now().isoformat()
            })
            # Помечаем как "ошибка"
            update_file_status(input_file, url, 'failed', line_number)
            logger.error(f"💀 Не удалось обработать после {max_retries} попыток: {title}")
        
        # Сохранение прогресса после каждого видео
        save_progress(progress_file, completed_urls, failed_urls)
        
        # Уведомление о прогрессе каждые 5 видео
        if i % 5 == 0:
            telegram_logger.log_batch_progress(
                completed=len(completed_urls),
                total=len(urls),
                current_video=title
            )
        
        # Пауза между видео (чтобы не перегружать сервер)
        if i < len(urls):
            logger.info(f"⏳ Пауза {delay_between_videos} сек перед следующим видео...")
            time.sleep(delay_between_videos)
    
    # Финальная статистика
    logger.info(f"\n🎉 БАТЧ-ОБРАБОТКА ЗАВЕРШЕНА!")
    logger.info(f"✅ Успешно обработано: {len(completed_urls)}")
    logger.info(f"❌ Ошибок: {len(failed_urls)}")
    logger.info(f"📊 Процент успеха: {len(completed_urls)/(len(completed_urls)+len(failed_urls))*100:.1f}%")
    
    # Уведомление о завершении батч-обработки
    telegram_logger.log_batch_completed(
        total=len(urls),
        successful=len(completed_urls),
        failed=len(failed_urls)
    )
    
    if failed_urls:
        logger.info(f"\n💥 Не удалось обработать:")
        for fail in failed_urls:
            logger.info(f"   - {fail['title']} ({fail['url']})")

def main():
    """CLI интерфейс"""
    import argparse
    
    ap = argparse.ArgumentParser(description="Батч-обработка видео из файла")
    ap.add_argument("input_file", help="CSV или TXT файл со ссылками")
    ap.add_argument("--no-resume", action="store_true", help="Начать с начала (не продолжать)")
    ap.add_argument("--max-retries", type=int, default=2, help="Максимум попыток на видео")
    ap.add_argument("--delay", type=int, default=10, help="Пауза между видео (секунды)")
    
    args = ap.parse_args()
    
    if not Path(args.input_file).exists():
        print(f"❌ Файл не найден: {args.input_file}")
        sys.exit(1)
    
    process_batch(
        input_file=args.input_file,
        resume=not args.no_resume,
        max_retries=args.max_retries,
        delay_between_videos=args.delay
    )

if __name__ == "__main__":
    main()
