from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
CONFIG_PATH = BASE_DIR / "config.json"
JOBS_PATH = BASE_DIR / "jobs.json"

DEFAULT_ENGINE_DIR = "/app/engine"

DEFAULT_CONFIG: Dict[str, Any] = {
    "engine_dir": DEFAULT_ENGINE_DIR,
    "server": {
        "host": "0.0.0.0",
        "port": 8000
    },
    "pipeline": {
        "cut_min": 10,
        "analysis_min": 30,
        "vertical_mode": "smart",
        "static_zoom": 0.75,
        "target_face": 0.25,
        "safety_gain": 1.4,
        "keep_source": False,
        "keep_reels": True
    },
    "providers": {
        "deepinfra_key": "",
        "cometa_key": "",
        "claude_model": "anthropic/claude-3-7-sonnet-latest"
    },
    "pricing": {
        "whisper_usd_per_min": 0.006,
        "chars_per_token": 4.0,
        "llm_input_usd_per_1m": 3.0,
        "llm_output_usd_per_1m": 15.0
    }
}

app = FastAPI()
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

jobs_lock = threading.Lock()
config_lock = threading.Lock()

job_queue: queue.Queue[str] = queue.Queue()

# job_id -> job dict
jobs: Dict[str, Dict[str, Any]] = {}


class JobCreate(BaseModel):
    url: str


class ConfigUpdate(BaseModel):
    config: Dict[str, Any]


STAGE_PROGRESS = {
    "starting": 2,
    "download": 10,
    "cutting": 25,
    "transcription": 55,
    "ai_analysis": 70,
    "episode_cutting": 85,
    "verticalization": 95,
    "archiving": 98,
    "done": 100,
    "failed": 100
}


def deep_merge(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> Dict[str, Any]:
    if not CONFIG_PATH.exists():
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return deep_merge(DEFAULT_CONFIG, data)


def save_config(cfg: Dict[str, Any]) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def load_jobs() -> None:
    if not JOBS_PATH.exists():
        return
    text = JOBS_PATH.read_text(encoding="utf-8").strip()
    if not text:
        return
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return
    if isinstance(data, dict):
        jobs.update(data)


def save_jobs() -> None:
    JOBS_PATH.write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")


def now_iso() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def append_log(job_id: str, line: str) -> None:
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return
        logs = job.setdefault("logs", [])
        logs.append(line.rstrip("\n"))
        if len(logs) > 500:
            job["logs"] = logs[-500:]
        save_jobs()


def set_stage(job_id: str, stage: str) -> None:
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return
        job["stage"] = stage
        job["progress"] = max(job.get("progress", 0), STAGE_PROGRESS.get(stage, 0))
        save_jobs()


def mark_failed(job_id: str, error: str) -> None:
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return
        job["status"] = "failed"
        job["error"] = error
        job["finished_at"] = now_iso()
        job["stage"] = "failed"
        job["progress"] = 100
        save_jobs()


def mark_done(job_id: str) -> None:
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return
        job["status"] = "success"
        job["finished_at"] = now_iso()
        job["stage"] = "done"
        job["progress"] = 100
        save_jobs()


def parse_progress(job_id: str, line: str) -> None:
    lower = line.lower()
    if "скачиваю" in lower:
        set_stage(job_id, "download")
    elif "режу на чанки" in lower:
        set_stage(job_id, "cutting")
    elif "транскриб" in lower:
        set_stage(job_id, "transcription")
    elif "анализ у claude" in lower or "анализ у claud" in lower or "анализ" in lower:
        set_stage(job_id, "ai_analysis")
    elif "вырезаю эпизоды" in lower:
        set_stage(job_id, "episode_cutting")
    elif "вертикализирую" in lower:
        set_stage(job_id, "verticalization")
    elif "создаю архив" in lower or "архив" in lower:
        set_stage(job_id, "archiving")
    elif "пайплайн готов" in lower:
        set_stage(job_id, "done")

    # Parse engine job id
    m = re.search(r"JOB:\s*([a-f0-9]{6,})", line)
    if m:
        with jobs_lock:
            job = jobs.get(job_id)
            if job:
                job["engine_job_id"] = m.group(1)
                save_jobs()

    # Parse reels count
    m = re.search(r"Готовые рилсы \((\d+) шт\)", line)
    if m:
        with jobs_lock:
            job = jobs.get(job_id)
            if job:
                job["reels_count"] = int(m.group(1))
                save_jobs()

    # Parse download url (relative or absolute)
    m = re.search(r"Ссылка для скачивания:\s*(\S+)", line)
    if m:
        with jobs_lock:
            job = jobs.get(job_id)
            if job:
                job["download_url"] = m.group(1)
                save_jobs()


def safe_engine_dir(cfg: Dict[str, Any]) -> Path:
    engine_dir = Path(cfg.get("engine_dir") or DEFAULT_ENGINE_DIR)
    if not engine_dir.exists():
        raise RuntimeError(f"Engine directory not found: {engine_dir}")
    return engine_dir


def get_engine_job_dir(engine_dir: Path, engine_job_id: str) -> Path:
    return engine_dir / "data" / "jobs" / engine_job_id


def estimate_costs(cfg: Dict[str, Any], metrics: Dict[str, Any]) -> Dict[str, Any]:
    pricing = cfg.get("pricing", {})
    whisper_per_min = float(pricing.get("whisper_usd_per_min", 0.0))
    chars_per_token = float(pricing.get("chars_per_token", 4.0))
    llm_in_per_1m = float(pricing.get("llm_input_usd_per_1m", 0.0))
    llm_out_per_1m = float(pricing.get("llm_output_usd_per_1m", 0.0))

    duration_min = float(metrics.get("duration_min", 0.0))
    transcript_chars = float(metrics.get("transcript_chars", 0.0))
    output_chars = float(metrics.get("analysis_output_chars", 0.0))

    input_tokens = transcript_chars / chars_per_token if chars_per_token > 0 else 0.0
    output_tokens = output_chars / chars_per_token if chars_per_token > 0 else 0.0

    whisper_cost = duration_min * whisper_per_min
    llm_input_cost = (input_tokens / 1_000_000.0) * llm_in_per_1m
    llm_output_cost = (output_tokens / 1_000_000.0) * llm_out_per_1m

    return {
        "whisper_cost": round(whisper_cost, 6),
        "llm_input_cost": round(llm_input_cost, 6),
        "llm_output_cost": round(llm_output_cost, 6),
        "total_cost": round(whisper_cost + llm_input_cost + llm_output_cost, 6),
        "input_tokens_est": int(input_tokens),
        "output_tokens_est": int(output_tokens)
    }


def collect_metrics(cfg: Dict[str, Any], job: Dict[str, Any]) -> None:
    engine_dir = safe_engine_dir(cfg)
    engine_job_id = job.get("engine_job_id")
    if not engine_job_id:
        return

    job_dir = get_engine_job_dir(engine_dir, engine_job_id)
    meta_path = job_dir / "meta.json"
    transcript_path = job_dir / "full_transcript.txt"
    episodes_path = job_dir / "all_claude_results.json"
    reels_dir = job_dir / "reels"

    metrics: Dict[str, Any] = {}

    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        metrics["title"] = meta.get("title")
        metrics["duration_sec"] = meta.get("duration_sec")

    if transcript_path.exists():
        text = transcript_path.read_text(encoding="utf-8")
        metrics["transcript_chars"] = len(text)

    if episodes_path.exists():
        text = episodes_path.read_text(encoding="utf-8")
        metrics["analysis_output_chars"] = len(text)
        try:
            data = json.loads(text)
            metrics["episodes_count"] = len(data.get("episodes", []))
        except Exception:
            metrics["episodes_count"] = None

    if reels_dir.exists():
        reel_files = sorted(reels_dir.glob("*.mp4"))
        metrics["reels_count"] = len(reel_files)
        metrics["reels_preview"] = [f.name for f in reel_files]

    if metrics.get("duration_sec"):
        metrics["duration_min"] = round(float(metrics["duration_sec"]) / 60.0, 2)

    job["metrics"] = metrics
    job["costs"] = estimate_costs(cfg, metrics)


def run_engine_job(job_id: str) -> None:
    with config_lock:
        cfg = load_config()

    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            return
        job["status"] = "running"
        job["started_at"] = now_iso()
        job["stage"] = "starting"
        job["progress"] = STAGE_PROGRESS["starting"]
        save_jobs()

    engine_dir = safe_engine_dir(cfg)
    pipeline = cfg.get("pipeline", {})
    providers = cfg.get("providers", {})

    args = [
        sys.executable,
        str(engine_dir / "main.py"),
        "--url",
        job["url"],
        "--cut-min",
        str(pipeline.get("cut_min", 10)),
        "--analysis-min",
        str(pipeline.get("analysis_min", 30)),
        "--vertical",
        str(pipeline.get("vertical_mode", "smart")),
        "--static-zoom",
        str(pipeline.get("static_zoom", 0.75)),
        "--target-face",
        str(pipeline.get("target_face", 0.25)),
        "--safety-gain",
        str(pipeline.get("safety_gain", 1.4))
    ]

    if pipeline.get("keep_source"):
        args.append("--keep-source")

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["DEEPINFRA_KEY"] = providers.get("deepinfra_key", "")
    env["COMETA_API_KEY"] = providers.get("cometa_key", "")
    env["CLAUDE_MODEL"] = providers.get("claude_model", "anthropic/claude-3-7-sonnet-latest")
    env["KEEP_REELS"] = "1" if pipeline.get("keep_reels") else "0"

    append_log(job_id, f"[system] Launching engine: {' '.join(args)}")

    try:
        proc = subprocess.Popen(
            args,
            cwd=str(engine_dir),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )

        if proc.stdout is not None:
            for line in proc.stdout:
                append_log(job_id, line)
                parse_progress(job_id, line)

        exit_code = proc.wait()
        if exit_code != 0:
            mark_failed(job_id, f"engine exit code {exit_code}")
            return

        with jobs_lock:
            job = jobs.get(job_id)
            if not job:
                return
            collect_metrics(cfg, job)
            save_jobs()

        mark_done(job_id)
    except Exception as exc:
        mark_failed(job_id, str(exc))


def worker_loop() -> None:
    while True:
        job_id = job_queue.get()
        if job_id is None:
            break
        try:
            run_engine_job(job_id)
        finally:
            job_queue.task_done()


def enqueue_job(url: str) -> Dict[str, Any]:
    job_id = f"job_{int(time.time()*1000)}"
    job = {
        "id": job_id,
        "url": url,
        "status": "queued",
        "created_at": now_iso(),
        "stage": "queued",
        "progress": 0,
        "logs": []
    }

    with jobs_lock:
        jobs[job_id] = job
        save_jobs()

    job_queue.put(job_id)
    return job


def recalc_all_costs() -> None:
    with config_lock:
        cfg = load_config()
    with jobs_lock:
        for job in jobs.values():
            try:
                collect_metrics(cfg, job)
            except Exception:
                continue
        save_jobs()


@app.get("/")
def root() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/config")
def get_config() -> Dict[str, Any]:
    with config_lock:
        return load_config()


@app.post("/api/config")
def update_config(payload: ConfigUpdate) -> Dict[str, Any]:
    with config_lock:
        cfg = deep_merge(load_config(), payload.config)
        save_config(cfg)
    recalc_all_costs()
    return cfg


@app.get("/api/jobs")
def list_jobs() -> List[Dict[str, Any]]:
    with jobs_lock:
        items = list(jobs.values())
    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return items


@app.post("/api/jobs")
def create_job(payload: JobCreate) -> Dict[str, Any]:
    url = payload.url.strip()
    if not url or not url.startswith("http"):
        raise HTTPException(status_code=400, detail="Invalid URL")
    job = enqueue_job(url)
    return job


@app.get("/api/jobs/{job_id}")
def job_detail(job_id: str) -> Dict[str, Any]:
    with jobs_lock:
        job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.get("/api/jobs/{job_id}/logs")
def job_logs(job_id: str) -> Dict[str, Any]:
    with jobs_lock:
        job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"logs": job.get("logs", [])}


@app.get("/media/{engine_job_id}/{filename}")
def get_media(engine_job_id: str, filename: str) -> FileResponse:
    cfg = load_config()
    engine_dir = safe_engine_dir(cfg)
    job_dir = get_engine_job_dir(engine_dir, engine_job_id)
    reel_path = job_dir / "reels" / filename
    if not reel_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(reel_path)


@app.get("/downloads/{filename}")
def get_download(filename: str) -> FileResponse:
    cfg = load_config()
    engine_dir = safe_engine_dir(cfg)
    public_dir = engine_dir / "public_downloads"
    file_path = public_dir / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(file_path)


# boot
load_jobs()
worker_thread = threading.Thread(target=worker_loop, daemon=True)
worker_thread.start()
