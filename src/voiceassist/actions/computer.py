"""Carries out what is on the list in computer_commands.tsv.

A target such as "files about {number}" begins with a verb. It decides who does it.
"""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from voiceassist.actions import machine
from voiceassist.actions.abilities import Abilities
from voiceassist.actions.answers import Answers
from voiceassist.actions.apps import OWN_APPS, App, OwnApp, installed_apps
from voiceassist.actions.briefing import briefing
from voiceassist.actions.classroom import TEAMS, Classroom, Scoreboard, Team
from voiceassist.actions.desktop import Desktop
from voiceassist.actions.display import Show
from voiceassist.actions.errors import ActionError
from voiceassist.actions.files import FILES, Files, NumberedFile
from voiceassist.actions.finder import FOUND, Finder
from voiceassist.actions.keyboard import TEXTS, Dictation, SavedText, Spelling, Typist, keys_in
from voiceassist.actions.lesson_notes import LessonNotes
from voiceassist.actions.logins import LOGINS, Login, Logins
from voiceassist.actions.media import media
from voiceassist.actions.modes import Mode
from voiceassist.actions.notes import NOTES, Note, Notes
from voiceassist.actions.open_files import Office, OpenFiles
from voiceassist.actions.reader import Reader, TextFinder
from voiceassist.actions.recording import ScreenRecorder
from voiceassist.actions.reminders import REMINDERS, Reminder, Reminders
from voiceassist.actions.routines import ROUTINES, Routine, Routines
from voiceassist.actions.screen import Screen
from voiceassist.actions.tidy import TIDIED, Tidier, Tidying
from voiceassist.actions.web import Web
from voiceassist.actions.windows import Windows, own_app
from voiceassist.core.numbers import NUMBER, Value, find_answer, slot_of
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Shelf

_NO_MODE = "Say “start dictation” or “start spelling” first."


class Computer:
    def __init__(
        self,
        database: Database,
        desktop: Desktop,
        show_slides: Callable[[Path], None],
        new_document: Callable[[str], None],
        office_text: Callable[[], str],
        office: Office,
        show: Show,
        abilities: Abilities,
    ) -> None:
        def may_click() -> bool:
            return database.get("clicking.enabled")

        self.mode: Mode | None = None
        self._desktop = desktop
        self._windows = windows = Windows(desktop)
        self._web = web = Web(desktop, windows, may_click)
        self.files = files = Files(Shelf(database, FILES, NumberedFile), show_slides, web.open)
        self._open_files = open_files = OpenFiles(files, desktop, windows, web, office)
        self._own_apps = Shelf(database, OWN_APPS, OwnApp)
        finder = Finder(files, Shelf(database, FOUND, NumberedFile))
        self.tidier = Tidier(
            Shelf(database, TIDIED, Tidying),
            lambda: machine.known_folder("DOWNLOAD"),
            files.places,
        )
        self._screen = screen = Screen(desktop, windows, show, may_click)
        self._typist = typist = Typist(desktop, Shelf(database, TEXTS, SavedText))
        logins = Logins(Shelf(database, LOGINS, Login), desktop, screen)
        self.reminders = reminders = Reminders(Shelf(database, REMINDERS, Reminder))
        self._notes = notes = Notes(Shelf(database, NOTES, Note))
        # They are looked up when they are needed, because the assistant fills them in later.
        routines = Routines(
            Shelf(database, ROUTINES, Routine), lambda step: abilities.carry_out(step)
        )
        answers = Answers(lambda *task: abilities.think(*task), lambda: abilities.will_think())
        self.lesson = LessonNotes(
            lambda *task: abilities.think(*task),
            lambda: database.get("recognition.mode") == "voice",
        )
        self.recorder = ScreenRecorder(
            lambda: _microphone(database), lambda message: abilities.notify(message)
        )
        self._texts = TextFinder(desktop, office_text, may_click)
        self._reader = Reader(abilities)
        # What follows the verb, and what was said for {number}, {duration} or {text}.
        self._verbs: dict[str, Callable[[str, Value | None], str | None]] = {
            "files": lambda what, number: files.about(number) if what == "about" else files.count(),
            "file": open_files.do,
            "find": lambda _, text: finder.find(str(text)),
            "found": finder.do,
            "tidy": lambda what, _: self.tidier.do(what),
            "new": lambda kind, _: new_document(kind),
            "search": web.search,
            "site": web.visit,
            "web": self._browse,
            "media": media,
            "window": lambda what, number: (
                windows.go_to_workspace(number, take_window=True)
                if what == "to"
                else windows.do(what)
            ),
            "app": self._change_app,
            "switch": lambda _, name: self._change_app("front", name),
            "quit": lambda _, name: self._change_app("close", name),
            "workspace": lambda what, number: (
                windows.turn_workspace(1 if what == "next" else -1)
                if what
                else windows.go_to_workspace(number)
            ),
            "scroll": lambda notches, _: desktop.scroll(int(notches)),
            "key": lambda keys, _: desktop.press(keys),
            "press": lambda _, said: self._press(said),
            "click": screen.do,
            "mouse": screen.move,
            "type": typist.type,
            "mode": lambda what, _: self._change_mode(what),
            "login": logins.fill_in,
            "remind": reminders.do,
            "note": notes.do,
            "class": Classroom(database, show).do,
            "score": Scoreboard(Shelf(database, TEAMS, Team), show).do,
            "routine": lambda number, _: routines.run(int(number)),
            "day": lambda _, __: self._brief(),
            "lesson": lambda _, __: self.lesson.open_last(),
            "answer": lambda _, question: answers.answer(question),
            "power": lambda how, _: machine.power(how),
            "light": machine.light,
            "energy": lambda mode, _: machine.energy(mode),
            "wifi": lambda what, _: machine.wifi(what),
            "bluetooth": lambda what, _: machine.bluetooth(what),
            "quiet": lambda what, _: machine.quiet(what),
            "screenshot": self._take_screenshot,
            "record": lambda what, _: self.recorder.do(what),
            "tell": lambda what, _: machine.tell(what),
            "folder": lambda name, _: machine.open_folder(name),
            "settings": lambda program, _: machine.open_settings(program),
        }

    def run(self, target: str, value: Value | None) -> str:
        verb, _, about = target.partition(" ")
        slot = slot_of(about)
        return self._verbs[verb](about.replace(slot, "").strip() if slot else about, value) or ""

    def _change_app(self, about: str, said: str | None) -> str:
        """ "close" and what somebody called it, or "close org.gnome.Calculator"."""
        what, _, app = about.partition(" ")
        if own := own_app(app or str(said), self._own_apps):
            if own.opens:
                file = NumberedFile(own.opens, own.program)
                return self._open_files.change(what, file, own.name)
            base = installed_apps().get(own.program)
            command = base.command if base else (own.program,)
            return self._windows.with_app(what, App(own.program, own.name, command))
        if said is not None:
            return self._windows.with_named(what, said)
        if known := installed_apps().get(app):
            return self._windows.with_app(what, known)
        raise ActionError("That app isn't installed on this computer.")

    def press_elsewhere(self, keys: str) -> bool:
        """Press these keys if the window in use is not LibreOffice, which has its own way."""
        try:
            is_elsewhere = not self._desktop.current().is_office
        except ActionError:
            return False
        if is_elsewhere:
            self._desktop.press(keys)
        return is_elsewhere

    def end_mode(self) -> str:
        self._screen.hide()
        mode, self.mode = self.mode, None
        return mode.end() if mode else ""

    def _change_mode(self, what: str) -> str:
        """Start or end one, or say something in it, such as "scratch that"."""
        if what in ("spelling", "dictation"):
            self.end_mode()
            self._desktop.current()  # There must be something to type into.
            self.mode = Spelling(self._typist) if what == "spelling" else Dictation(self._typist)
            return "Spell it." if what == "spelling" else "I'm typing."
        if what in ("reading", "reading-page"):
            self.end_mode()
            selected = self._texts.selected() if what == "reading" else ""
            self.mode = self._reader.begin(selected or self._texts.page())
            return ""
        if what == "reading-end":
            if self.mode is not self._reader:
                raise ActionError("I'm not reading.")
            return self.end_mode()
        if what == "reading-on":
            self.end_mode()
            self.mode = self._reader.go_on()
            return ""
        if what == "notes":
            if self.mode is self.lesson:
                raise ActionError("I'm already taking notes.")
            self.end_mode()
            self.mode = self.lesson.begin()
            return "I'm taking notes."
        if what == "notes-end":
            if self.mode is not self.lesson:
                raise ActionError("I'm not taking notes.")
            return self.end_mode()
        if what == "stop":
            if self.reminders.stop_ringing():
                return "The alarm is off."
            if not self.mode:
                raise ActionError("I'm not doing anything right now.")
            return self.end_mode()
        if self.mode:
            return self.mode.do(what)
        if what == "undo":
            return self._typist.do(what)
        raise ActionError(_NO_MODE)

    def _brief(self) -> str:
        to_do = [entry.value.text for entry in self._notes.open()]
        return briefing(datetime.now(), machine.battery(), self.reminders.today(), to_do)

    def _press(self, said: str) -> str:
        """ "Press control S" is about keys, and "press Sign in" about a button."""
        number = find_answer(NUMBER, said)
        if number is not None and self._screen.shows_numbers:
            return self._screen.do("left", number)
        if keys := keys_in(said):
            self._desktop.press(keys)
            return ""
        return self._screen.do("left", said)

    def _browse(self, what: str, value: Value | None) -> str | None:
        match what:
            case "open":
                return self._web.open()
            case "restart":
                return self._web.restart()
            case "tab":
                return self._web.go_to_tab(value)
            case "find":
                return self._web.find(value)
        return self._web.press(what)

    def _take_screenshot(self, part: str, _: Value | None) -> str:
        if part == "window":
            self._desktop.focus()  # not the assistant's own window
        return machine.screenshot(part)


def _microphone(database: Database) -> str:
    """The one that the assistant uses. Asked for late, because loading the sound system is slow."""
    from voiceassist.audio.devices import node_of

    return node_of(database.get("audio.microphone"))
