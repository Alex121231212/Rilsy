# smart_cleanup.py
# Умная очистка джобов: удаляем только после успешного создания вертикальных рилсов
# ВАЖНО: не удаляем ничего пока не готовы финальные результаты

import os
import shutil
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta

def setup_logging():
    """Настройка логирования для очистки"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s'
    )
    return logging.getLogger(__name__)

def check_job_completion(job_dir: Path) -> Dict[str, Any]:
    """
    Проверка завершенности джобы
    Возвращает статус и детали
    """
    status = {
        'job_id': job_dir.name,
        'is_complete': False,
        'has_source': False,
        'has_cuts': False,
        'has_transcript': False,
        'has_episodes': False,
        'has_raw_reels': False,
        'has_final_reels': False,
        'final_reels_count': 0,
        'can_cleanup': False,
        'errors': []
    }
    
    try:
        # Проверяем наличие ключевых файлов и папок
        source_file = job_dir / "source.mp4"
        cuts_dir = job_dir / "cuts"
        transcript_file = job_dir / "full_transcript.txt"
        episodes_file = job_dir / "all_claude_results.json"
        raw_reels_dir = job_dir / "reels_raw"
        final_reels_dir = job_dir / "reels"
        
        status['has_source'] = source_file.exists()
        status['has_cuts'] = cuts_dir.exists() and any(cuts_dir.glob("*.mp4"))
        status['has_transcript'] = transcript_file.exists() and transcript_file.stat().st_size > 0
        status['has_episodes'] = episodes_file.exists()
        status['has_raw_reels'] = raw_reels_dir.exists() and any(raw_reels_dir.glob("*.mp4"))
        status['has_final_reels'] = final_reels_dir.exists()
        
        # Подсчитываем финальные рилсы
        if status['has_final_reels']:
            final_reels = list(final_reels_dir.glob("*.mp4"))
            status['final_reels_count'] = len(final_reels)
            
            # Проверяем что все файлы не пустые
            valid_reels = 0
            for reel in final_reels:
                if reel.stat().st_size > 1024:  # Больше 1KB
                    valid_reels += 1
            
            status['final_reels_count'] = valid_reels
        
        # Джоба считается завершенной если есть финальные рилсы
        status['is_complete'] = status['final_reels_count'] > 0
        
        # Можно очищать только если джоба завершена
        status['can_cleanup'] = status['is_complete']
        
        # Проверяем на ошибки
        if not status['has_transcript']:
            status['errors'].append("Отсутствует транскрипт")
        if not status['has_episodes']:
            status['errors'].append("Отсутствует анализ Claude")
        if status['final_reels_count'] == 0:
            status['errors'].append("Нет финальных рилсов")
            
    except Exception as e:
        status['errors'].append(f"Ошибка при проверке: {e}")
    
    return status

def cleanup_job_safely(job_dir: Path, keep_finals: bool = True, keep_transcripts: bool = True) -> Dict[str, Any]:
    """
    Безопасная очистка джобы
    Удаляет только промежуточные файлы, оставляя результаты
    """
    logger = setup_logging()
    
    result = {
        'job_id': job_dir.name,
        'cleaned': False,
        'freed_space_mb': 0,
        'kept_files': [],
        'deleted_files': [],
        'errors': []
    }
    
    try:
        # Сначала проверяем можно ли очищать
        status = check_job_completion(job_dir)
        
        if not status['can_cleanup']:
            result['errors'].append("Джоба не завершена, очистка невозможна")
            return result
        
        logger.info(f"🧹 Начинаю безопасную очистку джобы: {job_dir.name}")
        
        # Файлы и папки для удаления (только промежуточные)
        to_delete = [
            "source.mp4",           # Исходное видео (самый большой файл)
            "cuts/",                # Промежуточные чанки
            "reels_raw/"            # Сырые рилсы (уже есть финальные)
        ]
        
        # Файлы для сохранения
        to_keep = []
        if keep_finals:
            to_keep.extend([
                "reels/",               # Финальные рилсы
                "all_claude_results.json"  # Метаданные
            ])
        
        if keep_transcripts:
            to_keep.append("full_transcript.txt")  # Транскрипт
        
        # Удаляем промежуточные файлы
        total_freed = 0
        
        for item_name in to_delete:
            item_path = job_dir / item_name
            
            if item_path.exists():
                # Подсчитываем размер перед удалением
                if item_path.is_file():
                    size_mb = item_path.stat().st_size / (1024 * 1024)
                    total_freed += size_mb
                    item_path.unlink()
                    result['deleted_files'].append(item_name)
                    logger.info(f"  🗑️  Удален файл: {item_name} ({size_mb:.1f} MB)")
                    
                elif item_path.is_dir():
                    # Подсчитываем размер папки
                    dir_size = sum(f.stat().st_size for f in item_path.rglob('*') if f.is_file())
                    size_mb = dir_size / (1024 * 1024)
                    total_freed += size_mb
                    shutil.rmtree(item_path)
                    result['deleted_files'].append(item_name)
                    logger.info(f"  🗑️  Удалена папка: {item_name} ({size_mb:.1f} MB)")
        
        # Проверяем что сохранили
        for item_name in to_keep:
            item_path = job_dir / item_name
            if item_path.exists():
                result['kept_files'].append(item_name)
        
        result['cleaned'] = True
        result['freed_space_mb'] = round(total_freed, 1)
        
        logger.info(f"✅ Очистка завершена: освобождено {result['freed_space_mb']} MB")
        logger.info(f"📦 Сохранено: {', '.join(result['kept_files'])}")
        
    except Exception as e:
        result['errors'].append(f"Ошибка при очистке: {e}")
        logger.error(f"❌ Ошибка при очистке {job_dir.name}: {e}")
    
    return result

def cleanup_old_jobs(
    jobs_dir: str = "data/jobs",
    max_age_hours: int = 24,
    keep_finals: bool = True,
    keep_transcripts: bool = True,
    dry_run: bool = False
) -> Dict[str, Any]:
    """
    Очистка старых джобов
    """
    logger = setup_logging()
    jobs_path = Path(jobs_dir)
    
    summary = {
        'total_jobs': 0,
        'completed_jobs': 0,
        'cleaned_jobs': 0,
        'failed_jobs': 0,
        'total_freed_mb': 0,
        'errors': []
    }
    
    if not jobs_path.exists():
        summary['errors'].append(f"Папка джобов не найдена: {jobs_dir}")
        return summary
    
    # Находим все джобы
    job_dirs = [d for d in jobs_path.iterdir() if d.is_dir() and not d.name.startswith('.')]
    summary['total_jobs'] = len(job_dirs)
    
    logger.info(f"🔍 Найдено джобов: {len(job_dirs)}")
    
    # Пороговое время
    threshold_time = datetime.now() - timedelta(hours=max_age_hours)
    
    for job_dir in job_dirs:
        try:
            # Проверяем возраст джобы
            job_time = datetime.fromtimestamp(job_dir.stat().st_mtime)
            
            if job_time > threshold_time:
                logger.info(f"⏭️  Пропускаю свежую джобу: {job_dir.name}")
                continue
            
            # Проверяем статус джобы
            status = check_job_completion(job_dir)
            
            if status['is_complete']:
                summary['completed_jobs'] += 1
                
                if dry_run:
                    logger.info(f"🔍 [DRY RUN] Можно очистить: {job_dir.name}")
                    continue
                
                # Очищаем джобу
                cleanup_result = cleanup_job_safely(job_dir, keep_finals, keep_transcripts)
                
                if cleanup_result['cleaned']:
                    summary['cleaned_jobs'] += 1
                    summary['total_freed_mb'] += cleanup_result['freed_space_mb']
                else:
                    summary['failed_jobs'] += 1
                    summary['errors'].extend(cleanup_result['errors'])
            else:
                logger.info(f"⏳ Джоба не завершена: {job_dir.name} (ошибки: {', '.join(status['errors'])})")
                
        except Exception as e:
            summary['failed_jobs'] += 1
            summary['errors'].append(f"Ошибка при обработке {job_dir.name}: {e}")
            logger.error(f"❌ Ошибка при обработке {job_dir.name}: {e}")
    
    # Итоговая статистика
    logger.info(f"\n📊 ИТОГИ ОЧИСТКИ:")
    logger.info(f"   Всего джобов: {summary['total_jobs']}")
    logger.info(f"   Завершенных: {summary['completed_jobs']}")
    logger.info(f"   Очищено: {summary['cleaned_jobs']}")
    logger.info(f"   Ошибок: {summary['failed_jobs']}")
    logger.info(f"   Освобождено: {summary['total_freed_mb']:.1f} MB")
    
    return summary

def auto_cleanup_after_job(job_dir: Path) -> bool:
    """
    Автоматическая очистка сразу после завершения джобы
    Вызывается из main.py
    """
    logger = setup_logging()
    
    try:
        # Проверяем готовность к очистке
        status = check_job_completion(job_dir)
        
        if not status['can_cleanup']:
            logger.warning(f"⚠️ Джоба {job_dir.name} не готова к очистке")
            return False
        
        # Очищаем
        result = cleanup_job_safely(job_dir, keep_finals=True, keep_transcripts=True)
        
        if result['cleaned']:
            logger.info(f"🧹 Автоочистка завершена: {job_dir.name} (-{result['freed_space_mb']} MB)")
            return True
        else:
            logger.error(f"❌ Ошибка автоочистки: {', '.join(result['errors'])}")
            return False
            
    except Exception as e:
        logger.error(f"💥 Неожиданная ошибка автоочистки: {e}")
        return False

def main():
    """CLI интерфейс"""
    import argparse
    
    ap = argparse.ArgumentParser(description="Умная очистка джобов")
    ap.add_argument("--jobs-dir", default="data/jobs", help="Папка с джобами")
    ap.add_argument("--max-age", type=int, default=24, help="Максимальный возраст джобов в часах")
    ap.add_argument("--no-keep-finals", action="store_true", help="Не сохранять финальные рилсы")
    ap.add_argument("--no-keep-transcripts", action="store_true", help="Не сохранять транскрипты")
    ap.add_argument("--dry-run", action="store_true", help="Показать что будет удалено, но не удалять")
    ap.add_argument("--job-id", help="Очистить конкретную джобу")
    
    args = ap.parse_args()
    
    if args.job_id:
        # Очистка конкретной джобы
        job_path = Path(args.jobs_dir) / args.job_id
        if not job_path.exists():
            print(f"❌ Джоба не найдена: {args.job_id}")
            return
        
        result = cleanup_job_safely(
            job_path, 
            keep_finals=not args.no_keep_finals,
            keep_transcripts=not args.no_keep_transcripts
        )
        
        if result['cleaned']:
            print(f"✅ Джоба очищена: {result['freed_space_mb']} MB освобождено")
        else:
            print(f"❌ Ошибка: {', '.join(result['errors'])}")
    else:
        # Очистка всех старых джобов
        cleanup_old_jobs(
            jobs_dir=args.jobs_dir,
            max_age_hours=args.max_age,
            keep_finals=not args.no_keep_finals,
            keep_transcripts=not args.no_keep_transcripts,
            dry_run=args.dry_run
        )

if __name__ == "__main__":
    main()
