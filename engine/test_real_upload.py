#!/usr/bin/env python3
"""
Тестовый скрипт для загрузки реальных видео из папки data/reels на Яндекс.Диск
"""

import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from yadisk_uploader import (
    upload_reels_from_folder,
    YaDiskError,
    YaDiskNoSpaceError,
    YaDiskAuthError
)

# Загружаем .env
load_dotenv()


def main():
    # Проверяем наличие токена
    access_token = os.getenv("YANDEX_ACCESS_TOKEN")
    if not access_token:
        print("❌ Не найден YANDEX_ACCESS_TOKEN в переменных окружения")
        sys.exit(1)
    
    print("✅ Токен найден")
    
    # Путь к папке с рилсами
    reels_folder = Path(__file__).parent / "data" / "reels"
    
    if not reels_folder.exists():
        print(f"❌ Папка с рилсами не найдена: {reels_folder}")
        sys.exit(1)
    
    # Подсчитываем видео
    videos = list(reels_folder.glob("*.mp4"))
    if not videos:
        print(f"❌ Не найдено видео в папке: {reels_folder}")
        sys.exit(1)
    
    print(f"\n📂 Найдено {len(videos)} видео в {reels_folder}")
    total_size = sum(v.stat().st_size for v in videos) / (1024**2)
    print(f"📊 Общий размер: {total_size:.1f} МБ")
    
    # Показываем список файлов
    print(f"\n📋 Список видео:")
    for i, video in enumerate(sorted(videos), 1):
        size_mb = video.stat().st_size / (1024**2)
        print(f"   {i:2d}. {video.name} ({size_mb:.1f} МБ)")
    
    # Генерируем уникальный ID для каждого теста
    import time
    test_id = f"test_{int(time.time())}"
    
    try:
        print("\n☁️ Начинаю загрузку на Яндекс.Диск...")
        print(f"📁 Тестовая папка: /VerticalVideos/{test_id}")
        print("="*60)
        
        # Загружаем рилсы (БЕЗ удаления локальных файлов для теста!)
        uploaded_reels = upload_reels_from_folder(
            reels_dir=str(reels_folder),
            job_id=test_id,
            video_title="Тестовая загрузка с локальной машины",
            delete_after_upload=False,  # НЕ удаляем для теста!
            make_public=True
        )
        
        print("\n" + "="*60)
        print(f"🎉 УСПЕШНО ЗАГРУЖЕНО {len(uploaded_reels)}/{len(videos)} ВИДЕО!")
        print("="*60)
        
        # Выводим публичные ссылки
        if uploaded_reels:
            print("\n🌐 Публичные ссылки:")
            for i, reel in enumerate(uploaded_reels, 1):
                if reel.get("public_url"):
                    print(f"\n{i}. {reel['filename']}")
                    print(f"   {reel['public_url']}")
        
        print(f"\n✅ Все видео загружены на Яндекс.Диск в папку /VerticalVideos/{test_id}/")
        
    except YaDiskNoSpaceError as e:
        print(f"\n❌ КРИТИЧЕСКАЯ ОШИБКА: {e}")
        print("⚠️ Недостаточно места на Яндекс.Диске!")
        sys.exit(1)
    except YaDiskAuthError as e:
        print(f"\n❌ ОШИБКА АВТОРИЗАЦИИ: {e}")
        print("⚠️ Проверьте токены доступа!")
        sys.exit(1)
    except YaDiskError as e:
        print(f"\n❌ ОШИБКА ЯНДЕКС.ДИСКА: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ НЕОЖИДАННАЯ ОШИБКА: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
