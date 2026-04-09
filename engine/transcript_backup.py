# transcript_backup.py
# Модуль для сохранения оригинальных транскриптов от Whisper API
# ВАЖНО: сохраняем ОРИГИНАЛЬНЫЙ ответ от Whisper ДО постобработки в 5-сек окна

import os
import json
import shutil
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional
import re

def extract_video_id(video_url: Optional[str]) -> str:
    """
    Извлекает video_id из YouTube URL
    Например: https://www.youtube.com/watch?v=m3MK13AyCHE -> m3MK13AyCHE
    """
    if not video_url:
        return "unknown"
    
    # YouTube стандартный формат
    if 'youtube.com/watch?v=' in video_url:
        return video_url.split('?v=')[1].split('&')[0]
    # YouTube короткий формат
    elif 'youtu.be/' in video_url:
        return video_url.split('youtu.be/')[1].split('?')[0]
    
    return "unknown"

def sanitize_filename(title: str, max_length: int = 100) -> str:
    """
    Создает безопасное имя файла из названия видео
    """
    # Убираем опасные символы
    safe_title = re.sub(r'[^\w\s\-_\.]', '', title)
    # Заменяем пробелы на подчеркивания
    safe_title = re.sub(r'\s+', '_', safe_title.strip())
    # Ограничиваем длину
    if len(safe_title) > max_length:
        safe_title = safe_title[:max_length]
    # Убираем точки в конце
    safe_title = safe_title.rstrip('.')
    
    return safe_title or "unknown_video"

def save_original_transcript(
    whisper_response: Dict[str, Any],
    video_title: str,
    job_id: str,
    video_url: Optional[str] = None,
    backup_dir: str = "data/transcripts_backup"
) -> str:
    """
    Сохраняет оригинальный ответ от Whisper API в backup папку
    
    Args:
        whisper_response: Полный ответ от Whisper API (со всеми сегментами)
        video_title: Название видео
        job_id: ID джобы
        video_url: URL видео (опционально)
        backup_dir: Папка для бэкапов
    
    Returns:
        Путь к сохраненному файлу
    """
    
    # Создаем папку если не существует
    backup_path = Path(backup_dir)
    backup_path.mkdir(parents=True, exist_ok=True)
    
    # Создаем имя файла с video_id для удобного поиска
    video_id = extract_video_id(video_url)
    safe_title = sanitize_filename(video_title)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{video_id}_{safe_title}_{job_id}_{timestamp}_original.json"
    
    # Полный путь к файлу
    file_path = backup_path / filename
    
    # Формируем данные для сохранения
    backup_data = {
        "metadata": {
            "video_title": video_title,
            "video_url": video_url,
            "job_id": job_id,
            "timestamp": datetime.now().isoformat(),
            "whisper_model": "openai/whisper-large-v3-turbo",
            "source": "deepinfra_api"
        },
        "whisper_response": whisper_response
    }
    
    # Сохраняем JSON
    try:
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(backup_data, f, ensure_ascii=False, indent=2)
        
        print(f"💾 Оригинальный транскрипт сохранен: {file_path}")
        return str(file_path)
        
    except Exception as e:
        print(f"❌ Ошибка при сохранении транскрипта: {e}")
        raise

def save_original_segments_readable(
    segments_lines: list[str],
    video_title: str,
    job_id: str,
    video_url: Optional[str] = None,
    backup_dir: str = "data/transcripts_backup"
) -> str:
    """
    Сохраняет оригинальные сегменты Whisper в читаемом виде
    """
    backup_path = Path(backup_dir)
    backup_path.mkdir(parents=True, exist_ok=True)
    
    video_id = extract_video_id(video_url)
    safe_title = sanitize_filename(video_title)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{video_id}_{safe_title}_{job_id}_{timestamp}_whisper_original.txt"
    
    file_path = backup_path / filename
    
    try:
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(f"# Оригинальные сегменты Whisper (точные таймкоды)\n")
            f.write(f"# Видео: {video_title}\n")
            f.write(f"# Job ID: {job_id}\n")
            f.write(f"# URL: {video_url}\n")
            f.write(f"# Дата: {datetime.now().isoformat()}\n")
            f.write(f"# Сегментов: {len(segments_lines)}\n\n")
            
            for line in segments_lines:
                f.write(line + "\n")
        
        print(f"📝 Оригинальные сегменты Whisper сохранены: {file_path}")
        return str(file_path)
        
    except Exception as e:
        print(f"❌ Ошибка при сохранении оригинальных сегментов: {e}")
        raise

def save_processed_transcript(
    processed_lines: list[str],
    video_title: str,
    job_id: str,
    video_url: Optional[str] = None,
    backup_dir: str = "data/transcripts_backup"
) -> str:
    """
    Сохраняет обработанный транскрипт (5-секундные окна) для сравнения
    """
    backup_path = Path(backup_dir)
    backup_path.mkdir(parents=True, exist_ok=True)
    
    video_id = extract_video_id(video_url)
    safe_title = sanitize_filename(video_title)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{video_id}_{safe_title}_{job_id}_{timestamp}_processed.txt"
    
    file_path = backup_path / filename
    
    try:
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(f"# Обработанный транскрипт (5-сек окна)\n")
            f.write(f"# Видео: {video_title}\n")
            f.write(f"# Job ID: {job_id}\n")
            f.write(f"# Дата: {datetime.now().isoformat()}\n")
            f.write(f"# Строк: {len(processed_lines)}\n\n")
            
            for line in processed_lines:
                f.write(line + "\n")
        
        print(f"📝 Обработанный транскрипт сохранен: {file_path}")
        return str(file_path)
        
    except Exception as e:
        print(f"❌ Ошибка при сохранении обработанного транскрипта: {e}")
        raise

def load_original_transcript(backup_file: str) -> Dict[str, Any]:
    """
    Загружает оригинальный транскрипт из backup файла
    """
    try:
        with open(backup_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data
    except Exception as e:
        print(f"❌ Ошибка при загрузке транскрипта: {e}")
        raise

def list_transcript_backups(backup_dir: str = "data/transcripts_backup") -> list[Dict[str, Any]]:
    """
    Получает список всех сохраненных транскриптов
    """
    backup_path = Path(backup_dir)
    
    if not backup_path.exists():
        return []
    
    transcripts = []
    
    for file_path in backup_path.glob("*_original.json"):
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            metadata = data.get("metadata", {})
            file_stats = file_path.stat()
            
            transcripts.append({
                "file_path": str(file_path),
                "filename": file_path.name,
                "video_title": metadata.get("video_title", "Unknown"),
                "job_id": metadata.get("job_id", "Unknown"),
                "timestamp": metadata.get("timestamp", "Unknown"),
                "video_url": metadata.get("video_url"),
                "file_size_mb": round(file_stats.st_size / (1024 * 1024), 2),
                "created_date": datetime.fromtimestamp(file_stats.st_ctime).isoformat()
            })
            
        except Exception as e:
            print(f"⚠️ Ошибка при чтении {file_path}: {e}")
            continue
    
    # Сортируем по дате создания (новые первыми)
    transcripts.sort(key=lambda x: x["created_date"], reverse=True)
    
    return transcripts

def cleanup_old_transcripts(
    backup_dir: str = "data/transcripts_backup",
    max_age_days: int = 30,
    max_count: int = 100,
    dry_run: bool = False
) -> Dict[str, Any]:
    """
    Очистка старых транскриптов для экономии места
    """
    backup_path = Path(backup_dir)
    
    if not backup_path.exists():
        return {"deleted": 0, "freed_mb": 0, "errors": []}
    
    transcripts = list_transcript_backups(backup_dir)
    
    # Определяем файлы для удаления
    to_delete = []
    
    # По возрасту
    from datetime import timedelta
    threshold_date = datetime.now() - timedelta(days=max_age_days)
    
    for transcript in transcripts:
        created_date = datetime.fromisoformat(transcript["created_date"].replace("Z", "+00:00").replace("+00:00", ""))
        if created_date < threshold_date:
            to_delete.append(transcript)
    
    # По количеству (оставляем только max_count новейших)
    if len(transcripts) > max_count:
        to_delete.extend(transcripts[max_count:])
    
    # Удаляем дубликаты
    to_delete = list({t["file_path"]: t for t in to_delete}.values())
    
    # Выполняем удаление
    deleted_count = 0
    freed_mb = 0
    errors = []
    
    for transcript in to_delete:
        try:
            file_path = Path(transcript["file_path"])
            
            if dry_run:
                print(f"🔍 [DRY RUN] Удалил бы: {transcript['filename']} ({transcript['file_size_mb']} MB)")
                continue
            
            if file_path.exists():
                freed_mb += transcript["file_size_mb"]
                file_path.unlink()
                deleted_count += 1
                print(f"🗑️ Удален: {transcript['filename']}")
                
                # Удаляем также соответствующий processed файл если есть
                processed_file = file_path.with_name(file_path.name.replace("_original.json", "_processed.txt"))
                if processed_file.exists():
                    processed_file.unlink()
                    print(f"🗑️ Удален: {processed_file.name}")
            
        except Exception as e:
            errors.append(f"Ошибка при удалении {transcript['filename']}: {e}")
    
    result = {
        "deleted": deleted_count,
        "freed_mb": round(freed_mb, 2),
        "errors": errors
    }
    
    if not dry_run:
        print(f"🧹 Очистка завершена: удалено {deleted_count} файлов, освобождено {result['freed_mb']} MB")
    
    return result

def main():
    """CLI интерфейс для управления backup транскриптов"""
    import argparse
    
    ap = argparse.ArgumentParser(description="Управление backup транскриптов")
    ap.add_argument("--list", action="store_true", help="Показать список сохраненных транскриптов")
    ap.add_argument("--cleanup", action="store_true", help="Очистить старые транскрипты")
    ap.add_argument("--max-age", type=int, default=30, help="Максимальный возраст в днях")
    ap.add_argument("--max-count", type=int, default=100, help="Максимальное количество файлов")
    ap.add_argument("--backup-dir", default="data/transcripts_backup", help="Папка с backup")
    ap.add_argument("--dry-run", action="store_true", help="Показать что будет удалено")
    
    args = ap.parse_args()
    
    if args.list:
        transcripts = list_transcript_backups(args.backup_dir)
        print(f"\n📋 Найдено транскриптов: {len(transcripts)}")
        
        total_size = sum(t["file_size_mb"] for t in transcripts)
        print(f"📊 Общий размер: {total_size:.2f} MB\n")
        
        for t in transcripts:
            print(f"📄 {t['filename']}")
            print(f"   Видео: {t['video_title']}")
            print(f"   Job ID: {t['job_id']}")
            print(f"   Размер: {t['file_size_mb']} MB")
            print(f"   Дата: {t['created_date']}")
            if t['video_url']:
                print(f"   URL: {t['video_url']}")
            print()
    
    elif args.cleanup:
        result = cleanup_old_transcripts(
            backup_dir=args.backup_dir,
            max_age_days=args.max_age,
            max_count=args.max_count,
            dry_run=args.dry_run
        )
        
        if result["errors"]:
            print(f"❌ Ошибки:")
            for error in result["errors"]:
                print(f"   {error}")
    
    else:
        ap.print_help()

if __name__ == "__main__":
    main()
