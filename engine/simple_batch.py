# -*- coding: utf-8 -*-
# Простой батч-обработчик для тестирования с Сатсанги.txt

import sys
import subprocess
import time

def update_file_status(file_path, line_number, status):
    """Обновление статуса в файле"""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        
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
                new_line = status_marks[status] + ' ' + clean_line + '\n'
                lines[line_number - 1] = new_line
                
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.writelines(lines)
                
                print("Обновлен статус: " + status_marks[status] + ' ' + clean_line)
    except Exception as e:
        print("Ошибка при обновлении файла: " + str(e))

def load_urls_from_file(file_path):
    """Загрузка URLs из файла"""
    urls = []
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        
        for i, line in enumerate(lines, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            
            # Проверяем статус
            status = 'pending'
            if line.startswith('✅'):
                status = 'completed'
                line = line[1:].strip()
            elif line.startswith('❌'):
                status = 'failed'
                line = line[1:].strip()
            elif line.startswith('🔄'):
                status = 'processing'
                line = line[1:].strip()
            
            if line.startswith('http'):
                # Извлекаем video_id
                video_id = 'unknown'
                if 'youtube.com/watch?v=' in line:
                    video_id = line.split('?v=')[1].split('&')[0]
                
                if status != 'completed':  # Пропускаем уже обработанные
                    urls.append({
                        'url': line,
                        'video_id': video_id,
                        'line_number': i,
                        'status': status
                    })
    except Exception as e:
        print("Ошибка при чтении файла: " + str(e))
    
    return urls

def process_video(url):
    """Обработка одного видео"""
    try:
        cmd = ['python3', 'main.py', '--url', url]
        result = subprocess.run(cmd, check=True, timeout=3600)  # 1 час таймаут
        return True
    except subprocess.TimeoutExpired:
        print("Таймаут при обработке")
        return False
    except subprocess.CalledProcessError:
        print("Ошибка при обработке")
        return False
    except Exception as e:
        print("Неожиданная ошибка: " + str(e))
        return False

def main():
    if len(sys.argv) < 2:
        print("Использование: python simple_batch.py <файл_с_ссылками>")
        sys.exit(1)
    
    file_path = sys.argv[1]
    urls = load_urls_from_file(file_path)
    
    print("Найдено {} URLs для обработки".format(len(urls)))
    
    for i, video in enumerate(urls, 1):
        url = video['url']
        video_id = video['video_id']
        line_number = video['line_number']
        
        print("\n" + "="*60)
        print("[{}/{}] Обрабатываю: {}".format(i, len(urls), video_id))
        print("URL: " + url)
        print("="*60)
        
        # Помечаем как "в процессе"
        update_file_status(file_path, line_number, 'processing')
        
        # Обрабатываем видео
        success = process_video(url)
        
        if success:
            print("✅ Успешно обработано: " + video_id)
            update_file_status(file_path, line_number, 'completed')
        else:
            print("❌ Ошибка при обработке: " + video_id)
            update_file_status(file_path, line_number, 'failed')
        
        # Пауза между видео
        if i < len(urls):
            print("Пауза 10 секунд...")
            time.sleep(10)
    
    print("\nБатч-обработка завершена!")

if __name__ == "__main__":
    main()
