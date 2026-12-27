"""Adding, testing and switching saved voices, in the window and in the terminal."""

import contextlib
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import Qt

from conftest import FakeMicrophone, frames
from test_recognition import CLENT, JONAH, save, sounds_like
from voiceassist import runtime
from voiceassist.audio.enroll import SENTENCES
from voiceassist.runtime import MicrophoneError
from voiceassist.ui import engine as engine_module
from voiceassist.ui import voices as voices_module
from voiceassist.ui.engine import Engine
from voiceassist.ui.settings import SettingsPage
from voiceassist.ui.voices import AddVoiceDialog, TestVoiceDialog


class LevelDetector:
    """Takes any frame that is not silent for speech."""

    def reset(self):
        pass

    def __call__(self, frames):
        return np.abs(frames).max(axis=1) > 0


class Speech(FakeMicrophone):
    """A microphone that hears a number of good sentences, and then silence."""

    def __init__(self, sentences):
        super().__init__(frames((0, 12), *[(0.1, 60), (0, 40)] * sentences))


@pytest.fixture
def microphone(monkeypatch):
    """Replaces the sound system. Set .heard to what the microphone should pick up."""

    class Sound:
        heard = Speech(0)
        problem = None
        voice = sounds_like(CLENT)

    @contextlib.contextmanager
    def opened(_database, *_, **__):
        if Sound.problem:
            raise MicrophoneError(Sound.problem)
        yield Sound.heard

    monkeypatch.setattr(engine_module, "open_microphone", opened)
    monkeypatch.setattr("voiceassist.runtime.open_microphone", opened)
    monkeypatch.setattr("voiceassist.audio.recorder.SpeechDetector", LevelDetector)
    monkeypatch.setattr("voiceassist.ui.downloads.missing_models", lambda *_: [])
    monkeypatch.setattr("voiceassist.runtime.missing_models", lambda *_: [])
    monkeypatch.setattr(
        "voiceassist.audio.voiceprint.VoicePrinter.__call__", lambda *_: Sound.voice
    )
    return Sound


@pytest.fixture
def page(qtbot, database, microphone):
    page = SettingsPage(database, Engine(database), lambda: page.changes.append(1))
    page.changes = []
    qtbot.addWidget(page)
    page.show()
    return page


def choose(page, mode):
    page.fields["recognition.mode"].setCurrentText(mode)
    page.save()


def test_general_is_chosen_until_a_voice_is_saved(page, database):
    assert page.fields["recognition.mode"].currentText() == "General"
    choose(page, "Voice Recognition")
    assert "Add a voice first" in page.message.text()
    assert database.get("recognition.mode") == "general"
    save(database, "Clent", CLENT)
    choose(page, "Voice Recognition")
    assert page.message.text() == "Settings saved."
    assert database.get("recognition.mode") == "voice"
    assert page.voices.message.text() == "Only Clent can give commands."


def test_switching_voices_works_at_once(page, database):
    save(database, "Clent", CLENT)
    save(database, "Jonah", JONAH)
    choose(page, "Voice Recognition")
    panel = page.voices
    assert panel.message.text() == "Only Clent and Jonah can give commands."
    page.changes.clear()
    panel.list.item(1).setCheckState(Qt.CheckState.Unchecked)
    assert panel.message.text() == "Only Clent can give commands."
    assert [v.name for v in database.voices() if v.enabled] == ["Clent"]
    assert page.changes  # the running assistant is told
    panel.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert panel.message.text().startswith("Nobody can give commands now.")
    assert panel.message.objectName() == "error"
    assert not panel.test.isEnabled()


def test_deleting_asks_first(page, database, qtbot, monkeypatch):
    save(database, "Clent", CLENT)
    page.refresh()
    assert not page.voices.delete.isEnabled()
    page.voices.list.setCurrentRow(0)
    for answer, left in ((False, ["Clent"]), (True, [])):
        monkeypatch.setattr(voices_module, "confirm", lambda *_, answer=answer: answer)
        qtbot.mouseClick(page.voices.delete, Qt.MouseButton.LeftButton)
        assert [v.name for v in database.voices()] == left
    assert not page.voices.list.isVisible()


def test_the_download_is_offered_first(page, qtbot, monkeypatch):
    monkeypatch.setattr("voiceassist.ui.downloads.missing_models", lambda *_: ["x"])
    page.refresh()
    assert page.voices.download.isVisible() and not page.voices.add.isVisible()
    asked = []
    monkeypatch.setattr(
        engine_module, "download_models", lambda _folder, _progress, extra: asked.append(extra)
    )
    with qtbot.waitSignal(page.voices.download.downloader.done):
        qtbot.mouseClick(page.voices.download.button, Qt.MouseButton.LeftButton)
    assert asked == ["recognition"]


def test_adding_a_voice_reads_every_sentence_and_saves_it(qtbot, page, database, microphone):
    microphone.heard = Speech(len(SENTENCES))
    dialog = AddVoiceDialog(page, database)
    qtbot.addWidget(dialog)
    dialog.show()
    assert not dialog.start.isEnabled()
    dialog.name.setText(" Clent ")
    with qtbot.waitSignal(dialog.accepted, timeout=8000):
        qtbot.mouseClick(dialog.start, Qt.MouseButton.LeftButton)
    assert [v.name for v in database.voices()] == ["Clent"]


def test_adding_a_voice_explains_what_went_wrong(qtbot, page, database, microphone):
    save(database, "Clent", CLENT)
    dialog = AddVoiceDialog(page, database)
    qtbot.addWidget(dialog)
    dialog.name.setText("clent")
    assert "already saved" in dialog.message.text()
    dialog._on_ready()
    assert SENTENCES[0] in dialog.text.text()
    dialog._on_heard("That was too short.")
    assert (dialog.message.text(), dialog.message.objectName()) == ("That was too short.", "error")
    microphone.problem = "Could not open the microphone"
    dialog._start()
    qtbot.waitUntil(lambda: dialog.message.text() == "Could not open the microphone")
    dialog.reject()
    assert database.voices()[0].print == sounds_like(CLENT).tobytes()  # nothing was replaced


def test_trying_a_voice_shows_who_is_heard(qtbot, page, database, microphone):
    save(database, "Clent", CLENT)
    for voice, text in ((CLENT, "This is Clent"), (JONAH, "Ignored.")):
        microphone.voice, microphone.heard = sounds_like(voice), Speech(1)
        dialog = TestVoiceDialog(page, database)
        qtbot.addWidget(dialog)
        dialog.show()
        dialog.listen(voices_module.load_voice_check(database))
        qtbot.waitUntil(lambda text=text, dialog=dialog: text in dialog.message.text())
        dialog.accept()


def test_listening_pauses_while_a_voice_is_added(page, monkeypatch):
    engine, order = page.voices._engine, []
    monkeypatch.setattr(type(engine), "is_running", property(lambda _: True))
    monkeypatch.setattr(engine, "stop", lambda **_: order.append("stop"))
    monkeypatch.setattr(engine, "start", lambda _: order.append("start"))
    monkeypatch.setattr(AddVoiceDialog, "exec", lambda _: order.append("dialog"))
    page.voices._add()
    assert order == ["stop", "dialog", "start"]


# --- Terminal -------------------------------------------------------------------------------


def test_voices_in_the_terminal(run, microphone):
    assert "No saved voices yet" in run("voice", "list")[1]
    assert "Add a voice first" in run("config", "set", "recognition.mode", "voice")[2]
    microphone.heard = Speech(len(SENTENCES))
    code, output, _ = run("voice", "add", "Clent")
    assert (code, output.count("Good."), "Saved Clent" in output) == (0, len(SENTENCES), True)
    assert run("config", "set", "recognition.mode", "voice")[0] == 0
    assert run("voice", "list")[1] == "* Clent\n"
    assert run("voice", "off", "clent")[0] == 0
    assert run("voice", "list")[1] == "  Clent\n"
    assert run("voice", "on", "Clent")[0] == 0
    assert run("voice", "delete", "Clent")[0] == 0


@pytest.mark.parametrize(
    ("mode", "hint"), [("general", "Say “Ana, next slide”."), ("voice", "Say a command.")]
)
def test_the_terminal_says_whether_the_name_is_needed(run, database, monkeypatch, mode, hint):
    save(database, "Clent", CLENT)
    database.set("recognition.mode", mode)
    assistant = contextlib.nullcontext(SimpleNamespace())
    monkeypatch.setattr(runtime, "build_assistant", lambda *_, **__: assistant)
    monkeypatch.setattr(runtime, "listen", lambda *_: None)
    assert f"Listening. {hint}" in run("run")[1]


def test_mistakes_with_voices_are_explained_before_reading_aloud(run, microphone):
    for arguments, problem in (
        (("voice", "add", " "), "needs a name"),
        (("voice", "delete", "Nobody"), "No saved voice"),
        (("voice", "test"), "no saved voice is switched on"),
        (("setup", "nonsense"), "Unknown part"),
    ):
        code, output, errors = run(*arguments)
        assert (code, output) == (1, "")
        assert problem in errors


def test_the_terminal_reports_a_lost_microphone(run, microphone):
    microphone.heard.is_active = False
    code, _, errors = run("voice", "add", "Clent")
    assert (code, errors) == (1, "Error: The microphone was disconnected.\n")
