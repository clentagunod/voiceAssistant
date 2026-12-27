"""What each action does, what it answers, and what happens when it cannot be done."""

import os
import threading
import time

import pytest

from voiceassist.actions import impress as impress_module
from voiceassist.actions import runner as runner_module
from voiceassist.actions import sound
from voiceassist.actions.apps import App
from voiceassist.actions.errors import ActionError
from voiceassist.actions.impress import ImpressController, ImpressError, _within
from voiceassist.actions.office import office_commands
from voiceassist.actions.runner import ActionRunner
from voiceassist.actions.timer import Timer
from voiceassist.core.assistant import Notice
from voiceassist.core.commands import Command

FIREFOX = App("firefox", "Firefox", ("firefox",))


class FakeImpress:
    """Writes down what it is asked to do."""

    def __init__(self):
        self.done = []

    def __getattr__(self, name):
        def call(*values):
            self.done.append((name, *values))
            return 4 if name == "skip" else None  # the number of the slide it shows

        return call


@pytest.fixture
def impress():
    return FakeImpress()


@pytest.fixture
def run_action(impress, database, monkeypatch):
    """Run one action. Returns what it says."""
    monkeypatch.setattr(runner_module, "installed_apps", lambda: {"firefox": FIREFOX})
    runner = ActionRunner(database, impress, lambda app: app in run_action.allowed)

    def run_action(action, target="", value=None):
        return runner.run(Command(["x"], action, target), value)

    run_action.allowed, run_action.runner = set(), runner
    return run_action


def test_slides(run_action, impress):
    assert run_action("presentation.goto", value=5) == "Slide 5."
    assert run_action("presentation.goto", "3") == "Slide 3."  # fixed in the command
    assert run_action("presentation.skip", value=2) == "Slide 4."
    assert run_action("presentation.back", value=2) == "Slide 4."
    assert run_action("presentation.blank") == run_action("presentation.resume") == ""
    assert impress.done == [
        ("go_to", 5),
        ("go_to", 3),
        ("skip", 2),
        ("skip", -2),
        ("blank",),
        ("resume",),
    ]


def test_libreoffice_gets_the_command_and_the_number(run_action, impress):
    size = "FontHeight?FontHeight.Height:float={number}"
    assert run_action("office.run", size, 24) == ""
    assert impress.done == [("do", office_commands()[size], 24)]


# --- Timer and clock ------------------------------------------------------------------------


def test_timer(run_action):
    with pytest.raises(ActionError, match="No timer is running"):
        run_action("timer.left")
    with pytest.raises(ActionError, match="No timer is running"):
        run_action("timer.cancel")
    assert run_action("timer.start", value=90) == "The timer is set for 1 minute and 30 seconds."
    assert run_action("timer.left") == "1 minute and 30 seconds left."
    assert run_action.runner.is_timer_running
    assert run_action("timer.cancel") == "The timer is off."
    assert not run_action.runner.is_timer_running
    assert run_action("timer.start", "5 minutes") == "The timer is set for 5 minutes."


def test_the_timer_rings_once():
    now = [100.0]
    timer = Timer(lambda: now[0])
    timer.start(60)
    now[0] = 159.5
    assert (timer.left, timer.is_up()) == (1, False)
    now[0] = 160
    assert timer.is_up()
    assert (timer.is_up(), timer.left) == (False, None)


def test_stopping_with_a_timer_says_so(make_assistant):
    assistant = make_assistant()
    assistant.test.runner.is_timer_running = True
    assistant.stop()
    assistant.run(None, None)
    messages = [e.message for e in assistant.test.events if isinstance(e, Notice)]
    assert messages == ["The timer stopped too. It only runs while I'm on."]


def test_clock(run_action):
    assert run_action("clock.time").startswith("It is ")
    assert run_action("clock.time").endswith((" AM.", " PM."))
    assert run_action("clock.date").startswith("Today is ")


# --- Sound ----------------------------------------------------------------------------------


@pytest.fixture
def speakers(monkeypatch):
    """Speakers that only exist here. Their volume is speakers["volume"]."""
    state = {"volume": 95, "asked": []}

    def pactl(program, command, device, *values):
        assert (program, device) == ("pactl", "@DEFAULT_SINK@")
        state["asked"].append((command, *values))
        volume = state["volume"]
        if volume is None:
            return None
        return f"Volume: front-left: 62259 / {volume}% / -1.34 dB, front-right: 0 / {volume}%"

    monkeypatch.setattr(sound, "run_tool", pactl)
    return state


@pytest.mark.parametrize(
    ("action", "value", "before", "answer", "asked"),
    [
        ("sound.up", None, 40, "Volume 50 percent.", ("set-sink-volume", "50%")),
        ("sound.up", None, 95, "Volume 100 percent.", ("set-sink-volume", "100%")),
        ("sound.down", None, 5, "Volume 0 percent.", ("set-sink-volume", "0%")),
        ("sound.set", 40, 95, "Volume 40 percent.", ("set-sink-volume", "40%")),
        ("sound.set", 4000, 95, "Volume 100 percent.", ("set-sink-volume", "100%")),
        ("sound.mute", None, 95, "", ("set-sink-mute", "1")),
        ("sound.unmute", None, 95, "", ("set-sink-mute", "0")),
    ],
)
def test_volume(run_action, speakers, action, value, before, answer, asked):
    speakers["volume"] = before
    assert run_action(action, value=value) == answer
    assert speakers["asked"][-1] == asked


def test_a_missing_sound_system_is_explained(run_action, speakers):
    speakers["volume"] = None
    with pytest.raises(ActionError, match="couldn't reach the sound system"):
        run_action("sound.up")


# --- Apps -----------------------------------------------------------------------------------


def test_an_app_opens_only_if_the_user_allowed_it(run_action, monkeypatch):
    opened = []
    monkeypatch.setattr(runner_module, "open_app", opened.append)
    with pytest.raises(ActionError, match="I may not open Firefox yet. Allow it on the Apps"):
        run_action("app.open", "firefox")
    assert opened == []
    run_action.allowed.add("firefox")
    assert run_action("app.open", "firefox") == "Opening Firefox."
    assert opened == [FIREFOX]


def test_apps_that_cannot_open_are_explained(run_action, monkeypatch):
    def fail(_app):
        raise OSError("no such file")

    monkeypatch.setattr(runner_module, "open_app", fail)
    run_action.allowed.update({"firefox", "gone"})
    with pytest.raises(ActionError, match="isn't installed"):
        run_action("app.open", "gone")
    with pytest.raises(ActionError, match="couldn't open Firefox"):
        run_action("app.open", "firefox")


@pytest.mark.parametrize("works_at", [1, 3, 99])
def test_libreoffice_is_started_again_if_it_ends_at_once(monkeypatch, tmp_path, works_at):
    starts, program = tmp_path / "starts", tmp_path / "soffice"
    starts.touch()
    program.write_text(f"#!/bin/sh\necho start >> '{starts}'\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(impress_module, "_START_SECONDS", 2)
    monkeypatch.setattr(impress_module, "_HANDOVER_SECONDS", 0.2)
    controller = ImpressController()

    def count():
        return len(starts.read_text().split())

    monkeypatch.setattr(controller, "_connect", lambda: "desktop" if count() >= works_at else None)
    if works_at < 99:
        assert controller._desktop(start=True) == "desktop"
        assert count() == works_at
    else:
        with pytest.raises(ImpressError, match="didn't respond"):
            controller._desktop(start=True)


def test_a_call_to_libreoffice_that_never_returns_is_given_up():
    answer, done = threading.Event(), []

    @_within(0.2)
    def call(what):
        if what == "fail":
            raise ImpressError("This is the last slide.")
        if what == "hang":
            answer.wait(5)
        done.append(what)
        return what

    assert call("work") == "work"
    with pytest.raises(ImpressError, match="last slide"):
        call("fail")
    for what in ("hang", "wait"):  # The second one doesn't get its turn.
        with pytest.raises(ImpressError, match="isn't answering"):
            call(what)
    answer.set()
    assert call("again") == "again"
    assert done == ["work", "hang", "again"]  # What waited too long isn't done later.


def test_calls_to_libreoffice_take_turns():
    at_once, most = [], []

    @_within(5)
    def call():
        at_once.append(1)
        time.sleep(0.02)
        most.append(len(at_once))
        at_once.pop()

    threads = [threading.Thread(target=call) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert most == [1] * 5
