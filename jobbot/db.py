import hashlib
import sqlite3
from pathlib import Path


class StateDB:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        # APScheduler runs jobs in a worker thread. max_instances=1 keeps access
        # serialized, while this flag allows that worker to use the connection.
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS processed_messages (
                message_id TEXT PRIMARY KEY,
                processed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                relevant_count INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS sent_notifications (
                notification_id TEXT PRIMARY KEY,
                message_id TEXT NOT NULL,
                title TEXT NOT NULL,
                sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS runtime_state (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                consecutive_failures INTEGER NOT NULL DEFAULT 0,
                alert_sent INTEGER NOT NULL DEFAULT 0,
                last_error TEXT
            );
            INSERT OR IGNORE INTO runtime_state(singleton) VALUES (1);
            """
        )
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def is_processed(self, message_id: str) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM processed_messages WHERE message_id = ?", (message_id,)
        ).fetchone()
        return row is not None

    def mark_processed(self, message_id: str, relevant_count: int) -> None:
        self.connection.execute(
            "INSERT OR IGNORE INTO processed_messages(message_id, relevant_count) VALUES (?, ?)",
            (message_id, relevant_count),
        )
        self.connection.commit()

    @staticmethod
    def notification_id(message_id: str, offer_index: int, title: str) -> str:
        raw = f"{message_id}\0{offer_index}\0{title}".encode()
        return hashlib.sha256(raw).hexdigest()

    def notification_sent(self, notification_id: str) -> bool:
        return self.connection.execute(
            "SELECT 1 FROM sent_notifications WHERE notification_id = ?", (notification_id,)
        ).fetchone() is not None

    def mark_notification_sent(self, notification_id: str, message_id: str, title: str) -> None:
        self.connection.execute(
            "INSERT OR IGNORE INTO sent_notifications(notification_id, message_id, title) VALUES (?, ?, ?)",
            (notification_id, message_id, title),
        )
        self.connection.commit()

    def record_success(self) -> None:
        self.connection.execute(
            "UPDATE runtime_state SET consecutive_failures = 0, alert_sent = 0, last_error = NULL WHERE singleton = 1"
        )
        self.connection.commit()

    def record_failure(self, error: str) -> tuple[int, bool]:
        self.connection.execute(
            "UPDATE runtime_state SET consecutive_failures = consecutive_failures + 1, last_error = ? WHERE singleton = 1",
            (error[:4000],),
        )
        self.connection.commit()
        return self.failure_state()

    def failure_state(self) -> tuple[int, bool]:
        row = self.connection.execute(
            "SELECT consecutive_failures, alert_sent FROM runtime_state WHERE singleton = 1"
        ).fetchone()
        return int(row[0]), bool(row[1])

    def mark_alert_sent(self) -> None:
        self.connection.execute("UPDATE runtime_state SET alert_sent = 1 WHERE singleton = 1")
        self.connection.commit()
