"""Writes the history to a file that a spreadsheet, a text editor or another program can open."""

import csv
import io
import json
from collections.abc import Callable, Sequence
from pathlib import Path

from voiceassist.storage.database import HistoryEntry

OUTCOMES = {
    "done": "Done",
    "asked": "Asked first",
    "cancelled": "Cancelled",
    "failed": "Failed",
    "unknown": "Not recognized",
}
_HOW = {"voice": "Voice", "talk": "Talk button", "typed": "Typed"}
_NOT_CHECKED = "Any voice"
# A spreadsheet would run a cell that starts with one of these as a formula.
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def write_log(path: Path, entries: Sequence[HistoryEntry]) -> str:
    """Save these entries, oldest first. The ending of the name decides about the format.

    Returns what to tell the user."""
    write = _FORMATS.get(path.suffix.lower(), _as_table)
    path.write_text(write([_row(entry) for entry in reversed(entries)]), encoding="utf-8")
    return f"Saved {len(entries)} {'entry' if len(entries) == 1 else 'entries'} to {path}"


def speaker(entry: HistoryEntry) -> str:
    """Whose command it was. Voices are only checked while Voice Recognition is on."""
    if entry.voice:
        return entry.voice
    return "Keyboard" if entry.how == "typed" else _NOT_CHECKED


def _row(entry: HistoryEntry) -> dict[str, str | float | None]:
    return {
        "Time": entry.at,
        "Speaker": speaker(entry),
        "Given by": _HOW.get(entry.how, ""),
        "Heard": entry.heard,
        "Closest phrase": entry.phrase,
        "Match %": round(entry.score * 100),
        "Action": entry.action,
        "Result": OUTCOMES.get(entry.outcome, entry.outcome),
        "Reply": entry.reply,
        "Seconds": None if entry.seconds is None else round(entry.seconds, 2),
    }


def _as_table(rows: list[dict]) -> str:
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(_row(HistoryEntry("", "", "", 0, "")))
    for row in rows:
        writer.writerow([_harmless(value) for value in row.values()])
    # The mark in front tells spreadsheets that this is UTF-8, so “é” and “ñ” stay as they are.
    return "\ufeff" + text.getvalue()


def _harmless(value: str | float | None) -> str | float | None:
    is_formula = isinstance(value, str) and value.startswith(_FORMULA_STARTS)
    return f"'{value}" if is_formula else value


def _as_text(rows: list[dict]) -> str:
    blocks = ("\n".join(f"{name}: {_shown(value)}" for name, value in r.items()) for r in rows)
    return "\n\n".join(blocks) + "\n"


def _shown(value: str | float | None) -> str:
    return "" if value is None else str(value)


def _as_json(rows: list[dict]) -> str:
    return json.dumps(rows, indent=2, ensure_ascii=False) + "\n"


_FORMATS: dict[str, Callable[[list[dict]], str]] = {
    ".csv": _as_table,
    ".txt": _as_text,
    ".json": _as_json,
}
