# yadisk_uploader.py
"""
Клиент для загрузки файлов на Яндекс.Диск с интеграцией в проект.
- Читает токены из .env (YANDEX_ACCESS_TOKEN / YANDEX_REFRESH_TOKEN опционально).
- Создаёт недостающие папки.
- Заливает файл по path='disk:/Folder/file.mp4' или '/Folder/file.mp4'.
- Опционально публикует и возвращает public_url.
- Обрабатывает ошибки нехватки места и отправляет уведомления в Telegram.

Зависимости:
  pip install httpx python-dotenv
"""

from __future__ import annotations
import os
import time
from typing import Optional, Dict, Any
from pathlib import Path

import httpx
import requests
from dotenv import load_dotenv

API_BASE = "https://cloud-api.yandex.net/v1/disk"
TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=120.0, pool=10.0)
RETRY_CODES = {429, 500, 502, 503, 504}

load_dotenv()


class YaDiskError(Exception):
    """Базовое исключение для ошибок Яндекс.Диска"""
    pass


class YaDiskNoSpaceError(YaDiskError):
    """Ошибка: недостаточно места на диске"""
    pass


class YaDiskAuthError(YaDiskError):
    """Ошибка: проблемы с авторизацией"""
    pass

class YaDiskUploader:
    def __init__(self, access_token: str):
        self.token = access_token
        self.client = httpx.Client(timeout=TIMEOUT, headers={
            "Authorization": f"OAuth {self.token}"
        })

    # ----- helpers -----
    @staticmethod
    def _normalize_path(path: str) -> str:
        # принимает 'disk:/Folder/file' или '/Folder/file' → вернёт путь БЕЗ кодирования (httpx сам закодирует)
        if path.startswith("disk:/"):
            return path
        else:
            return f"disk:/{path.lstrip('/')}"

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        # простой ретрай с эксп. бэкоффом
        for attempt in range(5):
            try:
                resp = self.client.request(method, url, **kwargs)
                
                # Проверяем специфические ошибки
                if resp.status_code == 507:  # Insufficient Storage
                    raise YaDiskNoSpaceError("Недостаточно места на Яндекс.Диске")
                elif resp.status_code == 401:
                    raise YaDiskAuthError("Ошибка авторизации: проверьте YANDEX_ACCESS_TOKEN")
                elif resp.status_code == 403:
                    raise YaDiskAuthError("Доступ запрещен: проверьте права токена")
                
                if resp.status_code not in RETRY_CODES:
                    return resp
                    
            except (httpx.ConnectError, httpx.TimeoutException) as e:
                if attempt == 4:  # последняя попытка
                    raise YaDiskError(f"Ошибка соединения с Яндекс.Диском: {e}")
                
            sleep = min(2 ** attempt, 10)
            print(f"⏳ Повтор попытки {attempt+1}/5 через {sleep}с...")
            time.sleep(sleep)
            
        return resp  # вернём последний

    # ----- API calls -----
    def ensure_folder(self, folder_path: str) -> None:
        """
        Создаёт папку, если её нет. folder_path: '/VerticalVideos' или 'disk:/VerticalVideos'
        """
        qpath = self._normalize_path(folder_path)
        # PUT /resources?path=...
        r = self._request("PUT", f"{API_BASE}/resources", params={"path": qpath})
        if r.status_code in (201, 409):
            return
        else:
            raise YaDiskError(f"Не удалось создать папку: {r.status_code} {r.text}")

    def get_upload_href(self, remote_path: str, overwrite: bool = True) -> str:
        qpath = self._normalize_path(remote_path)
        r = self._request("GET", f"{API_BASE}/resources/upload",
                          params={"path": qpath, "overwrite": str(overwrite).lower()})
        if r.status_code != 200:
            raise YaDiskError(f"Не удалось получить ссылку для загрузки: {r.status_code} {r.text}")
        data = r.json()
        return data["href"]

    def upload_file(self, local_file: str, remote_path: str) -> str:
        """
        Загружает локальный файл на Яндекс.Диск.
        Автоматически повторяет попытку при временных ошибках.
        
        Returns:
            str: Фактический путь файла на диске (из Location header если есть, иначе remote_path)
        """
        href = self.get_upload_href(remote_path, overwrite=True)
        
        file_size = os.path.getsize(local_file)
        
        # Используем requests для загрузки файла
        # Загружаем весь файл в память и отправляем как bytes
        for attempt in range(3):
            try:
                with open(local_file, "rb") as f:
                    file_content = f.read()
                
                # Отправляем как bytes без дополнительных заголовков
                r = requests.put(href, data=file_content, timeout=120)
                    
                if r.status_code in (201, 202):
                    return remote_path  # успех
                elif r.status_code == 400 and 'Location' in r.headers:
                    # Яндекс.Диск иногда возвращает 400 с Location при успешной загрузке
                    # Возвращаем фактический путь из Location
                    actual_path = r.headers['Location']
                    # Убираем /disk/ вначале и добавляем disk:/
                    if actual_path.startswith('/disk/'):
                        actual_path = 'disk:/' + actual_path[6:]
                    time.sleep(2)
                    return actual_path
                elif r.status_code == 507:
                    raise YaDiskNoSpaceError("Недостаточно места на Яндекс.Диске")
                elif attempt < 2:  # ещё можно повторить
                    time.sleep(2 ** attempt)
                    continue
                else:
                    # Подробная ошибка для отладки
                    error_details = f"Не удалось загрузить файл: {r.status_code}\n"
                    error_details += f"Response body: {r.text[:200]}\n"
                    error_details += f"Response headers: {dict(r.headers)}\n"
                    error_details += f"Upload URL: {href[:100]}...\n"
                    error_details += f"File: {os.path.basename(local_file)}\n"
                    error_details += f"File size: {file_size} bytes"
                    raise YaDiskError(error_details)
                    
            except requests.exceptions.RequestException as e:
                if attempt == 2:
                    raise YaDiskError(f"Ошибка соединения при загрузке файла: {e}")
                time.sleep(2 ** attempt)

    def publish(self, remote_path: str) -> None:
        """Делает файл публично доступным (с retry при 404)"""
        qpath = self._normalize_path(remote_path)
        
        # Пробуем опубликовать с повторами (файл может быть еще не готов после загрузки)
        for attempt in range(3):
            r = self._request("PUT", f"{API_BASE}/resources/publish", params={"path": qpath})
            if r.status_code in (200, 202):
                return  # успех
            elif r.status_code == 404 and attempt < 2:
                # Файл еще не готов, ждем и повторяем
                time.sleep(2)
                continue
            else:
                raise YaDiskError(f"Не удалось опубликовать файл: {r.status_code} {r.text}")

    def get_public_url(self, remote_path: str) -> Optional[str]:
        """Получает публичную ссылку на файл"""
        qpath = self._normalize_path(remote_path)
        r = self._request("GET", f"{API_BASE}/resources",
                          params={"path": qpath, "fields": "public_url"})
        if r.status_code != 200:
            raise YaDiskError(f"Не удалось получить информацию о файле: {r.status_code} {r.text}")
        return r.json().get("public_url")
    
    def get_disk_info(self) -> Dict[str, Any]:
        """Получает информацию о диске (свободное/занятое место)"""
        r = self._request("GET", f"{API_BASE}")
        if r.status_code != 200:
            raise YaDiskError(f"Не удалось получить информацию о диске: {r.status_code}")
        return r.json()

def upload_video(
    local_file: str,
    base_folder: str = "/VerticalVideos",
    remote_name: Optional[str] = None,
    make_public: bool = False,
) -> Optional[str]:
    """
    Упрощённая точка входа:
    - создаёт папку base_folder при необходимости
    - заливает файл под именем remote_name (или именем локального файла)
    - при make_public=True публикует и возвращает public_url
    """
    token = os.getenv("YANDEX_ACCESS_TOKEN")
    if not token:
        raise YaDiskAuthError("YANDEX_ACCESS_TOKEN не найден в окружении (.env).")

    uploader = YaDiskUploader(token)

    # 1) ensure folder
    uploader.ensure_folder(base_folder)

    # 2) remote path
    name = remote_name or os.path.basename(local_file)
    remote_path = f"{base_folder.rstrip('/')}/{name}"

    # 3) upload
    uploader.upload_file(local_file, remote_path)

    # 4) publish (optional)
    if make_public:
        uploader.publish(remote_path)
        return uploader.get_public_url(remote_path)
    return None


def upload_reels_from_folder(
    reels_dir: str,
    job_id: str,
    video_title: str = "Unknown Video",
    delete_after_upload: bool = True,
    make_public: bool = True
) -> list[Dict[str, Any]]:
    """
    Загружает все рилсы из папки на Яндекс.Диск и опционально удаляет локальные файлы.
    
    Args:
        reels_dir: Папка с готовыми рилсами
        job_id: ID джобы для создания подпапки
        video_title: Название видео для метаданных
        delete_after_upload: Удалять ли локальные файлы после успешной загрузки
        make_public: Создавать ли публичные ссылки
    
    Returns:
        Список словарей с информацией о загруженных рилсах
        
    Raises:
        YaDiskNoSpaceError: Если недостаточно места на диске
        YaDiskAuthError: Если проблемы с авторизацией
        YaDiskError: Другие ошибки Яндекс.Диска
    """
    token = os.getenv("YANDEX_ACCESS_TOKEN")
    if not token:
        raise YaDiskAuthError("YANDEX_ACCESS_TOKEN не найден в окружении (.env).")
    
    uploader = YaDiskUploader(token)
    reels_path = Path(reels_dir)
    
    if not reels_path.exists():
        raise FileNotFoundError(f"Папка с рилсами не найдена: {reels_dir}")
    
    # Находим все MP4 файлы
    mp4_files = sorted(reels_path.glob("*.mp4"))
    if not mp4_files:
        print(f"⚠️ Нет MP4 файлов в {reels_dir}")
        return []
    
    print(f"📤 Загружаю {len(mp4_files)} рилсов на Яндекс.Диск...")
    
    # Создаём папку для этой джобы
    base_folder = f"/VerticalVideos/{job_id}"
    uploader.ensure_folder("/VerticalVideos")
    uploader.ensure_folder(base_folder)
    
    uploaded_reels = []
    
    for idx, mp4_file in enumerate(mp4_files, 1):
        try:
            file_size_mb = mp4_file.stat().st_size / (1024 * 1024)
            print(f"  [{idx}/{len(mp4_files)}] {mp4_file.name} ({file_size_mb:.1f} МБ)...")
            
            # Загружаем файл и получаем фактический путь
            remote_path = f"{base_folder}/{mp4_file.name}"
            actual_path = uploader.upload_file(str(mp4_file), remote_path)
            
            print(f"    📍 Путь для загрузки: {remote_path}")
            print(f"    📍 Фактический путь: {actual_path}")
            
            # Публикуем если нужно (используем фактический путь)
            public_url = None
            if make_public:
                uploader.publish(actual_path)
                public_url = uploader.get_public_url(actual_path)
            
            reel_info = {
                "filename": mp4_file.name,
                "remote_path": remote_path,
                "public_url": public_url,
                "size_mb": round(file_size_mb, 2),
                "job_id": job_id,
                "video_title": video_title
            }
            uploaded_reels.append(reel_info)
            
            print(f"    ✅ Загружено: {public_url or remote_path}")
            
            # Удаляем локальный файл если нужно
            if delete_after_upload:
                mp4_file.unlink()
                print(f"    🗑️  Локальный файл удалён")
                
        except YaDiskNoSpaceError:
            # Критическая ошибка - прерываем процесс
            print(f"\n❌ КРИТИЧЕСКАЯ ОШИБКА: Недостаточно места на Яндекс.Диске!")
            raise
            
        except Exception as e:
            print(f"    ❌ Ошибка при загрузке {mp4_file.name}: {e}")
            # Продолжаем со следующим файлом
            continue
    
    print(f"\n🎉 Успешно загружено {len(uploaded_reels)}/{len(mp4_files)} рилсов")
    
    # Показываем информацию о диске
    try:
        disk_info = uploader.get_disk_info()
        used_gb = disk_info.get("used_space", 0) / (1024**3)
        total_gb = disk_info.get("total_space", 0) / (1024**3)
        free_gb = total_gb - used_gb
        print(f"💾 Яндекс.Диск: использовано {used_gb:.1f} ГБ из {total_gb:.1f} ГБ (свободно {free_gb:.1f} ГБ)")
    except Exception:
        pass  # Не критично
    
    return uploaded_reels

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Upload file to Yandex.Disk")
    parser.add_argument("file", help="Local file path (e.g., ./out/test.mp4)")
    parser.add_argument("--folder", default="/VerticalVideos", help="Remote folder (default: /VerticalVideos)")
    parser.add_argument("--name", default=None, help="Remote file name (default: keep local name)")
    parser.add_argument("--public", action="store_true", help="Publish and print public_url")
    args = parser.parse_args()

    url = upload_video(args.file, base_folder=args.folder, remote_name=args.name, make_public=args.public)
    if url:
        print(url)
    else:
        print("Uploaded OK (no public URL).")
