import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

import cv2
import numpy as np

from . import database as db
from hailo_engine import HAILO_AVAILABLE, HailoModelRunner

ROOT_DIR = Path(__file__).resolve().parent.parent
SNAPSHOTS_DIR = ROOT_DIR / "snapshots"
PPE_MODELS = ["helmet.pt", "vest.pt", "gloves.pt", "shoes.pt"]

_workers: Dict[int, threading.Event] = {}

COLOR_RANGES = {
    "orange": (
        np.array([0, 80, 80]),
        np.array([15, 255, 255]),
        np.array([170, 80, 80]),
        np.array([180, 255, 255]),
    ),
    "yellow": (np.array([20, 80, 80]), np.array([35, 255, 255]), None, None),
    "green": (np.array([40, 60, 60]), np.array([85, 255, 255]), None, None),
    "fluorescent_green": (np.array([30, 110, 150]), np.array([50, 255, 255]), None, None),
    "blue": (np.array([100, 80, 50]), np.array([130, 255, 255]), None, None),
    "white": (np.array([0, 0, 180]), np.array([180, 40, 255]), None, None),
}
CLASS_COLORS = {
    "helmet": ["yellow", "orange", "white", "green"],
    "vest": ["orange", "yellow", "green", "blue", "fluorescent_green"],
}


def _check_color(
    frame: np.ndarray,
    person_bbox: tuple,
    region_frac: tuple,
    color_names: list,
    min_pct: float = 8.0,
) -> bool:
    px1, py1, px2, py2 = person_bbox
    pw, ph = max(1, px2 - px1), max(1, py2 - py1)
    rx1 = max(0, int(px1 + region_frac[0] * pw))
    ry1 = max(0, int(py1 + region_frac[1] * ph))
    rx2 = min(frame.shape[1], int(px1 + region_frac[2] * pw))
    ry2 = min(frame.shape[0], int(py1 + region_frac[3] * ph))
    if rx2 <= rx1 or ry2 <= ry1:
        return False
    hsv = cv2.cvtColor(frame[ry1:ry2, rx1:rx2], cv2.COLOR_BGR2HSV)
    total_px = max(1, hsv.shape[0] * hsv.shape[1])
    for cname in color_names:
        rng = COLOR_RANGES.get(cname)
        if not rng:
            continue
        l1, u1, l2, u2 = rng
        mask = cv2.inRange(hsv, l1, u1)
        if l2 is not None and u2 is not None:
            mask = cv2.bitwise_or(mask, cv2.inRange(hsv, l2, u2))
        if (cv2.countNonZero(mask) / total_px) * 100.0 >= min_pct:
            return True
    return False


def _run_camera_analytics(
    camera_id: int, rtsp_url: str, stop_event: threading.Event, source: str = "live"
) -> None:
    try:
        from ultralytics import YOLO
    except ImportError:
        with db.get_connection() as conn:
            conn.execute(
                "INSERT INTO events (camera_id, event_type, details, people_count) VALUES (?, ?, ?, ?)",
                (camera_id, "ERROR", "ultralytics not installed. Run: pip install ultralytics", 0),
            )
        return

    MODELS_DIR = ROOT_DIR / "models"
    HEF_MODELS = ["helmet.hef", "gloves.hef", "shoes.hef", "vest.hef"]
    person_model = HailoModelRunner(MODELS_DIR / "yolov8n.hef") if HAILO_AVAILABLE and (MODELS_DIR / "yolov8n.hef").exists() else None
    ppe_models = {}
    if HAILO_AVAILABLE:
        ppe_models = {
            name.replace(".hef", ""): HailoModelRunner(MODELS_DIR / name)
            for name in HEF_MODELS
            if (MODELS_DIR / name).exists()
        }
    # --- Previous .pt model loading (kept commented) ---
    # person_model = YOLO(str(ROOT_DIR / "yolov8n.pt"))
    # ppe_models = {
    #     name.replace(".pt", ""): YOLO(str(ROOT_DIR / name))
    #     for name in PPE_MODELS
    #     if (ROOT_DIR / name).exists()
    # }

    # Prefer MediaMTX local restream for live; use direct RTSP for playback
    rec_start_dt = None
    if "/cam/playback" in rtsp_url:
        m_st = re.search(r"starttime=(\d{4}_\d{2}_\d{2}_\d{2}_\d{2}_\d{2})", rtsp_url)
        if m_st:
            rec_start_dt = datetime.strptime(m_st.group(1), "%Y_%m_%d_%H_%M_%S")
        cap = cv2.VideoCapture(rtsp_url, cv2.CAP_FFMPEG)
    else:
        stream_url = f"rtsp://127.0.0.1:8554/cam_{camera_id}"
        cap = cv2.VideoCapture(stream_url, cv2.CAP_FFMPEG)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(rtsp_url, cv2.CAP_FFMPEG)

    playback_t0 = time.time()
    last_log = 0.0
    last_alert_key = None
    last_alert_time = 0.0
    ALERT_COOLDOWN_SEC = 5.0
    try:
        while not stop_event.is_set() and cap.isOpened():
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.5)
                continue

            now = time.time()
            if now - last_log < 0.5:
                continue
            last_log = now

            # 1. People count (Hailo yolov8n.hef, COCO class 0 = person)
            p_dets = person_model.detect_with_conf(frame, conf_thresh=0.55, class_id=0) if person_model else []
            people_count = len(p_dets)

            annotated = frame.copy()
            for (x1, y1, x2, y2, conf) in p_dets:
                cv2.rectangle(annotated, (x1, y1), (x2, y2), (16, 185, 129), 2)
                cv2.putText(annotated, f"person {conf:.2f}", (x1, max(15, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (16, 185, 129), 2)
            # --- Previous .pt person tracking (kept commented) ---
            # p_res = person_model.track(
            #     frame, classes=[0], conf=0.55, persist=True, tracker="bytetrack.yaml", verbose=False
            # )
            # p_boxes = p_res[0].boxes if p_res and p_res[0].boxes is not None else []
            # people_count = len(p_boxes)
            # for box in p_boxes:
            #     x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
            #     conf = float(box.conf[0])
            #     tid = int(box.id[0]) if box.id is not None else None
            #     label = f"person #{tid} {conf:.2f}" if tid is not None else f"person {conf:.2f}"
            #     cv2.rectangle(annotated, (x1, y1), (x2, y2), (16, 185, 129), 2)
            #     cv2.putText(annotated, label, (x1, max(15, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (16, 185, 129), 2)

            # 2. PPE detection (Hailo .hef models, matched per person bounding box)
            ppe_conf_thresholds = {"helmet": 0.4, "vest": 0.4}
            ppe_boxes_by_type: Dict[str, List[tuple]] = {}
            if people_count > 0:
                for ppe_name, model in ppe_models.items():
                    conf_thresh = ppe_conf_thresholds.get(ppe_name, 0.5)
                    ppe_boxes_by_type[ppe_name] = model.detect(frame, conf_thresh=conf_thresh)
                    # --- Previous .pt PPE inference (kept commented) ---
                    # res = model(frame, conf=conf_thresh, verbose=False)
                    # boxes = res[0].boxes if res and res[0].boxes is not None else []
                    # ppe_boxes_by_type[ppe_name] = []
                    # for box in boxes:
                    #     x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                    #     ppe_boxes_by_type[ppe_name].append((x1, y1, x2, y2))

            missing_set: set[str] = set()
            for (px1, py1, px2, py2, _) in p_dets:
                for ppe_name in ppe_models:
                    matched = []
                    for (bx1, by1, bx2, by2) in ppe_boxes_by_type.get(ppe_name, []):
                        ix1, iy1 = max(px1, bx1), max(py1, by1)
                        ix2, iy2 = min(px2, bx2), min(py2, by2)
                        inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
                        ppe_area = max(1, (bx2 - bx1) * (by2 - by1))
                        if inter / ppe_area >= 0.50:
                            matched.append((bx1, by1, bx2, by2))
                    if matched:
                        for (bx1, by1, bx2, by2) in matched:
                            cv2.rectangle(annotated, (bx1, by1), (bx2, by2), (59, 130, 246), 2)
                            cv2.putText(annotated, ppe_name, (bx1, max(15, by1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (59, 130, 246), 2)
                    elif ppe_name in CLASS_COLORS:
                        region = (0.0, 0.0, 1.0, 0.25) if ppe_name == "helmet" else (0.1, 0.22, 0.9, 0.60)
                        min_pct = 12.0 if ppe_name == "helmet" else 8.0
                        if not _check_color(frame, (px1, py1, px2, py2), region, CLASS_COLORS[ppe_name], min_pct):
                            missing_set.add(ppe_name)
                    else:
                        missing_set.add(ppe_name)
            missing = sorted(missing_set)

            alert_key = (people_count, tuple(missing))
            if alert_key == last_alert_key and (now - last_alert_time) < ALERT_COOLDOWN_SEC:
                continue
            last_alert_key = alert_key
            last_alert_time = now

            snapshot_url = ""
            if missing or people_count > 0:
                SNAPSHOTS_DIR.mkdir(exist_ok=True)
                fname = f"cam_{camera_id}_{int(now)}.jpg"
                cv2.imwrite(str(SNAPSHOTS_DIR / fname), annotated)
                snapshot_url = f"/api/snapshots/{fname}"

            if missing:
                event_type = "PPE_ALERT"
                details = f"Missing: {', '.join(missing)}"
            else:
                event_type = "PEOPLE_COUNT"
                details = f"Detected {people_count} person(s), PPE OK" if people_count > 0 else "No people detected"

            event_ts = (
                (rec_start_dt + timedelta(seconds=now - playback_t0)).strftime("%Y-%m-%d %H:%M:%S")
                if rec_start_dt is not None
                else None
            )

            with db.get_connection() as conn:
                if event_ts:
                    conn.execute(
                        "INSERT INTO events (camera_id, event_type, details, people_count, snapshot_url, source, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (camera_id, event_type, details, people_count, snapshot_url, source, event_ts),
                    )
                else:
                    conn.execute(
                        "INSERT INTO events (camera_id, event_type, details, people_count, snapshot_url, source, created_at) VALUES (?, ?, ?, ?, ?, ?, datetime('now', 'localtime'))",
                        (camera_id, event_type, details, people_count, snapshot_url, source),
                    )
    finally:
        cap.release()


def start_analytics(camera_id: int, rtsp_url: str, source: str = "live") -> None:
    stop_analytics(camera_id)
    stop_event = threading.Event()
    _workers[camera_id] = stop_event
    t = threading.Thread(
        target=_run_camera_analytics,
        args=(camera_id, rtsp_url, stop_event, source),
        daemon=True,
    )
    t.start()


def stop_analytics(camera_id: int) -> None:
    ev = _workers.pop(camera_id, None)
    if ev:
        ev.set()
