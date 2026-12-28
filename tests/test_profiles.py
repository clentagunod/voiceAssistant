"""All settings under a name: saving them, changing to them, and what a running assistant does."""

import contextlib
import threading
from types import SimpleNamespace

import pytest

from conftest import (
    FakeDesktop,
    FakeImpress,
    FakeMicrophone,
    first_sample,
    frames,
    window,
    word_vectors,
)
from voiceassist import runtime
from voiceassist.actions.library import Library
from voiceassist.actions.runner import ActionRunner
from voiceassist.audio.recorder import SentenceSplitter
from voiceassist.core.assistant import Outcome, SettingsChanged, State
from voiceassist.core.matcher import Matcher
from voiceassist.core.settings import PREFERENCES, SETTINGS, SettingError
from voiceassist.profiles import PREVIOUS, PROFILES, Profile, Profiles, present_settings
from voiceassist.storage.database import SavedVoice
from voiceassist.storage.shelf import Shelf
from voiceassist.ui import profiles as panel_module
from voiceassist.ui.app import MainWindow
from voiceassist.ui.orb import Mood
from voiceassist.ui.profiles import NameDialog

READY = "I'm ready again."


@pytest.fixture
def profiles(database):
    return Profiles(database)


@pytest.fixture(autouse=True)
def outside(monkeypatch):
    """What would be changed on the real desktop."""
    calls = []
    monkeypatch.setattr("voiceassist.profiles.apply_outside", lambda _: calls.append("applied"))
    monkeypatch.setattr("voiceassist.ui.settings.apply_outside", lambda _: calls.append("applied"))
    return calls


def save_profile(database, name, settings):
    """One with only these settings, as an older version may have saved it."""
    Profiles(database)._put(name, settings)


def names(profiles):
    return [entry.value.name for entry in profiles.all()]


# --- Saving and changing --------------------------------------------------------------------


def test_every_setting_comes_back(database, profiles, outside):
    """Also those that are chosen on other pages, and none that the app keeps by itself."""
    changed = {
        "assistant.name": "Bea",
        "voice.beeps": True,
        "voice.volume": 0.4,
        "answers.level": "grade 7",
        "window.hide_files": True,
        "timer.warning": 5,
    }
    database.set_many({**changed, "class.current": 3})
    before = database.all_settings()
    assert profiles.save("Exam") == "Exam"
    for key in changed:
        database.reset(key)
    database.set("class.current", 4)
    change = profiles.use(profiles.find("exam").number)
    assert (change.name, change.problems, outside) == ("Exam", (), ["applied"])
    assert database.all_settings() == {**before, "class.current": 4}
    saved = profiles.find("Exam").value.settings
    assert set(saved) == {setting.key for setting in PREFERENCES}
    assert {s.key for s in SETTINGS} - set(saved) == {
        *("learning.since", "learning.told", "clicking.turned_on", "window.circle"),
        *("class.current", "class.chosen_at", "lesson.active"),
    }


def test_what_was_not_saved_is_kept_as_the_previous_profile(database, profiles):
    database.set("timer.warning", 7)
    save_profile(database, "Exam", {"timer.warning": 3})
    exam = profiles.find("Exam").number
    profiles.use(exam)
    assert names(profiles) == ["Exam", PREVIOUS] and database.get("timer.warning") == 3
    profiles.use(profiles.find("previous").number)
    assert database.get("timer.warning") == 7

    # What has a name of its own is not kept a second time.
    profiles.save("Normal")
    database.set("timer.warning", 3)
    profiles.use(profiles.find("Normal").number)
    assert profiles.find(PREVIOUS).value.settings["timer.warning"] == 7
    # And going back does not lose what was changed meanwhile.
    database.set("timer.warning", 9)
    profiles.use(profiles.find(PREVIOUS).number)
    assert database.get("timer.warning") == 7
    assert profiles.find(PREVIOUS).value.settings["timer.warning"] == 9


@pytest.mark.parametrize(
    ("typed", "saved"),
    [("  Exam  ", "Exam"), ("Exam profile", "Exam"), ("grade 7 profile", "grade 7")],
)
def test_names(profiles, typed, saved):
    assert profiles.save(typed) == saved
    assert profiles.find(typed.upper()).value.name == saved


@pytest.mark.parametrize(
    "name", ["", "  ", "…", "{text}", "x" * 41, "Previous", "previous profile"]
)
def test_names_that_cannot_be_used(profiles, name):
    with pytest.raises(SettingError):
        profiles.save(name)
    assert profiles.all() == []


def test_the_same_name_replaces_it(database, profiles):
    profiles.save("Exam")
    database.set("timer.warning", 4)
    assert not profiles.is_in_use(profiles.find("Exam").value)
    profiles.save("exam")
    assert names(profiles) == ["exam"] and profiles.is_in_use(profiles.find("exam").value)


def test_a_profile_from_another_version(database, profiles):
    """What this one doesn't know, or can't be right, stays as it is."""
    odd = {"timer.warning": 4, "voice.volume": 9, "answers.length": "endless", "new.thing": 1}
    save_profile(database, "Odd", {**odd, "class.current": 5, "assistant.name": ""})
    before = database.all_settings()
    change = profiles.use(profiles.find("Odd").number)
    assert database.all_settings() == {**before, "timer.warning": 4}
    assert not change.needs_restart and profiles.is_in_use(profiles.find("Odd").value)


def test_a_profile_that_is_gone(profiles):
    with pytest.raises(SettingError, match="isn't there any more"):
        profiles.use(4)


def test_models_that_were_deleted_are_not_chosen(database, profiles, tmp_path, monkeypatch):
    monkeypatch.setenv("VOICEASSIST_MODELS", str(tmp_path / "models"))
    (tmp_path / "models" / "piper").mkdir(parents=True)
    for ending in (".onnx", ".onnx.json"):
        (tmp_path / "models" / "piper" / f"my-voice{ending}").touch()
    settings = {"whisper.model": "whisper-large-v3-turbo", "voice.model": "my-voice"}
    save_profile(database, "Exam", {**settings, "language.model": "Qwen3.5-4B"})
    change = profiles.use(1)
    assert database.get("whisper.model") == "whisper-small.en"
    assert database.get("voice.model") == "my-voice"
    assert change.problems == ("Large Turbo isn't downloaded, so I keep the model that I have.",)
    assert change.needs_restart  # for the voice
    save_profile(database, "Exam", {"language.model": "Qwen3.5-4B", "language.enabled": True})
    assert "Qwen3.5 4B isn't downloaded" in profiles.use(1).report(is_running=True)


def test_nobody_is_locked_out(database, profiles, monkeypatch):
    save_profile(database, "Class", {"recognition.mode": "voice", "timer.warning": 2})
    change = profiles.use(1)
    assert database.get("recognition.mode") == "general" and database.get("timer.warning") == 2
    assert "I know no voices" in change.report(is_running=False)
    database.save_voice(SavedVoice("Clent", "test", b""))
    monkeypatch.setattr("voiceassist.profiles.is_model_here", lambda _, name: name != "recognition")
    assert profiles.use(1).problems and database.get("recognition.mode") == "general"
    monkeypatch.setattr("voiceassist.profiles.is_model_here", lambda *_: True)
    assert not profiles.use(1).problems and database.get("recognition.mode") == "voice"


def test_starting_with_the_computer_may_fail(database, profiles, monkeypatch):
    def fail(_):
        raise PermissionError

    monkeypatch.setattr("voiceassist.profiles.apply_outside", fail)
    profiles.save("Exam")
    assert "start with the computer" in profiles.use(1).problems[0]


# --- By voice -------------------------------------------------------------------------------


@pytest.fixture
def exam(teacher, database):
    save_profile(database, "Exam", {**present_settings(database), "timer.warning": 8})
    teacher.assistant.load([])
    return teacher


def outcome(events):
    return next(event for event in events if isinstance(event, Outcome))


@pytest.mark.parametrize(
    "said",
    ["use the exam profile", "use the profile exam", "exam profile", "switch to the exam profile"],
)
def test_changing_by_voice(exam, database, said):
    events = exam.say(f"Ana, {said}.")
    assert outcome(events).message == "The profile “Exam” is in use."
    assert database.get("timer.warning") == 8
    assert SettingsChanged() in events and not exam.assistant._is_outdated
    exam.say("Ana, use the previous profile.")
    assert database.get("timer.warning") == 1


def test_it_needs_the_name_and_a_trusted_voice(exam, database):
    assert not any(isinstance(e, Outcome) for e in exam.say("Use the exam profile."))
    for helper in ("Jonah", "Mia"):
        assert outcome(exam.say("Ana, use the exam profile.", by=helper)).kind == "failed"
    assert database.get("timer.warning") == 1
    database.set("recognition.mode", "general")
    exam.assistant.load([])
    assert "saved voice" in outcome(exam.say("Ana, use the exam profile.")).message
    assert exam.assistant.handle("use the exam profile", addressed=True, how="typed").kind == "done"


def test_the_change_counts_at_once(exam, database):
    save_profile(database, "Exam", {"voice.enabled": False, "assistant.name": "Bea"})
    exam.speaker.said = []
    exam.say("Ana, use the exam profile.")
    assert exam.speaker.said == []  # It is quiet from now on.
    assert not any(isinstance(e, Outcome) for e in exam.say("Ana, use the previous profile."))
    assert outcome(exam.say("Bea, use the previous profile.")).kind == "done"
    assert exam.speaker.said == ["The profile “Previous” is in use."]


def test_a_deleted_profile_is_explained(exam, database):
    Shelf(database, PROFILES, Profile).clear()  # The assistant doesn't know it yet.
    message = outcome(exam.say("Ana, use the exam profile.")).message
    assert message == "That profile isn't there any more."


# --- Starting again -------------------------------------------------------------------------


@pytest.fixture
def listening(make_assistant, database, monkeypatch):
    """Lets real assistants listen in turn, as the window and the terminal do.

    Each one hears the next sentence. After the last one, the microphone is gone.
    """
    built, events = [], []

    def listen(*sentences, begin=lambda _: True, asleep=False):
        heard = list(sentences)

        def build(_database, on_event, speak, asleep):
            desktop = FakeDesktop(window("notes", "My lesson"))
            assistant = make_assistant(
                runner=ActionRunner(database, FakeImpress(), desktop=desktop),
                asleep=asleep,
                library=Library(database),
                others=Matcher(word_vectors, 0.72, 0.60),
                transcribe=lambda _: heard.pop(0),
                may_be_called=lambda *_: False,
            )
            assistant._emit = on_event
            built.append(assistant)
            return assistant

        def run(assistant, _database):
            microphone = FakeMicrophone(frames((1, 20), (0, 15)) if heard else ())
            microphone.is_active = False  # after these frames
            assistant.run(microphone, SentenceSplitter(first_sample, pause_ms=320))

        monkeypatch.setattr(runtime, "build_assistant", build)
        monkeypatch.setattr(runtime, "listen", run)
        runtime.keep_listening(
            *(database, events.append, begin, lambda: events.append("loading")), asleep=asleep
        )
        return built, events

    return listen


def test_it_starts_again_for_settings_that_need_it(listening, database):
    save_profile(database, "Exam", {"audio.pause_ms": 900})

    def begin(assistant):  # Without Voice Recognition, only whoever sits at the keyboard may do it.
        handle = assistant.handle
        assistant.handle = lambda text, **_: handle(text, addressed=True, how="typed")
        return True

    (first, second), events = listening("use the exam profile", begin=begin)
    assert first.starts_again and not second.starts_again
    replies = [
        event if event == "loading" else event.message
        for event in events
        if event == "loading" or isinstance(event, Outcome)
    ]
    assert replies == [
        "The profile “Exam” is in use. I start again for it as soon as nothing else is running.",
        "loading",
        READY,
    ]
    assert second.test.speaker.said == [READY]


def test_other_settings_need_no_new_start(listening, database):
    save_profile(database, "Exam", {"timer.warning": 3})
    assert not Profiles(database).use(1).needs_restart
    (only,), events = listening(begin=lambda a: a.request_reload([]) or True)
    assert "loading" not in events and not only.starts_again


def test_asleep_it_starts_again_without_a_word(listening):
    def begin(assistant):
        if not begun:
            assistant.request_reload([], starts_again=True)
        begun.append(assistant)
        return True

    begun = []
    (first, second), events = listening(begin=begin, asleep=True)
    assert first.starts_again and second.is_asleep
    assert not any(isinstance(event, Outcome) for event in events)


def test_turning_it_off_while_it_loads(listening):
    (only,), events = listening("next slide", begin=lambda _: False)
    assert not only.starts_again and events == []


def test_it_does_not_start_again_when_it_is_turned_off(listening):
    def begin(assistant):
        assistant.request_reload([], starts_again=True)
        assistant.submit_text("turn off completely")
        return True

    (only,), events = listening(begin=begin)
    assert not only.starts_again and events[-1] is State.STOPPED


def test_nothing_is_interrupted_by_a_new_start(make_assistant):
    assistant, splitter = make_assistant(), SentenceSplitter(first_sample, pause_ms=320)
    assistant.test.runner.is_busy = True  # such as with a timer
    thread = threading.Thread(target=assistant.run, args=(FakeMicrophone(), splitter))
    thread.start()
    assistant.request_reload([], starts_again=True)
    thread.join(0.4)
    assert thread.is_alive()
    assistant.test.runner.is_busy = False
    thread.join(3)
    assert not thread.is_alive() and assistant.starts_again


def test_nobody_is_cut_off_by_a_new_start(make_assistant):
    assistant = make_assistant()
    splitter = SentenceSplitter(first_sample, pause_ms=320)
    assert assistant._is_free(splitter)
    assistant._be_attentive()  # It waits for an answer.
    assert not assistant._is_free(splitter)
    assistant.test.clock.now += 60
    assert assistant._is_free(splitter)
    for frame in frames((1, 5)):
        splitter.feed(frame)
    assert not assistant._is_free(splitter)


@pytest.mark.parametrize(
    "said",
    [
        "start dictation",
        "set a timer for 5 minutes",
        "take attendance",
        "start the captions",
    ],
)
def test_what_a_new_start_would_end(teacher, database, said):
    from voiceassist.actions.classroom import CLASSES, ClassList

    Shelf(database, CLASSES, ClassList).add(ClassList("7B", ["Ben", "Ella"]))
    runner = teacher.assistant.runner
    assert not runner.is_busy
    assert outcome(teacher.say(f"Ana, {said}.")).kind == "done" and runner.is_busy


# --- The window -----------------------------------------------------------------------------


@pytest.fixture
def main(qtbot, database):
    main = MainWindow(database)
    qtbot.addWidget(main)
    main.show()
    main.sidebar.setCurrentRow([main.sidebar.item(i).text() for i in range(9)].index("Settings"))
    return main


def save_as(monkeypatch, panel, name):
    def fill_in(dialog):
        dialog.name.setText(name)
        dialog.save.click()
        return dialog.result()

    monkeypatch.setattr(NameDialog, "exec", fill_in)
    panel.save.click()


def test_saving_and_using_one_in_the_window(main, database, monkeypatch):
    settings, panel = main.settings, main.settings.profiles
    assert not panel.box.isEnabled() and not panel.use.isEnabled() and not panel.delete.isEnabled()
    settings.fields["timer.warning"].setValue(6)  # not saved yet
    save_as(monkeypatch, panel, "Exam profile")
    assert database.get("timer.warning") == 6
    assert (panel.message.text(), panel.box.currentText()) == ("Saved as “Exam”.", "Exam (in use)")
    assert not panel.use.isEnabled() and panel.delete.isEnabled()

    settings.fields["timer.warning"].setValue(2)
    settings.save()
    assert panel.box.currentText() == "Exam" and panel.use.isEnabled()
    panel.use.click()
    assert settings.fields["timer.warning"].value() == database.get("timer.warning") == 6
    assert panel.message.text() == "The profile “Exam” is in use."
    assert [panel.box.itemText(i) for i in range(2)] == ["Exam (in use)", PREVIOUS]

    asked = []
    monkeypatch.setattr(panel_module, "confirm", lambda _, text, __: asked.append(text) or True)
    panel.delete.click()
    assert "“Exam”" in asked[0] and panel.box.currentText() == PREVIOUS
    assert database.get("timer.warning") == 6


def test_nothing_is_saved_if_the_page_has_a_mistake(main, database, monkeypatch):
    main.settings.fields["matcher.ask_score"].setValue(0.9)
    save_as(monkeypatch, main.settings.profiles, "Exam")
    assert Profiles(database).all() == [] and "Not saved" in main.settings.message.text()


def test_the_name_is_checked_while_typing(qtbot, database):
    profiles = Profiles(database)
    profiles.save("Exam")
    dialog = NameDialog(None, profiles)
    qtbot.addWidget(dialog)
    dialog.name.setText("exam")
    assert "replaces" in dialog.note.text()
    dialog.name.setText("Previous")
    assert "replaces" not in dialog.note.text()
    dialog.save.click()
    assert dialog.problem.text().startswith("I use the name “Previous” myself")


def test_a_change_by_voice_shows_at_once(main, database):
    field = main.settings.fields["timer.warning"]
    save_profile(database, "Exam", {"timer.warning": 9, "window.talk_bar": True})
    Profiles(database).use(1)
    assert field.value() == 1
    main.engine.event.emit(SettingsChanged())
    assert field.value() == 9 and main.settings.profiles.box.currentText() == "Exam (in use)"
    assert not main.home.typed.isHidden()


def test_the_window_starts_again_too(main, database, assistants, qtbot):
    save_profile(database, "Exam", {"compute.device": "hardware"})
    main.settings.profiles.refresh()
    engine = main.engine
    engine.start()
    qtbot.waitUntil(lambda: engine.mood is Mood.LISTENING)
    assert "gpu" not in engine.models
    main.settings.profiles.use.click()
    assert "as soon as nothing else is running" in main.settings.profiles.message.text()
    qtbot.waitUntil(lambda: len(assistants) == 2 and engine.mood is Mood.LISTENING, timeout=5000)
    assert engine.is_running and engine._assistant is assistants[1] and "gpu" in engine.models
    engine.stop(wait_seconds=3)
    qtbot.waitUntil(lambda: not engine.is_running)
    assert len(assistants) == 2


def test_a_new_start_that_is_wanted_while_it_loads_is_not_lost(
    main, assistants, qtbot, monkeypatch
):
    """It has read the old settings by then."""
    build, may_finish = runtime.build_assistant, threading.Event()

    def slowly(*arguments, **options):
        may_finish.wait(5)
        return build(*arguments, **options)

    monkeypatch.setattr(runtime, "build_assistant", slowly)
    engine = main.engine
    engine.start()
    engine.restart()
    may_finish.set()
    qtbot.waitUntil(lambda: len(assistants) == 2 and engine.mood is Mood.LISTENING, timeout=5000)
    qtbot.wait(300)
    assert len(assistants) == 2  # once, and not again and again
    engine.stop(wait_seconds=3)
    qtbot.waitUntil(lambda: not engine.is_running)
    engine.start()  # What was wanted before is no reason to start twice now.
    qtbot.waitUntil(lambda: len(assistants) == 3 and engine.mood is Mood.LISTENING, timeout=5000)
    qtbot.wait(300)
    engine.stop(wait_seconds=3)
    assert len(assistants) == 3


# --- The terminal ---------------------------------------------------------------------------


def test_profiles_in_the_terminal(run, database):
    database.set("timer.warning", 5)
    assert run("profile", "save", "Exam")[1] == "Saved as “Exam”.\n"
    database.set("timer.warning", 2)
    assert run("profile", "list")[1] == "  Exam\n"
    assert run("profile", "use", "exam")[1] == "The profile “Exam” is in use.\n"
    assert database.get("timer.warning") == 5
    assert run("profile", "list")[1] == "* Exam\n  Previous\n"
    assert run("profile", "delete", "Exam")[1] == "Deleted the profile “Exam”.\n"
    for command in ("use", "delete"):
        code, _, errors = run("profile", command, "Exam")
        assert code == 1 and "No profile is named “Exam”" in errors
    assert "myself" in run("profile", "save", "Previous")[2]


def test_a_profile_that_needs_the_window_ends_the_terminal(run, database, monkeypatch):
    def build(*_, **__):
        assistant = SimpleNamespace(starts_again=True, is_asleep=False, announce=lambda _: None)
        return contextlib.nullcontext(assistant)

    monkeypatch.setattr(runtime, "build_assistant", build)
    monkeypatch.setattr(runtime, "listen", lambda *_: database.set("assistant.mode", "button"))
    code, output, errors = run("run")
    assert (code, output.count("Listening."), output.count("Loading…")) == (1, 1, 2)
    assert "only in the window" in errors
