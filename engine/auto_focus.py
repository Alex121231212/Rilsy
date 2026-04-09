# auto_focus.py — Детекция лиц через OpenCV для умной вертикализации
# Использует OpenCV DNN face detector + Haar Cascade как fallback
# Возвращает медианный центр лица, размер, и диапазон движения (p10/p90) для защиты от вылета

from __future__ import annotations
import argparse, json, math, subprocess, shutil, tempfile, re
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import List, Tuple, Dict, Optional
import urllib.request

import numpy as np
import cv2

FFMPEG = "ffmpeg"

# OpenCV DNN модели для детекции лиц (более точный метод)
DNN_PROTO_URL = "https://raw.githubusercontent.com/opencv/opencv/master/samples/dnn/face_detector/deploy.prototxt"
DNN_MODEL_URL = "https://raw.githubusercontent.com/opencv/opencv_3rdparty/dnn_samples_face_detector_20170830/res10_300x300_ssd_iter_140000.caffemodel"

MODEL_DIR = Path("models")
DNN_PROTO_PATH = MODEL_DIR / "deploy.prototxt"
DNN_MODEL_PATH = MODEL_DIR / "res10_300x300_ssd_iter_140000.caffemodel"

# Haar Cascade для fallback (встроен в OpenCV, но можем скачать если нужно)
HAAR_CASCADE_URL = "https://raw.githubusercontent.com/opencv/opencv/master/data/haarcascades/haarcascade_frontalface_default.xml"
HAAR_CASCADE_PATH = MODEL_DIR / "haarcascade_frontalface_default.xml"

_CONF_THRESHOLD = 0.5  # Порог уверенности для DNN детектора

def _ensure_models() -> Tuple[Optional[cv2.dnn.Net], Optional[cv2.CascadeClassifier]]:
    """Скачивает и загружает модели OpenCV для детекции лиц"""
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    
    # DNN Face Detector (более точный)
    dnn_net = None
    try:
        if not DNN_PROTO_PATH.exists():
            print(f"📥 Скачиваю DNN proto...")
            urllib.request.urlretrieve(DNN_PROTO_URL, DNN_PROTO_PATH)
        
        if not DNN_MODEL_PATH.exists():
            print(f"📥 Скачиваю DNN model (может занять время)...")
            urllib.request.urlretrieve(DNN_MODEL_URL, DNN_MODEL_PATH)
        
        dnn_net = cv2.dnn.readNetFromCaffe(str(DNN_PROTO_PATH), str(DNN_MODEL_PATH))
        print("✅ DNN face detector загружен")
    except Exception as e:
        print(f"⚠️ Не удалось загрузить DNN детектор: {e}")
    
    # Haar Cascade (fallback)
    haar_cascade = None
    try:
        # Пытаемся загрузить встроенный Haar Cascade из OpenCV
        haar_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        
        # Проверяем что загрузился
        if haar_cascade.empty():
            # Скачиваем вручную если встроенный не работает
            if not HAAR_CASCADE_PATH.exists():
                print(f"📥 Скачиваю Haar Cascade...")
                urllib.request.urlretrieve(HAAR_CASCADE_URL, HAAR_CASCADE_PATH)
            haar_cascade = cv2.CascadeClassifier(str(HAAR_CASCADE_PATH))
        
        print("✅ Haar Cascade загружен")
    except Exception as e:
        print(f"⚠️ Не удалось загрузить Haar Cascade: {e}")
    
    return dnn_net, haar_cascade

def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

def _probe_size(path: str) -> tuple[int,int]:
    p = subprocess.run([FFMPEG,"-hide_banner","-nostdin","-i",path],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    m = re.search(r"(\d{2,5})x(\d{2,5})", p.stderr)
    return (int(m.group(1)), int(m.group(2))) if m else (1920,1080)

def _extract_frames(path: str, fps: float = 2.0, width: int = 640) -> list[Path]:
    tmp = Path(tempfile.mkdtemp(prefix="af_frames_"))
    _run([FFMPEG,"-hide_banner","-nostdin","-y","-i",path,"-vf",f"fps={fps},scale={width}:-2","-q:v","2", str(tmp/"%06d.jpg")])
    return sorted(tmp.glob("*.jpg"))

def _cleanup(frames: list[Path]) -> None:
    if frames:
        shutil.rmtree(frames[0].parent, ignore_errors=True)

def _detect_face_dnn(frame: np.ndarray, net: cv2.dnn.Net) -> Optional[Tuple[float,float,float,float]]:
    """
    Детекция лица через OpenCV DNN (более точный метод)
    Возвращает (x1, y1, x2, y2) в нормализованных координатах [0..1]
    """
    h, w = frame.shape[:2]
    
    # Подготовка изображения для DNN
    blob = cv2.dnn.blobFromImage(frame, 1.0, (300, 300), (104.0, 177.0, 123.0))
    net.setInput(blob)
    detections = net.forward()
    
    # Ищем самое уверенное детектирование
    best_confidence = 0
    best_box = None
    
    for i in range(detections.shape[2]):
        confidence = detections[0, 0, i, 2]
        
        if confidence > _CONF_THRESHOLD and confidence > best_confidence:
            box = detections[0, 0, i, 3:7]
            x1, y1, x2, y2 = box
            
            # Проверяем что координаты валидные
            if 0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1:
                best_confidence = confidence
                best_box = (float(x1), float(y1), float(x2), float(y2))
    
    return best_box

def _detect_face_haar(frame: np.ndarray, cascade: cv2.CascadeClassifier) -> Optional[Tuple[float,float,float,float]]:
    """
    Детекция лица через Haar Cascade (fallback метод)
    Возвращает (x1, y1, x2, y2) в нормализованных координатах [0..1]
    """
    h, w = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    
    # Детекция лиц
    faces = cascade.detectMultiScale(
        gray,
        scaleFactor=1.1,
        minNeighbors=5,
        minSize=(30, 30),
        flags=cv2.CASCADE_SCALE_IMAGE
    )
    
    if len(faces) == 0:
        return None
    
    # Берем самое большое лицо
    largest_face = max(faces, key=lambda face: face[2] * face[3])
    x, y, fw, fh = largest_face
    
    # Нормализуем координаты
    x1 = x / w
    y1 = y / h
    x2 = (x + fw) / w
    y2 = (y + fh) / h
    
    return (float(x1), float(y1), float(x2), float(y2))

def _detect_face(frame: np.ndarray, dnn_net: Optional[cv2.dnn.Net], haar_cascade: Optional[cv2.CascadeClassifier]) -> Optional[Tuple[float,float,float,float]]:
    """
    Комбинированная детекция: сначала DNN, потом Haar если не получилось
    """
    # Пробуем DNN (более точный)
    if dnn_net is not None:
        try:
            result = _detect_face_dnn(frame, dnn_net)
            if result is not None:
                return result
        except Exception as e:
            print(f"⚠️ DNN детекция не удалась: {e}")
    
    # Fallback на Haar Cascade
    if haar_cascade is not None:
        try:
            result = _detect_face_haar(frame, haar_cascade)
            if result is not None:
                return result
        except Exception as e:
            print(f"⚠️ Haar детекция не удалась: {e}")
    
    return None

def estimate_focus_and_face(path: str, fps_sample: float = 2.0, min_detections: int = 8) -> Dict[str, float]:
    """
    Основная функция: анализирует видео и возвращает параметры для вертикализации
    
    Возвращает:
    - focus: медианный центр X лица (0..1)
    - face_h_frac_src: медианная высота лица (0..1)
    - cx_p10, cx_p90: 10-й и 90-й процентили движения по X (для защиты от вылета)
    - src_w, src_h: размеры исходного видео
    """
    dnn_net, haar_cascade = _ensure_models()
    src_w, src_h = _probe_size(path)

    frames = _extract_frames(path, fps=fps_sample, width=640)
    xs: list[float] = []  # центры лиц по X
    hs: list[float] = []  # высоты лиц
    
    try:
        for fp in frames:
            frame = cv2.imread(str(fp))
            if frame is None:
                continue
            
            box = _detect_face(frame, dnn_net, haar_cascade)
            if box is None:
                continue
            
            x1, y1, x2, y2 = box
            cx = (x1 + x2) * 0.5  # центр X (нормированный)
            face_h = (y2 - y1)     # высота лица (нормированная)
            
            xs.append(cx)
            hs.append(face_h)
    finally:
        _cleanup(frames)

    # Если детекций мало, возвращаем дефолтные значения
    if len(xs) < min_detections:
        print(f"⚠️ Мало детекций лиц ({len(xs)} < {min_detections}), использую дефолтные значения")
        return {
            "focus": 0.5,
            "face_h_frac_src": 0.18,
            "src_w": src_w,
            "src_h": src_h,
            "cx_p10": 0.45,
            "cx_p90": 0.55
        }

    # Вычисляем статистику
    cx_p10 = float(np.percentile(xs, 10))
    cx_p90 = float(np.percentile(xs, 90))
    
    result = {
        "focus": float(median(xs)),
        "face_h_frac_src": float(median(hs)),
        "cx_p10": cx_p10,
        "cx_p90": cx_p90,
        "src_w": int(src_w),
        "src_h": int(src_h),
    }
    
    print(f"✅ Детектировано {len(xs)} лиц: focus={result['focus']:.3f}, face_h={result['face_h_frac_src']:.3f}, движение={cx_p10:.3f}..{cx_p90:.3f}")
    
    return result

def estimate_focus_for_video(path: str, fps_sample: float = 2.0, min_detections: int = 8) -> float:
    """Упрощенная функция: возвращает только фокус (центр по X)"""
    return estimate_focus_and_face(path, fps_sample, min_detections)["focus"]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src")
    ap.add_argument("--print-only", action="store_true")
    ap.add_argument("--glob")
    ap.add_argument("--out")
    ap.add_argument("--fps-sample", type=float, default=2.0)
    ap.add_argument("--min-detections", type=int, default=8)
    a = ap.parse_args()
    
    if a.src:
        d = estimate_focus_and_face(a.src, a.fps_sample, a.min_detections)
        if a.print_only or not a.out:
            print(json.dumps(d, ensure_ascii=False))
        else:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        return
    
    if a.glob:
        import glob
        out: Dict[str, Dict[str,float]] = {}
        for p in sorted(glob.glob(a.glob)):
            out[p] = estimate_focus_and_face(p, a.fps_sample, a.min_detections)
            print(Path(p).name, "->", out[p])
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return
    
    ap.print_help()

if __name__ == "__main__":
    main()
