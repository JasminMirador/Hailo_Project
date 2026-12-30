import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

DB_PATH = Path(__file__).resolve().parent.parent / "npu_analytics.db"


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS nvrs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                ip TEXT NOT NULL,
                port INTEGER NOT NULL DEFAULT 80,
                rtsp_port INTEGER NOT NULL DEFAULT 554,
                username TEXT NOT NULL,
                password TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS cameras (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nvr_id INTEGER NOT NULL,
                channel INTEGER NOT NULL,
                name TEXT NOT NULL,
                rtsp_url TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                analytics_enabled INTEGER NOT NULL DEFAULT 0,
                active_models TEXT NOT NULL DEFAULT '[]',
                FOREIGN KEY (nvr_id) REFERENCES nvrs(id) ON DELETE CASCADE,
                UNIQUE(nvr_id, channel)
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                camera_id INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                details TEXT NOT NULL,
                people_count INTEGER DEFAULT 0,
                snapshot_url TEXT DEFAULT '',
                source TEXT DEFAULT 'live',
                created_at TIMESTAMP DEFAULT (datetime('now', 'localtime')),
                FOREIGN KEY (camera_id) REFERENCES cameras(id) ON DELETE CASCADE
            );
            """
        )
        try:
            conn.execute("ALTER TABLE events ADD COLUMN snapshot_url TEXT DEFAULT ''")
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute("ALTER TABLE events ADD COLUMN source TEXT DEFAULT 'live'")
        except sqlite3.OperationalError:
            pass


def add_nvr(
    name: str, ip: str, port: int, rtsp_port: int, username: str, password: str
) -> int:
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO nvrs (name, ip, port, rtsp_port, username, password)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (name, ip, port, rtsp_port, username, password),
        )
        return int(cur.lastrowid)


def list_nvrs() -> List[Dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, name, ip, port, rtsp_port, username, created_at FROM nvrs ORDER BY id DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_nvr(nvr_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM nvrs WHERE id = ?", (nvr_id,)).fetchone()
        return dict(row) if row else None


def delete_nvr(nvr_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM cameras WHERE nvr_id = ?", (nvr_id,))
        conn.execute("DELETE FROM nvrs WHERE id = ?", (nvr_id,))


def upsert_camera(
    nvr_id: int, channel: int, name: str, rtsp_url: str
) -> Dict[str, Any]:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO cameras (nvr_id, channel, name, rtsp_url)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(nvr_id, channel) DO UPDATE SET
                name = excluded.name,
                rtsp_url = excluded.rtsp_url
            """,
            (nvr_id, channel, name, rtsp_url),
        )
        row = conn.execute(
            "SELECT * FROM cameras WHERE nvr_id = ? AND channel = ?",
            (nvr_id, channel),
        ).fetchone()
        return dict(row)


def list_cameras(nvr_id: Optional[int] = None) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        if nvr_id is not None:
            rows = conn.execute(
                "SELECT * FROM cameras WHERE nvr_id = ? ORDER BY channel ASC",
                (nvr_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM cameras ORDER BY nvr_id ASC, channel ASC"
            ).fetchall()
        return [dict(r) for r in rows]


def get_camera(camera_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        return dict(row) if row else None


def delete_camera(camera_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM cameras WHERE id = ?", (camera_id,))
