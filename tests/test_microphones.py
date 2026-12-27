"""Choosing a microphone, Bluetooth headsets, and what happens when one disappears."""

import json
import os
import queue
import re
import time

import numpy as np
import pytest
import sounddevice

from voiceassist.audio import bluetooth, devices, pipewire, recorder
from voiceassist.audio.bluetooth import Headset, HeadsetMode, connect, paired_headsets
from voiceassist.audio.devices import ChosenMicrophone, make_microphone, microphone_choices
from voiceassist.audio.pipewire import default_source, is_here, items, sources
from voiceassist.audio.recorder import Microphone
from voiceassist.runtime import MicrophoneError, open_microphone
from voiceassist.system import run_tool
from voiceassist.ui import microphones as panel_module
from voiceassist.ui.engine import Engine
from voiceassist.ui.microphones import TestMicrophoneDialog, judge
from voiceassist.ui.settings import SettingsPage

HEADSET, PHONE = "AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"
HEADSET_NODE = "bluez_input.AA_BB_CC_DD_EE_01.0"
BUILT_IN = "alsa_input.built_in"


def profile(index, name, priority, microphone=False):
    kinds = [["Audio/Sink", 1]] if index else []
    kinds += [["Audio/Source", 1]] if microphone else []
    about = {"index": index, "name": name, "priority": priority, "available": "yes"}
    return {**about, "classes": [len(kinds), *kinds]}


MUSIC = profile(1, "a2dp-sink", 18)
PHONE_CALL = profile(3, "headset-head-unit", 2, microphone=True)
PROFILES = [
    profile(0, "off", 0),
    MUSIC,
    profile(2, "headset-head-unit-cvsd", 9, microphone=True),
    PHONE_CALL,
]


def node(number, card, name, description, **more):
    about = {"media.class": "Audio/Source", "node.name": name, "node.description": description}
    return {"id": number, "info": {"props": {**about, "device.id": card, **more}}}


class FakeSystem:
    """Answers pw-dump, pw-cli and bluetoothctl as this computer would, with one headset."""

    def __init__(self):
        self.connected = True
        self.can_connect = True
        self.card_id = 70
        self.current = MUSIC
        self.changes = []

    def reconnect(self):
        self.connected, self.current = True, MUSIC
        self.card_id += 10  # PipeWire gives a new number each time

    def run(self, *command, seconds=5):
        assert all(isinstance(part, str) for part in command)
        answer = getattr(self, command[0].replace("-", "_"))
        return answer(*command[1:])

    def pw_dump(self):
        card = {"media.class": "Audio/Device", "device.description": "HD Audio Controller"}
        default = {"key": "default.audio.source", "value": {"name": BUILT_IN}}
        found = [
            {"id": 40, "info": {"props": card, "params": {}}},
            node(41, 40, BUILT_IN, "HD Audio Controller Digital Microphone"),
            node(42, 99, "alsa_input.usb", "Blue Yeti Analog Stereo"),
            {"id": 43, "info": {"props": {"media.class": "Audio/Sink", "node.name": "speakers"}}},
            {"id": 44, "metadata": [default], "props": {}},
            {"id": 45, "info": None},
        ]
        if self.connected:
            headset = {
                "media.class": "Audio/Device",
                "api.bluez5.address": HEADSET,
                "device.description": "My Headset",
            }
            params = {"EnumProfile": PROFILES, "Profile": [self.current]}
            found.append({"id": self.card_id, "info": {"props": headset, "params": params}})
            if self.current["name"].startswith("headset"):
                about = {"api.bluez5.address": HEADSET}
                found.append(node(71, self.card_id, HEADSET_NODE, "My Headset", **about))
        return json.dumps(found)

    def pw_cli(self, action, *about):
        if action == "info":
            is_here = f'"node.name": "{about[0]}"' in self.pw_dump()
            return f'*\t\tnode.name = "{about[0]}"' if is_here else "Error: unknown global"
        card, parameter, value = about
        assert (action, card, parameter) == ("set-param", str(self.card_id), "Profile")
        index = int(re.fullmatch(r"\{ index: (\d+), save: false \}", value)[1])
        self.current = next(p for p in PROFILES if p["index"] == index)
        self.changes.append(self.current["name"])
        return ""

    def bluetoothctl(self, action, *rest):
        if action == "devices":
            return f"Device {HEADSET} My Headset\nDevice {PHONE} Phone\nDevice oops; rm -rf\n\n"
        if action == "connect":
            assert rest == (HEADSET,)
            if self.can_connect:
                self.reconnect()
            return ""
        service = "0000111e" if rest == (HEADSET,) else "0000110a"
        state = "yes" if self.connected else "no"
        return f"\tConnected: {state}\n\tUUID: Something  ({service}-0000-1000-8000-00805f9b34fb)\n"


@pytest.fixture
def system(monkeypatch):
    system = FakeSystem()
    for module in (pipewire, bluetooth):
        monkeypatch.setattr(module, "run_tool", system.run)
    monkeypatch.setattr(bluetooth, "_SWITCH_SECONDS", 0.2)
    monkeypatch.setattr(bluetooth, "_ASK_SECONDS", 0.2)
    return system


# --- What can be chosen ---------------------------------------------------------------------


def test_microphones_have_readable_names(system):
    assert [(c.key, c.name, c.is_here) for c in microphone_choices()] == [
        ("", "System default (Digital Microphone)", True),
        (f"source:{BUILT_IN}", "Digital Microphone", True),
        ("source:alsa_input.usb", "Blue Yeti Analog Stereo", True),
        (f"bluetooth:{HEADSET}", "My Headset (Bluetooth)", True),
    ]
    system.connected = False
    assert microphone_choices()[-1].is_here is False


def test_a_quick_look_tells_whether_a_microphone_is_still_there(system):
    assert is_here(HEADSET_NODE) is False  # still playing music
    HeadsetMode(HEADSET).find()
    assert is_here(HEADSET_NODE) and is_here(BUILT_IN)
    system.connected = False
    assert [is_here(name) for name in (HEADSET_NODE, "", "alsa_input")] == [False] * 3


def test_only_paired_devices_with_a_microphone_are_headsets(system):
    assert paired_headsets() == [Headset(HEADSET, "My Headset", True)]


def test_without_pipewire_the_older_names_are_offered(system, monkeypatch):
    monkeypatch.setattr(system, "pw_dump", lambda: None)
    monkeypatch.setattr(devices, "list_microphones", lambda: ["USB (hw:1,0)"])
    assert [c.key for c in microphone_choices()] == ["", "USB (hw:1,0)"]


@pytest.mark.parametrize("answer", [None, "", "not json", "[]"])
def test_a_silent_sound_system_is_no_problem(system, monkeypatch, answer):
    monkeypatch.setattr(system, "pw_dump", lambda: answer)
    assert items() == sources() == []
    assert default_source([]) == ""
    assert HeadsetMode(HEADSET).find() == ""


def test_tools_that_fail_or_hang_give_nothing():
    assert run_tool("no-such-program-here") is None
    assert run_tool("false") is None
    start = time.monotonic()
    assert run_tool("sleep", "5", seconds=0.1) is None
    assert time.monotonic() - start < 2


# --- Switching a headset between music and its microphone -----------------------------------


def test_the_best_microphone_mode_is_used_and_music_returns(system):
    mode = HeadsetMode(HEADSET)
    assert mode.find() == HEADSET_NODE
    assert mode.find() == HEADSET_NODE
    assert system.changes == ["headset-head-unit"]  # not CVSD, although that has more priority
    mode.restore()
    assert system.current is MUSIC


def test_a_phone_call_in_progress_is_left_alone(system):
    system.current = PHONE_CALL
    mode = HeadsetMode(HEADSET)
    assert mode.find() == HEADSET_NODE
    mode.restore()
    assert system.changes == []


def test_music_chosen_by_someone_else_is_respected(system):
    mode = HeadsetMode(HEADSET)
    mode.find()
    system.current = MUSIC
    assert mode.find() == ""
    system.reconnect()
    assert mode.find() == HEADSET_NODE


def test_a_headset_that_is_away_or_has_no_microphone(system, monkeypatch):
    monkeypatch.setitem(PHONE_CALL, "available", "no")
    monkeypatch.setitem(PROFILES[2], "available", "no")
    assert HeadsetMode(HEADSET).find() == ""
    system.connected = False
    mode = HeadsetMode(HEADSET)
    assert mode.find() == ""
    mode.restore()
    assert system.changes == []


def test_only_real_addresses_reach_bluetoothctl(system):
    system.connected = False
    for address in ("", "AA:BB", "--help", f"{HEADSET}; reboot", HEADSET.lower()):
        connect(address)
        assert not system.connected
    connect(HEADSET)
    assert system.connected


# --- Listening with it ----------------------------------------------------------------------


class FakeStream:
    """Stands in for a sound stream, and writes down what was opened and closed."""

    log: list = []
    broken = False

    def __init__(self, device="", node="", only_this=False):
        if self.broken:
            raise sounddevice.PortAudioError("busy")
        self.name = node or device or "default"
        self.frames, self.level, self.is_active = queue.Queue(), 0.5, True
        self.frames.put(self.name)
        self.log.append(f"open {self.name}{' only' if only_this else ''}")

    def clear(self):
        self.frames = queue.Queue()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.log.append(f"close {self.name}")


@pytest.fixture
def streams(monkeypatch, system):
    monkeypatch.setattr(FakeStream, "log", [])
    monkeypatch.setattr(FakeStream, "broken", False)
    monkeypatch.setattr(devices, "Microphone", FakeStream)
    monkeypatch.setattr(devices, "_LOOK_SECONDS", 0.01)
    return FakeStream


class Listening:
    """Opens a microphone as the assistant does, running requests when asked to."""

    def __init__(self, key, **how):
        self.requests, self.notices = queue.Queue(), []
        self.microphone = make_microphone(
            key, notify=self.notices.append, later=self.requests.put, **how
        )

    def wait_for_notice(self, count):
        deadline = time.monotonic() + 3
        while len(self.notices) < count and time.monotonic() < deadline:
            time.sleep(0.005)
        return self.notices[-1]


def test_a_headset_is_used_and_returned_to_music(system, streams):
    with make_microphone(f"bluetooth:{HEADSET}") as microphone:
        assert microphone.frames.get() == HEADSET_NODE
        assert (microphone.level, microphone.is_active) == (0.5, True)
    assert streams.log == [f"open {HEADSET_NODE} only", f"close {HEADSET_NODE}"]
    assert system.current is MUSIC


def test_a_lost_headset_is_replaced_and_used_again_later(system, streams):
    listening = Listening(f"bluetooth:{HEADSET}", keep_listening=True)
    with listening.microphone as microphone:
        system.connected = False
        assert "My Headset was disconnected. Using the default" in listening.wait_for_notice(1)
        assert microphone.is_active
        system.reconnect()
        assert listening.wait_for_notice(2) == "My Headset is back."
        assert streams.log == [f"open {HEADSET_NODE}"]  # streams wait for the assistant's thread
        listening.requests.get(timeout=1)()
        assert streams.log[1:] == [f"open {HEADSET_NODE}", f"close {HEADSET_NODE}"]
    assert system.current is MUSIC


def test_listening_stops_when_that_is_chosen(system, streams):
    listening = Listening(f"bluetooth:{HEADSET}", keep_listening=False)
    with listening.microphone as microphone:
        system.connected = False
        deadline = time.monotonic() + 3
        while microphone.is_active and time.monotonic() < deadline:
            time.sleep(0.005)
        assert not microphone.is_active
    assert streams.log[0].endswith("only")  # the class is not recorded with another microphone


def test_a_headset_is_connected_first_if_wanted(system, streams):
    system.connected = False
    with make_microphone(f"bluetooth:{HEADSET}"):
        assert system.connected
    system.connected = False
    with (
        pytest.raises(ConnectionError, match="My Headset isn't connected"),
        make_microphone(f"bluetooth:{HEADSET}", connect_headset=False),
    ):
        pass
    assert not system.connected


def test_starting_without_the_headset(system, streams):
    system.connected = system.can_connect = False
    listening = Listening(f"bluetooth:{HEADSET}", keep_listening=True)
    with listening.microphone:
        assert "My Headset isn't connected. Using the default" in listening.notices[0]
        assert streams.log == ["open default"]


def test_a_stream_that_cannot_be_reopened_keeps_the_old_one(system, streams):
    listening = Listening(f"source:{BUILT_IN}", keep_listening=True)
    with listening.microphone as microphone:
        streams.broken = True
        microphone._reopen()
        assert microphone.frames.get() == BUILT_IN


def test_music_returns_even_if_the_microphone_cannot_be_opened(system, streams):
    streams.broken = True
    with pytest.raises(sounddevice.PortAudioError), make_microphone(f"bluetooth:{HEADSET}"):
        pass
    assert system.current is MUSIC


def test_names_from_older_versions_still_work(streams):
    assert make_microphone("HD-Audio (hw:2,0)").name == "HD-Audio (hw:2,0)"
    assert make_microphone("").name == "default"
    assert make_microphone("bluetooth:nonsense").name == "bluetooth:nonsense"


def test_problems_with_the_microphone_are_one_clear_message(system, streams, database):
    system.connected = system.can_connect = False
    database.set("audio.microphone", f"bluetooth:{HEADSET}")
    with (
        pytest.raises(MicrophoneError, match="My Headset isn't connected"),
        open_microphone(database),
    ):
        pass


def test_the_assistant_follows_the_settings(system, streams, database, make_assistant):
    system.connected = system.can_connect = False
    database.set("audio.microphone", f"bluetooth:{HEADSET}")
    a = make_assistant()
    with open_microphone(database, a) as microphone:
        assert isinstance(microphone, ChosenMicrophone)
    assert "Using the default microphone" in a.test.events[-1].message
    database.set("audio.if_away", "stop")
    with pytest.raises(MicrophoneError), open_microphone(database, a):
        pass


def test_pipewire_is_told_which_microphone_only_while_opening(monkeypatch):
    seen = []

    def stream(**options):
        seen.append((options["device"], os.environ.get("PIPEWIRE_ALSA")))

    monkeypatch.setattr(recorder.sounddevice, "InputStream", stream)
    monkeypatch.setenv("PIPEWIRE_ALSA", "mine")
    Microphone()
    Microphone(node="mic", only_this=True)
    assert seen[0] == (None, "mine")
    assert seen[1][0] == "pipewire"
    assert json.loads(seen[1][1]) == {"target.object": "mic", "node.dont-reconnect": True}
    assert os.environ["PIPEWIRE_ALSA"] == "mine"


# --- Settings and terminal ------------------------------------------------------------------


@pytest.fixture
def page(qtbot, database, system):
    page = SettingsPage(database, Engine(database), lambda: None)
    qtbot.addWidget(page)
    page.show()
    qtbot.waitUntil(lambda: page.microphone.box.count() > 2)
    return page


def test_a_headset_is_chosen_and_saved(page, database):
    box = page.fields["audio.microphone"]
    assert box.currentText() == "System default (Digital Microphone)"
    box.setCurrentText("My Headset (Bluetooth)")
    page.save()
    assert database.get("audio.microphone") == f"bluetooth:{HEADSET}"
    assert not page.microphone.message.isVisible()


def test_a_lost_choice_is_kept_and_new_devices_are_found(
    page, database, system, qtbot, monkeypatch
):
    database.set("audio.microphone", "source:gone")
    page.refresh()
    page.microphone.look()
    qtbot.waitUntil(lambda: "not found" in page.microphone.box.currentText())
    page.save()
    assert database.get("audio.microphone") == "source:gone"
    monkeypatch.setattr(system, "bluetoothctl", lambda *_: None)
    page.microphone.look()
    qtbot.waitUntil(page.microphone.message.isVisible)
    assert "No Bluetooth headset is paired yet" in page.microphone.message.text()


def test_the_test_uses_the_choice_before_it_is_saved(page, database, monkeypatch):
    page.microphone.box.setCurrentText("My Headset (Bluetooth)")
    opened = []
    monkeypatch.setattr(TestMicrophoneDialog, "exec", lambda self: opened.append(self._microphone))
    page.microphone._test()
    assert opened == [f"bluetooth:{HEADSET}"]
    assert database.get("audio.microphone") == ""


def test_the_test_says_whether_speech_is_loud_enough():
    speech = np.random.default_rng(0).normal(0, 0.05, 16_000).astype(np.float32)
    assert judge(speech) == "I hear you well."
    assert "quietly" in judge(speech * 0.05)


def test_the_window_opens_even_without_a_sound_system(qtbot, database, monkeypatch):
    monkeypatch.setattr(panel_module, "microphone_choices", lambda: 1 / 0)
    page = SettingsPage(database, Engine(database), lambda: None)
    qtbot.addWidget(page)
    page.show()
    qtbot.waitUntil(page.microphone.again.isEnabled)
    assert page.microphone.box.currentText() == "System default"


def test_microphones_in_the_terminal(run, system):
    output = run("devices")[1]
    assert f"My Headset (Bluetooth)\n    bluetooth:{HEADSET}\n" in output
    assert "Microphone: System default (Digital Microphone)" in run("doctor")[1]
    run("config", "set", "audio.microphone", f"bluetooth:{HEADSET}")
    system.connected = False
    assert "FAIL  Microphone: My Headset (Bluetooth) isn't connected" in run("doctor")[1]


# --- The real sound system ------------------------------------------------------------------


@pytest.mark.skipif(
    not os.environ.get("VOICEASSIST_SOUND_TEST"),
    reason="set VOICEASSIST_SOUND_TEST=1; adds a silent microphone for a few seconds",
)
def test_unplugging_a_real_microphone(monkeypatch):
    monkeypatch.setattr(devices, "_LOOK_SECONDS", 0.3)
    name = "voiceassist_test_mic"

    def plug_in():
        arguments = ("media.class=Audio/Source/Virtual", f"sink_name={name}", "channel_map=mono")
        return run_tool("pactl", "load-module", "module-null-sink", *arguments).strip()

    def linked_to():
        """Which microphone the newest recording of this process gets."""
        found = {item["id"]: item["info"] for item in items() if item.get("info")}
        streams = [i for i, about in found.items() if "Stream/Input" in str(about.get("props"))]
        links = [a for a in found.values() if a.get("input-node-id") == max(streams, default=-1)]
        return {found[a["output-node-id"]]["props"]["node.name"] for a in links}

    module = plug_in()
    try:
        time.sleep(0.5)
        listening = Listening(f"source:{name}", keep_listening=True)
        with listening.microphone as microphone:
            time.sleep(0.7)
            assert linked_to() == {name}
            run_tool("pactl", "unload-module", module)
            listening.wait_for_notice(1)
            microphone.clear()
            assert microphone.frames.get(timeout=2).size  # the default one took over
            assert name not in linked_to()
            module = plug_in()
            listening.wait_for_notice(2)
            listening.requests.get(timeout=2)()
            time.sleep(0.7)
            assert linked_to() == {name}
    finally:
        run_tool("pactl", "unload-module", module)
