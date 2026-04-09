FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY web /app/web
COPY engine /app/engine
RUN rm -f "/app/engine/Сатсанги.txt" /app/engine/bot.py /app/engine/yadisk_uploader.py /app/engine/test_real_upload.py

RUN pip install -r /app/web/requirements_web.txt \
    && pip install -r /app/engine/requirements.docker.txt

# Обновляем конфиг под контейнер
RUN python - <<'PY'
import json
from pathlib import Path
cfg_path = Path('/app/web/config.json')
if cfg_path.exists():
    cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
else:
    cfg = {}
cfg.setdefault('engine_dir', '/app/engine')
cfg['engine_dir'] = '/app/engine'
cfg.setdefault('server', {})
cfg['server']['host'] = '0.0.0.0'
cfg['server']['port'] = 8022
cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
PY

EXPOSE 8022
WORKDIR /app/web

CMD ["python3", "-m", "uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8022"]
