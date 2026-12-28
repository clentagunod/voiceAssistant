"""The speaker that is chosen, beeps in place of words, and voices in the background."""

import json
import os
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
import sounddevice

from conftest import FRAME, FakeSpeaker, FakeStream, first_sample
from voiceassist.actions.classroom import CLASSES, ClassList
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.audio import outputs, pipewire
from voiceassist.audio.beeps import Beep, sound_of
from voiceassist.audio.outputs import node_of, open_speaker, speaker_choices
from voiceassist.audio.pipewire import items
from voiceassist.audio.recorder import SentenceSplitter, loudness
from voiceassist.audio.speaker import Speaker
from voiceassist.core.assistant import Notice, Outcome
from voiceassist.core.settings import SettingError
from voiceassist.storage.shelf import Shelf
from voiceassist.system import run_tool
from voiceassist.ui import microphones as panel_module
from voiceassist.ui.engine import Engine
from voiceassist.ui.microphones import TestMicrophoneDialog
from voiceassist.ui.settings import SettingsPage

HEADSET = "AA:BB:CC:DD:EE:01"
RATE = 22_050


def node(number, name, description, card=40, **more):
    about = {"media.class": "Audio/Sink", "node.name": name, "node.description": description}
    return {"id": number, "info": {"props": {**about, "device.id": card, **more}}}


@pytest.fixture
def system(monkeypatch):
    """A laptop with a projector at its HDMI socket, and a headset that can be switched off."""
    system = SimpleNamespace(headset="bluez_output.AA_BB_CC_DD_EE_01.1", works=True)

    def pw_dump(*command, seconds=5):
        assert command == ("pw-dump",)
        card = {"media.class": "Audio/Device", "device.description": "HD Audio"}
        default = {"key": "default.audio.sink", "value": {"name": "alsa.built_in"}}
        found = [
            {"id": 40, "info": {"props": card}},
            node(41, "alsa.built_in", "HD Audio Speaker + Headphones"),
            node(42, "alsa.hdmi", "HD Audio HDMI / DisplayPort 1 Output"),
            node(43, "alsa.usb", "Logitech Analog Stereo", card=99),
            {"id": 45, "metadata": [default], "props": {}},
        ]
        if system.headset:
            about = {"api.bluez5.address": HEADSET}
            found.append(node(44, system.headset, "My Headset", card=70, **about))
        return json.dumps(found) if system.works else None

    monkeypatch.setattr(pipewire, "run_tool", pw_dump)
    return system


# --- Which speaker --------------------------------------------------------------------------


def test_speakers_have_readable_names(system):
    assert [(c.key, c.name) for c in speaker_choices()] == [
        ("", "System default (Speaker + Headphones)"),
        ("sink:alsa.built_in", "Speaker + Headphones"),
        ("sink:alsa.hdmi", "HDMI / DisplayPort 1 Output"),
        ("sink:alsa.usb", "Logitech Analog Stereo"),
        (f"bluetooth:{HEADSET}", "My Headset (Bluetooth)"),
    ]


def test_a_headset_is_found_again_under_another_name(system):
    """Its name changes when its microphone is switched on."""
    key = f"bluetooth:{HEADSET}"
    assert node_of(key) == "bluez_output.AA_BB_CC_DD_EE_01.1"
    system.headset = "bluez_output.AA_BB_CC_DD_EE_01.headset-head-unit"
    assert node_of(key) == system.headset
    system.headset = ""
    with pytest.raises(ConnectionError, match="isn't connected"):
        node_of(key)


def test_without_pipewire_the_names_of_the_devices_count(system, monkeypatch):
    system.works = False
    found = [
        {"name": "pulse", "max_output_channels": 2},
        {"name": "webcam", "max_output_channels": 0},
    ]
    monkeypatch.setattr(sounddevice, "query_devices", lambda: found)
    assert [choice.key for choice in speaker_choices()] == ["", "pulse"]


def test_the_sound_goes_to_the_chosen_speaker_and_nowhere_else(system, streams, monkeypatch):
    monkeypatch.setenv("PIPEWIRE_ALSA", "mine")
    open_speaker("sink:alsa.usb", RATE)
    open_speaker("", RATE)
    chosen, default = streams
    assert (chosen.device, default.device) == ("pipewire", None)
    options = {"target.object": "alsa.usb", "node.dont-reconnect": True}
    assert json.loads(chosen.options) == options
    assert default.options == os.environ["PIPEWIRE_ALSA"] == "mine"


def test_while_it_is_away_only_important_things_come_from_the_default_one(system, streams):
    system.headset = ""
    with pytest.raises(ConnectionError):
        open_speaker(f"bluetooth:{HEADSET}", RATE)
    assert not streams
    open_speaker(f"bluetooth:{HEADSET}", RATE, anywhere=True)
    assert streams[0].device is None


def test_a_speaker_that_disappears_while_it_is_opened_is_away_too(system, monkeypatch):
    def broken(*_, **__):
        raise sounddevice.PortAudioError("no such device")

    monkeypatch.setattr(sounddevice, "OutputStream", broken)
    with pytest.raises(ConnectionError):
        open_speaker("sink:alsa.usb", RATE)
    with pytest.raises(sounddevice.PortAudioError):  # The default one has another problem.
        open_speaker("", RATE)


# --- Playing --------------------------------------------------------------------------------


@pytest.fixture
def speaker(system, streams, monkeypatch):
    """Says a second of the same sound for every sentence."""
    monkeypatch.setattr("voiceassist.audio.speaker.PiperVoice", SimpleNamespace(load=lambda _: 0))
    speaker = Speaker(None, lambda: speaker.key)
    speaker.key = "sink:alsa.usb"
    voice = np.linspace(-0.5, 0.5, RATE, dtype=np.float32)
    monkeypatch.setattr(speaker, "synthesize", lambda text, *_: (voice[: RATE * bool(text)], RATE))
    speaker.voice = voice
    return speaker


def test_everything_is_played_to_the_end(speaker, streams):
    speaker.say("Hello.")
    (stream,) = streams
    assert np.array_equal(stream.sound[:RATE], speaker.voice)
    assert not stream.sound[RATE:].any() and stream.sound.size > RATE
    assert stream.cut_off == 0 and stream.is_closed
    speaker.say("")
    assert len(streams) == 1


@pytest.mark.parametrize("seconds", [0.3, 1.05])  # while it speaks, and in the very last moment
def test_a_speaker_that_is_unplugged_never_blocks_it(speaker, streams, monkeypatch, seconds):
    monkeypatch.setattr(FakeStream, "lose_after", seconds)
    with pytest.raises(ConnectionError, match="isn't connected"):
        speaker.say("Hello.")
    assert streams[0].is_closed
    monkeypatch.setattr(FakeStream, "lose_after", None)
    speaker.say("Hello again.")
    assert streams[1].cut_off == 0


def test_a_sound_system_that_stands_still_is_given_up(speaker, streams, monkeypatch):
    monkeypatch.setattr("voiceassist.audio.speaker._GONE_AFTER", 0.05)
    monkeypatch.setattr(FakeStream, "seconds", 0)
    with pytest.raises(ConnectionError):
        speaker.say("Hello.")
    speaker.key = ""
    with pytest.raises(sounddevice.PortAudioError, match="doesn't play"):
        speaker.say("Hello.")
    assert all(stream.is_closed for stream in streams)


def test_it_can_be_hushed_and_speaks_again(speaker, streams):
    talking = threading.Thread(target=speaker.say, args=("A long story.",))
    talking.start()
    while not (streams and streams[0].sound.size):
        time.sleep(0.001)
    speaker.hush()
    talking.join(1)
    assert not talking.is_alive() and streams[0].sound.size < RATE and streams[0].is_closed
    speaker.beep(Beep.DONE)
    assert streams[1].cut_off == 0


@pytest.mark.parametrize(("own", "speed", "scale"), [(1, 1.0, 1), (1.15, 1.0, 1.15), (1.2, 2, 0.6)])
def test_a_voice_keeps_the_pace_it_was_made_for(monkeypatch, own, speed, scale):
    """Jarvis is made for a slower one. The speed in Settings counts from there."""
    asked = []

    def synthesize(_text, config):
        asked.append(config.length_scale)
        return []

    voice = SimpleNamespace(config=SimpleNamespace(length_scale=own), synthesize=synthesize)
    monkeypatch.setattr(
        "voiceassist.audio.speaker.PiperVoice", SimpleNamespace(load=lambda _: voice)
    )
    Speaker(None).synthesize("Hello.", speed, 1.0)
    assert asked == [pytest.approx(scale)]


def test_beeps_differ_and_begin_and_end_softly():
    sounds = {beep: sound_of(beep, RATE) for beep in Beep}
    for sound in sounds.values():
        assert 0.1 < sound.size / RATE < 0.4 and 0.2 < np.abs(sound).max() < 0.5
        assert abs(sound[0]) < 0.01 and abs(sound[-1]) < 0.01  # Anything else is a click.

    def pitch(sound):
        return np.argmax(np.abs(np.fft.rfft(sound, RATE)))  # in hertz

    assert pitch(sounds[Beep.FAILED]) < pitch(sounds[Beep.ASKING]) <= 990
    assert pitch(sounds[Beep.DONE]) == pytest.approx(880, abs=5)


# --- Beeps in place of words ----------------------------------------------------------------


@pytest.fixture
def beeping(teacher, database):
    """What it said or played after a sentence of the teacher."""
    database.set("voice.beeps", True)
    teacher.assistant.load([])

    def hear(text):
        teacher.speaker.said, teacher.speaker.beeps = [], []
        teacher.say(text)
        return teacher.speaker.said or teacher.speaker.beeps

    return hear


@pytest.mark.parametrize(
    ("said", "sound"),
    [
        ("Ana.", [Beep.ASKING]),
        ("Ana, go to slide 5.", [Beep.DONE]),
        ("Ana, start dictation.", [Beep.DONE]),
        ("Ana, abracadabra.", [Beep.FAILED]),
    ],
)
def test_a_beep_is_enough_for_what_can_be_seen(beeping, said, sound):
    assert beeping(said) == sound


@pytest.mark.parametrize(
    ("said", "words"),
    [
        ("Ana, what is 15 percent of 240?", "36"),
        ("Ana, what time is it?", "It is"),
        ("Ana, set a timer for 5 minutes.", "5 minutes"),
        ("Ana, note buy chalk.", "chalk"),
        ("Ana, shut down the computer.", "Should I"),  # a question
        ("Ana, open file number 7.", "7"),  # what went wrong
    ],
)
def test_what_a_beep_cannot_tell_is_still_spoken(beeping, said, words):
    (reply,) = beeping(said)
    assert words in reply


def test_a_cancelled_question_ends_with_a_beep(beeping):
    beeping("Ana, shut down the computer.")
    assert beeping("No.") == [Beep.DONE]


def test_a_routine_speaks_if_one_of_its_steps_tells_something(beeping, teacher, database):
    for name, last in (("silent", "go to slide 6"), ("telling", "what time is it")):
        routine = Routine(f"my {name} routine", ["go to slide 5", last])
        Shelf(database, ROUTINES, Routine).add(routine)
    teacher.assistant.load([])
    assert beeping("Ana, my silent routine.") == [Beep.DONE]
    assert "It is" in beeping("Ana, my telling routine.")[0]


def test_without_spoken_replies_there_are_only_beeps(beeping, teacher, database):
    database.set("voice.enabled", False)
    teacher.assistant.load([])
    assert beeping("Ana, what time is it?") == [Beep.DONE]
    assert beeping("Ana, shut down the computer.") == [Beep.ASKING]
    assert beeping("Ana, open file number 7.") == [Beep.FAILED]
    database.set("voice.beeps", False)
    teacher.assistant.load([])
    assert beeping("Ana, what time is it?") == []


def test_timers_are_spoken_whatever_is_chosen(beeping, teacher, database):
    database.set("voice.enabled", False)
    teacher.assistant.load([])
    teacher.assistant.runner.reminder = lambda: "Time is up!"
    teacher.speaker.said = []
    teacher.assistant._remind()
    assert teacher.speaker.said == ["Time is up!"]


# --- A speaker that is away -----------------------------------------------------------------


def test_nobody_else_hears_the_replies_while_the_speaker_is_away(teacher):
    teacher.speaker.is_away = True
    events = teacher.say("Ana, what time is it?")
    assert teacher.speaker.said == []
    assert any(isinstance(e, Outcome) and e.message.startswith("It is") for e in events)
    assert "only shown" in events[-1].message and isinstance(events[-1], Notice)
    teacher.speaker.is_away = False
    assert Notice("") in teacher.say("Ana, what time is it?")  # The notice goes away.
    assert Notice("") not in teacher.say("Ana, what time is it?")


def test_timers_and_reminders_are_heard_anyway(teacher):
    teacher.speaker.is_away = True
    runner = teacher.assistant.runner
    runner.reminder = lambda: "Reminder: buy chalk."
    teacher.assistant._remind()
    runner.warning = lambda: "1 minute left."
    teacher.assistant._remind()
    assert teacher.speaker.said == ["Reminder: buy chalk.", "1 minute left."]


def test_scores_stay_private_while_the_speaker_is_away(teacher, database):
    Shelf(database, CLASSES, ClassList).add(ClassList("7B", ["Ben", "Ella", "Mia"]))
    teacher.say("Ana, enter scores for quiz 3 out of 20.")
    teacher.speaker.is_away, teacher.speaker.said = True, []
    teacher.say("Number 2 has 18.")
    assert teacher.speaker.said == []


def test_reading_aloud_explains_that_the_speaker_is_away(teacher):
    teacher.speaker.is_away = True
    teacher.impress.slide = lambda _: SimpleNamespace(notes="Remember the experiment.")
    outcome = next(e for e in teacher.say("Ana, read my slide notes.") if isinstance(e, Outcome))
    assert (outcome.kind, outcome.message) == (
        "failed",
        "The speaker for my voice isn't connected.",
    )


# --- Voices in the background ---------------------------------------------------------------


def speech(level, count):
    """Frames that are this loud, as loudness() measures it."""
    return [np.full(FRAME, 10 ** ((level * 34 - 52) / 20), np.float32)] * count


def split(softest, *parts):
    """How many frames the sentences have, if everything but silence is speech."""
    splitter = SentenceSplitter(lambda f: f.any(axis=1) * 1.0, pause_ms=320, softest=softest)
    results = [splitter.feed(frame) for part in parts for frame in part]
    return [result.size // FRAME for result in results if result is not None]


def test_softer_voices_are_ignored():
    assert loudness(speech(0.3, 1)[0]) == pytest.approx(0.3, abs=0.01)
    silence = [np.zeros(FRAME, np.float32)] * 12
    quiet, clear = speech(0.3, 20), speech(0.7, 20)
    assert split(0, quiet, silence) == split(0.6, clear, silence) == [30]
    assert split(0.6, quiet, silence) == []


def test_a_sentence_ends_although_others_go_on():
    others, teacher = speech(0.3, 30), speech(0.7, 20)
    assert split(0, others, teacher, others) == []  # It would never end.
    assert split(0.6, others, teacher, others) == [9 + 20 + 10]


def test_the_limit_comes_from_the_settings(make_assistant, database, monkeypatch):
    from voiceassist import runtime
    from voiceassist.audio import recorder

    made = []
    monkeypatch.setattr(recorder, "SpeechDetector", lambda: first_sample)
    monkeypatch.setattr(recorder, "SentenceSplitter", lambda *about: made.append(about))
    monkeypatch.setattr(runtime, "open_microphone", lambda *_: threading.Lock())
    database.set("audio.quiet_limit", 45)
    runtime.listen(SimpleNamespace(run=lambda *_: None), database)
    assert made == [(first_sample, 600, 0.45)]
    with pytest.raises(SettingError):
        database.set("audio.quiet_limit", 95)


# --- Settings and terminal ------------------------------------------------------------------


@pytest.fixture
def page(qtbot, database, system, monkeypatch):
    monkeypatch.setattr(panel_module, "microphone_choices", list)
    page = SettingsPage(database, Engine(database), lambda: None)
    qtbot.addWidget(page)
    page.show()
    qtbot.waitUntil(lambda: page.speaker.box.count() > 2)
    return page


def test_a_speaker_is_chosen_tested_and_saved(page, database, qtbot, monkeypatch):
    heard, speaker = [], FakeSpeaker()

    def load_voice(name, chosen):
        heard.append((name, chosen()))
        return speaker

    monkeypatch.setattr("voiceassist.ui.models.load_voice", load_voice)
    page.fields["audio.speaker"].setCurrentText("My Headset (Bluetooth)")
    with qtbot.waitSignal(page.speaker._sample.done):
        page.speaker.test.click()
        assert not page.speaker.test.isEnabled()
    assert heard == [("en_US-hfc_female-medium", f"bluetooth:{HEADSET}")]  # before it is saved
    assert speaker.said and page.speaker.message.isHidden()
    speaker.is_away = True
    with qtbot.waitSignal(page.speaker._sample.done):
        page.speaker.test.click()
    assert page.speaker.message.text() == "The speaker for my voice isn't connected."
    page.save()
    assert database.get("audio.speaker") == f"bluetooth:{HEADSET}"


def test_a_speaker_that_is_away_stays_chosen(page, database, system, qtbot):
    database.set("audio.speaker", f"bluetooth:{HEADSET}")
    system.headset = ""
    page.refresh()
    page.speaker.look()
    qtbot.waitUntil(lambda: page.speaker.box.currentText() == "The saved speaker (not found)")
    page.save()
    assert database.get("audio.speaker") == f"bluetooth:{HEADSET}"


def test_the_microphone_test_shows_how_loud_it_is(qtbot, page, database, monkeypatch):
    opened = []
    monkeypatch.setattr(TestMicrophoneDialog, "exec", lambda self: opened.append(self))
    page.fields["audio.quiet_limit"].setValue(45)  # not saved yet
    page.microphone._test()
    (dialog,) = opened
    qtbot.addWidget(dialog)
    texts = [widget.text() for widget in dialog.findChildren(type(dialog.loudness))]
    assert "Below 45 percent, I would ignore it." in texts
    assert dialog.loudness.text() == "Loudness: 0 percent"
    dialog._recorder = SimpleNamespace(level=0.62, stop=lambda: None)
    for _ in range(15):
        dialog._show_loudness()
    dialog._recorder.level = 0  # A short pause between two words doesn't change it.
    dialog._show_loudness()
    assert dialog.loudness.text() == "Loudness: 62 percent"


def test_speakers_in_the_terminal(run, system):
    output = run("devices")[1]
    assert "Speakers:\nSystem default (Speaker + Headphones)\n    \n" in output
    assert f"My Headset (Bluetooth)\n    bluetooth:{HEADSET}\n" in output
    assert "Speakers: System default (Speaker + Headphones)" in run("doctor")[1]
    run("config", "set", "audio.speaker", f"bluetooth:{HEADSET}")
    assert "ok    Speakers: My Headset (Bluetooth)" in run("doctor")[1]
    system.headset = ""
    assert "FAIL  Speakers: the chosen one was not found" in run("doctor")[1]


# --- The real sound system ------------------------------------------------------------------


@pytest.mark.skipif(
    not os.environ.get("VOICEASSIST_SOUND_TEST"),
    reason="set VOICEASSIST_SOUND_TEST=1; adds a silent speaker for a few seconds",
)
def test_unplugging_a_real_speaker(monkeypatch):
    monkeypatch.setattr("voiceassist.audio.speaker.PiperVoice", SimpleNamespace(load=lambda _: 0))
    name = "voiceassist_test_speaker"

    def plug_in():
        return run_tool("pactl", "load-module", "module-null-sink", f"sink_name={name}").strip()

    def is_playing_there():
        found = {item["id"]: item["info"] for item in items() if item.get("info")}
        node = next(i for i, a in found.items() if (a.get("props") or {}).get("node.name") == name)
        return any(about.get("input-node-id") == node for about in found.values())

    speaker = Speaker(None, lambda: f"sink:{name}")
    sound = np.full(3 * RATE, 0.1, np.float32)
    monkeypatch.setattr(speaker, "synthesize", lambda *_: (sound, RATE))
    problems = []

    def speak():
        try:
            speaker.say("")
        except ConnectionError as error:
            problems.append(error)

    module = plug_in()
    try:
        time.sleep(0.5)
        talking = threading.Thread(target=speak)
        talking.start()
        time.sleep(1)
        assert is_playing_there()
        run_tool("pactl", "unload-module", module)
        talking.join(outputs._BUFFER_SECONDS + 3)
        assert not talking.is_alive() and problems
        with pytest.raises(ConnectionError):
            speaker.check()
    finally:
        run_tool("pactl", "unload-module", module)
