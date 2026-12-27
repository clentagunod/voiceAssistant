"""The terminal commands."""

import csv
import json

import pytest


def test_config_round_trip(run):
    assert run("config", "set", "voice.speed", "1.3")[0] == 0
    assert run("config", "get", "voice.speed")[1].strip() == "1.3"
    assert json.loads(run("config", "list", "--json")[1])["voice.speed"] == 1.3
    run("config", "reset", "voice.speed")
    assert run("config", "get", "voice.speed")[1].strip() == "1.0"


@pytest.mark.parametrize(
    "arguments",
    [
        ("config", "set", "voice.speed", "99"),
        ("config", "get", "nope"),
        ("file", "add", "/no/such/file.pdf"),
        ("file", "add", "/etc/passwd"),
        ("file", "add", "/etc/passwd", "--with", "no-such-app"),
        ("file", "remove", "9"),
        ("history", "--export", "/no/such/folder/log.csv"),
        ("run", "--mode", "psychic"),
    ],
)
def test_mistakes_give_one_clear_line(run, arguments):
    code, _, errors = run(*arguments)
    assert code == 1
    assert errors.startswith("Error: ")
    assert len(errors.strip().splitlines()) == 1


def test_files_get_numbers_in_the_terminal(run, tmp_path):
    (tmp_path / "deck.pptx").touch()
    assert "No files yet" in run("file", "list")[1]
    code, output, _ = run("file", "add", str(tmp_path / "deck.pptx"), "--with", "edit")
    assert (code, output) == (0, "This is file 1 now. Say: open file number 1\n")
    run("file", "add", "https://example.org")
    assert "2. website: https://example.org" in run("file", "list")[1]
    first = json.loads(run("file", "list", "--json")[1])[0]
    assert first == {
        "number": 1,
        "kind": "presentation",
        "place": str(tmp_path / "deck.pptx"),
        "opens": "edit",
    }
    (tmp_path / "deck.pptx").unlink()
    assert "FAIL  Files: not found any more: file 1" in run("doctor")[1]
    assert run("file", "remove", "1")[1] == "File 1 is off the list.\n"
    assert "ok    Files: 1 with a number" in run("doctor")[1]


@pytest.mark.models
def test_dry_run_reports_the_match_and_does_nothing(run):
    code, output, _ = run("test", "neck slide", "--dry-run", "--json")
    result = json.loads(output)
    assert code == 0
    assert (result["decision"], result["action"]) == ("run", "presentation.next")
    assert json.loads(run("history", "--json")[1]) == []
    result = json.loads(run("test", "open file number 1", "--dry-run", "--json")[1])
    assert (result["decision"], result["phrase"]) == ("run", "open file number 1")


@pytest.mark.models
def test_the_history_can_be_exported(run, tmp_path):
    run("test", "open file number 9", "--json")
    path = tmp_path / "log.csv"
    assert run("history", "--export", str(path))[1] == f"Saved 1 entry to {path}\n"
    with path.open(encoding="utf-8-sig") as file:
        (row,) = csv.DictReader(file)
    assert (row["Heard"], row["Given by"]) == ("open file number 9", "Typed")
    assert (row["Result"], row["Reply"]) == ("Failed", "There is no file 9.")


def test_actions_can_be_found_and_switched(run):
    code, output, _ = run("action", "list", "draw", "heart")
    assert code == 0
    assert "office.run SymbolShapes.heart" in output
    assert "Nothing found" in run("action", "list", "xylophone")[1]
    assert run("action", "on", "office.run", "Bold")[0] == 0
    bold = json.loads(run("action", "list", "bold", "text", "--json")[1])[0]
    assert (bold["key"], bold["on"]) == ("office.run Bold", True)
    run("action", "off", "office.run", "Bold")
    assert not json.loads(run("action", "list", "bold", "text", "--json")[1])[0]["on"]
    code, _, errors = run("action", "on", "office.run", "Quit")
    assert (code, errors.startswith("Error: Unknown action")) == (1, True)
