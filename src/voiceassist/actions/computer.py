"""Carries out what is on the list in computer_commands.tsv.

A target such as "files about {number}" begins with a verb. It decides who does it.
"""

import contextlib
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from voiceassist.actions import machine
from voiceassist.actions.abilities import Abilities
from voiceassist.actions.answers import Answers
from voiceassist.actions.apps import OWN_APPS, App, OwnApp, installed_apps
from voiceassist.actions.attendance import RollCall
from voiceassist.actions.briefing import briefing
from voiceassist.actions.captions import Captions
from voiceassist.actions.classroom import (
    TEAMS,
    Classes,
    ClassList,
    Classroom,
    Scoreboard,
    Team,
    noise_meter,
)
from voiceassist.actions.desktop import Desktop
from voiceassist.actions.display import Show
from voiceassist.actions.errors import ActionError, NeedsYes
from voiceassist.actions.files import FILES, Files, NumberedFile, desktop_open
from voiceassist.actions.finder import FOUND, Finder
from voiceassist.actions.keyboard import TEXTS, Dictation, SavedText, Spelling, Typist, keys_in
from voiceassist.actions.learning import Learning
from voiceassist.actions.lesson_notes import LessonNotes
from voiceassist.actions.logins import LOGINS, Login, Logins
from voiceassist.actions.media import media
from voiceassist.actions.modes import Mode
from voiceassist.actions.notes import NOTES, Note, Notes
from voiceassist.actions.open_files import Office, OpenFiles
from voiceassist.actions.quiz import Quizzes
from voiceassist.actions.reader import Reader, TextFinder
from voiceassist.actions.recording import ScreenRecorder
from voiceassist.actions.records import Records
from voiceassist.actions.reminders import REMINDERS, Reminder, Reminders
from voiceassist.actions.routines import ROUTINES, Routine, Routines, take_all
from voiceassist.actions.scores import ScoreEntry
from voiceassist.actions.screen import Screen
from voiceassist.actions.slides import Slides
from voiceassist.actions.tidy import TIDIED, Tidier, Tidying
from voiceassist.actions.timer import ClassTimer
from voiceassist.actions.timetable import Timetable
from voiceassist.actions.web import Web
from voiceassist.actions.windows import Windows, own_app
from voiceassist.core.numbers import NUMBER, Value, find_answer, slot_of
from voiceassist.core.settings import SettingError
from voiceassist.profiles import Profiles
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Shelf

_NO_MODE = "Say “start dictation” or “start spelling” first."
_LONG_ANSWER = 200  # letters, about 12 seconds
_PATIENCE = 15  # seconds that a question waits for the AI model: nothing else is heard meanwhile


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

        def may_speak() -> bool:
            return database.get("voice.enabled")

        self.mode: Mode | None = None
        self._may_speak = may_speak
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
        self._learning = Learning(database)
        self._abilities = abilities
        # They are looked up when they are needed, because the assistant fills them in later.
        routines = Routines(
            Shelf(database, ROUTINES, Routine), lambda step: abilities.carry_out(step)
        )
        self._answers = Answers(
            lambda *task: (
                abilities.answer(*task)
                if abilities.answer
                else abilities.think(*task, "", _PATIENCE)
            ),
            lambda: abilities.will_think(),
            database.get,
        )

        def knows_voices() -> bool:
            return database.get("recognition.mode") == "voice"

        self.lesson = LessonNotes(lambda *task: abilities.think(*task), knows_voices)
        self.captions = Captions(show, knows_voices)
        self.recorder = ScreenRecorder(
            lambda: _microphone(database), lambda message: abilities.notify(message)
        )
        self.timer = ClassTimer(show, lambda: 60 * database.get("timer.warning"))
        self._texts = TextFinder(desktop, office_text, may_click)
        self._reader = Reader(abilities)
        self._slides = slides = Slides(office)
        self.quizzes = Quizzes(office, abilities, database.get)
        self.timetable = Timetable(database)
        self._profiles = Profiles(database)
        self._classes = Classes(database)
        self._records = records = Records(database)
        self._roll_call = RollCall(records, self._class_in_use)
        self._scores = ScoreEntry(records, self._class_in_use)
        # What follows the verb, and what was said for {number}, {duration} or {text}.
        self._verbs: dict[str, Callable[[str, Value | None], str | None]] = {
            "files": lambda what, number: files.about(number) if what == "about" else files.count(),
            "file": open_files.do,
            "find": lambda _, text: finder.find(str(text)),
            "found": finder.do,
            "tidy": lambda what, _: self.tidier.do(what),
            "new": lambda kind, _: new_document(kind),
            "search": web.search,
            "youtube": web.play,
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
            "timetable": self.timetable.do,
            "attendance": self._keep_attendance,
            "scores": lambda _, about: self._enter_scores(str(about)),
            "quiz": self.quizzes.do,
            "records": lambda _, __: desktop_open(str(records.write(self._class_in_use()))),
            "timer": self._change_timer,
            "noise": noise_meter(database, show),
            "captions": self.captions.do,
            "slides": slides.do,
            "routine": lambda number, _: routines.run(int(number)),
            "profile": lambda number, _: self._use_profile(int(number)),
            "day": lambda _, __: self._brief(),
            "habit": lambda what, _: self._about_habits(what),
            "lesson": lambda _, __: self.lesson.open_last(),
            "answer": lambda _, question: self._answer(str(question)),
            "greet": lambda what, _: (
                f"I'm {database.get('assistant.name')}, your voice assistant."
                if what == "name"
                else "Hello! How can I help?"
            ),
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
        if what == "status":
            return self._windows.status(str(said))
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

    def _use_profile(self, number: int) -> str:
        try:
            change = self._profiles.use(number)
        except SettingError as error:
            raise ActionError(f"{error}.") from None
        self._abilities.use_settings(change.needs_restart)
        return change.report(is_running=True)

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
        if what == "reading-notes":
            notes = self._slides.notes()
            self.end_mode()
            self.mode = self._reader.begin(notes)
            return ""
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
        today, learned = self.reminders.today(), self._learning.news()
        classes = self.timetable.today()
        return briefing(datetime.now(), machine.battery(), today, to_do, learned, classes)

    def _class_in_use(self) -> ClassList:
        return self._classes.current().value

    def _keep_attendance(self, what: str, said: Value | None) -> str:
        if what != "take":
            return self._roll_call.run(what, said)
        self.end_mode()
        self.mode = self._roll_call.begin()
        return self._roll_call.greeting

    def _enter_scores(self, about: str) -> str:
        self.end_mode()
        self.mode = self._scores.begin(about)
        return self._scores.greeting

    def _change_timer(self, what: str, said: Value | None) -> str:
        """ "Ten more minutes" is for an alarm that rings, or the timer, or the last reminder."""
        reminders = self.reminders
        is_reminder = reminders.is_ringing or (reminders.can_repeat and not self.timer.is_running)
        if what == "add" and is_reminder:
            return reminders.do("again", said)
        return self.timer.do(what, said)

    def _answer(self, question: str) -> str:
        """Only the pauses of the reader make it possible to stop a long answer. In another mode it
        can't read, so the answer stays short."""
        may_be_long = self.mode is None and self._answers.are_detailed
        answer = self._answers.answer(question, is_short=not may_be_long)
        if may_be_long and len(answer) > _LONG_ANSWER and self._may_speak():
            with contextlib.suppress(ActionError):  # It has no voice, so it only shows the answer.
                self.mode = self._reader.begin(answer)
        return answer

    def _about_habits(self, what: str) -> str:
        if what == "report":
            return self._learning.report()
        if what == "forget":
            self._learning.forget()
            return "I forgot what I learned about you."
        if (habit := self._learning.usual()) is None:
            raise ActionError("I don't know yet what you usually do around this time.")

        def do_it() -> str:
            return take_all(habit.phrases, lambda step: self._abilities.carry_out(step, True))

        raise NeedsYes(f"You usually {habit} around now. Should I?", do_it)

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
            case "c" if self.captions.is_on:  # "Turn off the captions" means these.
                return self.captions.do("off")
        return self._web.press(what)

    def _take_screenshot(self, part: str, _: Value | None) -> str:
        if part == "window":
            self._desktop.focus()  # not the assistant's own window
        return machine.screenshot(part)


def _microphone(database: Database) -> str:
    """The one that the assistant uses. Asked for late, because loading the sound system is slow."""
    from voiceassist.audio.devices import node_of

    return node_of(database.get("audio.microphone"))
