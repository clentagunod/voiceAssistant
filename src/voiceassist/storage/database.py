"""SQLite storage for preferences, history, saved voices, actions and the user's lists."""

import contextlib
import json
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from voiceassist.core.settings import SETTINGS, SettingError, check_scores, get_setting

_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id      INTEGER PRIMARY KEY,
    at      TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    heard   TEXT NOT NULL,
    phrase  TEXT NOT NULL,
    score   REAL NOT NULL,
    outcome TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS voices (
    name    TEXT PRIMARY KEY COLLATE NOCASE,
    model   TEXT NOT NULL,
    print   BLOB NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS actions (
    key     TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS entries (
    kind   TEXT NOT NULL,
    number INTEGER NOT NULL,
    data   TEXT NOT NULL,
    PRIMARY KEY (kind, number)
);
"""
# Added to the history later on, so an older database gets them when it is opened.
_NEWER_COLUMNS = {
    "voice": "TEXT NOT NULL DEFAULT ''",
    "how": "TEXT NOT NULL DEFAULT ''",
    "action": "TEXT NOT NULL DEFAULT ''",
    "reply": "TEXT NOT NULL DEFAULT ''",
    "seconds": "REAL",
}
_HISTORY_LIMIT = 10_000
LONGEST_VOICE_NAME = 40


@dataclass(frozen=True)
class HistoryEntry:
    at: str
    heard: str
    phrase: str
    score: float
    outcome: str
    voice: str = ""  # the saved voice that said it
    how: str = ""  # "voice", "talk" for the Talk button, or "typed"
    action: str = ""
    reply: str = ""
    seconds: float | None = None  # from the end of the sentence until it was done


@dataclass(frozen=True)
class SavedVoice:
    """How someone sounds, as numbers. The recording itself is never kept."""

    name: str
    model: str  # numbers from different models cannot be compared
    print: bytes
    enabled: bool = True


def check_voice_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > LONGEST_VOICE_NAME:
        raise SettingError(f"A voice needs a name of 1 to {LONGEST_VOICE_NAME} letters")
    return name


class Database:
    """One shared connection. The lock lets the GUI and the assistant thread both use it."""

    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._connection = sqlite3.connect(path, check_same_thread=False, timeout=5)
        if str(path) != ":memory:":
            with contextlib.suppress(OSError):  # Some disks have no permissions to set.
                Path(path).chmod(0o600)  # Voices and history are nobody else's business.
        # Voices are personal: overwrite deleted ones instead of leaving them in the file.
        self._connection.execute("PRAGMA secure_delete = ON")
        with self._lock, self._connection:
            self._connection.executescript(_SCHEMA)
            here = {row[1] for row in self._connection.execute("PRAGMA table_info(history)")}
            for name, kind in _NEWER_COLUMNS.items():
                if name not in here:
                    self._connection.execute(f"ALTER TABLE history ADD COLUMN {name} {kind}")

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def get(self, key: str) -> Any:
        """Return a saved preference, or its default if unset or no longer valid."""
        setting = get_setting(key)
        with self._lock:
            row = self._connection.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return setting.default
        try:
            return setting.parse(json.loads(row[0]))
        except (SettingError, json.JSONDecodeError):
            return setting.default

    def set(self, key: str, value: Any) -> Any:
        return self.set_many({key: value})[key]

    def set_many(self, values: dict[str, Any]) -> dict[str, Any]:
        """Validate every value first, then save them together."""
        parsed = {key: get_setting(key).parse(value) for key, value in values.items()}
        merged = {**self.all_settings(), **parsed}
        check_scores(merged["matcher.run_score"], merged["matcher.ask_score"])
        if parsed.get("recognition.mode") == "voice" and not any(v.enabled for v in self.voices()):
            raise SettingError("Add a voice first. Voice Recognition only obeys saved voices")
        with self._lock, self._connection:
            self._connection.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                [(key, json.dumps(value)) for key, value in parsed.items()],
            )
        return parsed

    def reset(self, key: str) -> None:
        get_setting(key)
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM settings WHERE key = ?", (key,))

    def all_settings(self) -> dict[str, Any]:
        return {setting.key: self.get(setting.key) for setting in SETTINGS}

    def add_history(
        self,
        heard: str,
        phrase: str,
        score: float,
        outcome: str,
        *,
        voice: str = "",
        how: str = "",
        action: str = "",
        reply: str = "",
        seconds: float | None = None,
    ) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO history "
                "(heard, phrase, score, outcome, voice, how, action, reply, seconds) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (heard, phrase, score, outcome, voice, how, action, reply, seconds),
            )
            self._connection.execute(
                "DELETE FROM history WHERE id <= (SELECT MAX(id) FROM history) - ?",
                (_HISTORY_LIMIT,),
            )

    def history(self, limit: int = 100) -> list[HistoryEntry]:
        """The newest first. A negative limit gives everything."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT at, heard, phrase, score, outcome, voice, how, action, reply, seconds "
                "FROM history ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [HistoryEntry(*row) for row in rows]

    def voices(self) -> list[SavedVoice]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT name, model, print, enabled FROM voices ORDER BY name"
            ).fetchall()
        return [SavedVoice(*row[:3], enabled=bool(row[3])) for row in rows]

    def save_voice(self, voice: SavedVoice) -> None:
        """Add a voice, or replace the one with the same name."""
        name = check_voice_name(voice.name)
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO voices (name, model, print, enabled) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (name) DO UPDATE SET name = excluded.name, model = excluded.model, "
                "print = excluded.print, enabled = excluded.enabled",
                (name, voice.model, voice.print, voice.enabled),
            )

    def enable_voice(self, name: str, enabled: bool) -> None:
        self._change_voice("UPDATE voices SET enabled = ? WHERE name = ?", (enabled, name))

    def delete_voice(self, name: str) -> None:
        self._change_voice("DELETE FROM voices WHERE name = ?", (name,))

    def _change_voice(self, statement: str, values: tuple[Any, ...]) -> None:
        with self._lock, self._connection:
            if not self._connection.execute(statement, values).rowcount:
                raise SettingError(f"No saved voice is named “{values[-1]}”")

    def switched_actions(self) -> dict[str, bool]:
        """Only what the user changed; see actions/library.py for the rest."""
        with self._lock:
            rows = self._connection.execute("SELECT key, enabled FROM actions").fetchall()
        return {key: bool(enabled) for key, enabled in rows}

    def switch_action(self, key: str, enabled: bool) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO actions (key, enabled) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET enabled = excluded.enabled",
                (key, enabled),
            )

    def clear_history(self) -> None:
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM history")

    def entries(self, kind: str) -> list[tuple[int, str]]:
        """The numbers and contents of one of the user's lists; see shelf.py."""
        with self._lock:
            return self._connection.execute(
                "SELECT number, data FROM entries WHERE kind = ? ORDER BY number", (kind,)
            ).fetchall()

    def add_entry(self, kind: str, data: str) -> int:
        """Save it under the first number that is free, and return that number."""
        with self._lock, self._connection:
            rows = self._connection.execute(
                "SELECT number FROM entries WHERE kind = ?", (kind,)
            ).fetchall()
            taken = {row[0] for row in rows}
            number = next(n for n in range(1, len(taken) + 2) if n not in taken)
            self._put(kind, number, data)
        return number

    def put_entry(self, kind: str, number: int, data: str) -> None:
        with self._lock, self._connection:
            self._put(kind, number, data)

    def remove_entry(self, kind: str, number: int) -> bool:
        with self._lock, self._connection:
            result = self._connection.execute(
                "DELETE FROM entries WHERE kind = ? AND number = ?", (kind, number)
            )
        return bool(result.rowcount)

    def clear_entries(self, kind: str) -> None:
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM entries WHERE kind = ?", (kind,))

    def _put(self, kind: str, number: int, data: str) -> None:
        self._connection.execute(
            "INSERT INTO entries (kind, number, data) VALUES (?, ?, ?) "
            "ON CONFLICT (kind, number) DO UPDATE SET data = excluded.data",
            (kind, number, data),
        )
