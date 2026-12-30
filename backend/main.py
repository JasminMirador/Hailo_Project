import json
import os
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

import cv2
import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import analytics_worker, database as db
from .dahua_client import DahuaClient

app = FastAPI(title="NPU Analytics NVR", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
SNAPSHOTS_DIR = Path(__file__).resolve().parent.parent / "snapshots"


@app.on_event("startup")
def on_startup() -> None:
    db.init_db()
    MODELS_DIR.mkdir(exist_ok=True)
    SNAPSHOTS_DIR.mkdir(exist_ok=True)


SNAPSHOTS_DIR.mkdir(exist_ok=True)
app.mount("/api/snapshots", StaticFiles(directory=str(SNAPSHOTS_DIR)), name="snapshots")


class NVRCreate(BaseModel):
    name: str
    ip: str
    port: int = 80
    rtsp_port: int = 554
    username: str
    password: str


class AnalyticsConfig(BaseModel):
    enabled: bool
    models: List[str]
    rtsp_url: Optional[str] = None
    source: str = "live"


class PlaybackRequest(BaseModel):
    rtsp_url: str


class EventCreate(BaseModel):
    event_type: str
    details: str
    people_count: int = 0


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/nvrs")
def get_nvrs() -> list:
    return db.list_nvrs()


@app.post("/api/nvrs")
async def create_nvr(payload: NVRCreate) -> dict:
    client = DahuaClient(
        ip=payload.ip,
        username=payload.username,
        password=payload.password,
        port=payload.port,
        rtsp_port=payload.rtsp_port,
    )
    try:
        discovered = await client.fetch_cameras()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=400, detail=f"Failed to connect to Dahua NVR: {exc}"
        ) from exc

    nvr_id = db.add_nvr(
        name=payload.name,
        ip=payload.ip,
        port=payload.port,
        rtsp_port=payload.rtsp_port,
        username=payload.username,
        password=payload.password,
    )
    saved_cameras = [
        db.upsert_camera(nvr_id, c["channel"], c["name"], c["rtsp_url"])
        for c in discovered
    ]
    return {"id": nvr_id, "cameras": saved_cameras}


@app.delete("/api/nvrs/{nvr_id}")
def remove_nvr(nvr_id: int) -> dict:
    db.delete_nvr(nvr_id)
    return {"deleted": nvr_id}


@app.get("/api/cameras")
def get_cameras(nvr_id: Optional[int] = Query(default=None)) -> list:
    return db.list_cameras(nvr_id=nvr_id)


@app.delete("/api/cameras/{camera_id}")
def remove_camera(camera_id: int) -> dict:
    db.delete_camera(camera_id)
    return {"deleted": camera_id}


@app.get("/api/cameras/{camera_id}/recordings")
async def get_recordings(
    camera_id: int,
    start_time: str = Query(..., description="YYYY-MM-DD HH:MM:SS"),
    end_time: str = Query(..., description="YYYY-MM-DD HH:MM:SS"),
) -> list:
    cam = db.get_camera(camera_id)
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found")
    nvr = db.get_nvr(cam["nvr_id"])
    if not nvr:
        raise HTTPException(status_code=404, detail="NVR not found")

    client = DahuaClient(
        ip=nvr["ip"],
        username=nvr["username"],
        password=nvr["password"],
        port=nvr["port"],
        rtsp_port=nvr["rtsp_port"],
    )
    try:
        return await client.search_recordings(cam["channel"], start_time, end_time)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"NVR query failed: {exc}") from exc


def _mjpeg_generator(cap: cv2.VideoCapture):
    try:
        while cap.isOpened():
            ok, frame = cap.read()
            if not ok:
                break
            ok_jpg, buf = cv2.imencode(".jpg", frame)
            if not ok_jpg:
                continue
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n" + buf.tobytes() + b"\r\n"
            )
    finally:
        cap.release()


@app.get("/api/cameras/{camera_id}/player")
async def get_camera_player(camera_id: int) -> dict:
    """Register camera RTSP in MediaMTX for instant WebRTC, or fall back to MJPEG."""
    cam = db.get_camera(camera_id)
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found")
    stream_name = f"cam_{camera_id}"
    payload = {"source": cam["rtsp_url"], "sourceOnDemand": True}
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            r = await client.post(
                f"http://127.0.0.1:9997/v3/config/paths/add/{stream_name}",
                json=payload,
            )
            if r.status_code == 400:
                r = await client.patch(
                    f"http://127.0.0.1:9997/v3/config/paths/patch/{stream_name}",
                    json=payload,
                )
            if r.status_code < 400:
                return {
                    "mode": "mediamtx",
                    "url": f"http://localhost:8889/{stream_name}?controls=false",
                }
    except httpx.HTTPError:
        pass
    return {"mode": "mjpeg", "url": f"/api/cameras/{camera_id}/stream"}


@app.post("/api/playback/player")
async def get_playback_player(payload: PlaybackRequest) -> dict:
    """Return MJPEG playback URL (supports H.265/HEVC from Dahua NVR recordings)."""
    return {
        "mode": "mjpeg",
        "url": f"/api/playback/stream?rtsp_url={quote(payload.rtsp_url, safe='')}",
    }


@app.get("/api/playback/stream")
def stream_playback(rtsp_url: str = Query(...)):
    cap = cv2.VideoCapture(rtsp_url, cv2.CAP_FFMPEG)
    cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000)
    cap.set(cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000)
    if not cap.isOpened():
        cap.release()
        raise HTTPException(status_code=502, detail="Playback stream unavailable")
    return StreamingResponse(
        _mjpeg_generator(cap),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/api/cameras/{camera_id}/stream")
def stream_camera(camera_id: int):
    cam = db.get_camera(camera_id)
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found")
    cap = cv2.VideoCapture(cam["rtsp_url"], cv2.CAP_FFMPEG)
    cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 3000)
    cap.set(cv2.CAP_PROP_READ_TIMEOUT_MSEC, 3000)
    if not cap.isOpened():
        cap.release()
        raise HTTPException(status_code=502, detail="Camera stream unavailable")
    return StreamingResponse(
        _mjpeg_generator(cap),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/api/models")
def list_models() -> list:
    root_models = Path(__file__).resolve().parent.parent
    hef_files = [p.name for p in MODELS_DIR.glob("*.hef")]
    pt_files = [p.name for p in root_models.glob("*.pt")]
    return [
        {"name": f, "format": "hef", "ready": True} for f in hef_files
    ] + [
        {"name": f, "format": "pt", "ready": False} for f in pt_files
    ]


@app.post("/api/cameras/{camera_id}/analytics")
def set_analytics(camera_id: int, cfg: AnalyticsConfig) -> dict:
    cam = db.get_camera(camera_id)
    if not cam:
        raise HTTPException(status_code=404, detail="Camera not found")
    with db.get_connection() as conn:
        conn.execute(
            "UPDATE cameras SET analytics_enabled = ?, active_models = ? WHERE id = ?",
            (1 if cfg.enabled else 0, json.dumps(cfg.models), camera_id),
        )
    if cfg.enabled:
        source = "playback" if cfg.rtsp_url else cfg.source
        analytics_worker.start_analytics(camera_id, cfg.rtsp_url or cam["rtsp_url"], source=source)
    else:
        analytics_worker.stop_analytics(camera_id)
    return {"camera_id": camera_id, "enabled": cfg.enabled, "models": cfg.models}


@app.get("/api/cameras/{camera_id}/events")
def get_camera_events(
    camera_id: int,
    limit: int = Query(default=200),
    source: Optional[str] = Query(default=None),
) -> list:
    with db.get_connection() as conn:
        if source:
            rows = conn.execute(
                "SELECT * FROM events WHERE camera_id = ? AND COALESCE(source, 'live') = ? ORDER BY id DESC LIMIT ?",
                (camera_id, source, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM events WHERE camera_id = ? ORDER BY id DESC LIMIT ?",
                (camera_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]


@app.post("/api/cameras/{camera_id}/events")
def create_camera_event(camera_id: int, payload: EventCreate) -> dict:
    with db.get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO events (camera_id, event_type, details, people_count) VALUES (?, ?, ?, ?)",
            (camera_id, payload.event_type, payload.details, payload.people_count),
        )
        return {"id": cur.lastrowid}


# Serve built React frontend if present
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
