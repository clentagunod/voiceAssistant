"""The user's own commands: what may be in them, how they are saved, and where they came from."""

import json
from pathlib import Path

import pytest

from voiceassist.core.commands import (
    Command,
    CommandError,
    load_commands,
    parse_commands,
    save_commands,
    starter_commands,
)
from voiceassist.runtime import open_database, own_commands
from voiceassist.storage.shelf import Shelf


def data_with(**changes):
    command = {"phrases": ["hello"], "action": "assistant.say", "reply": "Hi", **changes}
    return {"commands": [command]}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"action": "shell.run"}, "unknown action"),
        ({"action": ["presentation.next"]}, "unknown action"),
        ({"action": "presentation.next", "target": "5"}, "does not use a target"),
        ({"phrases": []}, "at least one phrase"),
        ({"phrases": ["  "]}, "cannot be empty"),
        ({"phrases": ["?!"]}, "no words"),
        ({"phrases": "hello"}, "at least one phrase"),
        ({"reply": ""}, "needs a reply"),
        ({"reply": 5}, "must be text"),
        ({"action": "office.run", "target": "Quit"}, "not on the list of LibreOffice actions"),
        ({"action": "computer.run", "target": "rm -rf"}, "not on the list of computer actions"),
        ({"action": "app.open", "target": "../x; rm"}, "not the name of an app"),
        ({"action": "file.open", "target": "/etc/passwd"}, "something like “5”"),
        ({"action": "presentation.goto", "phrases": ["picture"]}, r"write \{number\} in “picture”"),
        ({"action": "presentation.next", "phrases": ["next {number}"]}, "does not work with"),
        ({"action": "timer.start", "phrases": ["wait {number}"]}, "does not work with"),
        ({"action": "timer.start", "target": "soon"}, "something like “5 minutes”"),
        ({"action": "presentation.goto", "target": "end"}, "something like “5”"),
    ],
)
def test_mistakes_are_explained(change, message):
    with pytest.raises(CommandError, match=message):
        parse_commands(data_with(**change))


@pytest.mark.parametrize("data", [[], {"commands": {}}, {"commands": ["next"]}])
def test_other_files_are_not_commands(data):
    with pytest.raises(CommandError):
        parse_commands(data)


@pytest.mark.parametrize(
    "change",
    [
        {"action": "presentation.goto", "target": "3", "phrases": ["show the diagram"]},
        {"action": "presentation.goto", "phrases": ["picture {number}"]},
        {"action": "timer.start", "target": "5 minutes", "phrases": ["start the group work"]},
        {"action": "timer.start", "phrases": ["work for {duration}"]},
        {"action": "app.open", "target": "org.gnome.Calculator"},
        {"action": "office.run", "target": "Bold"},
        {"action": "file.open", "target": "2", "phrases": ["open the attendance sheet"]},
        {"action": "computer.run", "target": "files count", "phrases": ["show me what we have"]},
    ],
)
def test_numbers_apps_and_listed_actions_are_accepted(change):
    data = data_with(**change)
    assert [command.to_dict() for command in parse_commands(data)] == data["commands"]


def test_same_phrase_in_two_commands_is_rejected():
    data = data_with()
    data["commands"].append({"phrases": ["Hello"], "action": "presentation.next"})
    with pytest.raises(CommandError, match="used by commands 1 and 2"):
        parse_commands(data)


def test_broken_json_names_the_line(tmp_path):
    (tmp_path / "commands.json").write_text('{\n "commands": oops\n}')
    with pytest.raises(CommandError, match="line 2"):
        load_commands(tmp_path / "commands.json")


def test_save_and_load_round_trip(tmp_path):
    save_commands(tmp_path / "new folder" / "mine.json", starter_commands())
    assert load_commands(tmp_path / "new folder" / "mine.json") == starter_commands()


def test_invalid_save_keeps_the_old_file(tmp_path):
    path = tmp_path / "mine.json"
    save_commands(path, starter_commands())
    with pytest.raises(CommandError):
        save_commands(path, [*starter_commands(), Command([], "presentation.next")])
    assert load_commands(path) == starter_commands()
    assert list(tmp_path.iterdir()) == [path]


# --- Older versions had lessons -------------------------------------------------------------


def lesson(title, resources, *commands):
    return json.dumps({"title": title, "resources": resources, "commands": list(commands)})


@pytest.fixture
def old_data(data):
    """The data folder of the older version, with two lessons."""
    (data / "commands.json").unlink()
    folder = data / "lessons"
    (folder / "files").mkdir(parents=True)
    (folder / "files" / "cells.pptx").touch()
    (folder / "photosynthesis.json").write_text(
        lesson(
            "Photosynthesis",
            {"deck": "files/cells.pptx", "site": "https://example.org/a"},
            {"phrases": ["start the lesson"], "action": "presentation.open", "target": "deck"},
            {"phrases": ["show the site"], "action": "url.open", "target": "site"},
            {"phrases": ["next slide"], "action": "presentation.next", "reply": "Next slide."},
        )
    )
    (folder / "another.json").write_text(
        lesson("Another", {"deck": "/x/other.pptx", "same": "files/cells.pptx"})
    )
    (folder / "broken.json").write_text("{oops")
    return data


def places(database):
    from voiceassist.actions.files import FILES, NumberedFile

    return {e.number: e.value.place for e in Shelf(database, FILES, NumberedFile).all()}


def test_old_lessons_become_files_and_commands(old_data):
    before = {path: path.read_bytes() for path in (old_data / "lessons").rglob("*.json")}
    database = open_database()
    assert places(database) == {
        1: str(old_data / "lessons" / "files" / "cells.pptx"),
        2: "https://example.org/a",
        3: "/x/other.pptx",
    }
    assert own_commands() == [
        Command(["start the lesson"], "file.open", "1"),
        Command(["show the site"], "file.open", "2"),
        Command(["next slide"], "presentation.next", reply="Next slide."),
    ]
    assert before == {path: path.read_bytes() for path in before}
    database.close()


def test_old_lessons_are_brought_over_only_once(old_data):
    open_database().close()
    save_commands(old_data / "commands.json", [])
    again = open_database()
    assert own_commands() == []
    assert len(places(again)) == 3
    again.close()


def test_a_new_user_starts_with_the_slide_commands(data):
    Path(data / "commands.json").unlink()
    database = open_database()
    assert own_commands() == starter_commands()
    assert places(database) == {}
    database.close()


def test_alternative_replies_round_trip(tmp_path):
    path = tmp_path / "commands.json"
    lines = ["Hello!", "Good to see you.", "How are you?"]
    for commands in (
        data_with(reply=lines),
        {"commands": [{"phrases": ["hello"], "action": "assistant.say", "replies": lines}]},
    ):
        parsed = parse_commands(commands)
        assert parsed[0].replies == tuple(lines)
        save_commands(path, parsed)
        assert json.loads(path.read_text())["commands"][0]["replies"] == lines
        assert load_commands(path) == parsed
    assert parse_commands(data_with(reply=["Hello", " Hello "]))[0].replies == ("Hello",)


@pytest.mark.parametrize("replies", [[], [" "], [1], ["Hello", None], "Hi"])
def test_invalid_reply_lists_are_rejected(replies):
    with pytest.raises(CommandError):
        parse_commands(
            {"commands": [{"phrases": ["hello"], "action": "assistant.say", "replies": replies}]}
        )


def test_two_reply_fields_are_ambiguous():
    with pytest.raises(CommandError, match="either"):
        parse_commands(data_with(replies=["Hi again"]))
