# telegram_logger.py
# Простой Telegram-бот для уведомлений о работе сервера
# Только логирование и уведомления, без интерактивности

import os
import asyncio
import logging
from datetime import datetime
from typing import Optional, Dict, Any
from pathlib import Path

# Подключаем aiogram только если он доступен
try:
    from aiogram import Bot
    # В новой версии aiogram нет ParseMode в types
    try:
        from aiogram.types import ParseMode
    except ImportError:
        # В aiogram 3.x используется enums.ParseMode
        from aiogram.enums import ParseMode
    AIOGRAM_AVAILABLE = True
    print("📱 aiogram успешно загружен, версия доступна")
except ImportError as e:
    AIOGRAM_AVAILABLE = False
    print(f"⚠️ Ошибка загрузки aiogram: {e}")

# Подхватим .env если есть
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

class TelegramLogger:
    """Простой логгер для отправки уведомлений в Telegram"""
    
    def __init__(self, bot_token: Optional[str] = None, chat_id: Optional[str] = None):
        self.bot_token = bot_token or os.getenv("TELEGRAM_BOT_TOKEN")
        self.chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID")
        self.bot = None
        self.enabled = False
        
        if not AIOGRAM_AVAILABLE:
            print("📱 Telegram логгер отключен: aiogram не установлен")
            return
        
        if not self.bot_token or not self.chat_id:
            print("📱 Telegram логгер отключен: не указан BOT_TOKEN или CHAT_ID")
            return
        
        self.bot = Bot(token=self.bot_token)
        self.enabled = True
        print(f"📱 Telegram логгер инициализирован для чата: {self.chat_id}")
    
    async def send_message(self, text: str, parse_mode: str = "HTML"):
        """Отправка сообщения в Telegram"""
        if not self.enabled:
            return False
        
        try:
            # Ограничиваем длину сообщения
            if len(text) > 4000:
                text = text[:3900] + "\n\n... (сообщение обрезано)"
            
            await self.bot.send_message(
                chat_id=self.chat_id,
                text=text,
                parse_mode=parse_mode
            )
            return True
            
        except Exception as e:
            print(f"❌ Ошибка отправки в Telegram: {e}")
            return False
    
    def send_sync(self, text: str):
        """Синхронная отправка сообщения"""
        if not self.enabled:
            return False
        
        try:
            # Создаем новый event loop если его нет
            try:
                loop = asyncio.get_event_loop()
            except RuntimeError:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
            
            return loop.run_until_complete(self.send_message(text))
            
        except Exception as e:
            print(f"❌ Ошибка синхронной отправки: {e}")
            return False
    
    def log_job_started(self, job_id: str, video_title: str, video_url: Optional[str] = None):
        """Уведомление о начале обработки джобы"""
        text = f"🎬 <b>Новая джоба запущена</b>\n\n"
        text += f"📋 Job ID: <code>{job_id}</code>\n"
        text += f"🎞️ Видео: {video_title}\n"
        if video_url:
            text += f"🔗 URL: {video_url}\n"
        text += f"⏰ Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        
        self.send_sync(text)
    
    def log_job_completed(self, job_id: str, video_title: str, reels_count: int, reels_urls: list = None):
        """Уведомление о завершении джобы"""
        text = f"✅ <b>Джоба завершена успешно</b>\n\n"
        text += f"📋 Job ID: <code>{job_id}</code>\n"
        text += f"🎞️ Видео: {video_title}\n"
        text += f"🎬 Создано рилсов: {reels_count}\n"
        text += f"⏰ Завершено: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        
        if reels_urls:
            text += f"\n🌐 <b>Ссылки на рилсы:</b>\n"
            for i, url in enumerate(reels_urls[:5], 1):  # Показываем максимум 5 ссылок
                text += f"{i}. {url}\n"
            
            if len(reels_urls) > 5:
                text += f"... и еще {len(reels_urls) - 5} рилсов"
        
        self.send_sync(text)
    
    def log_job_failed(self, job_id: str, video_title: str, error: str, stage: str = "unknown"):
        """Уведомление об ошибке в джобе"""
        text = f"❌ <b>Ошибка в джобе</b>\n\n"
        text += f"📋 Job ID: <code>{job_id}</code>\n"
        text += f"🎞️ Видео: {video_title}\n"
        text += f"🚨 Этап: {stage}\n"
        text += f"💥 Ошибка: <code>{error[:500]}</code>\n"
        text += f"⏰ Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        
        self.send_sync(text)
    
    def log_batch_started(self, total_videos: int, input_file: str):
        """Уведомление о начале батч-обработки"""
        text = f"🚀 <b>Батч-обработка запущена</b>\n\n"
        text += f"📊 Всего видео: {total_videos}\n"
        text += f"📄 Файл: {input_file}\n"
        text += f"⏰ Старт: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        
        self.send_sync(text)
    
    def log_batch_progress(self, completed: int, total: int, current_video: str = ""):
        """Уведомление о прогрессе батч-обработки"""
        progress_percent = (completed / total) * 100
        text = f"📈 <b>Прогресс батч-обработки</b>\n\n"
        text += f"✅ Завершено: {completed}/{total} ({progress_percent:.1f}%)\n"
        if current_video:
            text += f"🎬 Текущее: {current_video}\n"
        text += f"⏰ Обновлено: {datetime.now().strftime('%H:%M:%S')}"
        
        self.send_sync(text)
    
    def log_batch_completed(self, total: int, successful: int, failed: int):
        """Уведомление о завершении батч-обработки"""
        text = f"🎉 <b>Батч-обработка завершена</b>\n\n"
        text += f"📊 Всего видео: {total}\n"
        text += f"✅ Успешно: {successful}\n"
        text += f"❌ Ошибок: {failed}\n"
        text += f"📈 Успешность: {(successful/total)*100:.1f}%\n"
        text += f"⏰ Завершено: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        
        self.send_sync(text)
    
    def log_server_status(self, status: str, details: Dict[str, Any] = None):
        """Уведомление о статусе сервера"""
        text = f"🖥️ <b>Статус сервера</b>\n\n"
        text += f"📊 Статус: {status}\n"
        
        if details:
            if "disk_usage" in details:
                text += f"💾 Диск: {details['disk_usage']}\n"
            if "memory_usage" in details:
                text += f"🧠 Память: {details['memory_usage']}\n"
            if "active_jobs" in details:
                text += f"⚙️ Активных джобов: {details['active_jobs']}\n"
            if "total_reels" in details:
                text += f"🎬 Всего рилсов: {details['total_reels']}\n"
        
        text += f"⏰ Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        
        self.send_sync(text)
    
    def log_cleanup_completed(self, freed_space_mb: float, cleaned_jobs: int):
        """Уведомление об очистке"""
        text = f"🧹 <b>Очистка завершена</b>\n\n"
        text += f"📦 Очищено джобов: {cleaned_jobs}\n"
        text += f"💾 Освобождено: {freed_space_mb:.1f} MB\n"
        text += f"⏰ Время: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        
        self.send_sync(text)
    
    async def close(self):
        """Закрытие соединения с ботом"""
        if self.bot:
            await self.bot.session.close()

# Глобальный экземпляр логгера
_global_logger = None

def get_logger() -> TelegramLogger:
    """Получение глобального экземпляра логгера"""
    global _global_logger
    if _global_logger is None:
        _global_logger = TelegramLogger()
    return _global_logger

def init_logger(bot_token: str, chat_id: str) -> TelegramLogger:
    """Инициализация глобального логгера с параметрами"""
    global _global_logger
    _global_logger = TelegramLogger(bot_token, chat_id)
    return _global_logger

# Удобные функции для быстрого использования
def log_job_started(job_id: str, video_title: str, video_url: str = None):
    get_logger().log_job_started(job_id, video_title, video_url)

def log_job_completed(job_id: str, video_title: str, reels_count: int, reels_urls: list = None):
    get_logger().log_job_completed(job_id, video_title, reels_count, reels_urls)

def log_job_failed(job_id: str, video_title: str, error: str, stage: str = "unknown"):
    get_logger().log_job_failed(job_id, video_title, error, stage)

def log_batch_started(total_videos: int, input_file: str):
    get_logger().log_batch_started(total_videos, input_file)

def log_batch_progress(completed: int, total: int, current_video: str = ""):
    get_logger().log_batch_progress(completed, total, current_video)

def log_batch_completed(total: int, successful: int, failed: int):
    get_logger().log_batch_completed(total, successful, failed)

def log_server_status(status: str, details: Dict[str, Any] = None):
    get_logger().log_server_status(status, details)

def log_cleanup_completed(freed_space_mb: float, cleaned_jobs: int):
    get_logger().log_cleanup_completed(freed_space_mb, cleaned_jobs)

def send_message(text: str):
    """Отправка произвольного сообщения"""
    get_logger().send_sync(text)

def main():
    """Тестирование Telegram логгера"""
    import argparse
    
    ap = argparse.ArgumentParser(description="Тестирование Telegram логгера")
    ap.add_argument("--test-message", help="Отправить тестовое сообщение")
    ap.add_argument("--bot-token", help="Токен бота")
    ap.add_argument("--chat-id", help="ID чата")
    
    args = ap.parse_args()
    
    if args.bot_token and args.chat_id:
        logger = init_logger(args.bot_token, args.chat_id)
    else:
        logger = get_logger()
    
    if args.test_message:
        success = logger.send_sync(f"🧪 Тестовое сообщение: {args.test_message}")
        if success:
            print("✅ Сообщение отправлено успешно")
        else:
            print("❌ Ошибка при отправке сообщения")
    else:
        # Демонстрация всех типов уведомлений
        print("📱 Демонстрация Telegram уведомлений...")
        
        logger.log_job_started("test123", "Тестовое видео", "https://youtube.com/test")
        logger.log_job_completed("test123", "Тестовое видео", 3, ["http://example.com/reel1.mp4"])
        logger.log_server_status("Работает", {"disk_usage": "75%", "active_jobs": 2})
        
        print("✅ Демонстрация завершена")

if __name__ == "__main__":
    main()
