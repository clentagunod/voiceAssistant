from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt

from voiceassist import runtime
from voiceassist.core.assistant import Heard, Outcome, Preview, Problem, State
from voiceassist.core.commands import load_commands
from voiceassist.core.settings import get_setting
from voiceassist.storage.database import Database
from voiceassist.ui.app import MainWindow
from voiceassist.ui.commands import CommandDialog
from voiceassist.ui.floating import DIAMETER
from voiceassist.ui.orb import Mood
from voiceassist.ui.theme import STYLE


@pytest.fixture
def window(qtbot, database):
    window = MainWindow(database)
    window.setStyleSheet(STYLE)
    qtbot.addWidget(window)
    window.show()
    return window


@pytest.fixture
def running(window, qtbot, monkeypatch, make_assistant):
    """A window whose assistant really runs, but on typed text instead of a microphone."""
    made = []

    def build(_database, on_event, **_):
        assistant = make_assistant()
        assistant._emit = on_event
        made.append(assistant)
        return assistant

    def listen(assistant, _database):
        assistant._set_state(State.WAITING)
        while not assistant._stop.wait(0.01):
            assistant._run_requests()

    monkeypatch.setattr(runtime, "build_assistant", build)
    monkeypatch.setattr(runtime, "listen", listen)
    monkeypatch.setattr("voiceassist.ui.home.missing_for_start", lambda _: [])
    window._database.set("window.talk_bar", True)
    window.home.refresh()
    qtbot.mouseClick(window.home.orb, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: window.home.headline.text() == "Listening…")
    yield window, made[0]
    window.engine.stop(wait_seconds=3)


def type_command(window, qtbot, text):
    window.home.typed.setText(text)
    qtbot.keyClick(window.home.typed, Qt.Key.Key_Return)


def test_typed_command_runs_and_shows_the_reply(running, qtbot):
    window, assistant = running
    type_command(window, qtbot, "next slide")
    qtbot.waitUntil(lambda: window.home.detail.text() == "Ana: Next slide.")
    assert assistant.test.runner.ran == ["presentation.next"]


def test_clicking_the_circle_stops(running, qtbot):
    window, _ = running
    qtbot.mouseClick(window.home.orb, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: window.home.headline.text() == "Not listening")
    assert window.engine.mood is Mood.OFF
    assert not window.home.typed.isEnabled()


def test_talk_and_the_command_field_are_off_until_they_are_ticked(running, qtbot, monkeypatch):
    window, _ = running
    home, tick = window.home, window.settings.fields["window.talk_bar"]
    pressed = []
    monkeypatch.setattr(window.engine._assistant, "press_talk", lambda: pressed.append(1))

    def save(ticked, mode="name"):
        tick.setChecked(ticked)
        window.settings.fields["assistant.mode"].choose(mode)
        window.settings.save()
        window.sidebar.setCurrentRow(1)
        window.sidebar.setCurrentRow(0)
        window.activateWindow()
        qtbot.waitActive(window).__exit__(None, None, None)
        qtbot.keyClick(window, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
        qtbot.wait(200)  # A button that is pressed by its keys only clicks after 0.1 s.
        seen, count = (home.talk.isVisible(), home.typed.isVisible()), len(pressed)
        pressed.clear()
        return seen, count

    assert get_setting("window.talk_bar").default is False
    assert save(True) == ((True, True), 1)
    assert save(False) == ((False, False), 0)  # Ctrl+Space is off as well.
    # It only listens after Talk, so without that button nobody could give a command.
    assert save(False, mode="button") == ((True, False), 1)


def add_phrase(window, qtbot, monkeypatch, row, phrase):
    """Use the real edit dialog, as a person would."""

    def fill_in(dialog):
        dialog.phrases.appendPlainText(phrase)
        dialog._try_to_save()
        return dialog.result()

    monkeypatch.setattr(CommandDialog, "exec", fill_in)
    window.sidebar.setCurrentRow(1)
    window.commands.table.selectRow(row)
    qtbot.mouseClick(window.commands.edit, Qt.MouseButton.LeftButton)


def test_added_phrase_works_at_once_and_survives_restart(running, qtbot, monkeypatch, data):
    window, assistant = running
    add_phrase(window, qtbot, monkeypatch, 1, "abracadabra")
    type_command(window, qtbot, "abracadabra")
    qtbot.waitUntil(lambda: assistant.test.runner.ran == ["presentation.next"])
    assert "abracadabra" in load_commands(data / "commands.json")[1].phrases


def test_dialog_explains_a_duplicate_phrase(window, qtbot, commands):
    dialog = CommandDialog(window, commands, 1)
    qtbot.addWidget(dialog)
    dialog.phrases.appendPlainText("go back")
    dialog._try_to_save()
    assert "“go back” is used by commands" in dialog.problem.text()
    assert "go back" not in commands[1].phrases


def test_broken_commands_are_explained_not_fatal(window, data):
    (data / "commands.json").write_text("{oops")
    for row in range(window.sidebar.count()):
        window.sidebar.setCurrentRow(row)
    window.sidebar.setCurrentRow(0)
    assert "line 1" in window.home.commands_problem.text()
    window.sidebar.setCurrentRow(1)
    assert "line 1" in window.commands.problem.text()
    assert not window.commands.add.isEnabled()
    assert not window.commands.add_command()


def test_settings_are_saved_for_the_next_start(window, data):
    window.settings.fields["assistant.name"].setText("Maria")
    window.settings.fields["voice.speed"].setValue(1.2)
    window.settings.save()
    again = Database(data / "voiceassist.db")
    assert (again.get("assistant.name"), again.get("voice.speed")) == ("Maria", 1.2)
    again.close()


def test_invalid_settings_are_explained(window, database):
    window.settings.fields["matcher.ask_score"].setValue(0.99)
    window.settings.save()
    assert window.settings.message.text().startswith("Not saved")
    assert database.get("matcher.ask_score") == 0.60


def test_wishes_for_answers_have_a_limit_while_typing(window, database):
    window.settings.fields["answers.instructions"].insert("Be kind. " * 50)
    window.settings.save()
    assert window.settings.message.text() == "Settings saved."
    assert len(database.get("answers.instructions")) in (299, 300)


def test_qwen_context_is_saved_across_lines_and_can_be_cleared(window, data, database, monkeypatch):
    page = window.settings
    calls = []
    monkeypatch.setattr(page, "_on_change", lambda starts_again=False: calls.append(starts_again))
    field = page.fields["answers.context"]
    assert field.accessibleName() == "Context for Qwen" and not field.toPlainText()
    context = "You help me control my computer.\n\nCall me Coach."
    field.setPlainText(context)
    assert page.save()
    again = Database(data / "voiceassist.db")
    assert again.get("answers.context") == context
    again.close()
    field.clear()
    page.refresh()
    assert field.toPlainText() == context
    page._show_defaults()
    assert not field.toPlainText() and page.save()
    assert database.get("answers.context") == "" and calls == [False, False]


def test_long_qwen_context_is_explained_without_losing_the_edit(window, database):
    page = window.settings
    field = page.fields["answers.context"]
    longest = get_setting("answers.context").longest
    field.setPlainText("a" * longest)
    assert page.save()
    field.setPlainText("b" * (longest + 1))
    assert not page.save()
    assert str(longest) in page.message.text()
    assert field.toPlainText() == "b" * (longest + 1)
    assert database.get("answers.context") == "a" * longest


def test_missing_models_offer_the_download(window, monkeypatch):
    waiting = [SimpleNamespace(size=75_000_000), SimpleNamespace(size=3_000_000)]
    monkeypatch.setattr("voiceassist.ui.home.missing_for_start", lambda _: waiting)
    window.home.refresh()
    assert window.home.download.isVisible()
    assert window.home.download.text() == "Download voice models (78 MB)"
    assert not window.home.orb.isVisible()


# --- The circles and the live text --------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "mood"),
    [
        (State.WAITING, Mood.LISTENING),
        (State.ATTENTIVE, Mood.HEARING),
        (State.HEARING, Mood.HEARING),
        (State.THINKING, Mood.WORKING),
        (State.SPEAKING, Mood.SPEAKING),
        (State.STOPPED, Mood.OFF),
    ],
)
def test_both_circles_show_every_state(window, state, mood):
    window.engine.event.emit(state)
    assert window.home.orb.mood is mood
    assert window.circle.mood is mood


def test_a_problem_stays_visible_after_it_stops_listening(window):
    window.engine.event.emit(State.WAITING)
    window.engine.event.emit(Problem("The microphone was disconnected."))
    window.engine.event.emit(State.STOPPED)
    assert window.circle.mood is window.home.orb.mood is Mood.PROBLEM
    assert window.home.problem.text() == "The microphone was disconnected."


def test_moods_look_different_without_colour():
    looks = [(mood.value.symbol, mood.value.moves, mood.value.label) for mood in Mood]
    assert len(set(looks)) == len(Mood)
    assert len({mood.value.color for mood in Mood}) == len(Mood)


def test_text_follows_what_is_said_and_then_returns(running, qtbot, monkeypatch):
    window, _ = running
    monkeypatch.setattr("voiceassist.ui.home._KEEP_REPLY_MS", 150)
    send, home = window.engine.event.emit, window.home
    send(State.HEARING)
    assert home.headline.text() == "Listening…"
    send(Preview("Ana, next"))
    assert home.headline.text() == "Ana, next"
    send(State.THINKING)
    assert home.headline.text() == "Ana, next"
    send(Heard("Ana, next slide.", addressed=True))
    send(Outcome("done", "Next slide."))
    send(State.WAITING)
    assert (home.headline.text(), home.detail.text()) == ("Ana, next slide.", "Ana: Next slide.")
    qtbot.waitUntil(lambda: home.headline.text() == "Listening…")


def test_question_stays_on_screen_while_waiting_for_the_answer(running, qtbot, monkeypatch):
    window, _ = running
    monkeypatch.setattr("voiceassist.ui.home._KEEP_REPLY_MS", 10)
    window.engine.event.emit(Outcome("asked", "Did you mean: next slide?"))
    window.engine.event.emit(State.ATTENTIVE)
    qtbot.wait(100)
    assert window.home.detail.text() == "Ana: Did you mean: next slide?"


def test_long_sentences_keep_their_newest_words(window):
    window.engine.event.emit(Preview("word " * 60 + "ending"))
    text = window.home.headline.text()
    assert text.startswith("…") and text.endswith("ending") and len(text) <= 111


# --- Shrinking to the small circle ---------------------------------------------------------


def test_shrink_keeps_working_and_click_restores(running, qtbot):
    window, assistant = running
    qtbot.mouseClick(window.home.shrink, Qt.MouseButton.LeftButton)
    assert window.circle.isVisible() and not window.isVisible()
    window.engine.submit_text("next slide")
    qtbot.waitUntil(lambda: assistant.test.runner.ran == ["presentation.next"])
    qtbot.mouseClick(window.circle, Qt.MouseButton.LeftButton)
    assert window.isVisible() and not window.circle.isVisible()
    assert window.engine.is_running


def drag(qtbot, circle, by):
    middle = QPoint(DIAMETER // 2, DIAMETER // 2)
    qtbot.mousePress(circle, Qt.MouseButton.LeftButton, pos=middle)
    qtbot.mouseMove(circle, middle + by)
    qtbot.mouseRelease(circle, Qt.MouseButton.LeftButton, pos=middle)


def test_drag_moves_without_opening_and_is_remembered(window, qtbot, database):
    window.shrink()
    window.circle.move(300, 300)
    drag(qtbot, window.circle, QPoint(-120, -80))
    assert window.circle.pos() == QPoint(180, 220)
    assert window.circle.isVisible() and not window.isVisible()
    again = MainWindow(database)
    qtbot.addWidget(again)
    again.shrink()
    assert again.circle.pos() == QPoint(180, 220)
    again.circle.hide()


@pytest.mark.parametrize("saved", ["", "junk", "1,2,3", "99999,99999", "9" * 40 + ",1"])
def test_unusable_position_falls_back_to_a_visible_corner(window, saved):
    window.circle.place(saved)
    assert window.screen().geometry().contains(window.circle.geometry())


def test_circle_near_the_edge_is_pulled_fully_on_screen(window):
    window.circle.place("-40,-40")
    assert window.circle.pos() == QPoint(0, 0)


def test_circle_menu(window):
    def texts():
        return [a.text() for a in window.circle.build_menu().actions() if a.text()]

    assert texts() == ["Show window", "Start listening", "Quit"]
    window.engine.event.emit(State.WAITING)
    assert texts() == ["Show window", "Stop listening", "Turn off completely", "Quit"]
    window.engine.event.emit(State.ASLEEP)
    assert texts() == ["Show window", "Start listening", "Turn off completely", "Quit"]


def test_quit_from_the_circle_closes_everything(running, qtbot):
    window, _ = running
    window.shrink()
    with qtbot.waitSignal(window.closed):
        window.circle.quit_requested.emit()
    assert window.engine.has_stopped
    assert not window.circle.isVisible()


def test_live_words_only_while_home_is_visible(running, database):
    window, assistant = running
    assert assistant.live_words is True
    window.sidebar.setCurrentRow(1)
    assert assistant.live_words is False
    window.sidebar.setCurrentRow(0)
    window.shrink()
    assert assistant.live_words is False
    window.restore()
    assert assistant.live_words is True
    database.set("window.live_words", False)
    window._apply_changes()
    assert assistant.live_words is False


def test_animation_stops_when_nothing_moves_or_is_hidden(window, qtbot):
    orb = window.home.orb
    window.engine.event.emit(State.WAITING)
    assert orb.is_animating
    window.shrink()
    assert not orb.is_animating and window.circle.is_animating
    window.restore()
    assert not window.circle.is_animating
    window.engine.event.emit(State.STOPPED)
    qtbot.waitUntil(lambda: not orb.is_animating)


def test_qwen_replies_are_independent_of_free_wording(window, database, monkeypatch):
    calls = []
    page = window.settings
    monkeypatch.setattr(page, "_on_change", lambda starts_again=False: calls.append(starts_again))
    assert not page.fields["replies.enabled"].isChecked()
    assert page.fields["replies.model"].currentData() == "Qwen3.5-0.8B"
    page.fields["replies.enabled"].setChecked(True)
    page.fields["replies.model"].choose("Qwen3.5-2B")
    page.fields["replies.temperature"].setValue(0.3)
    page.fields["replies.instructions"].setText("Call me Coach.")
    assert "Qwen3.5 2B" in page.replies.message.text()
    assert page.save()
    assert database.get("replies.enabled") and not database.get("language.enabled")
    assert database.get("replies.model") == "Qwen3.5-2B"
    assert database.get("replies.instructions") == "Call me Coach."
    assert database.get("replies.temperature") == 0.3
    page.fields["replies.instructions"].setText("Speak plainly.")
    assert page.save()
    assert calls == [True, False]
