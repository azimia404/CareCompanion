"""Хранилище SQLite: согласие, анкета о близком, история разговора и дневник случаев.

Всё лежит в одном файле data/helper.db на компьютере, где запущен бот.
Данные сохраняются только для тех, кто разрешил это при первом запуске;
команда /delete стирает о человеке всё.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config

MAX_STORED_MESSAGES = 200  # старые сообщения сверх этого удаляются: для ответа нужны только последние

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id     INTEGER PRIMARY KEY,
    consent     INTEGER,            -- 1 разрешил хранить, 0 отказался
    profile     TEXT,               -- анкета в JSON
    created_at  TEXT
);
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    role        TEXT NOT NULL,      -- user или assistant
    content     TEXT NOT NULL,
    created_at  TEXT
);
CREATE TABLE IF NOT EXISTS episodes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    recorded_at   TEXT,             -- когда записали
    occurred_date TEXT,             -- когда случилось: ГГГГ-ММ-ДД
    occurred_time TEXT,             -- ЧЧ:ММ, если известно
    time_of_day   TEXT,             -- утро, день, вечер, ночь
    behavior      TEXT,             -- блуждание, беспокойство, ...
    details       TEXT,
    trigger       TEXT,             -- что было перед этим
    helped        TEXT,             -- что сделали и помогло ли
    raw           TEXT,             -- запись словами пользователя
    message_id    INTEGER           -- из какого сообщения записано (чтобы не записать дважды)
);
CREATE INDEX IF NOT EXISTS messages_user ON messages(user_id, id);
CREATE INDEX IF NOT EXISTS episodes_user ON episodes(user_id, occurred_date);
"""

PROFILE_FIELDS = ["who", "diagnosis", "medications", "caregiver"]


# Записи без точного времени ставим примерно туда, где обычно бывает это время суток
TIME_OF_DAY_CLOCK = {"ночь": "03:00", "утро": "08:00", "день": "14:00", "вечер": "20:00"}


def clock_key(entry: dict) -> str:
    return entry.get("occurred_time") or TIME_OF_DAY_CLOCK.get(entry.get("time_of_day") or "", "99:99")


def local_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=config.UTC_OFFSET_HOURS))).replace(microsecond=0)


class Storage:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path or config.USER_DB)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def _run(self, sql: str, params: tuple = ()) -> tuple[list[sqlite3.Row], int]:
        """Выполняет запрос и возвращает строки и id новой записи."""
        with closing(self._connect()) as db, db:
            cursor = db.execute(sql, params)
            return cursor.fetchall(), cursor.lastrowid

    # --- Согласие и анкета ---
    def consent(self, user_id: int) -> bool | None:
        """True — разрешил хранить данные, False — отказался, None — ещё не спрашивали."""
        rows = self._run("SELECT consent FROM users WHERE user_id = ?", (user_id,))[0]
        return None if not rows or rows[0]["consent"] is None else bool(rows[0]["consent"])

    def set_consent(self, user_id: int, value: bool) -> None:
        self._run("INSERT INTO users (user_id, consent, created_at) VALUES (?, ?, ?) "
                  "ON CONFLICT(user_id) DO UPDATE SET consent = excluded.consent",
                  (user_id, int(value), local_now().isoformat()))

    def profile(self, user_id: int) -> dict:
        rows = self._run("SELECT profile FROM users WHERE user_id = ?", (user_id,))[0]
        return json.loads(rows[0]["profile"]) if rows and rows[0]["profile"] else {}

    def save_profile_field(self, user_id: int, field: str, value: str) -> None:
        profile = self.profile(user_id)
        profile[field] = value.strip()[:500]
        self._run("UPDATE users SET profile = ? WHERE user_id = ?", (json.dumps(profile, ensure_ascii=False), user_id))

    def clear_profile(self, user_id: int) -> None:
        self._run("UPDATE users SET profile = NULL WHERE user_id = ?", (user_id,))

    # --- История разговора ---
    def add_message(self, user_id: int, role: str, content: str) -> int:
        _, row_id = self._run("INSERT INTO messages (user_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                           (user_id, role, content, local_now().isoformat()))
        self._run("DELETE FROM messages WHERE user_id = ? AND id NOT IN "
                  "(SELECT id FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT ?)",
                  (user_id, user_id, MAX_STORED_MESSAGES))
        return row_id

    def message_text(self, user_id: int, message_id: int) -> str | None:
        rows = self._run("SELECT content FROM messages WHERE id = ? AND user_id = ? AND role = 'user'",
                         (message_id, user_id))[0]
        return rows[0]["content"] if rows else None

    def history(self, user_id: int, limit: int) -> list[dict]:
        rows = self._run("SELECT role, content FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                         (user_id, limit))[0]
        history = [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]
        while history and history[0]["role"] != "user":  # модель ждёт, что разговор начинается с пользователя
            history.pop(0)
        return history

    def clear_history(self, user_id: int) -> None:
        self._run("DELETE FROM messages WHERE user_id = ?", (user_id,))

    # --- Дневник ---
    def add_episode(self, user_id: int, entry: dict, raw: str, message_id: int | None = None) -> int:
        _, row_id = self._run(
            "INSERT INTO episodes (user_id, recorded_at, occurred_date, occurred_time, time_of_day, behavior, "
            "details, trigger, helped, raw, message_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, local_now().isoformat(), entry.get("date"), entry.get("time"), entry.get("time_of_day"),
             entry.get("behavior"), entry.get("details"), entry.get("trigger"), entry.get("helped"),
             raw, message_id))
        return row_id

    def episode_from_message(self, user_id: int, message_id: int) -> bool:
        rows = self._run("SELECT 1 FROM episodes WHERE user_id = ? AND message_id = ?", (user_id, message_id))[0]
        return bool(rows)

    def episodes(self, user_id: int, since: str | None = None, limit: int | None = None) -> list[dict]:
        """Записи по дате случая, от старых к новым. since — ГГГГ-ММ-ДД; limit — только последние N."""
        sql = "SELECT * FROM episodes WHERE user_id = ?"
        params: list = [user_id]
        if since:
            sql += " AND occurred_date >= ?"
            params.append(since)
        sql += " ORDER BY occurred_date DESC, occurred_time DESC, id DESC"
        if limit:
            sql += " LIMIT ?"
            params.append(limit)
        rows = [dict(row) for row in self._run(sql, tuple(params))[0]]
        return sorted(rows, key=lambda e: (e["occurred_date"] or "", clock_key(e), e["id"]))

    # --- Удаление ---
    def delete_user(self, user_id: int) -> None:
        for table in ("episodes", "messages", "users"):
            self._run(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
