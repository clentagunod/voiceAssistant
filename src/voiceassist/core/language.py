"""Works out what free wording means, with a small language model on this computer.

The assistant asks it only when no phrase fits. It can only answer with something from the list that
it was given, because a grammar allows nothing else, so it cannot make up actions. Apart from that,
it can answer a question or write a summary, which are only words. It runs in llama.cpp's server: a
program of its own, reached through a file in a private folder instead of a network.
"""

import contextlib
import http.client
import json
import logging
import math
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from os.path import commonprefix
from pathlib import Path
from textwrap import shorten
from typing import Any

from voiceassist.core.commands import Command, slot_for
from voiceassist.core.matcher import Candidate
from voiceassist.core.numbers import fill_in, find_slot, slot_of
from voiceassist.system import run_tool

log = logging.getLogger(__name__)

# What the model's opinion is worth, next to a score from 0 to 1 for the phrases. With these, 271
# sentences in free wording were understood best.
_BONUS = 0.15  # for its pick, and up to the same again if it is certain
_PENALTY = 0.15  # for everything, if it thinks that nothing fits
_NO_PHRASE = 0.3  # for a pick with phrases that are nowhere near the sentence

_CONTEXT = 10240  # tokens: the list with its hints takes about 9000
_ROOM_FOR_A_SENTENCE = 300
# The list stays in one half of the memory, ready for the next sentence. Other tasks use the other
# half, because reading the list again takes 5 seconds, or a minute without a graphics card.
_FOR_THE_LIST, _FOR_WRITING = 0, 1
_LONGEST_TEXT = 30_000  # letters that fit into the other half, with some room to spare
_MOST_HINTS = 4  # per action
_LONGEST_HINT = 60  # letters
_LOADING_SECONDS = 90
_READING_SECONDS = 300
_ANSWER_SECONDS = 10
_WRITING_SECONDS = 40
_LETTERS_PER_SECOND = 40  # what even a slow processor can read, ten times over
_TOKENS_PER_SECOND = 3  # the same for writing, with the largest model
_PROCESSOR = "none"  # llama.cpp's word for "no graphics card"

STILL_LOADING = "The AI model is still getting ready. Please say that again in a moment."
STILL_WRITING = "The AI model is still writing something else. Please ask me again in a minute."

_INSTRUCTIONS = (
    "You are the ears of a voice assistant for a teacher. It runs on a computer with a slideshow, "
    "LibreOffice Impress, a timer and apps. This is everything it can do:\n{choices}\n\n"
    "The teacher talks freely and rarely uses these words. Answer with what the teacher wants to "
    "happen, in a few plain words, then => and the action from the list that does it, exactly as "
    "it is written there, without the words in brackets. Write none as the action for small talk, "
    "for questions about other topics, and for wishes that no action fulfills."
)
_END = "<|im_end|>"  # of each message
# Nobody should see or hear these. But a star between numbers is a sign, as in 3 * 4.
_MARKUP = re.compile(r"\*\*|(?<!\w)\*(?=\w)|(?<=\w)\*(?!\w)|[#`<>|\\]")
# Control marks are made of these. In a text, the model gets wide ones instead, and copies them.
_TO_WIDE, _FROM_WIDE = str.maketrans("<>|", "＜＞｜"), str.maketrans("＜＞｜", "<>|")
_NOTHING = "none"
_ARROW = " => "
_EXAMPLES = (
    ("could you make this writing dark and heavy", "thick letters", "Bold"),
    ("what do plants eat", "a question about plants", _NOTHING),
    ("i need something shaped like an egg", "an egg shape on the slide", "Insert an oval"),
    ("the kids get a quarter of an hour", "count down fifteen minutes", "Start a timer"),
    ("who is absent", "a question about the class", _NOTHING),
    ("nobody should see this yet", "cover the screen", "Make the screen black"),
    (
        "make the box as wide as the other one",
        "two objects with the same width",
        "Make the objects equally wide",
    ),
    ("i typed that wrong, go back to how it was", "reverse the last change", "Undo"),
    ("switch on the fan", "a fan in the room, not on the computer", _NOTHING),
    ("i want to search the web", "a web browser", "Open Firefox Web Browser"),
    ("nice work everybody", "praise for the class", _NOTHING),
    ("the picture covers the title", "the picture behind the title", "Send one step back"),
    ("mail this to my friend", "the file by email", "Send the file by email"),
    ("let me see how the presentation ends", "the end of the slides", "Go to the last slide"),
    ("are we running out of time", "how much time is left", "Say how much time is left"),
    ("which date do i write on the board", "today's date", "Say what day it is"),
    ("nobody in the back can hear this", "more volume", "Make the sound louder"),
    ("could you clone this slide", "the same slide again", "Duplicate this slide"),
    ("these should act as a single object", "keep the objects together", "Group the objects"),
    ("lean the text a little", "slanted letters", "Italic"),
    ("i need to do some math", "a calculator", "Open Calculator"),
    ("i want to see the entire slide", "the whole slide", "Fit the whole slide on the screen"),
    ("change your name", "another name for you", _NOTHING),
    ("i need this on paper", "print the slides", "Print"),
    ("turn off the lights", "the lights in the room, not on the computer", _NOTHING),
    ("give me a star with five points", "a star on the slide", "Insert a star"),
)


class LanguageError(RuntimeError):
    """The model did not start or did not answer."""


@dataclass(frozen=True)
class Choice:
    """Something the model may pick."""

    group: str
    title: str
    hints: tuple[str, ...]  # the same in other words
    command: Command


@dataclass(frozen=True)
class Idea:
    """What the model makes of a sentence."""

    wish: str  # in plain words, such as "thick letters"
    command: Command | None  # None if nothing on the list does that
    certainty: float  # from 0 to 1
    known: frozenset[tuple[str, ...]]  # what the commands on the list do


def weigh(idea: Idea, candidates: Iterable[Candidate], said: str) -> list[Candidate]:
    """Combine the model's idea with how well the phrases fit, best first.

    Together they are right more often than alone. The model knows what words mean, but mixes up
    similar actions. The phrases are better at telling those apart.
    """
    best: dict[tuple[str, ...], Candidate] = {}
    for candidate in candidates:
        key = what_it_does(candidate.command)
        if key not in best or candidate.score > best[key].score:
            best[key] = candidate
    if idea.command is None:
        weighed = [
            replace(other, score=other.score - _PENALTY) if key in idea.known else other
            for key, other in best.items()
        ]
    else:
        pick = best.pop(what_it_does(idea.command), None) or _without_a_phrase(idea.command, said)
        score = min(0.99, pick.score + _BONUS + _BONUS * idea.certainty)
        weighed = [replace(pick, score=score)]
        for key, other in best.items():
            # The model may have picked this one, had it been on its list. A tie means: ask.
            is_rival = key not in idea.known and pick.score <= other.score < score
            weighed.append(replace(other, score=score) if is_rival else other)
    return sorted(weighed, key=lambda candidate: candidate.score, reverse=True)


def what_it_does(command: Command) -> tuple[str, ...]:
    """The same for a command in two lists, where it has different phrases."""
    return command.action, command.target, *command.replies


def _without_a_phrase(command: Command, said: str) -> Candidate:
    slot = slot_for(command.action, command.target)
    found = find_slot(slot, said) if slot else None
    value = found.value if found else None
    phrase = next((p for p in command.phrases if slot_of(p) == slot), command.phrases[0])
    return Candidate(_NO_PHRASE, fill_in(phrase, value), command, value)


class _Line:
    """Lets one at a time through, in the order they came.

    With an ordinary lock, a quiz with its many short requests would let no question in between.
    """

    def __init__(self) -> None:
        self._moved = threading.Condition()
        self._waiting: list[object] = []

    @contextlib.contextmanager
    def turn(self, patience: float | None) -> Iterator[None]:
        """Raises TimeoutError if this turn doesn't come within `patience` seconds."""
        me = object()
        try:
            with self._moved:
                self._waiting.append(me)
                if not self._moved.wait_for(lambda: self._waiting[0] is me, patience):
                    raise TimeoutError
            yield
        finally:
            with self._moved:
                self._waiting.remove(me)
                self._moved.notify_all()


class LanguageModel:
    """Loads and works in the background. Until it is ready, it has no ideas."""

    def __init__(
        self,
        program: Path,
        weights: Path,
        threads: int,
        use_card: bool = False,
        notify: Callable[[str], None] = lambda _: None,
    ) -> None:
        self._program = program
        self._weights = weights
        self._threads = threads
        self._use_card = use_card
        self._notify = notify
        self._choices: Sequence[Choice] = ()
        self._lock = threading.Lock()  # a new list and "ready" must not cross each other
        self._changed = threading.Event()
        self._ready = threading.Event()
        self._closed = threading.Event()
        self._line = _Line()  # for the half that writes
        self._server: _Server | None = None
        self._task: _Task | None = None
        self._thread: threading.Thread | None = None

    def offer(self, choices: Sequence[Choice]) -> None:
        """Pick from these from now on. An empty list starts it just for writing."""
        if self._thread is not None and choices == self._choices:
            return
        with self._lock:
            self._choices = choices
            self._ready.clear()
            self._changed.set()
        if self._thread is None:
            # The server ends together with this thread, even if the app is killed.
            self._thread = threading.Thread(target=self._work, name="language", daemon=True)
            self._thread.start()

    def __call__(self, said: str) -> Idea | None:
        """What a sentence asks for, or None while the model isn't ready."""
        task = self._task
        return self._ask(lambda server: task.answer(server, said)) if task else None

    def write(
        self,
        task: str,
        text: str,
        most_tokens: int,
        grammar: str = "",
        patience: float | None = None,
        *,
        temperature: float = 0,
        seconds: float | None = None,
        examples: Sequence[tuple[str, str]] = (),
    ) -> str | None:
        """Free text about something else, such as an answer to a question, in one or more lines.

        If the tokens don't suffice, it ends after the last whole sentence or line. A `grammar` in
        llama.cpp's own form allows nothing else. None while the model isn't ready. Other threads
        may use this too, for longer work. Raises TimeoutError if they are still not done after
        `patience` seconds. With a short `seconds` limit, a slow reply may be skipped without
        stopping the model that other tasks share.
        """
        text = text[:_LONGEST_TEXT]
        prompt = _message("system", _harmless(task))
        for question, answer in examples:
            prompt += _message("user", _harmless(question)) + _reply(_harmless(answer))
        prompt += _message("user", _harmless(text)) + _reply()
        limit = seconds or (
            max(_WRITING_SECONDS, most_tokens / _TOKENS_PER_SECOND)
            + len(text) / _LETTERS_PER_SECOND
        )
        # If it waited at the server, its time limit would run already, and that stops the model.
        with self._line.turn(patience):
            return self._ask(
                lambda server: _write(server, prompt, most_tokens, grammar, temperature, limit),
                may_time_out=seconds is not None,
            )

    def _ask[T](self, use: Callable[["_Server"], T], may_time_out: bool = False) -> T | None:
        server = self._server
        if not self._ready.is_set() or server is None:
            return None
        try:
            return use(server)
        except LanguageError as error:
            if may_time_out and isinstance(error.__cause__, TimeoutError):
                raise TimeoutError from None
            if self._closed.is_set():
                return None
            log.warning("The language model stopped: %s", error)
            self.close()
            self._notify("The AI model stopped. Only the phrases count until you start me again.")
            return None

    @property
    def is_ready(self) -> bool:
        return self._ready.is_set()

    @property
    def is_getting_ready(self) -> bool:
        """True for some seconds after a start or a change, and for a minute without a card."""
        is_working = self._thread is not None and self._thread.is_alive()
        return is_working and not self._ready.is_set()

    def wait(self, seconds: float = _LOADING_SECONDS + _READING_SECONDS) -> bool:
        """Wait until it is ready. False if it isn't by then, or doesn't work."""
        deadline = time.monotonic() + seconds
        while not self._ready.wait(0.1):
            has_ended = self._thread is None or not self._thread.is_alive()
            if has_ended or time.monotonic() > deadline:
                return False
        return True

    def where_it_runs(self) -> str:
        """For a health check. Raises LanguageError if it would not work."""
        if not self._use_card:
            _list_devices(self._program)
            return "the processor"
        if not _graphics_card(self._program):
            raise LanguageError("it can't use the graphics card, so it would be slower")
        return "the graphics card"

    def close(self) -> None:
        """Free its memory. After this, it stays without ideas."""
        self._closed.set()
        self._ready.clear()
        self._changed.set()
        if self._server:
            self._server.stop()
        if self._thread:
            self._thread.join(_ANSWER_SECONDS)

    def rest(self) -> None:
        """Free its memory until there is something to offer again."""
        if self._thread is None:
            return
        self.close()
        self._choices, self._thread, self._server, self._task = (), None, None, None
        self._closed.clear()

    def _work(self) -> None:
        if self._use_card and self._work_on_card():
            return
        try:
            self._work_on(_PROCESSOR)
        except LanguageError as error:
            log.warning("The language model does not work: %s", error)
            self._notify("The AI model doesn't work, so only the phrases count for now.")

    def _work_on_card(self) -> bool:
        """Returns False if the processor has to take over."""
        try:
            if card := _graphics_card(self._program):
                self._work_on(card)
                return True
            log.warning("llama.cpp did not find an NVIDIA graphics card")
        except LanguageError as error:
            log.warning("The language model does not work on the graphics card: %s", error)
        self._notify(
            "The AI model can't use the graphics card. It runs on the processor, which is slower."
        )
        return False

    def _work_on(self, device: str) -> None:
        """Read the list, and again whenever there is a new one, until this is closed."""
        self._server = server = _Server(self._program, self._weights, device, self._threads)
        try:
            server.wait_until_loaded(self._closed)
            while not self._closed.is_set():
                self._changed.clear()
                choices = self._choices
                self._task = _Task.that_fits(server, choices) if choices else None
                if self._task:
                    self._task.prepare(server)
                with self._lock:
                    if not self._changed.is_set():
                        self._ready.set()
                self._changed.wait()
        except LanguageError:
            if not self._closed.is_set():
                raise
        finally:
            server.stop()


def _graphics_card(program: Path) -> str:
    """What llama.cpp calls the NVIDIA card, such as "Vulkan1", or "" if it can't use one."""
    found = re.search(r"^\s*(\w+): .*NVIDIA", _list_devices(program), re.MULTILINE)
    return found[1] if found else ""


def _list_devices(program: Path) -> str:
    listed = run_tool(str(program), "--list-devices", seconds=20)
    if listed is None:
        raise LanguageError("llama.cpp does not start on this computer")
    return listed


class _Task:
    """A list in the form the model needs it: as instructions, and as the only possible answers."""

    def __init__(self, choices: Sequence[Choice], hints: int) -> None:
        self._commands: dict[str, Command] = {}
        lines = []
        for group, members in groupby(choices, key=lambda choice: choice.group):
            texts = []
            for choice in members:
                title = _plain(choice.title)
                if not title or title == _NOTHING or title in self._commands:
                    continue
                self._commands[title] = choice.command
                others = ", ".join(
                    shorten(_plain(hint), _LONGEST_HINT, placeholder="")
                    for hint in choice.hints[:hints]
                )
                texts.append(f"{title} ({others})" if others else title)
            lines.append(f"{_plain(group)}: {'; '.join(texts)}")
        self._known = frozenset(map(what_it_does, self._commands.values()))
        answers = [*self._commands, _NOTHING]
        self._start = _message("system", _INSTRUCTIONS.format(choices="\n".join(lines))) + "".join(
            _message("user", said) + _reply(f"{wish}{_ARROW}{title}")
            for said, wish, title in _EXAMPLES
            if title in answers
        )
        self._grammar = (
            f'root ::= wish "{_ARROW}" action\n'
            "wish ::= [a-zA-Z0-9 ,'-]{3,70}\n"
            f"action ::= {_one_of(answers)}"
        )

    @classmethod
    def that_fits(cls, server: "_Server", choices: Sequence[Choice]) -> "_Task":
        """With as many hints as the model's memory has room for."""
        for hints in range(_MOST_HINTS, -1, -1):
            task = cls(choices, hints)
            tokens = server.ask("/tokenize", {"content": task._start})["tokens"]
            if len(tokens) <= _CONTEXT - _ROOM_FOR_A_SENTENCE:
                return task
        raise LanguageError("there are too many commands")

    def prepare(self, server: "_Server") -> None:
        """Let the model read the list and answer once, so that all later answers are quick."""
        self.answer(server, "hello", _READING_SECONDS)

    def answer(self, server: "_Server", said: str, seconds: float = _ANSWER_SECONDS) -> Idea:
        prompt = self._start + _message("user", _plain(said)[:300]) + _reply()
        answer = server.ask(
            "/completion",
            {
                "prompt": prompt,
                "grammar": self._grammar,
                "temperature": 0,
                "n_predict": 60,
                "n_probs": 1,
                "stop": [_END],
                "id_slot": _FOR_THE_LIST,
            },
            seconds,
        )
        try:
            wish, _, title = answer["content"].strip().partition(_ARROW)
            certainty, seen = 1.0, ""
            for token in answer["completion_probabilities"]:
                if _ARROW.rstrip() in seen:
                    certainty *= math.exp(token["logprob"])
                seen += token["token"]
        except (AttributeError, KeyError, TypeError) as error:
            raise LanguageError(f"unexpected answer: {error}") from error
        return Idea(wish, self._commands.get(title), certainty, self._known)


def _write(
    server: "_Server",
    prompt: str,
    most_tokens: int,
    grammar: str,
    temperature: float,
    seconds: float,
) -> str:
    answer = server.ask(
        "/completion",
        {
            "prompt": prompt,
            "temperature": temperature,
            "n_predict": most_tokens,
            "stop": [_END],
            "id_slot": _FOR_WRITING,
            **({"grammar": grammar} if grammar else {}),
        },
        seconds,
    )
    if not isinstance(answer.get("content"), str):
        return ""
    written = _MARKUP.sub("", answer["content"])
    if answer.get("stop_type") == "limit":
        ends = [found.end() for found in re.finditer(r"[.!?](?!\S)|\n", written)]
        written = written[: ends[-1]] if ends else written
    lines = (line.strip(" -*") for line in written.translate(_FROM_WIDE).splitlines())
    return "\n".join(filter(None, lines))


def _harmless(text: str) -> str:
    """With all its signs, but nothing in it can pass for a control mark."""
    return "\n".join(" ".join(line.split()) for line in text.translate(_TO_WIDE).splitlines())


def _plain(text: str) -> str:
    """Only words and simple punctuation, so that no text can pass for a control mark."""
    return " ".join(re.sub(r"[^\w\s.,?!'’%&+:/-]", " ", text).split())


def _message(role: str, text: str) -> str:
    return f"<|im_start|>{role}\n{text}{_END}\n"


def _reply(text: str = "") -> str:
    """The model's part of the talk. It skips its thinking, which would take several seconds."""
    start = "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    return f"{start}{text}{_END}\n" if text else start


def _one_of(texts: Sequence[str]) -> str:
    """A grammar for exactly these texts. Those with the same start share it, which is faster."""
    groups: dict[str, list[str]] = {}
    for text in texts:
        groups.setdefault(text[:1], []).append(text[1:])
    parts = []
    for letter, rests in groups.items():
        same = commonprefix(rests)
        ends = _one_of([rest[len(same) :] for rest in rests]) if len(rests) > 1 else ""
        parts.append(f'"{letter}{same}" {ends}'.strip())
    return f"({' | '.join(parts)})" if len(parts) > 1 else parts[0]


class _Socket(http.client.HTTPConnection):
    """HTTP through a file instead of a network."""

    def __init__(self, path: Path, seconds: float) -> None:
        super().__init__("localhost", timeout=seconds)
        self._path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self._path))


class _Server:
    """llama.cpp's server with the model in it. It holds over a gigabyte, so it must always end."""

    def __init__(self, program: Path, weights: Path, device: str, threads: int) -> None:
        self._folder = Path(tempfile.mkdtemp(prefix="voiceassist-"))  # Only this user may enter it.
        self._socket = self._folder / "model.sock"
        self._log = self._folder / "log.txt"
        if device == _PROCESSOR:
            # Reading the list takes a minute. Listening goes first in that time.
            start, load = ["nice", "-n", "10"], ["--threads", str(threads)]
        else:
            start, load = [], ["--threads", "2", "--gpu-layers", "all"]
        if shutil.which("setpriv"):  # Otherwise it would live on if the app is killed.
            start += ["setpriv", "--pdeathsig", "TERM"]
        command = [
            *start,
            *(str(program), "--model", str(weights), "--host", str(self._socket)),
            *("--device", device, *load),
            *("--ctx-size", str(2 * _CONTEXT), "--parallel", "2"),
            # Small steps let it return to the end of the list after each sentence. With less than 4
            # checkpoints, it forgets where that is if a sentence is long or comes twice, and reads
            # the whole list again. By default it would also keep up to 8 GB of old sentences.
            *("--batch-size", "64", "--ubatch-size", "64"),
            *("--cache-ram", "0", "--ctx-checkpoints", "4"),
            *("--offline", "--no-webui", "--no-slots"),
        ]
        try:
            with self._log.open("wb") as output:
                self._process = subprocess.Popen(  # noqa: S603 - our own program, no shell
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
        except OSError as error:
            shutil.rmtree(self._folder, ignore_errors=True)
            raise LanguageError(f"it does not start: {error}") from error

    def wait_until_loaded(self, cancelled: threading.Event) -> None:
        deadline = time.monotonic() + _LOADING_SECONDS
        while not cancelled.wait(0.1):
            if self._process.poll() is not None:
                raise LanguageError(f"it ended: {self._last_words()}")
            if time.monotonic() > deadline:
                raise LanguageError("it took too long to load")
            with contextlib.suppress(LanguageError):  # It refuses until the model is loaded.
                self.ask("/health")
                return

    def ask(
        self, path: str, body: dict[str, Any] | None = None, seconds: float = _ANSWER_SECONDS
    ) -> dict[str, Any]:
        connection = _Socket(self._socket, seconds)
        try:
            connection.request(
                "GET" if body is None else "POST",
                path,
                None if body is None else json.dumps(body),
                {"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            answer = json.loads(response.read())
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise LanguageError(f"no answer: {error!r}") from error
        finally:
            connection.close()
        if response.status != http.HTTPStatus.OK:
            raise LanguageError(f"it refused {path}: {answer}")
        return answer

    def stop(self) -> None:
        """May be called twice, and while another thread waits for an answer."""
        self._process.terminate()
        try:
            self._process.wait(5)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        shutil.rmtree(self._folder, ignore_errors=True)

    def _last_words(self) -> str:
        with contextlib.suppress(OSError):
            return self._log.read_text(errors="replace")[-500:].strip()
        return ""
