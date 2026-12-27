import hashlib
import os
import queue
import shutil
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from voiceassist import cli
from voiceassist.actions.abilities import Abilities
from voiceassist.actions.computer import Computer
from voiceassist.actions.desktop import Window
from voiceassist.actions.errors import ActionError
from voiceassist.actions.files import FILES, NumberedFile
from voiceassist.actions.library import Library
from voiceassist.audio.recorder import FRAME
from voiceassist.core.assistant import Assistant
from voiceassist.core.commands import load_commands
from voiceassist.core.matcher import Matcher
from voiceassist.models import missing_models
from voiceassist.paths import PROJECT_ROOT
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Shelf

MODELS = PROJECT_ROOT / "data" / "models"
COMMANDS = Path(__file__).with_name("commands.json")


def pytest_collection_modifyitems(items):
    for marker in ("models", "recognition", "gpu", "language"):
        extra = "" if marker == "models" else marker
        if not missing_models(MODELS, extra):
            continue
        skip = pytest.mark.skip(reason=f"run: python -m voiceassist setup {extra}")
        for item in items:
            if marker in item.keywords:
                item.add_marker(skip)


@pytest.fixture(autouse=True)
def no_real_screen(request, monkeypatch):
    """No test may press keys or move windows on the screen of whoever runs it. Those with the
    marks "impress" and "screen" need one, and only start on a virtual one."""
    if not {"impress", "screen"} & set(request.keywords):
        monkeypatch.delenv("DISPLAY", raising=False)
        monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)


def word_vectors(sentences):
    """Stand-in for MiniLM: sentences that share words point in similar directions."""
    rows = []
    for sentence in sentences:
        row = np.zeros(256)
        for word in sentence.split():
            row[hashlib.sha256(word.encode()).digest()[0]] += 1
        rows.append(row / (np.linalg.norm(row) or 1))
    return np.array(rows)


class FakeRunner:
    """Writes down what it is asked to do."""

    is_timer_running = is_ringing = is_writing = False

    def __init__(self):
        self.abilities = Abilities()
        self.ran = []
        self.error = None
        self.mode = None
        self.is_closed = False

    def run(self, command, value=None):
        if self.error:
            raise self.error
        self.ran.append(command.action if value is None else (command.action, value))
        return ""

    def end_mode(self):
        self.mode = None
        return ""

    def reminder(self):
        return ""

    def stop_ringing(self):
        self.is_ringing = False

    def reload(self):
        pass

    def close(self):
        self.is_closed = True


class FakeDesktop:
    """Stands in for the screen. `open` are the windows, the front one first.

    `behind` are the titles of the other tabs of a window, and `asking` the windows that ask
    whether to save instead of closing. Both go by the number of the window.
    """

    def __init__(self, *windows):
        self.open, self.done, self.now = list(windows), [], 0
        self.behind, self.asking = {}, set()

    def windows(self):
        return list(self.open)

    def close(self, window):
        self.done.append(("close", window))
        if window.id not in self.asking:
            self.open = [w for w in self.open if w.id != window.id]

    def press(self, keys):
        self.done.append(("press", keys))
        if keys == "ctrl+w" and self.open and self.open[0].id not in self.asking:
            front = self.open.pop(0)
            if titles := self.behind.get(front.id):
                self.open.insert(0, replace(front, title=titles.pop(0)))

    def current(self):
        if not self.open:
            raise ActionError("No window is open.")
        return self.open[0]

    def focus(self, window=None):
        window = window or self.current()
        self.open.sort(key=lambda w: w is not window)
        return window

    def workspace(self):
        return self.now

    def workspaces(self):
        return 4

    def __getattr__(self, name):
        return lambda *values: self.done.append((name, *values))


def make_computer(
    database,
    desktop,
    show_slides=print,
    new_document=print,
    show=print,
    abilities=None,
    office_text=str,
    office=None,
):
    abilities = abilities or Abilities()
    parts = show_slides, new_document, office_text, office, show, abilities
    return Computer(database, desktop, *parts)


def window(kind, title="", number=1):
    return Window(number, kind, title, 1, 0, False, (0, 0, 800, 600))


class FakeSpeaker:
    def __init__(self):
        self.said = []

    def say(self, text, _speed, _volume):
        self.said.append(text)

    def hush(self):
        pass


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


class FakeMicrophone:
    is_active = True
    level = 0.0

    def __init__(self, frames=()):
        self.frames = queue.Queue()
        for frame in frames:
            self.frames.put(frame)

    def clear(self):
        while not self.frames.empty():
            self.frames.get_nowait()


def frames(*parts):
    return [np.full(FRAME, level, np.float32) for level, count in parts for _ in range(count)]


def first_sample(frames):
    return frames[:, 0]


@pytest.fixture
def data(tmp_path, monkeypatch) -> Path:
    """Private folders, so tests never touch the user's commands, history or desktop."""
    shutil.copy(COMMANDS, tmp_path / "commands.json")
    monkeypatch.setenv("VOICEASSIST_DATA", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))  # what starts at login
    monkeypatch.setenv("VOICEASSIST_MODELS", str(MODELS))
    return tmp_path


@pytest.fixture
def database(data):
    database = Database(data / "voiceassist.db")
    yield database
    database.close()


@pytest.fixture
def commands(data):
    """The user's own commands."""
    return load_commands(data / "commands.json")


@pytest.fixture
def files(database, tmp_path):
    """What is on the Files page: a presentation, a document, a folder and a website."""
    folder = tmp_path / "private"
    (folder / "grades 7B").mkdir(parents=True)
    for name in ("secret plans.pptx", "letter to the principal.odt"):
        (folder / name).touch()
    places = [*sorted(map(str, folder.iterdir()), reverse=True), "https://example.org/private"]
    shelf = Shelf(database, FILES, NumberedFile)
    for place in places:
        shelf.add(NumberedFile(place))
    return shelf


@pytest.fixture
def make_assistant(database, commands):
    def make(embed=word_vectors, **extra):
        events, clock = [], Clock()
        runner, speaker = FakeRunner(), FakeSpeaker()
        matcher = Matcher(embed, 0.72, 0.60)
        assistant = Assistant(
            database,
            commands,
            matcher,
            runner,
            speaker,
            on_event=events.append,
            clock=clock,
            **extra,
        )
        assistant.test = type(
            "Parts", (), {"events": events, "clock": clock, "runner": runner, "speaker": speaker}
        )
        return assistant

    return make


@pytest.fixture
def menu(tmp_path, monkeypatch):
    """A private apps menu. Returns a function that adds an app to it, and its program."""
    folder, programs = tmp_path / "menu" / "applications", tmp_path / "programs"
    folder.mkdir(parents=True)
    programs.mkdir()
    monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "menu"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "nothing"))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "XFCE")

    def add(name, extra="", **values):
        entry = {"Type": "Application", "Name": name.title(), "Exec": name, **values}
        lines = [f"{key}={value}" for key, value in entry.items()]
        path = folder / f"{name}.desktop"
        path.write_text("\n".join(["[Desktop Entry]", *lines, extra]), encoding="utf-8")
        program = programs / entry["Exec"].split()[0]
        program.touch(mode=0o755)

    return add


@pytest.fixture
def library(database, menu):
    menu("calculator", Exec="gnome-calculator %U")
    menu("chrome", Name="Google Chrome", GenericName="Web Browser")
    return Library(database)


@pytest.fixture(scope="session")
def embedder():
    from voiceassist.core.embedder import Embedder

    return Embedder(MODELS / "minilm")


@pytest.fixture
def run(data, monkeypatch, capsys):
    """Run a command line the way a terminal would. Returns (exit code, output, errors)."""

    def run(*arguments):
        monkeypatch.setattr(sys, "argv", ["voiceassist", *arguments])
        code = 0
        try:
            cli.main()
        except SystemExit as error:
            code = error.code or 0
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run
