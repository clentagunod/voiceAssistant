"""Typing by voice: text, letters, dictation, saved texts and logins. Nothing is really typed."""

import json

import numpy as np
import pytest

from conftest import FakeDesktop, make_computer, window, word_vectors
from voiceassist.actions import logins, screen
from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.keyboard import TEXTS, SavedText, keys_in
from voiceassist.actions.logins import LOGINS, Login
from voiceassist.actions.runner import ActionRunner
from voiceassist.audio.recorder import SentenceSplitter
from voiceassist.audio.transcriber import SAMPLE_RATE
from voiceassist.core.assistant import Heard, ModeChanged, Outcome
from voiceassist.core.matcher import Matcher
from voiceassist.storage.shelf import Shelf


class Paper(FakeDesktop):
    """A window that shows what was typed into it."""

    text = ""

    def write(self, text):
        self.text += text

    def press(self, keys):
        for key in keys.split():
            if key == "backspace":
                self.text = self.text[:-1]
            else:
                self.text += {"shift+enter": "\n", "enter": "¶\n", "tab": "\t"}.get(key, f"[{key}]")


@pytest.fixture
def paper():
    return Paper(window("writer", "Letter"))


@pytest.fixture
def do(database, paper):
    computer = make_computer(database, paper)
    do = lambda target, value=None: computer.run(target, value)  # noqa: E731 - also has a mode
    return do, computer


@pytest.mark.parametrize(
    ("said", "keys"),
    [
        ("enter", "enter"),
        ("the escape key", "escape"),
        ("Control S.", "ctrl+s"),
        ("control shift T", "ctrl+shift+t"),
        ("control plus plus", "ctrl+plus"),
        ("alt F4", "alt+F4"),
        ("F five", "F5"),
        ("page down", "pagedown"),
        ("arrow down", "down"),
        ("the letter b", "b"),
        ("seven", "7"),
        ("OK", None),
        ("sign in", None),
        ("save", None),
        ("S control", None),
        ("F thirteen", None),
        ("", None),
    ],
)
def test_which_keys_were_meant(said, keys):
    assert keys_in(said) == keys


# --- Text and letters -------------------------------------------------------------------------


def test_text_and_letters(do, paper):
    do, _ = do
    do("type text {text}", "Good morning, class!")
    do("type letters {text}", "capital A, b as in boy, three")
    assert paper.text == "Good morning, class!Ab3"
    do("mode undo")
    assert paper.text == "Good morning, class!"
    do("mode undo")
    assert paper.text == ""
    with pytest.raises(ActionError, match="haven't typed anything yet"):
        do("mode undo")
    with pytest.raises(ActionError, match="Say it like “B as in boy”"):
        do("type letters {text}", "hello everybody")
    assert paper.text == ""


def test_saved_texts(do, paper, database):
    do, _ = do
    with pytest.raises(ActionError, match="no saved text called “signature”. Add it on the Organ"):
        do("type saved {text}", "signature")
    texts = Shelf(database, TEXTS, SavedText)
    texts.add(SavedText("signature", "Kind regards,\nMs. Reyes"))
    texts.add(SavedText("address", "12 School Street"))
    do("type saved {text}", "signatures")
    assert paper.text == "Kind regards,\nMs. Reyes"
    do("mode undo")
    do("type text {text}", "my address")
    assert paper.text == "12 School Street"
    do("mode undo")
    do("type text {text}", "My name is Ana.")
    assert paper.text == "My name is Ana."


# --- Dictation and spelling -------------------------------------------------------------------


def dictate(computer, *sentences):
    for sentence in sentences:
        computer.mode.take(sentence)


def test_dictation_types_sentences_as_people_write_them(do, paper):
    do, computer = do
    assert do("mode dictation") == "I'm typing."
    dictate(computer, "Dear parents, new line. We will visit", "The museum on Friday.")
    assert paper.text == "Dear parents\nWe will visit the museum on Friday."
    dictate(computer, "Bring water", "period", "New paragraph.", "Thank you", "Exclamation mark!")
    assert paper.text.endswith("Friday. Bring water.¶\nThank you!")
    assert do("mode say") == "!"
    do("mode undo")
    do("mode undo")
    assert paper.text.endswith("water.¶\n")
    do("mode newline")
    assert do("mode stop") == "Typed 11 words."
    assert computer.mode is None
    with pytest.raises(ActionError, match="not doing anything right now"):
        do("mode stop")


def test_a_line_break_that_someone_talks_about_is_text(do, paper):
    do, computer = do
    do("mode dictation")
    dictate(computer, "Start a new line for every answer.")
    assert paper.text == "Start a new line for every answer."


def test_a_sign_replaces_the_one_that_was_guessed(do, paper):
    do, computer = do
    do("mode dictation")
    dictate(computer, "Is it raining.", "Question mark.")
    assert paper.text == "Is it raining?"


def test_spelling_never_says_what_it_typed_unless_asked(do, paper):
    do, computer = do
    assert do("mode spelling") == "Spell it."
    assert computer.mode.is_private
    assert computer.mode.take("Capital A. B as in boy.") == "Typed 2 characters."
    assert computer.mode.take("7") == "Typed 1 character."
    with pytest.raises(ActionError, match="didn't get that"):
        computer.mode.take("What was it again")
    assert paper.text == "Ab7"
    do("mode undo")
    assert do("mode say") == "capital A, B."
    assert do("mode stop") == "Typed 2 characters."
    with pytest.raises(ActionError, match="haven't typed anything"):
        do("mode undo")  # It has forgotten what may be a password.


def test_a_mode_needs_a_window_and_some_words_need_a_mode(do, paper):
    do, computer = do
    for what in ("newline", "paragraph", "say"):
        with pytest.raises(ActionError, match="Say “start dictation” or “start spelling” first"):
            do(f"mode {what}")
    paper.open.clear()
    with pytest.raises(ActionError, match="No window is open"):
        do("mode dictation")
    assert computer.mode is None


# --- Logins -----------------------------------------------------------------------------------


@pytest.fixture
def keyring(monkeypatch):
    """Stands in for the keyring of the desktop."""
    kept = {"one": "Se cret!7", "two": "abc"}

    def run(_python, _isolated, _program, what, key, send=None, **_):
        if what == "save":
            kept[key] = send
        elif what == "forget":
            kept.pop(key, None)
        return kept.get(key, "" if what != "read" else None)

    monkeypatch.setattr(logins, "run_tool", run)
    return kept


@pytest.fixture
def cursor(monkeypatch, database):
    """The kind of field that the cursor is in, which can be changed."""
    database.set("clicking.enabled", True)
    fields = []

    def read(*_, **__):
        thing = {"name": "", "box": (0, 0, 90, 20), "is_focused": True}
        return json.dumps([{**thing, "kind": kind} for kind in fields])

    monkeypatch.setattr(screen, "run_tool", read)
    return fields


@pytest.fixture
def saved(database):
    shelf = Shelf(database, LOGINS, Login)
    shelf.add(Login("Gmail", "ana@example.org", "one"))
    shelf.add(Login("School portal", "ana.r", "two", title="DepEd LIS"))
    return shelf


def test_the_window_tells_which_login_fits(do, paper, saved, keyring, cursor):
    do, _ = do
    cursor[:] = ["password"]
    paper.open[:] = [window("brave", "LIS - DepEd - Brave")]
    do("login password")
    assert paper.text == "abc"
    paper.text, paper.open[:] = "", [window("brave", "Sign in - Gmail")]
    cursor[:] = ["field"]
    do("login both")
    assert paper.text == "ana@example.org\tSe cret!7"
    paper.text = ""
    do("login user")
    assert paper.text == "ana@example.org"


def test_a_login_can_be_called_by_its_name(do, paper, saved, keyring, cursor):
    do, _ = do
    cursor[:] = ["password"]
    do("login password {text}", "g mail")
    assert paper.text == "Se cret!7"
    with pytest.raises(ActionError, match="no login called “Facebook”"):
        do("login password {text}", "Facebook")
    with pytest.raises(ActionError, match="For which login"):
        do("login password")  # The window says nothing about it.


@pytest.mark.parametrize("field", [[], ["field"]])
def test_a_password_is_never_typed_into_the_open_by_accident(
    do, paper, saved, keyring, cursor, field
):
    do, _ = do
    cursor[:] = field
    with pytest.raises(NeedsYes, match="Should I type your password for Gmail") as question:
        do("login password {text}", "Gmail")
    assert paper.text == ""
    question.value.go_on()
    assert paper.text == "Se cret!7"


def test_without_logins_or_a_password(do, saved, keyring, cursor, paper):
    do, _ = do
    keyring.clear()
    cursor[:] = ["password"]
    with pytest.raises(ActionError, match="can't find that password in the keyring"):
        do("login password {text}", "Gmail")
    saved.clear()
    with pytest.raises(ActionError, match="no logins yet. Add them on the Organizer page"):
        do("login password")


def test_the_password_travels_where_nobody_can_read_it(monkeypatch):
    calls = []
    monkeypatch.setattr(logins, "run_tool", lambda *args, **kw: calls.append((args, kw)) or "")
    logins.save_password("key", "top secret")
    [(command, how)] = calls
    assert not any("top secret" in part for part in command)
    assert how["send"] == "top secret"
    monkeypatch.setattr(logins, "run_tool", lambda *_, **__: None)
    with pytest.raises(ActionError, match="couldn't use the keyring"):
        logins.save_password("key", "top secret")


# --- Together with the assistant ----------------------------------------------------------------


class Ears:
    """Stands in for speech recognition. Remembers in which way it was asked to listen."""

    def __init__(self):
        self.says, self.ways = "", []

    def __call__(self, _audio):
        self.ways.append("command")
        return self.says

    def written(self, _audio):
        self.ways.append("written")
        return self.says

    def spelling(self, _audio):
        self.ways.append("spelling")
        return self.says


@pytest.fixture
def ears():
    return Ears()


@pytest.fixture
def assistant(make_assistant, library, database, paper, ears):
    database.set("assistant.mode", "always")
    assistant = make_assistant(
        library=library, others=Matcher(word_vectors, 0.72, 0.60), transcribe=ears
    )
    assistant.runner = ActionRunner(database, desktop=paper)
    return assistant


@pytest.fixture
def say(assistant, ears):
    """Say something. Without a voice name, nobody checked who it was."""

    def say(text, how="typed"):
        if how == "typed":
            return assistant.handle(text, addressed=True, how=how)
        ears.says = text
        return assistant._hear(np.zeros(SAMPLE_RATE, np.float32))

    return say


def events(assistant, kind):
    return [event for event in assistant.test.events if isinstance(event, kind)]


def test_dictation_from_beginning_to_end(assistant, say, ears, paper, database):
    say("start dictation")
    assert "Typing what you say" in events(assistant, ModeChanged)[-1].explanation
    say("Dear parents,", "aloud")
    say("Next slide please.", "aloud")  # This is text now, not a command.
    assert ears.ways == ["written", "written"]
    assert paper.text == "Dear parents, next slide please."
    say("Scratch that.", "aloud")
    say("That is all we know about the museum.", "aloud")
    assert paper.text == "Dear parents, that is all we know about the museum."
    say("Stop dictation.", "aloud")
    assert events(assistant, ModeChanged)[-1].explanation == ""
    assert events(assistant, Outcome)[-1].message == "Typed 10 words."
    saved = [entry.heard for entry in database.history()]
    assert not any("museum" in heard or "parents" in heard for heard in saved)


def test_commands_with_the_name_still_work_while_dictating(assistant, say, paper):
    say("start dictation")
    say("Ana, press control B", "aloud")
    assert paper.text == "" and events(assistant, Outcome)[-1].kind == "failed"  # Not trusted.
    say("Ana, what time is it?", "aloud")
    assert events(assistant, Outcome)[-1].message.startswith("It is ")
    say("Ana was here yesterday.", "aloud")
    assert paper.text == "Ana was here yesterday."


def test_what_is_spelled_stays_secret(assistant, say, ears, paper, database):
    say("start spelling")
    say("Capital A, B as in boy, 3.", "aloud")
    assert ears.ways == ["spelling"] and paper.text == "Ab3"
    say("Read it back.", "aloud")
    assert assistant.test.speaker.said[-1] == "capital A, B, 3."
    say("Done.", "aloud")
    seen = repr(events(assistant, Heard)) + repr(database.history())
    assert "boy" not in seen and "•••" in seen
    assert "capital A, B" not in repr(database.history())


def test_a_forgotten_mode_ends_by_itself(assistant, say, paper):
    say("start spelling")
    splitter = SentenceSplitter(lambda frames: frames[:, 0], pause_ms=320)
    assistant.test.clock.now += 59
    assert not assistant._leave_idle_mode(splitter)
    say("B.", "aloud")
    assistant.test.clock.now += 59
    assert not assistant._leave_idle_mode(splitter)
    assistant.test.clock.now += 2
    assert assistant._leave_idle_mode(splitter)
    assert events(assistant, ModeChanged)[-1].explanation == ""
    assert events(assistant, Outcome)[-1].message == (
        "It was quiet for a while, so I stopped. Typed 1 character."
    )


def test_strangers_cannot_type(assistant, say, paper):
    for said in ("Ana, type hello", "Ana, start dictation", "Ana, press enter"):
        say(said, "aloud")
        assert "saved voice" in events(assistant, Outcome)[-1].message
    assert paper.text == ""


def test_what_was_typed_is_not_in_the_history(assistant, say, database, paper):
    say("type My password is Tr0ub4dor")
    say("spell capital T r")
    assert paper.text == "My password is Tr0ub4dorTr"
    entries = repr(database.history())
    assert "Tr0ub4dor" not in entries and "capital T r" not in entries
    assert "type …" in entries


def test_a_login_leaves_no_trace(assistant, say, database, paper, saved, keyring, cursor):
    asked = say("fill in my password for Gmail")
    assert (asked.kind, paper.text) == ("asked", "")
    assert say("yes").kind == "done"
    assert paper.text == "Se cret!7"
    everything = repr(database.history()) + repr(assistant.test.events)
    assert "Se cret" not in everything
