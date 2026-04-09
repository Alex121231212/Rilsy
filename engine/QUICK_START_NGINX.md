# ⚡ БЫСТРЫЙ СТАРТ - Nginx для скачивания

## 📋 5 команд для запуска:

```bash
# 1. Создать папку
mkdir -p /opt/reels_project/public_downloads && chmod 755 /opt/reels_project/public_downloads

# 2. Создать конфиг Nginx
sudo bash -c 'cat > /etc/nginx/sites-available/reels-downloads << EOF
server {
    listen 8888;
    server_name _;
    location /downloads/ {
        alias /opt/reels_project/public_downloads/;
        autoindex off;
        client_max_body_size 1G;
        add_header Content-Disposition "attachment";
    }
}
EOF'

# 3. Активировать и перезапустить
sudo ln -s /etc/nginx/sites-available/reels-downloads /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl restart nginx

# 4. Открыть порт
sudo ufw allow 8888/tcp

# 5. Настроить автоудаление
bash -c 'cat > /opt/reels_project/cleanup_old_downloads.sh << EOF
#!/bin/bash
find /opt/reels_project/public_downloads -type f -name "*.zip" -mmin +60 -delete
EOF'
chmod +x /opt/reels_project/cleanup_old_downloads.sh
(crontab -l 2>/dev/null; echo "*/10 * * * * /opt/reels_project/cleanup_old_downloads.sh") | crontab -
```

## 🔧 Добавить в .env:
```bash
echo "SERVER_IP=$(curl -s ifconfig.me)" >> /opt/reels_project/.env
```

## ✅ Проверить:
```bash
# Узнать IP
echo "Твой IP: $(curl -s ifconfig.me)"

# Проверить порт
sudo netstat -tlnp | grep 8888

# Тестовый файл
echo "test" > /opt/reels_project/public_downloads/test.txt
curl http://$(curl -s ifconfig.me):8888/downloads/test.txt
```

## 🎉 Готово!
Теперь обнови `main.py` на сервере и запускай!

