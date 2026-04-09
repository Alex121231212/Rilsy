# verticalizer.py — «умный» статический кадр 9:16 с отъездом и защитой от вылета лица.
# Логика SMART:
#  - оценим median центр X и median размер лица + диапазон движения (p10..p90)
#  - базовый «отъезд» по target-face
#  - ДОПОЛНИТЕЛЬНО расширим окно Wcrop >= 1080 + movement_px (с запасом),
#    чтобы при отклонениях (жестикуляции) лицо не выходило за края
#
# Для тонкой ручной настройки всегда есть режим STATIC: --static-zoom 0.88..0.95

from __future__ import annotations
import os, argparse, subprocess, re
from pathlib import Path

# ffmpeg используется как системная зависимость
FFMPEG = "ffmpeg"
FF_BASE = [FFMPEG, "-hide_banner", "-nostdin"]

def _run(cmd, cwd=None): subprocess.run(cmd, check=True, cwd=cwd, stdin=subprocess.DEVNULL)

def _probe_size(path: str) -> tuple[int,int]:
    p = subprocess.run([FFMPEG,"-hide_banner","-nostdin","-i",path],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    m = re.search(r"(\d{2,5})x(\d{2,5})", p.stderr)
    return (int(m.group(1)), int(m.group(2))) if m else (1920,1080)

def _bg_blur_graph() -> str:
    return ("scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,boxblur=luma_radius=min(h\\,w)/25:luma_power=1")

def _parse_focus(v: str|None) -> float:
    if v is None: return 0.5
    s=v.strip().lower()
    if s=="left": return 0.25
    if s=="center": return 0.5
    if s=="right": return 0.75
    try: return max(0.0,min(1.0,float(s)))
    except: return 0.5

def _build_fc(iw_1920: float, focus_cx: float, Wcrop: int) -> tuple[str,int,int]:
    cx = focus_cx * iw_1920
    Wcrop = max(1080, min(int(round(iw_1920)), int(Wcrop)))
    x = int(max(0, min(iw_1920 - Wcrop, cx - Wcrop/2.0)))
    fc = (
        f"[0:v]scale=-2:1920[s0];"
        f"[s0]crop={Wcrop}:1920:{x}:0[s1];"
        f"[s1]scale=1080:-2[s2];"
        f"[0:v]{_bg_blur_graph()}[bg];"
        f"[bg][s2]overlay=(W-w)/2:(H-h)/2[v]"
    )
    return fc, Wcrop, x

def process_static(src: str, out: str, static_zoom: float, focus: str|None):
    sw, sh = _probe_size(src)
    iw_1920 = sw * (1920.0 / sh)  # ширина после scale=-2:1920
    zoom = max(0.75, min(1.0, static_zoom))
    Wcrop = int(round(1080.0 / zoom))
    fc, Wcrop, x = _build_fc(iw_1920, _parse_focus(focus), Wcrop)

    tmp = Path(out).with_suffix("").as_posix()+"_tmp"
    Path(tmp).mkdir(parents=True, exist_ok=True); main = str(Path(tmp)/"main.mp4")
    _run([*FF_BASE,"-y","-i",src,"-filter_complex",fc,"-map","[v]","-map","0:a?","-c:v","libx264","-preset","veryfast","-crf","20","-pix_fmt","yuv420p","-c:a","aac","-b:a","128k",main])
    Path(main).replace(out)
    try:
        for p in Path(tmp).glob("*"): p.unlink(missing_ok=True)
        Path(tmp).rmdir()
    except: pass
    print(f"✅ STATIC → {out} (zoom={1080/Wcrop:.3f}, Wcrop={Wcrop}, x={x})")

def process_smart(src: str, out: str, target_face: float, safety_gain: float, fps_sample: float, min_det: int):
    import auto_focus
    sw, sh = _probe_size(src)
    iw_1920 = sw * (1920.0 / sh)

    stats = auto_focus.estimate_focus_and_face(src, fps_sample=fps_sample, min_detections=min_det)
    focus_cx = float(stats.get("focus",0.5))
    face_h   = max(1e-4, float(stats.get("face_h_frac_src",0.18)))
    cx_p10   = float(stats.get("cx_p10", focus_cx-0.03))
    cx_p90   = float(stats.get("cx_p90", focus_cx+0.03))

    # БАЗОВЫЙ отъезд по размеру лица
    base_zoom = min(1.0, max(0.75, target_face/face_h))  # 0.75..1.0
    W_base    = int(round(1080.0 / base_zoom))

    # ДОП. расширение окна, чтобы покрыть движение головы (p10..p90) с запасом safety_gain
    move_px   = max(0.0, (cx_p90 - cx_p10) * iw_1920)
    W_need    = int(round(1080.0 + move_px * safety_gain))

    Wcrop = max(W_base, W_need)
    fc, Wcrop, x = _build_fc(iw_1920, focus_cx, Wcrop)

    tmp = Path(out).with_suffix("").as_posix()+"_tmp"
    Path(tmp).mkdir(parents=True, exist_ok=True); main = str(Path(tmp)/"main.mp4")
    _run([*FF_BASE,"-y","-i",src,"-filter_complex",fc,"-map","[v]","-map","0:a?","-c:v","libx264","-preset","veryfast","-crf","20","-pix_fmt","yuv420p","-c:a","aac","-b:a","128k",main])
    Path(main).replace(out)
    try:
        for p in Path(tmp).glob("*"): p.unlink(missing_ok=True)
        Path(tmp).rmdir()
    except: pass
    eff_zoom = 1080/float(Wcrop)
    print(f"✅ SMART → {out} (eff_zoom={eff_zoom:.3f}, Wcrop={Wcrop}, x={x}, face_h={face_h:.3f}, move_px≈{move_px:.1f})")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    # режимы
    ap.add_argument("--smart", action="store_true", help="авто отъезд + защита от вылета (рекомендуется)")
    ap.add_argument("--static-zoom", type=float, default=None, help="ручной отъезд 0.75..1.0 (напр. 0.90)")
    ap.add_argument("--focus", default=None, help="left|center|right|<0..1> (только для static)")
    # параметры SMART
    ap.add_argument("--target-face", type=float, default=0.30, help="желаемая доля высоты, которую занимает лицо (0.28..0.34)")
    ap.add_argument("--safety-gain", type=float, default=1.15, help="на сколько расширять окно относительно диапазона движения (1.1..1.3)")
    ap.add_argument("--fps-sample", type=float, default=4.0)
    ap.add_argument("--min-detections", type=int, default=15)
    a = ap.parse_args()

    if a.static_zoom is not None:
        process_static(a.src, a.out, a.static_zoom, a.focus)
    else:
        process_smart(a.src, a.out, a.target_face, a.safety_gain, a.fps_sample, a.min_detections)

if __name__ == "__main__":
    main()
