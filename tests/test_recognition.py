"""Voice Recognition: who may give commands."""

import numpy as np
import pytest

from voiceassist.audio.enroll import SENTENCES, Enrollment
from voiceassist.audio.voiceprint import _features, trim_silence
from voiceassist.core.assistant import Heard, Ignored, Preview, Problem
from voiceassist.core.recognition import (
    LIMITS,
    VOICE_MODEL,
    Recognized,
    VoiceCheck,
    load_reference_voices,
)
from voiceassist.core.settings import SettingError
from voiceassist.storage.database import Database, SavedVoice

RATE = 16_000


def unit(vector):
    return vector / np.linalg.norm(vector)


REFERENCE = load_reference_voices()
AVERAGE = REFERENCE.mean(axis=0)
CLENT, JONAH, STRANGER = (
    unit(np.random.default_rng(seed).normal(size=256)).astype(np.float32) for seed in range(3)
)


def sounds_like(person, share=1.0, other=STRANGER):
    """A voiceprint that is this much one person and otherwise another one."""
    return unit(AVERAGE + share * person + (1 - share) * other).astype(np.float32)


def save(database, name, person, **details):
    voice = {"model": VOICE_MODEL, "print": sounds_like(person).tobytes(), **details}
    database.save_voice(SavedVoice(name, **voice))


@pytest.fixture
def check(database):
    """Clent and Jonah are saved. What it "hears" is a voiceprint instead of sound."""
    save(database, "Clent", CLENT)
    save(database, "Jonah", JONAH)
    return VoiceCheck(database, lambda heard: heard, REFERENCE)


# --- Telling voices apart -------------------------------------------------------------------


def test_saved_voices_are_accepted_by_name(check):
    assert (check(sounds_like(CLENT)).name, check(sounds_like(CLENT)).accepted) == ("Clent", True)
    assert (check(sounds_like(JONAH)).name, check(sounds_like(JONAH)).accepted) == ("Jonah", True)


def test_a_stranger_is_not_accepted(check):
    who = check(sounds_like(STRANGER))
    assert not who.accepted
    assert who.match < 0.5


def test_too_little_speech_is_not_accepted(check):
    check._voiceprint = lambda _: None
    assert check(np.zeros(100, np.float32)) == Recognized()


def test_nobody_is_accepted_without_saved_voices(database):
    check = VoiceCheck(database, lambda heard: heard, REFERENCE)
    assert not check(sounds_like(CLENT)).accepted
    with pytest.raises(SettingError, match="Add your voice"):
        check.require_a_voice()


def test_switched_off_and_outdated_voices_are_ignored(check, database):
    database.enable_voice("Clent", False)
    save(database, "Jonah", JONAH, model="an-older-model")
    check.reload()
    assert not check(sounds_like(CLENT)).accepted
    assert not check(sounds_like(JONAH)).accepted


def test_strictness_and_short_answers_change_how_much_proof_is_needed(check, database):
    def accepted(**how):
        shares = np.linspace(0, 1, 400)
        return sum(check(sounds_like(CLENT, share), **how).accepted for share in shares)

    counts = []
    for strictness in ("strict", "balanced", "relaxed"):
        database.set("recognition.strictness", strictness)
        check.reload()
        counts.append(accepted())
        assert accepted(short_answer=True) > accepted()
    assert 0 < counts[0] < counts[1] < counts[2] < 400


def test_more_saved_voices_need_more_proof(check, database):
    def accepted():
        check.reload()
        return sum(check(sounds_like(CLENT, share)).accepted for share in np.linspace(0, 1, 400))

    two = accepted()
    database.enable_voice("Jonah", False)
    assert 0 < two < accepted() < 400


def test_a_match_of_one_half_is_just_enough(check, database):
    results = [check(sounds_like(CLENT, share)) for share in np.linspace(0, 1, 400)]
    assert all(who.accepted == (who.match >= 0.5) for who in results)


# --- Voiceprints ----------------------------------------------------------------------------


def test_sound_features_equal_the_ones_the_model_learned_from():
    """The numbers come from the official library, kaldi_native_fbank."""
    t = np.arange(RATE) / RATE
    tone = 0.3 * np.sin(2 * np.pi * 220 * t) + 0.1 * np.sin(2 * np.pi * (500 + 1500 * t) * t)
    features = _features(tone.astype(np.float32))
    assert features.shape == (98, 80)
    official = {(0, 0): 1.459, (0, 40): -2.089, (20, 10): -0.010, (50, 33): -0.344, (97, 79): 1.184}
    for place, value in official.items():
        assert features[place] == pytest.approx(value, abs=0.002)


def test_silence_around_speech_is_cut_off():
    speech = np.random.default_rng(0).normal(0, 0.1, RATE).astype(np.float32)
    quiet = np.zeros(RATE // 2, np.float32)
    assert trim_silence(np.concatenate([quiet, speech, quiet])).size == speech.size
    assert trim_silence(quiet).size == 0
    assert trim_silence(quiet[:0]).size == 0


# --- Learning a voice -----------------------------------------------------------------------


def spoken(seconds=2.0, loudness=0.1):
    return np.random.default_rng(0).normal(0, loudness, int(seconds * RATE)).astype(np.float32)


def test_a_voice_is_learned_from_good_sentences_only():
    vectors = iter([sounds_like(CLENT, 0.9), sounds_like(JONAH), None])
    enrollment = Enrollment(lambda _: next(vectors, sounds_like(CLENT)))
    assert enrollment.sentence == SENTENCES[0]
    assert "too short" in enrollment.add(spoken(seconds=0.8))
    assert "very quiet" in enrollment.add(spoken(loudness=0.002))
    assert "too loud" in enrollment.add(np.sign(spoken()))
    assert enrollment.accepted == 0
    assert enrollment.add(spoken()) == ""
    assert "someone else" in enrollment.add(spoken())
    assert "couldn't hear" in enrollment.add(spoken())
    assert enrollment.sentence == SENTENCES[1]
    while not enrollment.is_complete:
        assert enrollment.add(spoken()) == ""
    voice = enrollment.result("Clent")
    assert (voice.name, voice.model, len(voice.print)) == ("Clent", VOICE_MODEL, 256 * 4)
    assert np.frombuffer(voice.print, np.float32) @ sounds_like(CLENT) > 0.99


# --- What the assistant does with it --------------------------------------------------------


class FakeCheck:
    """Says who is speaking without listening."""

    def __init__(self, name):
        self.name = name
        self.short_answers = []

    def reload(self):
        pass

    def __call__(self, _audio, short_answer=False):
        self.short_answers.append(short_answer)
        return Recognized(self.name or "Clent", 0.9 if self.name else 0.1, bool(self.name))


AUDIO = np.zeros(RATE, np.float32)


@pytest.fixture
def obeys_voices(make_assistant, database):
    """An assistant that only obeys saved voices, while `speaker` says `text`."""

    def make(speaker, text):
        save(database, "Clent", CLENT)
        database.set("recognition.mode", "voice")
        heard = []

        def transcribe(audio):
            heard.append(audio)
            return text

        assistant = make_assistant(recognize=FakeCheck(speaker), transcribe=transcribe)
        assistant.test.transcribed = heard
        return assistant

    return make


def test_a_saved_voice_needs_no_name(obeys_voices, database):
    a = obeys_voices("Clent", "Next slide.")
    assert a._hear(AUDIO)
    assert a.test.runner.ran == ["presentation.next"]
    assert Heard("Next slide.", addressed=True, voice="Clent") in a.test.events
    assert database.history()[0].outcome == "done"


def test_other_voices_are_ignored_even_with_the_name(obeys_voices, database):
    a = obeys_voices("", "Ana, next slide.")
    assert not a._hear(AUDIO)
    assert a.test.runner.ran == a.test.speaker.said == a.test.transcribed == []
    assert a.test.events[-1] == Ignored()
    assert database.history() == []


@pytest.mark.parametrize("text", ["Plants need water.", "The next step is on the next slidey."])
def test_a_lecture_is_not_interrupted_or_saved(obeys_voices, database, text):
    a = obeys_voices("Clent", text)
    assert not a._hear(AUDIO)
    assert a.test.runner.ran == a.test.speaker.said == database.history() == []


def test_saved_voices_can_still_use_the_name(obeys_voices):
    a = obeys_voices("Clent", "Ana, abracadabra.")
    assert a._hear(AUDIO)
    assert a.test.speaker.said == ["Sorry, I don't know that command."]


def test_only_answers_need_less_proof(obeys_voices):
    a = obeys_voices("Clent", "yes")
    a._hear(AUDIO)
    a._be_attentive()
    a._hear(AUDIO)
    assert a._recognize.short_answers == [False, True]


def test_nobody_gets_in_when_the_check_breaks(obeys_voices):
    a = obeys_voices("Clent", "next slide")
    a._recognize = type("Broken", (), {"__call__": lambda *_: 1 / 0})()
    assert not a._hear(AUDIO)
    assert a.test.runner.ran == a.test.transcribed == []
    assert any(isinstance(event, Problem) for event in a.test.events)


def test_live_words_show_only_saved_voices(obeys_voices):
    for speaker, shown in (("Clent", ["words"]), ("", [])):
        a = obeys_voices(speaker, "words")
        a.live_words, a._until_preview = True, 0
        microphone = type("Quiet", (), {"frames": type("Empty", (), {"empty": lambda _: True})()})
        splitter = type("Busy", (), {"is_speaking": True, "so_far": lambda _: AUDIO})()
        a._preview(microphone, splitter, AUDIO.size)
        assert [e.text for e in a.test.events if isinstance(e, Preview)] == shown


def test_general_mode_never_checks_voices(make_assistant):
    a = make_assistant(recognize=FakeCheck(""), transcribe=lambda _: "Ana, next slide")
    assert a._hear(AUDIO)
    assert a.test.runner.ran == ["presentation.next"]
    assert a._recognize.short_answers == []


# --- Storage --------------------------------------------------------------------------------


def test_voices_survive_a_restart_and_names_ignore_case(database, data):
    save(database, "Clent", CLENT)
    save(database, " clent ", JONAH)
    database.enable_voice("CLENT", False)
    again = Database(data / "voiceassist.db")
    assert again.voices() == [
        SavedVoice("clent", VOICE_MODEL, sounds_like(JONAH).tobytes(), enabled=False)
    ]
    again.close()


def test_a_deleted_voice_leaves_no_trace_in_the_file(database, data):
    save(database, "Clent", CLENT)
    file, print_ = data / "voiceassist.db", sounds_like(CLENT).tobytes()
    assert print_ in file.read_bytes()
    database.delete_voice("Clent")
    assert print_[:64] not in file.read_bytes()
    assert database.voices() == []


def test_only_the_owner_can_read_the_file(database, data):
    assert (data / "voiceassist.db").stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("name", ["", "   ", "x" * 41])
def test_voices_need_a_sensible_name(database, name):
    with pytest.raises(SettingError, match="1 to 40 letters"):
        save(database, name, CLENT)


def test_unknown_voices_cannot_be_changed(database):
    for change in (database.delete_voice, lambda name: database.enable_voice(name, True)):
        with pytest.raises(SettingError, match="No saved voice is named “Nobody”"):
            change("Nobody")


def test_voice_mode_needs_a_voice_that_is_switched_on(database):
    with pytest.raises(SettingError, match="Add a voice first"):
        database.set("recognition.mode", "voice")
    save(database, "Clent", CLENT, enabled=False)
    with pytest.raises(SettingError):
        database.set("recognition.mode", "voice")
    database.enable_voice("Clent", True)
    assert database.set("recognition.mode", "voice") == "voice"


def test_the_general_mode_is_the_default(database):
    assert database.get("recognition.mode") == "general"
    assert set(LIMITS) == {"relaxed", "balanced", "strict"}
