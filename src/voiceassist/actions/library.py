"""Everything the assistant can do, besides the user's own commands, as one long list.

Switched on: always ready, together with the own commands. These need no name if Voice Recognition
or the "always" mode is on. Switched off: only after the assistant's name.
Apps are different, because opening one is a matter of trust: switched off means never.
"""

from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cache, cached_property
from itertools import chain

from voiceassist.actions.apps import OWN_APPS, App, OwnApp, as_app, installed_apps, names_of
from voiceassist.actions.catalog import ACTIONS, TargetKind
from voiceassist.actions.computer_list import computer_commands, is_here
from voiceassist.actions.listed import Listed
from voiceassist.actions.office import office_commands
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.core.commands import Command
from voiceassist.core.language import Choice
from voiceassist.core.numbers import QUESTIONS, TEXT, example, slot_of
from voiceassist.core.text import normalize, words
from voiceassist.profiles import Profiles
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Shelf

APPS = "Apps"
MY_ROUTINES = "My routines"
MY_PROFILES = "My profiles"
OFFICE = "LibreOffice"
_MODE = "mode "  # how the targets begin that are about dictation and the like
_OPEN = "open "
_FOR_AN_APP = "app "
_WITH_AN_APP = (
    ("close", "Close", ("close", "exit", "quit")),
    ("front", "Switch to", ("switch to", "bring up")),
    ("minimize", "Hide", ("minimize", "hide")),
    ("maximize", "Enlarge", ("maximize",)),
)
# While it types what it hears, these need no name. Elsewhere, some of them mean something else.
_ONLY_IN_A_MODE = {
    "mode undo": ("undo that", "delete that", "take that back", "remove that", "undo"),
    "mode paragraph": ("next paragraph",),
    "mode stop": ("done", "i am done", "that is all"),
}


@dataclass(frozen=True)
class Item:
    group: str
    title: str
    action: str
    target: str
    phrases: tuple[str, ...]
    casual: tuple[str, ...] = ()  # said to people as well ("louder!"), so only after the name
    is_on: bool = False  # unless the user chose otherwise
    asks_first: bool = False
    needs_trust: bool = False  # only for saved voices, or whoever sits at the keyboard
    is_private: bool = False  # what was said is never saved
    tells: bool = False  # A beep can't replace the reply.
    ask: str = ""  # if a number or text is missing
    about: str = ""  # what an app says about itself, or the steps of a routine

    @property
    def key(self) -> str:
        return f"{self.action} {self.target}".strip()

    @property
    def is_app(self) -> bool:
        return self.action == "app.open"

    @property
    def say(self) -> list[str]:
        """What to say, with an example where a number belongs."""
        return [example(phrase) for phrase in (*self.phrases, *self.casual)]

    @property
    def hints(self) -> tuple[str, ...]:
        """What it does in everyday words."""
        return tuple(filter(None, (self.about, *map(example, self.casual))))

    def command(self, phrases: Iterable[str]) -> Command:
        return Command(list(phrases), self.action, self.target)

    def fits(self, wanted: str) -> bool:
        """Whether a word that was typed into a search occurs in it. Any number fits a number."""
        return wanted in self._text or (wanted.isdecimal() and bool(slot_of(self.phrases[0])))

    @cached_property
    def words(self) -> set[str]:
        return set(words(" ".join([self.title, self.group, *self.say])))

    @cached_property
    def _text(self) -> str:
        return " ".join(self.words)


class Library:
    def __init__(self, database: Database) -> None:
        self._database = database
        self.reload()

    def reload(self) -> None:
        """Read again what the user switched on and off, and added."""
        self._switches = self._database.switched_actions()
        apps = list(_apps(self._database))
        self.items = [
            *_routines(self._database),
            *_profiles(self._database),
            *_built_in(),
            *_computer(),
            *apps,
            *_office(),
            *chain.from_iterable(map(_while_open, filter(self.is_on, apps))),
        ]
        self._by_key = {item.key: item for item in self.items}

    def find(self, action: str, target: str = "") -> Item | None:
        return self._by_key.get(f"{action} {target}".strip())

    def search(self, text: str) -> list[Item]:
        """The actions in which all of these words occur, the best ones first.

        Best is a title with these words, then a phrase with them, then parts of words.
        """
        wanted = set(words(text))
        found = [item for item in self.items if all(item.fits(word) for word in wanted)]
        return sorted(
            found, key=lambda i: (not wanted <= set(words(i.title)), not wanted <= i.words)
        )

    def is_on(self, item: Item) -> bool:
        return self._switches.get(item.key, item.is_on)

    def switch(self, item: Item, on: bool) -> None:
        self._database.switch_action(item.key, on)
        self._switches[item.key] = on

    def may_open(self, app: str) -> bool:
        item = self.find("app.open", app)
        return item is not None and self.is_on(item)

    def question(self, command: Command) -> str:
        """What to ask before doing something that cannot be undone, or "" for anything else."""
        item = self.find(command.action, command.target)
        if item is None or not item.asks_first:
            return ""
        return f"Should I {item.title[0].lower()}{item.title[1:]}?"

    def ask_for(self, command: Command, slot: str) -> str:
        """What to ask if the number or the text is missing."""
        item = self.find(command.action, command.target)
        return (item and item.ask) or QUESTIONS[slot]

    def needs_trust(self, command: Command) -> bool:
        item = self.find(command.action, command.target)
        return item is not None and item.needs_trust

    def is_private(self, command: Command) -> bool:
        item = self.find(command.action, command.target)
        return item is not None and item.is_private

    def tells(self, command: Command) -> bool:
        """Whether the reply is worth hearing, and not only a sign that it worked."""
        item = self.find(command.action, command.target)
        return ACTIONS[command.action].tells or (item is not None and item.tells)

    def describe(self, command: Command) -> str:
        """What one of the user's own commands does, in words."""
        item = self.find(command.action, command.target)
        if item is None and command.action == "app.open":
            return f"Open {command.target} (not installed)"
        if item is None:
            info = ACTIONS[command.action]
            is_fixed = command.target and info.target in (TargetKind.NUMBER, TargetKind.DURATION)
            return f"{info.label}: {command.target}" if is_fixed else info.label
        return item.title if self.is_on(item) or not item.is_app else f"{item.title} (not allowed)"

    def ready(self, own: Iterable[Command]) -> list[Command]:
        """The user's own commands and everything that is switched on. The own ones go first.

        Phrases with free text are not here. "Note …" begins too many ordinary sentences.
        """
        own = list(own)
        commands = [Command(_fixed(c.phrases), c.action, c.target, c.reply) for c in own]
        taken = _phrases_of(own)
        for item in filter(self.is_on, self.items):
            phrases = [p for p in _fixed(item.phrases) if normalize(p) not in taken]
            same = (c for c in commands if (c.action, c.target) == (item.action, item.target))
            if command := next(same, None):
                command.phrases += phrases  # It keeps the reply that the user gave it.
            elif phrases:
                commands.append(item.command(phrases))
        return [command for command in commands if command.phrases]

    def others(self, own: Iterable[Command]) -> list[Command]:
        """What needs the name first. Apps that are not allowed are here to say so."""
        own = list(own)
        taken = _phrases_of(own)
        replies = {(c.action, c.target): c.reply for c in reversed(own)}
        commands = [
            Command(phrases, c.action, c.target, c.reply)
            for c in own
            if (phrases := _free(c.phrases))
        ]
        for item in self.items:
            known = _free(item.phrases) if self.is_on(item) else item.phrases
            if phrases := [p for p in (*known, *item.casual) if normalize(p) not in taken]:
                # The first one keeps a phrase: "open spotify" is the website, not a locked app.
                taken.update(map(normalize, phrases))
                command = item.command(phrases)
                command.reply = replies.get((item.action, item.target), "")
                commands.append(command)
        return commands

    def in_a_mode(self) -> dict[str, Command]:
        """What can be said without the name while it types everything it hears."""
        return {
            normalize(phrase): item.command(item.phrases)
            for item in self.items
            if item.target.startswith(_MODE)
            for phrase in (*item.phrases, *_ONLY_IN_A_MODE.get(item.target, ()))
        }

    def choices(self, own: Iterable[Command]) -> list[Choice]:
        """What the language model may pick from, each action once.

        That is everything with a description in everyday words. The rest is too special, such as
        "Insert a bent connector with two circles", and would only confuse a small model. It
        cannot tell free text from the rest of a sentence, so those actions are left out too.
        """
        own = list(own)
        choices, commands = [], {}
        for command in [*self.ready(own), *self.others(own)]:
            if _free(command.phrases):
                continue
            if item := self.find(command.action, command.target):
                commands.setdefault(item.key, command)
            else:
                first, *others = command.phrases
                title = first[:1].upper() + first[1:]  # like all the others
                choices.append(Choice("My commands", title, tuple(others), command))
        for item in self.items:
            if item.target.startswith(_FOR_AN_APP):
                continue  # Four for each app would be too many for a small model.
            if item.key in commands and (item.hints or self.is_on(item)):
                choices.append(Choice(item.group, item.title, item.hints, commands[item.key]))
        return choices


def _fixed(phrases: Iterable[str]) -> list[str]:
    return [phrase for phrase in phrases if TEXT not in phrase]


def _free(phrases: Iterable[str]) -> list[str]:
    """Those with free text in them."""
    return [phrase for phrase in phrases if TEXT in phrase]


def _phrases_of(commands: Iterable[Command]) -> set[str]:
    return {normalize(phrase) for command in commands for phrase in command.phrases}


@cache
def _built_in() -> tuple[Item, ...]:
    return tuple(
        Item(group, ACTIONS[action].label, action, "", *map(_split, (phrases, casual)), is_on)
        for group, is_on, actions in _BUILT_IN
        for action, phrases, casual in actions
    )


def _split(phrases: str) -> tuple[str, ...]:
    return tuple(phrases.split("|"))


_BUILT_IN = (
    (
        "Files",
        True,
        (
            (
                "file.open",
                "open file number {number}|open file {number}|file number {number}"
                "|show file number {number}|open document number {number}|go to file {number}",
                "file {number}|show me file {number}|open number {number}|open a file|open file"
                "|open one of my files",
            ),
        ),
    ),
    (
        "Slideshow",
        True,
        (
            (
                "presentation.next",
                "next page|go to the next page|move on to the next slide|proceed to the next slide"
                "|show the next slide|go forward one slide|go forward a slide|forward a slide",
                "move on|go ahead|proceed|what comes next|continue with the next one"
                "|the slide after this one",
            ),
            (
                "presentation.previous",
                "previous page|go to the previous page|one slide back|back to the previous slide"
                "|show the previous slide|go back one slide|go back a slide|back a slide",
                "one back|the one before this|go back to the one before|the slide before this one"
                "|what we had a moment ago",
            ),
            (
                "presentation.first",
                "back to the beginning|go to the beginning|back to the first slide"
                "|return to the start|first page|back to the first page",
                "start over|from the top|back to the start|the very first one"
                "|the front of the presentation",
            ),
            (
                "presentation.last",
                "last page|go to the last page|go to the end|final slide|show the last slide",
                "the very last one|skip to the end|let me see how it ends",
            ),
            (
                "presentation.goto",
                "go to slide {number}|slide {number}|slide number {number}|jump to slide {number}"
                "|show slide {number}|open slide {number}|go to page {number}"
                "|go to the {number} slide",
                "page {number}|i want slide {number}|show me number {number}"
                "|go to slide|jump to a slide|open a certain slide",
            ),
            (
                "presentation.skip",
                "skip {number} slides|go forward {number} slides|move forward {number} slides"
                "|jump ahead {number} slides|jump {number} slides",
                "leave out {number} slides|jump over {number} slides|{number} slides ahead"
                "|skip some slides|skip a few slides",
            ),
            (
                "presentation.back",
                "go back {number} slides|back {number} slides|move back {number} slides",
                "{number} slides back|return {number} slides|rewind {number} slides"
                "|go back some slides",
            ),
            (
                "presentation.blank",
                "black screen|make the screen black|blank the screen|turn the screen black",
                "cover the screen|dark screen|make everything dark|hide the slide for a moment",
            ),
            (
                "presentation.resume",
                "show the slide again|bring back the slide|turn the screen back on",
                "continue|continue the slideshow|show it again|make the screen bright again"
                "|put the slide back on the screen",
            ),
            (
                "presentation.close",
                "exit|exit the slideshow|stop the slideshow|close the slideshow"
                "|end the presentation|exit the presentation|finish the presentation"
                "|exit the powerpoint|close the powerpoint",
                "we are done with the slides|stop presenting|leave the slideshow",
            ),
        ),
    ),
    (
        "Timer and clock",
        True,
        (
            (
                "timer.start",
                "set a timer for {duration}|start a timer for {duration}|timer for {duration}"
                "|set a {duration} timer|start the countdown for {duration}"
                "|set a timer|start a timer|set the timer|start the timer|start the countdown",
                "give them {duration}|give us {duration}|they have {duration}"
                "|count down {duration}",
            ),
            (
                "timer.left",
                "how much time is left|how much time do we have left|check the timer"
                "|how many minutes are left|how many minutes are left on the timer"
                "|how long is left",
                "how long do they still have|is the time almost up|how much longer do they have"
                "|are we running out of time",
            ),
            (
                "timer.cancel",
                "stop the timer|cancel the timer|turn off the timer|end the timer",
                "forget the timer|no more timer|stop counting|forget the countdown",
            ),
        ),
    ),
    (
        "Assistant",
        True,
        (
            (
                "assistant.stop",
                "stop listening|go to sleep",
                "take a break|be quiet for now|you can rest|sleep now|goodbye",
            ),
            (
                "assistant.wake",
                "wake up|start listening",
                "are you there|listen to me|i need you|come back",
            ),
            (
                "assistant.off",
                "turn yourself off|turn off completely|turn off the voice assistant",
                "shut yourself down|switch yourself off|stop the voice assistant",
            ),
        ),
    ),
    (
        "Timer and clock",
        False,
        (
            (
                "clock.time",
                "what time is it|what is the time|tell me the time",
                "do you know what time it is|do you know the time|the time please",
            ),
            (
                "clock.date",
                "what day is it|what is the date today|tell me the date",
                "today's date|which day is it today|which date do i write",
            ),
        ),
    ),
    (
        "Sound",
        False,
        (
            (
                "sound.up",
                "volume up|turn up the volume|increase the volume|turn it up|make the sound louder",
                "louder|make it louder|it is too quiet|more volume|a little louder|speak up",
            ),
            (
                "sound.down",
                "volume down|turn down the volume|lower the volume|turn it down"
                "|make the sound softer",
                "softer|quieter|make it softer|it is too loud|less volume",
            ),
            (
                "sound.set",
                "volume {number} percent|set the volume to {number} percent|volume {number}",
                "{number} percent volume|sound at {number} percent"
                "|set the volume|change the volume",
            ),
            ("sound.mute", "mute the sound|mute|turn off the sound", "silence|no sound please"),
            (
                "sound.unmute",
                "unmute the sound|unmute|turn the sound back on",
                "sound on|bring the sound back|let us hear it again",
            ),
        ),
    ),
)


def _routines(database: Database) -> Iterator[Item]:
    """What the user put together. The name of a routine is what to say."""
    for entry in Shelf(database, ROUTINES, Routine).all():
        name, steps = entry.value.name, ", ".join(entry.value.steps)
        yield Item(
            MY_ROUTINES, name, "computer.run", f"routine {entry.number}", (name,), about=steps
        )


def _profiles(database: Database) -> Iterator[Item]:
    for entry in Profiles(database).all():
        name = entry.value.name
        yield Item(
            MY_PROFILES,
            f"Use the profile “{name}”",
            "computer.run",
            f"profile {entry.number}",
            (f"use the {name} profile", f"use the profile {name}", f"change to the {name} profile"),
            (f"{name} profile", f"switch to the {name} profile", f"use the {name} settings"),
            needs_trust=True,  # It can change who may give commands.
            tells=True,
        )


@cache
def _computer() -> tuple[Item, ...]:
    return tuple(
        _listed(command, command.group, "computer.run")
        for command in filter(is_here, computer_commands().values())
    )


@cache
def _office() -> tuple[Item, ...]:
    return tuple(
        _listed(command, f"{OFFICE}: {command.group}", "office.run")
        for command in office_commands().values()
    )


def _listed(command: Listed, group: str, action: str) -> Item:
    return Item(
        group,
        command.label,
        action,
        command.target,
        command.phrases,
        command.casual,
        is_on=command.is_on,
        asks_first=command.asks_first,
        needs_trust=command.needs_trust,
        is_private=command.is_private,
        tells=command.tells,
        ask=command.question,
    )


def _apps(database: Database) -> Iterator[Item]:
    """What the user added, and then the apps in the menu whose program is really here."""
    menu = installed_apps()
    own = [as_app(e.number, e.value, menu) for e in Shelf(database, OWN_APPS, OwnApp).all()]
    installed = sorted(
        filter(lambda app: app.works, menu.values()),
        key=lambda app: (bool(app.shortcut), app.title.casefold()),
    )
    ways = {app.id: _ways_to_say(app) for app in (*own, *installed)}
    taken = {way for app in own for way in ways[app.id]}
    shared = Counter(way for app in installed for way in ways[app.id])
    for app in own:
        yield Item(APPS, app.title, "app.open", app.id, tuple(ways[app.id]), is_on=True)
    for app in installed:
        # "Open the web browser" is no help if there are three of them.
        clear = [way for way in ways[app.id] if shared[way] == 1 and way not in taken]
        about = "" if app.shortcut or app.is_settings else app.about
        phrases = clear or [f"{way} app" for way in ways[app.id][:1]]
        yield Item(APPS, app.title, "app.open", app.id, tuple(phrases), about=about)


def _while_open(app: Item) -> Iterator[Item]:
    """What else can be done with an app that may be opened. Those need no name either."""
    names = [say.removeprefix(_OPEN) for say in app.phrases if say.startswith(_OPEN)]
    for what, label, verbs in _WITH_AN_APP if names else ():
        phrases = tuple(f"{verb} {name}" for name in names for verb in verbs)
        title = app.title.replace("Open", label, 1)
        target = f"{_FOR_AN_APP}{what} {app.target}"
        yield Item(APPS, title, "computer.run", target, phrases, is_on=True)


def _ways_to_say(app: App) -> list[str]:
    """ "Firefox Web Browser" -> open firefox web browser, open firefox, open web browser."""
    names, kind = names_of(app), app.kind.lower()
    if app.shortcut:
        ways = [f"{name} {app.shortcut.lower()}" for name in names]
    else:
        ways = [f"{verb} {name}" for name in [*names, kind] if name for verb in ("open", "start")]
        if app.is_settings and "settings" not in names[0]:
            ways.append(f"open {names[0]} settings")
    return list(dict.fromkeys(ways))
