"""SQLite persistence layer for the inspection dashboard.

Schema
------
  inspections(id, timestamp, result, defect_type, confidence, duration_ms, filename)

Designed to be:
  * Called from any thread (uses a dedicated lock).
  * Self-maintaining: auto-rotate records older than `retention_days`.
  * Lightweight: indices on timestamp + result only.
  * Safe for 24/7 production: auto-cleanup runs daily in a background thread.
  * Write-optimised: single persistent write connection (no per-call open/close).
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from utils import resolve_data_path

log = logging.getLogger(__name__)

# Default storage path — ao lado do executável (compatível com PyInstaller)
_DEFAULT_DB_PATH = resolve_data_path("data/inspections.db")

# Retention: keep 90 days by default
DEFAULT_RETENTION_DAYS = 90

# Auto-cleanup: run once every 24 h (in seconds)
_AUTO_CLEANUP_INTERVAL_S = 24 * 3600

# Write-buffer: commit every N inserts OR every T seconds (whichever comes first)
_BATCH_COMMIT_SIZE = 50
_BATCH_COMMIT_INTERVAL_S = 10


class InspectionDB:
    """Thread-safe SQLite wrapper for inspection history."""

    def __init__(self, db_path: Optional[Path] = None, retention_days: int = DEFAULT_RETENTION_DAYS):
        self._path = Path(db_path) if db_path else _DEFAULT_DB_PATH
        self._retention_days = retention_days
        self._lock = threading.Lock()

        # Pending-write buffer (reduces fsync calls at high throughput)
        self._pending: list = []
        self._last_commit = datetime.now()

        # Ensure parent directory exists
        self._path.parent.mkdir(parents=True, exist_ok=True)

        # Shutdown event: sinaliza threads daemon para parar de esperar
        self._shutdown = threading.Event()

        self._init_db()
        self._start_auto_cleanup()
        self._start_batch_flush()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")  # Better concurrent access
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS inspections (
                        id          INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp   TEXT    NOT NULL,
                        result      TEXT    NOT NULL,
                        defect_type TEXT,
                        confidence  REAL    DEFAULT 0.0,
                        duration_ms INTEGER DEFAULT 0,
                        filename    TEXT
                    );

                    CREATE INDEX IF NOT EXISTS idx_timestamp
                        ON inspections (timestamp);

                    CREATE INDEX IF NOT EXISTS idx_result
                        ON inspections (result);
                """)
                conn.commit()
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Auto-maintenance timers
    # ------------------------------------------------------------------

    def _start_auto_cleanup(self) -> None:
        """Schedule daily cleanup in a daemon thread. Never blocks the GUI."""
        def _run():
            # First run: 1 h after startup (not immediately)
            self._shutdown.wait(_AUTO_CLEANUP_INTERVAL_S / 24)
            while not self._shutdown.is_set():
                try:
                    deleted = self.cleanup_old()
                    if deleted > 0:
                        self.vacuum()
                        log.info("[DB] Auto-cleanup: %d registros removidos", deleted)
                except Exception as exc:
                    log.warning("[DB] Auto-cleanup erro: %s", exc)
                self._shutdown.wait(_AUTO_CLEANUP_INTERVAL_S)

        t = threading.Thread(target=_run, daemon=True, name="DB-AutoCleanup")
        t.start()

    def _start_batch_flush(self) -> None:
        """Flush the write buffer every _BATCH_COMMIT_INTERVAL_S seconds."""
        def _run():
            while not self._shutdown.is_set():
                self._shutdown.wait(_BATCH_COMMIT_INTERVAL_S)
                if self._shutdown.is_set():
                    break
                try:
                    self._flush_pending()
                except Exception as exc:
                    log.warning("[DB] Batch flush erro: %s", exc)

        t = threading.Thread(target=_run, daemon=True, name="DB-BatchFlush")
        t.start()

    def get_pending_count(self) -> int:
        """Retorna número de registros ainda não commitados."""
        with self._lock:
            return len(self._pending)

    def _flush_pending(self) -> None:
        """Commit buffered writes to disk."""
        with self._lock:
            if not self._pending:
                return
            conn = self._connect()
            try:
                conn.executemany(
                    """INSERT INTO inspections
                       (timestamp, result, defect_type, confidence, duration_ms, filename)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    self._pending,
                )
                conn.commit()
                self._pending.clear()
                self._last_commit = datetime.now()
            except Exception as exc:
                log.warning("[DB] Flush erro: %s", exc)
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def save_result(
        self,
        filename: str,
        approved: bool,
        score: float,
        reason: str,
        duration_ms: int = 0,
    ) -> None:
        """Buffer one inspection result — commits in batch. Safe from any thread."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        result = "OK" if approved else "REJEITADO"
        defect_type = reason if not approved else None
        row = (timestamp, result, defect_type, round(score, 4), duration_ms, filename)

        with self._lock:
            self._pending.append(row)
            should_flush = (
                len(self._pending) >= _BATCH_COMMIT_SIZE
                or (datetime.now() - self._last_commit).total_seconds() >= _BATCH_COMMIT_INTERVAL_S
            )

        if should_flush:
            # Flush fora do lock para não bloquear inspeção
            try:
                self._flush_pending()
            except Exception:
                pass  # Nunca travar a inspeção

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def cleanup_old(self) -> int:
        """Remove records older than retention_days. Returns deleted count."""
        # Flush buffer first so we don't delete records still in memory
        self._flush_pending()
        cutoff = (datetime.now() - timedelta(days=self._retention_days)).strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM inspections WHERE timestamp < ?", (cutoff,))
                conn.commit()
                deleted = cur.rowcount
                conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
                return deleted
            finally:
                conn.close()

    def vacuum(self) -> None:
        """Compact the database file (run occasionally)."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("VACUUM")
                conn.commit()
            finally:
                conn.close()

    def get_retention_days(self) -> int:
        """Return configured retention period."""
        return self._retention_days

    def set_retention_days(self, days: int) -> None:
        """Change retention period at runtime (minimum 1 day)."""
        self._retention_days = max(1, days)

    # ------------------------------------------------------------------
    # Queries for Dashboard
    # ------------------------------------------------------------------

    def get_summary(self, shift_start_ts: Optional[str] = None) -> Dict[str, int]:
        """Return OK/REJECT counts for current shift, this week and this month.

        Args:
            shift_start_ts: ISO timestamp of current shift start
                            (e.g. '2026-03-06 07:15:00'). When provided,
                            'today_ok'/'today_rej' count only from this
                            timestamp.  When ``None``, falls back to
                            calendar-day midnight.
        """
        now = datetime.now()
        today_from = shift_start_ts or now.strftime("%Y-%m-%d")
        week_start = (now - timedelta(days=now.weekday())).strftime("%Y-%m-%d")
        month_start = now.strftime("%Y-%m-01")

        with self._lock:
            conn = self._connect()
            try:
                def _counts(from_date: str) -> Tuple[int, int]:
                    cur = conn.execute(
                        """SELECT result, COUNT(*) as n
                           FROM inspections
                           WHERE timestamp >= ?
                           GROUP BY result""",
                        (from_date,),
                    )
                    ok = rej = 0
                    for row in cur.fetchall():
                        if row["result"] == "OK":
                            ok = row["n"]
                        else:
                            rej = row["n"]
                    return ok, rej

                ok_d, rej_d = _counts(today_from)
                ok_w, rej_w = _counts(week_start)
                ok_m, rej_m = _counts(month_start)

                return {
                    "today_ok": ok_d,
                    "today_rej": rej_d,
                    "week_ok": ok_w,
                    "week_rej": rej_w,
                    "month_ok": ok_m,
                    "month_rej": rej_m,
                }
            finally:
                conn.close()

    def get_trend(self, days: int = 14) -> List[Dict]:
        """Return daily OK/REJECT counts for the last `days` calendar days."""
        from_date = (datetime.now() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """SELECT substr(timestamp,1,10) as day, result, COUNT(*) as n
                       FROM inspections
                       WHERE timestamp >= ?
                       GROUP BY day, result
                       ORDER BY day""",
                    (from_date,),
                )
                rows = cur.fetchall()
            finally:
                conn.close()

        # Build ordered list with all days filled (even zero)
        data: Dict[str, Dict] = {}
        for i in range(days):
            day = (datetime.now() - timedelta(days=days - 1 - i)).strftime("%Y-%m-%d")
            data[day] = {"day": day, "ok": 0, "rej": 0}

        for row in rows:
            day = row["day"]
            if day in data:
                if row["result"] == "OK":
                    data[day]["ok"] = row["n"]
                else:
                    data[day]["rej"] = row["n"]

        return list(data.values())

    def get_defect_breakdown(self, days: int = 30) -> List[Dict]:
        """Return defect type counts for rejected parts in the last `days` days."""
        from_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """SELECT defect_type, COUNT(*) as n
                       FROM inspections
                       WHERE result = 'REJEITADO' AND timestamp >= ?
                         AND defect_type IS NOT NULL
                       GROUP BY defect_type
                       ORDER BY n DESC""",
                    (from_date,),
                )
                return [{"defect": row["defect_type"], "count": row["n"]} for row in cur.fetchall()]
            finally:
                conn.close()

    def get_recent(
        self,
        limit: int = 200,
        result_filter: Optional[str] = None,
        days: int = 7,
    ) -> List[Dict]:
        """Return most recent inspections for the history table."""
        from_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        with self._lock:
            conn = self._connect()
            try:
                if result_filter:
                    cur = conn.execute(
                        """SELECT timestamp, result, defect_type, confidence, filename
                           FROM inspections
                           WHERE timestamp >= ? AND result = ?
                           ORDER BY id DESC LIMIT ?""",
                        (from_date, result_filter, limit),
                    )
                else:
                    cur = conn.execute(
                        """SELECT timestamp, result, defect_type, confidence, filename
                           FROM inspections
                           WHERE timestamp >= ?
                           ORDER BY id DESC LIMIT ?""",
                        (from_date, limit),
                    )
                return [dict(row) for row in cur.fetchall()]
            finally:
                conn.close()

    def get_last_rejections(self, limit: int = 10) -> List[Dict]:
        """Return the most recent rejected parts for the alert panel."""
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """SELECT timestamp, defect_type, confidence, filename
                       FROM inspections
                       WHERE result = 'REJEITADO'
                       ORDER BY id DESC LIMIT ?""",
                    (limit,),
                )
                return [dict(row) for row in cur.fetchall()]
            finally:
                conn.close()

    def get_total_count(self) -> int:
        """Return total number of records in the database."""
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("SELECT COUNT(*) FROM inspections")
                return cur.fetchone()[0]
            finally:
                conn.close()

    def get_shift_data(self, date_str: str, shift_start: str, shift_end: str) -> List[Dict]:
        """Return all inspections for a specific shift period.
        
        Args:
            date_str: Date in 'YYYY-MM-DD' format
            shift_start: Start time in 'HH:MM' format (e.g., '07:15')
            shift_end: End time in 'HH:MM' format (e.g., '16:15')
        
        Returns:
            List of dicts with timestamp, result, defect_type, confidence, filename
        """
        # Handle overnight shifts (e.g., 24:50 → 07:15 next day)
        if shift_end < shift_start:
            # Split into two queries: today 24:50-23:59 + tomorrow 00:00-07:15
            from_ts = f"{date_str} {shift_start}:00"
            to_ts_today = f"{date_str} 23:59:59"
            
            next_date = (datetime.strptime(date_str, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
            from_ts_next = f"{next_date} 00:00:00"
            to_ts_next = f"{next_date} {shift_end}:00"
            
            with self._lock:
                conn = self._connect()
                try:
                    cur = conn.execute(
                        """SELECT timestamp, result, defect_type, confidence, filename
                           FROM inspections
                           WHERE (timestamp >= ? AND timestamp <= ?)
                              OR (timestamp >= ? AND timestamp <= ?)
                           ORDER BY timestamp""",
                        (from_ts, to_ts_today, from_ts_next, to_ts_next),
                    )
                    return [dict(row) for row in cur.fetchall()]
                finally:
                    conn.close()
        else:
            # Normal same-day shift
            from_ts = f"{date_str} {shift_start}:00"
            to_ts = f"{date_str} {shift_end}:00"
            
            with self._lock:
                conn = self._connect()
                try:
                    cur = conn.execute(
                        """SELECT timestamp, result, defect_type, confidence, filename
                           FROM inspections
                           WHERE timestamp >= ? AND timestamp <= ?
                           ORDER BY timestamp""",
                        (from_ts, to_ts),
                    )
                    return [dict(row) for row in cur.fetchall()]
                finally:
                    conn.close()

    def get_distinct_dates(self) -> List[str]:
        """Return all distinct dates (YYYY-MM-DD) that have inspection data."""
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    "SELECT DISTINCT substr(timestamp, 1, 10) AS day "
                    "FROM inspections ORDER BY day"
                )
                return [row[0] for row in cur.fetchall()]
            finally:
                conn.close()

    def get_db_size_kb(self) -> float:
        """Return current database file size in KB."""
        try:
            return self._path.stat().st_size / 1024
        except FileNotFoundError:
            return 0.0
