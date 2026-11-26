"""
Persistencia local en SQLite para el asistente personal de Telegram:
- Historial de conversación por chat
- Notas personales, reflexiones, rutinas y planes de entreno
- Recordatorios programados con aviso en Telegram
- Lista de compras, lista de deseos y seguimiento de ofertas
"""

import os
import sqlite3
from datetime import datetime
from typing import List, Dict, Optional

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "memory.db")


class MemoryStore:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    category TEXT NOT NULL DEFAULT 'general',
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    message TEXT NOT NULL,
                    trigger_at TEXT NOT NULL,
                    sent INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS shopping_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    item TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'dia_a_dia',
                    target_price TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS seen_emails (
                    account TEXT NOT NULL,
                    uid TEXT NOT NULL,
                    seen_at TEXT NOT NULL,
                    PRIMARY KEY (account, uid)
                );

                CREATE TABLE IF NOT EXISTS habits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS habit_logs (
                    habit_id INTEGER NOT NULL,
                    log_date TEXT NOT NULL,
                    PRIMARY KEY (habit_id, log_date)
                );

                CREATE TABLE IF NOT EXISTS journal_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    log_date TEXT NOT NULL,
                    mood TEXT DEFAULT '',
                    summary TEXT NOT NULL,
                    highlights TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    # ── Historial de chat ──────────────────────────────────────────────────
    def add_message(self, chat_id: int, role: str, content: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO messages (chat_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (chat_id, role, content, datetime.now().isoformat()),
            )

    def get_recent_messages(self, chat_id: int, limit: int = 20) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT role, content, created_at
                FROM messages
                WHERE chat_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (chat_id, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def clear_messages(self, chat_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))

    # ── Notas personales / diario / entrenos ───────────────────────────────
    def add_note(self, chat_id: int, category: str, content: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO notes (chat_id, category, content, created_at) VALUES (?, ?, ?, ?)",
                (chat_id, category.strip().lower() or "general", content.strip(), datetime.now().isoformat()),
            )
            return int(cur.lastrowid)

    def get_recent_notes(self, chat_id: int, limit: int = 15, category: Optional[str] = None) -> List[Dict]:
        with self._connect() as conn:
            if category:
                rows = conn.execute(
                    """
                    SELECT id, category, content, created_at
                    FROM notes
                    WHERE chat_id = ? AND category = ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (chat_id, category.strip().lower(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, category, content, created_at
                    FROM notes
                    WHERE chat_id = ?
                    ORDER BY id DESC LIMIT ?
                    """,
                    (chat_id, limit),
                ).fetchall()
        return [dict(r) for r in rows]

    def search_notes(self, chat_id: int, query: str, limit: int = 10) -> List[Dict]:
        like = f"%{query.strip()}%"
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, category, content, created_at
                FROM notes
                WHERE chat_id = ? AND (content LIKE ? OR category LIKE ?)
                ORDER BY id DESC LIMIT ?
                """,
                (chat_id, like, like, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    # ── Recordatorios ──────────────────────────────────────────────────────
    def add_reminder(self, chat_id: int, message: str, trigger_at_iso: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO reminders (chat_id, message, trigger_at, sent, created_at) VALUES (?, ?, ?, 0, ?)",
                (chat_id, message.strip(), trigger_at_iso, datetime.now().isoformat()),
            )
            return int(cur.lastrowid)

    def get_due_reminders(self, now_iso: str) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, chat_id, message, trigger_at
                FROM reminders
                WHERE sent = 0 AND trigger_at <= ?
                ORDER BY trigger_at ASC
                """,
                (now_iso,),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_reminder_sent(self, reminder_id: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE reminders SET sent = 1 WHERE id = ?", (reminder_id,))

    def list_pending_reminders(self, chat_id: int) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, message, trigger_at
                FROM reminders
                WHERE chat_id = ? AND sent = 0
                ORDER BY trigger_at ASC
                """,
                (chat_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    # ── Compras y seguimiento de ofertas ───────────────────────────────────
    def add_shopping_item(
        self,
        chat_id: int,
        item: str,
        category: str = "dia_a_dia",
        target_price: str = "",
        notes: str = "",
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO shopping_items (chat_id, item, category, target_price, notes, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    chat_id,
                    item.strip(),
                    category.strip().lower() or "dia_a_dia",
                    target_price.strip(),
                    notes.strip(),
                    datetime.now().isoformat(),
                ),
            )
            return int(cur.lastrowid)

    def list_shopping_items(self, chat_id: int, status: str = "pending", category: Optional[str] = None) -> List[Dict]:
        with self._connect() as conn:
            if category:
                rows = conn.execute(
                    """
                    SELECT id, item, category, target_price, notes, status, created_at
                    FROM shopping_items
                    WHERE chat_id = ? AND status = ? AND category = ?
                    ORDER BY id DESC
                    """,
                    (chat_id, status, category.strip().lower()),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, item, category, target_price, notes, status, created_at
                    FROM shopping_items
                    WHERE chat_id = ? AND status = ?
                    ORDER BY category ASC, id DESC
                    """,
                    (chat_id, status),
                ).fetchall()
        return [dict(r) for r in rows]

    def mark_shopping_bought(self, chat_id: int, item_query: str) -> int:
        like = f"%{item_query.strip()}%"
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE shopping_items
                SET status = 'bought'
                WHERE chat_id = ? AND status = 'pending' AND item LIKE ?
                """,
                (chat_id, like),
            )
            return cur.rowcount

    # ── Correos ya procesados (para alertas multi-cuenta) ──────────────────
    def is_email_seen(self, account: str, uid: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM seen_emails WHERE account = ? AND uid = ?",
                (account, uid),
            ).fetchone()
        return row is not None

    def mark_email_seen(self, account: str, uid: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO seen_emails (account, uid, seen_at) VALUES (?, ?, ?)",
                (account, uid, datetime.now().isoformat()),
            )

    # ── Rachas de hábitos ──────────────────────────────────────────────────
    def add_habit(self, chat_id: int, name: str) -> int:
        clean = name.strip()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM habits WHERE chat_id = ? AND LOWER(name) = LOWER(?) AND active = 1",
                (chat_id, clean),
            ).fetchone()
            if existing:
                return int(existing["id"])
            cur = conn.execute(
                "INSERT INTO habits (chat_id, name, active, created_at) VALUES (?, ?, 1, ?)",
                (chat_id, clean, datetime.now().isoformat()),
            )
            return int(cur.lastrowid)

    def mark_habit_done(self, chat_id: int, habit_query: str, date_str: str) -> Optional[str]:
        like = f"%{habit_query.strip()}%"
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, name FROM habits WHERE chat_id = ? AND active = 1 AND name LIKE ? LIMIT 1",
                (chat_id, like),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "INSERT OR IGNORE INTO habit_logs (habit_id, log_date) VALUES (?, ?)",
                (row["id"], date_str),
            )
            return str(row["name"])

    def get_habits_with_streaks(self, chat_id: int, today_str: str) -> List[Dict]:
        from datetime import date, timedelta

        today = date.fromisoformat(today_str)
        with self._connect() as conn:
            habits = conn.execute(
                "SELECT id, name FROM habits WHERE chat_id = ? AND active = 1 ORDER BY id ASC",
                (chat_id,),
            ).fetchall()
            result = []
            for h in habits:
                logs = {
                    r["log_date"]
                    for r in conn.execute(
                        "SELECT log_date FROM habit_logs WHERE habit_id = ?",
                        (h["id"],),
                    ).fetchall()
                }
                done_today = today_str in logs
                streak = 0
                cursor = today if done_today else today - timedelta(days=1)
                while cursor.isoformat() in logs:
                    streak += 1
                    cursor -= timedelta(days=1)
                result.append(
                    {
                        "id": h["id"],
                        "name": h["name"],
                        "done_today": done_today,
                        "streak": streak,
                    }
                )
        return result

    # ── Diario y resumen diario ────────────────────────────────────────────
    def save_journal_entry(
        self, chat_id: int, log_date: str, summary: str, mood: str = "", highlights: str = ""
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO journal_entries (chat_id, log_date, mood, summary, highlights, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (chat_id, log_date, mood.strip(), summary.strip(), highlights.strip(), datetime.now().isoformat()),
            )
            return int(cur.lastrowid)

    def get_recent_journal(self, chat_id: int, limit: int = 7) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, log_date, mood, summary, highlights, created_at
                FROM journal_entries
                WHERE chat_id = ?
                ORDER BY log_date DESC, id DESC
                LIMIT ?
                """,
                (chat_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    # ── Settings & default habits ──────────────────────────────────────────
    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def get_setting(self, key: str) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else None

    def ensure_default_habits(self, chat_id: int, defaults: List[str]) -> None:
        with self._connect() as conn:
            existing = {
                r["name"].lower()
                for r in conn.execute(
                    "SELECT name FROM habits WHERE chat_id = ? AND active = 1",
                    (chat_id,),
                ).fetchall()
            }
            now_iso = datetime.now().isoformat()
            for name in defaults:
                if name.lower() not in existing:
                    conn.execute(
                        "INSERT INTO habits (chat_id, name, active, created_at) VALUES (?, ?, 1, ?)",
                        (chat_id, name, now_iso),
                    )

    def toggle_habit_by_id(self, habit_id: int, date_str: str) -> bool:
        with self._connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM habit_logs WHERE habit_id = ? AND log_date = ?",
                (habit_id, date_str),
            ).fetchone()
            if exists:
                conn.execute(
                    "DELETE FROM habit_logs WHERE habit_id = ? AND log_date = ?",
                    (habit_id, date_str),
                )
                return False
            conn.execute(
                "INSERT OR IGNORE INTO habit_logs (habit_id, log_date) VALUES (?, ?)",
                (habit_id, date_str),
            )
            return True
