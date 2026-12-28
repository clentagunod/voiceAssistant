"""Recording the screen, with a stand-in for ffmpeg. No test may record a real screen or room."""

import shutil
from types import SimpleNamespace

import pytest

from voiceassist.actions import recording
from voiceassist.actions.errors import ActionError
from voiceassist.actions.recording import ScreenRecorder
from voiceassist.audio import devices
from voiceassist.audio.pipewire import SoundDevice
from voiceassist.system import wait_for

_PROGRAM = """#!/bin/sh
for last; do :; done
echo "$@" > "{folder}/command"
{what}
"""
_UNTIL_TOLD = 'read -r -n 1 key 2>/dev/null || key=$(head -c 1); echo video > "$last"'


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """A recorder whose videos end up in a private folder, and what it showed."""
    programs, videos, shown = tmp_path / "programs", tmp_path / "videos", []
    programs.mkdir(), videos.mkdir()

    def use(what=_UNTIL_TOLD, countdown=0.0):
        program = programs / "ffmpeg"
        program.write_text(_PROGRAM.format(folder=tmp_path, what=what))
        program.chmod(0o755)
        return ScreenRecorder(lambda: "the microphone", shown.append, countdown)

    monkeypatch.setenv("PATH", f"{programs}:/usr/bin:/bin")
    monkeypatch.setenv("DISPLAY", ":123")
    monkeypatch.setattr(recording, "known_folder", lambda name: {"VIDEOS": videos}[name])
    return SimpleNamespace(
        use=use, shown=shown, videos=videos, programs=programs, command=tmp_path / "command"
    )


def test_from_start_to_stop(studio):
    recorder = studio.use()
    assert recorder.do("about") == "No, I'm not recording."
    assert recorder.do("start") == "Recording starts in 3 seconds."
    assert wait_for(lambda: studio.command.exists() and studio.shown, 5)
    assert studio.shown[0].startswith("Recording the screen and the microphone.")
    with pytest.raises(ActionError, match="already recording"):
        recorder.do("start")
    assert recorder.do("about") == "Yes, I've been recording for 1 second."
    assert recorder.do("stop") == "Saved 1 second in your Videos folder."
    (video,) = studio.videos.iterdir()
    assert video.name.startswith("Recording 20") and video.read_text() == "video\n"
    assert studio.shown[-1] == "" and recorder.news() == ""
    said = studio.command.read_text()
    assert "x11grab -framerate 15 -i :123" in said and "-f pulse -i the microphone" in said
    with pytest.raises(ActionError, match="I'm not recording"):
        recorder.do("stop")


def test_changing_ones_mind_before_it_starts(studio):
    recorder = studio.use(countdown=60)
    recorder.start()
    assert recorder.stop() == "Okay, I won't record."
    assert not studio.command.exists() and studio.shown == []
    assert recorder.close() is None and studio.shown == []


def test_it_tells_when_it_ends_by_itself(studio):
    recorder = studio.use('echo video > "$last"')  # as it does at the longest time or size
    recorder.start()
    news = wait_for(recorder.news, 5)
    assert news.startswith("The recording ended") and "Videos folder" in news
    assert recorder.news() == "" and wait_for(lambda: studio.shown[-1:] == [""], 5)


def test_a_microphone_that_cannot_be_used(studio, caplog):
    recorder = studio.use('echo "no such microphone" >&2; exit 1')
    recorder.start()
    assert wait_for(recorder.news, 5) == "I couldn't record the screen."
    assert "no such microphone" in caplog.text


def test_the_video_is_saved_when_the_assistant_is_turned_off(studio):
    recorder = studio.use()
    recorder.start()
    assert wait_for(lambda: studio.command.exists() and studio.shown, 5)
    recorder.close()
    assert studio.shown[-1] == "The recording ended too. Saved 1 second in your Videos folder."


def test_what_is_missing_is_explained(studio, monkeypatch):
    recorder = studio.use()
    full = SimpleNamespace(free=1_500_000_000)
    with monkeypatch.context() as change:
        change.setattr(shutil, "disk_usage", lambda _: full)
        with pytest.raises(ActionError, match="too little free space"):
            recorder.start()
    with monkeypatch.context() as change:
        change.delenv("DISPLAY")
        with pytest.raises(ActionError, match="can't see the screen"):
            recorder.start()
    with monkeypatch.context() as change:
        change.setenv("PATH", str(studio.videos))
        with pytest.raises(ActionError, match="needs the program ffmpeg"):
            recorder.start()


def test_the_microphone_of_the_assistant_is_recorded(monkeypatch):
    here = [
        SoundDevice("built-in", "Microphone"),
        SoundDevice("bluez_input.1", "Headset", "00:11:22:33:44:55"),
    ]
    monkeypatch.setattr(devices, "sources", lambda: here)
    assert devices.node_of("source:built-in") == "built-in"
    assert devices.node_of("bluetooth:00:11:22:33:44:55") == "bluez_input.1"
    for elsewhere in ("", "source:gone", "bluetooth:66:77:88:99:AA:BB", "an old name"):
        assert devices.node_of(elsewhere) == ""
