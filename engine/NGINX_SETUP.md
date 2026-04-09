# 🚀 Настройка Nginx для раздачи архивов с рилсами

## 📋 Что это дает?
После обработки видео в Telegram придет ссылка для скачивания архива со всеми рилсами:
```
✅ Готово: 15 рилсов
📹 Название видео

📦 Скачать архив:
http://ВАШ_IP:8888/downloads/abc123_название.zip

⏰ Ссылка будет доступна 1 час
```

---

## 🔧 УСТАНОВКА НА СЕРВЕРЕ

### Шаг 1: Создать папку для публичных файлов
```bash
mkdir -p /opt/reels_project/public_downloads
chmod 755 /opt/reels_project/public_downloads
```

---

### Шаг 2: Настроить Nginx

Создать конфигурационный файл:
```bash
sudo nano /etc/nginx/sites-available/reels-downloads
```

Вставить этот конфиг:
```nginx
server {
    listen 8888;
    server_name _;
    
    # Папка с файлами для скачивания
    location /downloads/ {
        alias /opt/reels_project/public_downloads/;
        autoindex off;
        
        # Разрешаем скачивание больших файлов
        client_max_body_size 1G;
        
        # Заголовки для скачивания
        add_header Content-Disposition 'attachment';
        add_header X-Content-Type-Options nosniff;
        
        # CORS (если нужно)
        add_header Access-Control-Allow-Origin *;
    }
    
    # Логи
    access_log /var/log/nginx/reels_downloads.log;
    error_log /var/log/nginx/reels_downloads_error.log;
}
```

Сохранить (Ctrl+O, Enter, Ctrl+X)

---

### Шаг 3: Активировать конфиг
```bash
# Создать символическую ссылку
sudo ln -s /etc/nginx/sites-available/reels-downloads /etc/nginx/sites-enabled/

# Проверить конфиг на ошибки
sudo nginx -t

# Перезапустить Nginx
sudo systemctl restart nginx

# Проверить статус
sudo systemctl status nginx
```

---

### Шаг 4: Открыть порт в файрволе

Если используется UFW:
```bash
sudo ufw allow 8888/tcp
sudo ufw status
```

Если используется firewalld:
```bash
sudo firewall-cmd --permanent --add-port=8888/tcp
sudo firewall-cmd --reload
```

Проверить что порт слушается:
```bash
sudo netstat -tlnp | grep 8888
# Должно быть: tcp 0 0.0.0.0:8888 ... LISTEN nginx
```

---

### Шаг 5: Настроить автоудаление старых файлов

Создать скрипт очистки:
```bash
nano /opt/reels_project/cleanup_old_downloads.sh
```

Вставить:
```bash
#!/bin/bash
# Удаляет архивы старше 1 часа
find /opt/reels_project/public_downloads -type f -name "*.zip" -mmin +60 -delete
echo "$(date): Cleaned up old downloads" >> /opt/reels_project/cleanup.log
```

Сделать исполняемым:
```bash
chmod +x /opt/reels_project/cleanup_old_downloads.sh
```

Добавить в cron (запуск каждые 10 минут):
```bash
crontab -e
```

Добавить строку:
```
*/10 * * * * /opt/reels_project/cleanup_old_downloads.sh
```

Сохранить и выйти (Ctrl+O, Enter, Ctrl+X для nano, или :wq для vim)

---

### Шаг 6: Настроить переменную окружения SERVER_IP

Добавить в `.env`:
```bash
nano /opt/reels_project/.env
```

Добавить строку с IP твоего сервера:
```
SERVER_IP=123.45.67.89
```

Или узнать IP автоматически:
```bash
# Узнать внешний IP
curl ifconfig.me

# Или локальный IP
hostname -I | awk '{print $1}'
```

---

## ✅ ПРОВЕРКА РАБОТЫ

### Тест 1: Проверить что Nginx слушает порт
```bash
sudo netstat -tlnp | grep 8888
```
Должно быть: `tcp ... 0.0.0.0:8888 ... LISTEN ... nginx`

### Тест 2: Создать тестовый файл
```bash
echo "Test file" > /opt/reels_project/public_downloads/test.txt
```

### Тест 3: Скачать через браузер или curl
```bash
curl -O http://ВАШ_IP:8888/downloads/test.txt
cat test.txt
```

Должен скачаться файл с содержимым "Test file"

### Тест 4: Проверить автоудаление
```bash
# Создать старый файл (2 часа назад)
touch -d "2 hours ago" /opt/reels_project/public_downloads/old.zip

# Запустить скрипт очистки
/opt/reels_project/cleanup_old_downloads.sh

# Проверить что файл удалился
ls -la /opt/reels_project/public_downloads/
```

---

## 🔒 ОПЦИОНАЛЬНАЯ ЗАЩИТА ПАРОЛЕМ

Если хочешь добавить базовую авторизацию:

```bash
# Установить утилиту для создания паролей
sudo apt install apache2-utils

# Создать пароль (замени USERNAME на твой логин)
sudo htpasswd -c /etc/nginx/.htpasswd USERNAME

# Добавить в конфиг nginx (в блок location):
nano /etc/nginx/sites-available/reels-downloads
```

Добавить после `autoindex off;`:
```nginx
auth_basic "Restricted Downloads";
auth_basic_user_file /etc/nginx/.htpasswd;
```

Перезапустить Nginx:
```bash
sudo nginx -t
sudo systemctl restart nginx
```

Теперь при скачивании будет запрашиваться логин и пароль.

---

## 🐛 УСТРАНЕНИЕ ПРОБЛЕМ

### Проблема: Nginx не запускается
```bash
# Проверить логи
sudo tail -f /var/log/nginx/error.log

# Проверить конфиг
sudo nginx -t
```

### Проблема: 404 Not Found при скачивании
```bash
# Проверить права на папку
ls -la /opt/reels_project/public_downloads/

# Должно быть: drwxr-xr-x
# Если нет:
chmod 755 /opt/reels_project/public_downloads
chmod 644 /opt/reels_project/public_downloads/*.zip
```

### Проблема: Порт 8888 занят
```bash
# Узнать кто занимает порт
sudo lsof -i :8888

# Изменить порт в конфиге nginx и в .env (SERVER_PORT)
```

### Проблема: Файлы не удаляются автоматически
```bash
# Проверить что cron работает
sudo service cron status

# Проверить лог очистки
cat /opt/reels_project/cleanup.log

# Запустить вручную
/opt/reels_project/cleanup_old_downloads.sh
```

---

## 📊 МОНИТОРИНГ

Смотреть логи скачиваний:
```bash
tail -f /var/log/nginx/reels_downloads.log
```

Смотреть ошибки:
```bash
tail -f /var/log/nginx/reels_downloads_error.log
```

Проверить размер папки с архивами:
```bash
du -sh /opt/reels_project/public_downloads/
```

Список архивов и их возраст:
```bash
ls -lth /opt/reels_project/public_downloads/
```

---

## 🎉 ГОТОВО!

После настройки при завершении обработки видео в Telegram будет приходить сообщение со ссылкой:
```
✅ Готово: 15 рилсов
📹 Название видео

📦 Скачать архив:
http://123.45.67.89:8888/downloads/abc123_название.zip

⏰ Ссылка будет доступна 1 час
```

Кликаешь по ссылке → скачивается ZIP с всеми рилсами! 🚀

