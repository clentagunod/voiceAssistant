"""What a saved voice may do, when it is not everything."""

from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import Qt

from conftest import word_vectors
from test_recognition import CLENT, JONAH, save
from voiceassist.actions.keyboard import Dictation
from voiceassist.actions.library import Library
from voiceassist.core.assistant import Heard, State
from voiceassist.core.matcher import Matcher
from voiceassist.core.recognition import Recognized
from voiceassist.core.rights import CAREFUL, EVERYTHING, SLIDES
from voiceassist.core.settings import SettingError
from voiceassist.storage.database import Database
from voiceassist.ui.engine import Engine
from voiceassist.ui.settings import SettingsPage


@pytest.fixture
def class_(make_assistant, database, menu):
    """Clent may do everything, Jonah only helps with the slides, and Maria not with private
    things. `say` gives the assistant a sentence from one of them."""
    save(database, "Clent", CLENT)
    save(database, "Jonah", JONAH, rights=SLIDES)
    save(database, "Maria", JONAH, rights=CAREFUL)
    database.set("recognition.mode", "voice")
    heard = {}

    def recognize(_audio, _short):
        return Recognized(heard["by"], accepted=True, is_sure=True)

    recognize.reload = lambda: None
    assistant = make_assistant(
        library=Library(database),
        others=Matcher(word_vectors, 0.72, 0.60),
        transcribe=lambda _: heard["text"],
        recognize=recognize,
    )

    def say(text, by):
        heard.update(text=text, by=by)
        assistant.test.events.clear()
        assistant._hear(np.zeros(16_000, np.float32))
        return next(e for e in reversed(assistant.test.events) if not isinstance(e, State))

    assistant.say = say
    return assistant


def ran(assistant):
    done, assistant.test.runner.ran[:] = list(assistant.test.runner.ran), []
    return done


def test_a_helper_controls_the_slides_the_timer_and_the_score(class_):
    for text in ("Next slide.", "Ana, go to slide 5.", "Ana, set a timer for 5 minutes."):
        class_.say(text, by="Jonah")
    class_.say("Ana, point for team A.", by="Jonah")
    assert ran(class_) == [
        "presentation.next",
        ("presentation.goto", 5),
        ("timer.start", 300),
        ("computer.run", "team A"),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Ana, fill in my password.",
        "Ana, shut down the computer.",
        "Ana, open file number 1.",
        "Ana, type hello.",
        "Ana, what is on my list?",
        "Ana, turn yourself off.",
    ],
)
def test_a_helper_may_do_nothing_else(class_, text):
    outcome = class_.say(text, by="Jonah")
    assert (outcome.kind, ran(class_)) == ("failed", [])
    assert outcome.message == "Jonah may only control the slides, the timer and the score."


def test_everything_except_private_things(class_):
    assert class_.say("Ana, fill in my password.", by="Maria").kind == "failed"
    assert class_.say("Ana, shut down the computer.", by="Maria").kind == "failed"
    assert ran(class_) == []
    class_.say("Ana, open file number 1.", by="Maria")
    assert ran(class_) == [("file.open", 1)]


def test_a_refusal_without_the_name_stays_silent(class_):
    """A student who says "open file number 1" to somebody else must not start an argument."""
    class_.test.speaker.said.clear()
    assert isinstance(class_.say("Open file number 1.", by="Jonah"), Heard)
    assert (ran(class_), class_.test.speaker.said) == ([], [])


def test_a_helper_cannot_say_yes_to_what_only_others_may_do(class_):
    assert class_.say("Ana, shut down the computer.", by="Clent").kind == "asked"
    assert class_.say("Yes.", by="Jonah").kind == "failed"
    assert ran(class_) == []


def test_a_helper_is_never_typed(class_, monkeypatch):
    typed = []
    mode = Dictation(SimpleNamespace(begin=lambda: None))
    monkeypatch.setattr(mode, "take", lambda text: typed.append(text) or "")
    class_.test.runner.mode = mode
    class_._follow_mode()
    class_.say("I like turtles.", by="Jonah")
    class_.say("Next slide.", by="Jonah")
    assert (typed, ran(class_)) == ([], ["presentation.next"])
    class_.say("Dear parents.", by="Clent")
    assert typed == ["Dear parents."]


def test_a_helper_teaches_it_nothing(class_):
    for _ in range(3):
        if class_.say("Ana, the next slides now.", by="Jonah").kind == "asked":
            class_.say("Yes.", by="Jonah")
    assert not class_._learning.meaning_of("the next slides now.")


def test_routines_check_every_step(class_):
    class_._said = None
    seen = []
    run = class_.test.runner.run

    def routine(command, value=None):
        if command.action != "file.open":
            return run(command, value)
        seen.append(class_._take_step("press enter"))
        return ""

    class_.test.runner.run = routine
    assert class_.say("Ana, open file number 1.", by="Clent").kind == "done"
    assert class_.say("Ana, open file number 1.", by="Maria").kind == "failed"
    assert len(seen) == 1


# --- Saving them ------------------------------------------------------------------------------


def test_older_voices_may_still_do_everything(data):
    path = data / "old.db"
    old = Database(path)
    old._connection.execute("ALTER TABLE voices DROP COLUMN rights")
    old._connection.execute("INSERT INTO voices VALUES ('Clent', 'm', x'00', 1)")
    old._connection.commit()
    old.close()
    database = Database(path)
    assert [(v.name, v.enabled, v.rights) for v in database.voices()] == [
        ("Clent", True, EVERYTHING)
    ]
    database.close()


def test_reading_a_voice_again_keeps_its_rights(database):
    save(database, "Jonah", JONAH)
    database.set_rights("Jonah", SLIDES)
    save(database, "Jonah", JONAH)
    assert database.voices()[0].rights == SLIDES


def test_only_known_rights_are_saved_and_unknown_ones_allow_little(database):
    save(database, "Jonah", JONAH)
    with pytest.raises(SettingError, match="must be one of"):
        database.set_rights("Jonah", "king")
    database._connection.execute("UPDATE voices SET rights = 'from the future'")
    assert database.voices()[0].rights == SLIDES


def test_rights_are_chosen_for_the_selected_voice(qtbot, database):
    save(database, "Clent", CLENT)
    save(database, "Jonah", JONAH)
    changes = []
    page = SettingsPage(database, Engine(database), lambda: changes.append(1))
    qtbot.addWidget(page)
    page.show()
    panel = page.voices
    assert (panel.may_do.text(), panel.rights.currentData()) == ("Clent may do:", EVERYTHING)
    panel.list.setCurrentRow(1)
    panel.rights.setCurrentIndex(panel.rights.findData(SLIDES))
    panel.rights.activated.emit(panel.rights.currentIndex())
    assert {v.name: v.rights for v in database.voices()} == {"Clent": EVERYTHING, "Jonah": SLIDES}
    assert (panel.may_do.text(), panel.rights.currentData()) == ("Jonah may do:", SLIDES)
    assert changes  # the running assistant is told
    database.set("recognition.mode", "voice")
    panel.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert panel.message.text() == "Only Jonah can give commands. No voice may do everything now."


def test_rights_in_the_terminal(run, database):
    save(database, "Jonah", JONAH)
    assert run("voice", "rights", "Jonah", "slides")[1] == (
        "Jonah may do: Only slides, timer and score.\n"
    )
    assert "* Jonah  (Only slides, timer and score)" in run("voice", "list")[1]
    assert "must be one of" in run("voice", "rights", "Jonah", "king")[2]
    assert "No saved voice" in run("voice", "rights", "Nobody", "slides")[2]
