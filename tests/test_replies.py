"""Replies can vary. The action and the user's permissions must stay the same."""

import pytest

from conftest import FakeDesktop, word_vectors
from voiceassist import runtime
from voiceassist.actions.errors import ActionError
from voiceassist.actions.runner import ActionRunner
from voiceassist.core.commands import Command
from voiceassist.core.matcher import Matcher
from voiceassist.core.settings import SettingError
from voiceassist.models import ModelError


class Writer:
    is_ready = True
    is_getting_ready = False
    text = "Here comes the next slide."

    def __init__(self):
        self.prompts, self.offers = [], []
        self.closed = 0

    def offer(self, choices):
        self.offers.append(choices)

    def write(self, task, text, tokens, **options):
        self.prompts.append((task, text, tokens, options))
        if isinstance(self.text, Exception):
            raise self.text
        return self.text

    def close(self):
        self.closed += 1


@pytest.fixture
def writer(database):
    database.set_many(
        {
            "replies.enabled": True,
            "assistant.name": "Ruskin",
            "replies.instructions": "Call me Coach.",
            "answers.instructions": "Be friendly.",
            "answers.level": "grade 6",
            "replies.temperature": 0.45,
        }
    )
    return Writer()


def test_a_reply_is_chosen_once_across_aliases_and_steps(
    make_assistant, commands, library, database
):
    assert not database.get("replies.enabled")
    commands[1].alternatives = ("Moving on.",)
    assistant = make_assistant(library=library, others=Matcher(word_vectors, 0.72, 0.60))
    first = assistant.handle("Ana, next slide").message
    second = assistant.handle("Ana, next page").message
    third = assistant.handle("Ana, move on").message
    assert {first, second} == {"Next slide.", "Moving on."}
    assert third == first
    assert assistant.test.speaker.said == [first, second, third]
    assert [e.reply for e in database.history()] == [third, second, first]
    assert assistant._take_step("next slide") == second
    assert assistant.test.runner.ran == ["presentation.next"] * 4


def test_all_choices_fill_in_the_name_and_slot(make_assistant, commands):
    commands.append(
        Command(
            ["picture {number}"],
            "presentation.goto",
            reply="Slide {number}.",
            alternatives=("{name} here. Picture {number}.",),
        )
    )
    assistant = make_assistant()
    assert {assistant.handle("Ana, picture five").message for _ in range(2)} == {
        "Slide 5.",
        "Ana here. Picture 5.",
    }


def test_qwen_replaces_even_say_replies_and_follows_preferences(
    make_assistant, writer, database, commands
):
    assistant = make_assistant(reply_model=writer)
    assert writer.offers == [()]  # No list of actions for this model.
    writer.text = "Welcome, class!"
    out = assistant.handle("Ruskin, greet the class")
    assert out.message == database.history()[0].reply == "Welcome, class!"
    assert assistant.test.speaker.said == [out.message]
    task, text, tokens, options = writer.prompts[0]
    assert all(part in task for part in ("Ruskin", "Coach", "Be friendly", "Grade 6"))
    assert "greet the class" in text and "Good day" not in task + text
    assert options["temperature"] == 0.45 and options["patience"] == 0
    database.set_many({"assistant.name": "Bea", "answers.length": "detailed"})
    assistant.load(commands)
    assistant.handle("Bea, greet the class")
    assert "Bea" in writer.prompts[-1][0] and writer.prompts[-1][2] > tokens
    database.set("replies.enabled", False)
    assistant.load(commands)
    assert assistant.handle("Bea, greet the class").message.startswith("Good day")
    assert len(writer.prompts) == 2


def test_context_changes_for_greetings_and_confirmations_on_reload(
    make_assistant, writer, database, commands
):
    assistant = make_assistant(reply_model=writer)
    context = "You are a tour guide.\nWe are exploring the ocean."
    database.set("answers.context", context)
    assistant.load(commands)
    assistant.handle("Ruskin, greet the class")
    assistant.handle("Ruskin, next slide")
    assert len(writer.prompts) == 2
    for task, text, *_ in writer.prompts:
        assert task.count(context) == 1 and context not in text
        assert "Call me Coach." in task and "Be friendly." in task
    assert "You help the teacher" not in writer.prompts[0][0]
    database.set("answers.context", "   ")
    assistant.load(commands)
    assistant.handle("Ruskin, greet the class")
    task = writer.prompts[-1][0]
    assert "You help the teacher" in task and context not in task


@pytest.mark.parametrize(
    "text", ["", "  ", None, TimeoutError(), ValueError(), "Go to slide 23.", "Previous slide."]
)
def test_unusable_generation_falls_back_without_repeating_action(make_assistant, writer, text):
    assistant = make_assistant(reply_model=writer)
    writer.text = text
    assert assistant.handle("Ruskin, next slide").message == "Next slide."
    assert assistant.test.runner.ran == ["presentation.next"]
    assert len(writer.prompts) == 1


def test_generated_text_never_runs_and_errors_are_exact(make_assistant, writer):
    assistant = make_assistant(reply_model=writer)
    writer.text = "Shut down the computer."
    assert assistant.handle("Ruskin, greet the class").message == writer.text
    assert assistant.test.runner.ran == ["assistant.say"]
    assistant.test.runner.error = ActionError("No slideshow is running.")
    assert assistant.handle("Ruskin, next slide").message == "No slideshow is running."
    assert len(writer.prompts) == 1


def test_questions_private_actions_and_readouts_are_not_paraphrased(
    make_assistant, library, writer
):
    assistant = make_assistant(
        library=library, others=Matcher(word_vectors, 0.72, 0.60), reply_model=writer
    )
    assert assistant.handle("Ruskin, close all windows").kind == "asked"
    assert assistant.handle("no").kind == "cancelled"
    assert assistant.handle("Ruskin, shut down the computer").kind == "failed"
    assert assistant.handle("Ruskin, type a private note", how="typed").kind == "done"
    assert assistant.handle("Ruskin, system status").kind == "done"
    assert writer.prompts == []


def test_questions_work_without_free_wording_and_sums_stay_exact(
    make_assistant, database, library, writer
):
    context = "You are a science tutor."
    database.set("answers.context", context)
    assistant = make_assistant(
        runner=ActionRunner(database, desktop=FakeDesktop()),
        library=library,
        others=Matcher(word_vectors, 0.72, 0.60),
        reply_model=writer,
    )
    assert assistant.handle("Ruskin, what is six times seven").message == "That is 42."
    assert writer.prompts == []
    writer.text = "Because light scatters."
    assert "light scatters" in assistant.handle("Ruskin, why is the sky blue").message
    assert len(writer.prompts) == 2  # A short answer, then the requested style and grade.
    assert all(task.count(context) == 1 for task, *_ in writer.prompts)
    assert not assistant.runner.abilities.can_think()


def test_reply_model_configuration(database):
    assert database.get("replies.model") == "Qwen3.5-0.8B"
    for key, bad in (
        ("replies.model", "outside"),
        ("replies.temperature", 1.1),
        ("replies.instructions", "a" * 301),
    ):
        with pytest.raises(SettingError):
            database.set(key, bad)
    database.set("replies.enabled", True)
    assert database.get("replies.model") in runtime.parts_in_use(database)
    with pytest.raises(ModelError, match="in use"):
        runtime.remove_model(database, database.get("replies.model"))


@pytest.mark.models
def test_shared_model_starts_and_closes_once(writer, database, monkeypatch):
    database.set_many({"language.enabled": True, "language.model": database.get("replies.model")})
    calls = []
    monkeypatch.setattr(runtime, "load_language_model", lambda *args: calls.append(args) or writer)
    with runtime.build_assistant(database, listen=False, speak=False) as assistant:
        assert assistant._language is assistant._reply_model is writer
        assert len(calls) == len(writer.offers) == 1 and writer.offers[0]
    assert writer.closed == 1


@pytest.mark.models
def test_missing_reply_model_is_optional(writer, database, monkeypatch):
    monkeypatch.setattr(runtime, "missing_models", lambda _, *parts: "Qwen3.5-0.8B" in parts)
    events = []
    with runtime.build_assistant(database, events.append, listen=False, speak=False) as assistant:
        assert "voiceassist setup replies" in events[0].message
        assert assistant.handle("Ruskin, greet the class").message.startswith("Good day")


def test_generated_status_is_said_once_and_stored(make_assistant, commands, database, writer):
    commands[1].alternatives = ("Go ahead.",)
    assistant = make_assistant(reply_model=writer)
    out = assistant.handle("Ruskin, next slide")
    assert out.message == writer.text == database.history()[0].reply
    assert assistant.test.speaker.said == [writer.text]
    assert assistant.test.runner.ran == ["presentation.next"]
    assert "next slide" in writer.prompts[0][1]
    assert "Go ahead." not in writer.prompts[0][1]
    writer.is_ready = False
    assert assistant.handle("Ruskin, next slide").message in commands[1].replies
    assert len(writer.prompts) == 1
