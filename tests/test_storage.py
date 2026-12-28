"""What is saved, and the log file made from it."""

import csv
import json
import sqlite3

import pytest

from voiceassist.core.settings import SETTINGS, SettingError
from voiceassist.storage.database import Database
from voiceassist.storage.log import write_log


def test_defaults_are_valid(database):
    for setting in SETTINGS:
        assert setting.parse(setting.default) == setting.default
        assert database.get(setting.key) == setting.default


def test_values_survive_a_restart(data):
    path = data / "again.db"
    first = Database(path)
    first.set("voice.speed", "1.25")
    first.set("voice.enabled", "off")
    first.close()
    second = Database(path)
    assert second.get("voice.speed") == 1.25
    assert second.get("voice.enabled") is False
    second.close()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("voice.speed", "fast"),
        ("voice.speed", "9"),
        ("voice.speed", "nan"),
        ("voice.enabled", "maybe"),
        ("assistant.mode", "psychic"),
        ("assistant.name", "  "),
        ("answers.level", "grade 13"),
        ("answers.instructions", "x" * 301),
        ("no.such", "1"),
        ("matcher.ask_score", "0.95"),
    ],
)
def test_bad_values_are_rejected(database, key, value):
    with pytest.raises(SettingError):
        database.set(key, value)


def test_one_bad_value_saves_nothing(database):
    with pytest.raises(SettingError):
        database.set_many({"voice.speed": 1.5, "voice.volume": 7})
    assert database.get("voice.speed") == 1.0


def test_history_newest_first_and_clear(database):
    database.add_history("neck slide", "next slide", 0.74, "done")
    database.add_history("go back", "go back", 1.0, "done")
    assert [e.heard for e in database.history()] == ["go back", "neck slide"]
    database.clear_history()
    assert database.history() == []


def test_an_older_history_stays_and_gets_the_new_details(data):
    path = data / "old.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE history (id INTEGER PRIMARY KEY, at TEXT NOT NULL DEFAULT 'then', "
        "heard TEXT NOT NULL, phrase TEXT NOT NULL, score REAL NOT NULL, outcome TEXT NOT NULL)"
    )
    old.execute("INSERT INTO history (heard, phrase, score, outcome) VALUES ('a', 'b', 1, 'done')")
    old.commit()
    old.close()
    database = Database(path)
    database.add_history("c", "d", 0.5, "failed", voice="Clent", reply="No.", seconds=0.25)
    new, first = database.history()
    assert (first.at, first.heard, first.voice, first.seconds) == ("then", "a", "", None)
    assert (new.voice, new.reply, new.seconds) == ("Clent", "No.", 0.25)
    database.close()


# --- The log file ---------------------------------------------------------------------------

COLUMNS = "Time,Speaker,Given by,Heard,Closest phrase,Match %,Action,Result,Reply,Seconds"


@pytest.fixture
def logged(database):
    database.add_history(
        "next slide",
        "next slide",
        0.974,
        "done",
        voice="Peña",
        how="voice",
        action="presentation.next",
        reply="Next slide.",
        seconds=0.4567,
    )
    database.add_history("=1+1", "", 0, "unknown", how="typed", reply="Sorry", seconds=0.1)
    return database.history(-1)


def test_a_log_for_a_spreadsheet(logged, tmp_path):
    write_log(tmp_path / "log.csv", logged)
    raw = (tmp_path / "log.csv").read_bytes()
    assert raw.startswith("\ufeff".encode())  # so that Calc and Excel read “ñ” correctly
    rows = list(csv.DictReader(raw.decode("utf-8-sig").splitlines()))
    assert list(rows[0]) == COLUMNS.split(",")
    assert rows[0] | {"Time": ""} == {
        "Time": "",
        "Speaker": "Peña",
        "Given by": "Voice",
        "Heard": "next slide",
        "Closest phrase": "next slide",
        "Match %": "97",
        "Action": "presentation.next",
        "Result": "Done",
        "Reply": "Next slide.",
        "Seconds": "0.46",
    }
    assert len(rows[0]["Time"]) == len("2026-12-26 21:45:00")
    assert rows[1]["Heard"] == "'=1+1"  # never run as a formula
    assert (rows[1]["Speaker"], rows[1]["Result"]) == ("Keyboard", "Not recognized")


def test_a_log_as_text_and_as_data(logged, tmp_path):
    write_log(tmp_path / "log.txt", logged)
    write_log(tmp_path / "log.json", logged)
    assert "Speaker: Peña\nGiven by: Voice\nHeard: next slide" in (tmp_path / "log.txt").read_text()
    first, second = json.loads((tmp_path / "log.json").read_text())
    assert (first["Match %"], second["Heard"]) == (97, "=1+1")
