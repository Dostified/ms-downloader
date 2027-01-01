"""Thread-safe SQLite store for download queue and history persistence."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from msdownloader.config import get_db_path
from msdownloader.models import DownloadItem, DownloadStatus


class DownloadStore:
    """Persists DownloadItem records safely across threads and restarts."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path or get_db_path()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS downloads (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    page_url TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    filename TEXT NOT NULL DEFAULT '',
                    save_dir TEXT NOT NULL DEFAULT '',
                    filepath TEXT NOT NULL DEFAULT '',
                    quality TEXT NOT NULL DEFAULT 'best_mp4',
                    quality_label TEXT NOT NULL DEFAULT 'Best Video (MP4)',
                    source TEXT NOT NULL DEFAULT 'Web',
                    browser TEXT NOT NULL DEFAULT '',
                    engine TEXT NOT NULL DEFAULT 'auto',
                    status TEXT NOT NULL DEFAULT 'queued',
                    stage TEXT NOT NULL DEFAULT '',
                    progress REAL NOT NULL DEFAULT 0.0,
                    downloaded_bytes INTEGER NOT NULL DEFAULT 0,
                    total_bytes INTEGER,
                    speed REAL NOT NULL DEFAULT 0.0,
                    eta INTEGER,
                    error TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    completed_at REAL
                )
                """
            )
            # Migrate existing databases smoothly
            existing_cols = {
                row[1] for row in self._conn.execute("PRAGMA table_info(downloads)").fetchall()
            }
            if "stage" not in existing_cols:
                self._conn.execute(
                    "ALTER TABLE downloads ADD COLUMN stage TEXT NOT NULL DEFAULT ''"
                )
            self._conn.commit()

    def normalize_interrupted_items(self) -> None:
        """Convert in-flight states from a prior crash/exit into paused."""
        with self._lock:
            self._conn.execute(
                """
                UPDATE downloads
                SET status = ?, speed = 0.0, eta = NULL
                WHERE status IN (?, ?, ?)
                """,
                (
                    DownloadStatus.PAUSED,
                    DownloadStatus.PROBING,
                    DownloadStatus.DOWNLOADING,
                    DownloadStatus.MERGING,
                ),
            )
            self._conn.commit()

    def upsert(self, item: DownloadItem) -> None:
        data = item.to_dict()
        cols = list(data.keys())
        placeholders = ", ".join("?" for _ in cols)
        updates = ", ".join(f"{c} = excluded.{c}" for c in cols if c != "id")
        sql = (
            f"INSERT INTO downloads ({', '.join(cols)}) VALUES ({placeholders}) "
            f"ON CONFLICT(id) DO UPDATE SET {updates}"
        )
        with self._lock:
            self._conn.execute(sql, [data[c] for c in cols])
            self._conn.commit()

    def get(self, item_id: str) -> DownloadItem | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM downloads WHERE id = ?", (item_id,)
            ).fetchone()
        return DownloadItem.from_dict(dict(row)) if row else None

    def list_all(self) -> list[DownloadItem]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM downloads ORDER BY created_at DESC"
            ).fetchall()
        return [DownloadItem.from_dict(dict(r)) for r in rows]

    def delete(self, item_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM downloads WHERE id = ?", (item_id,))
            self._conn.commit()

    def clear_completed(self) -> int:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM downloads WHERE status IN (?, ?)",
                (DownloadStatus.COMPLETED, DownloadStatus.CANCELLED),
            )
            self._conn.commit()
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            self._conn.close()
