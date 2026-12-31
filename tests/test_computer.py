"""What it does on the computer: windows, the browser, music, and the computer itself.

Nothing here is real. test_desktop.py tries windows and keys on a virtual screen.
"""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import FakeDesktop, make_computer, window
from voiceassist.actions import machine, media, web
from voiceassist.actions.computer_list import computer_commands, is_here
from voiceassist.actions.errors import ActionError
from voiceassist.actions.runner import ActionRunner
from voiceassist.core.commands import Command
from voiceassist.core.matcher import Matcher
from voiceassist.core.numbers import slot_of


@pytest.fixture
def desktop(menu):
    menu("firefox", Name="Firefox Web Browser", GenericName="Web Browser", Categories="WebBrowser;")
    menu("calculator", Name="Calculator", Exec="gnome-calculator %U")
    menu("brave", Name="Brave", GenericName="Web Browser", Categories="WebBrowser;")
    return FakeDesktop(window("gnome-calculator", "Calculator", 1), window("firefox", "News", 2))


@pytest.fixture
def tools(monkeypatch):
    """Stands in for the programs of the desktop. Unknown ones fail, as if they were missing."""

    class Tools:
        answers: dict = {}  # what a command says, by its first words
        ran: list = []

        def run(self, *command, **_):
            self.ran.append(" ".join(command))
            fits = (a for start, a in self.answers.items() if " ".join(command).startswith(start))
            return next(fits, None)

        def start(self, *command):
            self.ran.append(" ".join(command))

    tools = Tools()
    tools.answers, tools.ran = {}, []
    for module in (machine, media, web):
        monkeypatch.setattr(module, "run_tool", tools.run)
    monkeypatch.setattr(machine, "start_program", tools.start)
    monkeypatch.setattr("voiceassist.actions.apps.start_program", tools.start)
    monkeypatch.setattr("voiceassist.actions.files.start_program", tools.start)
    monkeypatch.setattr(machine.shutil, "which", lambda name: f"/usr/bin/{name}")
    return tools


@pytest.fixture
def do(database, desktop, tools):
    computer = make_computer(database, desktop, new_document=tools.start)
    return lambda target, value=None: computer.run(target, value)


# --- The list -------------------------------------------------------------------------------


def test_the_list_is_complete_and_clear(database, desktop):
    known = make_computer(database, desktop)._verbs
    commands = computer_commands().values()
    assert len(commands) > 200
    for command in commands:
        verb, _, about = command.target.partition(" ")
        assert verb in known and about, command.target
        assert command.label and command.group and command.phrases, command.target
        assert command.tells or not command.label.startswith(("Say", "Tell")), command.target
        slot = slot_of(about)
        others = {slot_of(phrase) for phrase in command.phrases} - {slot, ""}
        assert not others, command.target
        assert not slot or any(slot in phrase for phrase in command.phrases), command.target


def test_power_asks_first_and_needs_trust():
    power = {t: c for t, c in computer_commands().items() if t.startswith("power ")}
    assert set(power) == {f"power {how}" for how in ("lock", "suspend", "halt", "reboot", "logout")}
    assert all(command.needs_trust for command in power.values())
    assert {t for t, c in power.items() if not c.asks_first} == {"power lock"}


def test_keys_that_change_something_need_trust():
    keys = {t for t, c in computer_commands().items() if t.startswith("key ") and not c.needs_trust}
    assert keys == {"key pagedown", "key pageup", "key ctrl+home", "key ctrl+end"}


def test_the_mouse_typing_and_logins_need_trust():
    verbs = ("click", "mouse", "press", "type", "login")
    commands = {t: c for t, c in computer_commands().items() if t.startswith(verbs)}
    assert len(commands) > 25 and all(command.needs_trust for command in commands.values())
    private = {target for target, command in computer_commands().items() if command.is_private}
    logins = {target for target in commands if target.startswith("login")}
    typed = {"type text {text}", "type letters {text}", "mode say"}
    absent = {
        f"attendance {what}" for what in ("say", "absent {text}", "late {text}", "here {text}")
    }
    assert private == {*typed, *logins, *absent, "slides next"}


def test_what_is_known_about_students_needs_trust():
    verbs = ("attendance", "scores", "records")
    about_students = [c for t, c in computer_commands().items() if t.startswith(verbs)]
    assert len(about_students) == 7 and all(c.needs_trust for c in about_students)


def test_websites_are_safe_and_can_be_said_in_two_ways():
    sites = {t: c for t, c in computer_commands().items() if re.match("(site|search) http", t)}
    assert all(re.match(r"(site|search) https://[\w./?=&#+%:{}-]+$", target) for target in sites)
    youtube = sites["site https://www.youtube.com"]
    assert youtube.phrases == ("open youtube", "go to youtube")


def test_settings_of_missing_programs_are_not_offered(monkeypatch):
    sound = computer_commands()["settings pavucontrol"]
    monkeypatch.setattr("voiceassist.actions.computer_list.shutil.which", lambda _: "/usr/bin/it")
    assert is_here(sound)
    monkeypatch.setattr("voiceassist.actions.computer_list.shutil.which", lambda _: None)
    assert not is_here(sound)
    assert is_here(computer_commands()["tell battery"])


# --- Windows --------------------------------------------------------------------------------


def test_the_window_in_use_is_changed(do, desktop):
    calculator = desktop.open[0]
    for what in ("minimize", "maximize", "restore"):
        do(f"window {what}")
        assert desktop.done.pop() == (what, calculator)
    do("window left")
    assert desktop.done.pop() == ("tile", calculator, "left")
    do("window on-top")
    assert desktop.done.pop() == ("keep_on_top", calculator, True)
    do("window close")
    assert desktop.done.pop() == ("close", calculator)


@pytest.mark.parametrize("said", ["Firefox", "the browser", "firefox window", "fire fox", "news"])
def test_switching_finds_a_window_by_any_of_its_names(do, desktop, said):
    do("switch {text}", said)
    assert desktop.open[0].kind == "firefox"


def test_a_window_that_is_not_there(do, desktop):
    with pytest.raises(ActionError, match="I don't see a window called Spotify"):
        do("switch {text}", "Spotify")
    desktop.open.clear()
    with pytest.raises(ActionError, match="No window is open"):
        do("window close")


def test_quitting_closes_every_window_of_an_app(do, desktop):
    desktop.open.append(window("firefox", "Mail", 3))
    assert do("quit {text}", "the browser") == "Closing Firefox Web Browser."
    assert [w.id for _, w in desktop.done] == [2, 3]


def test_what_is_open_is_told_without_titles(do, desktop):
    desktop.open.append(window("secret-tool", "Grades 7B", 3))
    answer = do("window list")
    assert answer == "Open are Calculator, Firefox Web Browser and Secret Tool."
    do("window next")
    assert desktop.open[0].kind == "firefox"


def test_workspaces(do, desktop):
    assert do("workspace {number}", 3) == "Workspace 3."
    assert desktop.done.pop() == ("go_to_workspace", 2, None)
    assert do("workspace previous") == "Workspace 4."  # round and round
    do("window to {number}", 2)
    assert desktop.done.pop() == ("go_to_workspace", 1, desktop.open[0])
    with pytest.raises(ActionError, match="There is no workspace 9. The last one is 4"):
        do("workspace {number}", 9)


# --- The internet ---------------------------------------------------------------------------


@pytest.fixture
def browser(tools):
    """Brave is the default browser. Returns what was opened in it."""
    tools.answers["xdg-settings get default-web-browser"] = "brave.desktop\n"
    return lambda: tools.ran[-1]


def test_searching_opens_the_default_browser(do, browser):
    search = "search https://www.google.com/search?q={text}"
    assert do(search, "photosynthesis & light") == "Searching for photosynthesis & light."
    assert browser() == "brave https://www.google.com/search?q=photosynthesis%20%26%20light"


@pytest.mark.parametrize(
    ("said", "address"),
    [
        ("example dot com", "https://example.com"),
        ("www.Example.com", "https://example.com"),
        ("my dash school dot edu dot ph slash news", "https://my-school.edu.ph/news"),
        ("the best recipes", "https://www.google.com/search?q=the%20best%20recipes"),
        ("javascript:alert(1)", "https://www.google.com/search?q=javascript%3Aalert%281%29"),
        ("file:///etc/passwd", "https://www.google.com/search?q=file%3A%2F%2F%2Fetc%2Fpasswd"),
    ],
)
def test_only_real_addresses_are_opened(do, browser, said, address):
    do("site {text}", said)
    assert browser() == f"brave {address}"


def test_the_default_browser_can_be_asked_for_in_two_ways(do, tools):
    tools.answers["xdg-settings get default-web-browser"] = "custom-WebBrowser.desktop\n"
    tools.answers["xdg-mime query default x-scheme-handler/https"] = "brave.desktop\n"
    do("web open")
    assert tools.ran[-1] == "brave"


def test_without_a_default_browser_the_desktop_decides(do, tools):
    do("site https://www.youtube.com")
    assert tools.ran[-1] == "/usr/bin/xdg-open https://www.youtube.com"
    with pytest.raises(ActionError, match="couldn't find a browser"):
        do("web open")


READABLE = "--force-renderer-accessibility"


def test_pages_can_only_be_read_if_the_user_wants_to_click(do, browser, database):
    do("web open")
    assert browser() == "brave"
    database.set("clicking.enabled", True)
    do("web open")
    assert browser() == f"brave {READABLE}"
    do("site https://www.youtube.com")
    assert browser() == f"brave {READABLE} https://www.youtube.com"


def test_restarting_the_browser_brings_the_tabs_back(do, desktop, database, tools, monkeypatch):
    monkeypatch.setattr(web, "_CLOSING_SECONDS", 0.3)
    database.set("clicking.enabled", True)
    with pytest.raises(ActionError, match="Close this browser and open it again"):
        do("web restart")  # Firefox needs nothing special.
    desktop.open[:] = [window("brave", "A", 5), window("gnome-calculator"), window("brave", "B", 6)]
    desktop.asking = {5, 6}
    with pytest.raises(ActionError, match="still open. It may be waiting for an answer"):
        do("web restart")
    assert tools.ran == []
    desktop.asking.clear()
    do("web restart")
    assert [w.kind for w in desktop.open] == ["gnome-calculator"]
    assert tools.ran == [f"brave {READABLE} --restore-last-session"]


def test_keys_go_to_the_browser_even_from_another_window(do, desktop):
    do("web ctrl+t")
    assert desktop.open[0].kind == "firefox"
    assert desktop.done == [("press", "ctrl+t")]


def test_firefox_and_the_others_use_different_keys(do, desktop):
    do("web ctrl+shift+n|ctrl+shift+p")
    do("web tab {number}", 3)
    desktop.open[:] = [window("brave")]
    do("web ctrl+shift+n|ctrl+shift+p")
    do("web tab {number}", 3)
    keys = [pressed for _, pressed in desktop.done]
    assert keys == ["ctrl+shift+p", "alt+3", "ctrl+shift+n", "ctrl+3"]
    with pytest.raises(ActionError, match="first 8 tabs"):
        do("web tab {number}", 12)


def test_finding_words_on_a_page(do, desktop):
    do("web find {text}", "light")
    assert desktop.done == [("press", "ctrl+f"), ("write", "light"), ("press", "enter")]
    desktop.open[:] = [window("gnome-calculator")]
    with pytest.raises(ActionError, match="No browser is open"):
        do("web find {text}", "light")


# --- Keys for any app -----------------------------------------------------------------------


class Office:
    def __init__(self):
        self.done = []

    def new(self, kind):
        self.done.append(kind)

    def do(self, command, _number):
        self.done.append(command.target)

    def open(self, _path):
        pass

    def text(self):
        return ""


@pytest.mark.parametrize(
    ("front", "pressed", "in_office"),
    [
        ("firefox", [("press", "ctrl+c")], []),
        ("libreoffice-writer", [], ["Copy"]),
        (None, [], ["Copy"]),
    ],
)
def test_copying_works_wherever_the_user_is(database, desktop, front, pressed, in_office):
    desktop.open[:] = [window(front)] if front else []
    office = Office()
    runner = ActionRunner(database, office, desktop=desktop)
    runner.run(Command(["copy"], "office.run", "Copy"))
    assert (desktop.done, office.done) == (pressed, in_office)


def test_what_only_libreoffice_can_do_always_goes_there(database, desktop):
    office = Office()
    ActionRunner(database, office, desktop=desktop).run(
        Command(["heart"], "office.run", "SymbolShapes.heart")
    )
    assert desktop.done == [] and office.done == ["SymbolShapes.heart"]


# --- Music and video ------------------------------------------------------------------------


def playing(tools, **states):
    names = [f"org.mpris.MediaPlayer2.{name}" for name in states]
    tools.answers["busctl --user list"] = "\n".join(f"{name} 1 x" for name in [":1.5", *names])
    tools.answers["busctl --user call"] = ""
    for name, state in zip(names, states.values(), strict=True):
        start = f"busctl --user --json=short get-property {name} {' '.join(media._PLACE)}"
        tools.answers[f"{start} PlaybackStatus"] = json.dumps({"type": "s", "data": state})


def test_the_player_that_plays_is_used(do, tools):
    playing(tools, music="Paused", browser="Playing")
    do("media Pause")
    assert tools.ran[-1].split()[3] == "org.mpris.MediaPlayer2.browser"
    assert tools.ran[-1].endswith("Player Pause")
    do("media back {duration}", 30)
    assert tools.ran[-1].endswith("Seek x -30000000")
    do("media forward")
    assert tools.ran[-1].endswith("Seek x 10000000")


def test_what_is_playing(do, tools):
    playing(tools, music="Playing")
    about = {"xesam:title": {"data": "Bahay Kubo"}, "xesam:artist": {"data": ["The Class"]}}
    start = "busctl --user --json=short get-property org.mpris.MediaPlayer2.music"
    tools.answers[f"{start} {' '.join(media._PLACE)} Metadata"] = json.dumps({"data": about})
    assert do("media about") == "This is Bahay Kubo by The Class."


def test_nothing_is_playing(do, tools):
    for answer in (None, "", ":1.5 1 x"):
        tools.answers = {"busctl --user list": answer} if answer else {}
        with pytest.raises(ActionError, match="Nothing is playing"):
            do("media Play")


# --- The computer itself --------------------------------------------------------------------


def test_the_desktop_shuts_down_so_that_programs_can_ask(do, tools, monkeypatch):
    assert do("power halt") == "Goodbye."
    assert tools.ran == ["xfce4-session-logout --halt"]
    monkeypatch.setattr(machine.shutil, "which", lambda _: None)
    do("power halt")
    do("power reboot")
    assert tools.ran[1:] == ["systemctl poweroff", "systemctl reboot"]
    with pytest.raises(ActionError, match="can't log you out"):
        do("power logout")
    do("power lock")
    assert tools.ran[-1] == "loginctl lock-session"


@pytest.fixture
def screen(tmp_path, monkeypatch, tools):
    light = tmp_path / "backlight" / "panel"
    light.mkdir(parents=True)
    (light / "max_brightness").write_text("200")
    (light / "brightness").write_text("100")
    monkeypatch.setattr(machine, "_BACKLIGHTS", light.parent)
    tools.answers["busctl call"] = ""
    return light


@pytest.mark.parametrize(
    ("what", "percent", "value"),
    [("up", 60, 120), ("down", 40, 80), ("max", 100, 200), ("min", 5, 10)],
)
def test_brightness(do, tools, screen, what, percent, value):
    assert do(f"light {what}") == f"Brightness {percent} percent."
    assert tools.ran[-1].endswith(f"SetBrightness ssu backlight panel {value}")


def test_brightness_has_limits(do, screen, tools):
    assert do("light {number}", 0) == "Brightness 5 percent."  # never a black screen
    assert do("light {number}", 250) == "Brightness 100 percent."
    tools.answers.clear()
    with pytest.raises(ActionError, match="couldn't change the brightness"):
        do("light up")
    screen.rename(screen.with_name("gone")).joinpath("brightness").unlink()


@pytest.mark.parametrize(
    ("level", "status", "answer"),
    [
        ("80", "Charging", "The battery is at 80 percent and charging."),
        ("100", "Full", "The battery is at 100 percent and plugged in."),
        ("50", "Discharging", "The battery is at 50 percent. 2 hours and 30 minutes left."),
    ],
)
def test_battery(do, tmp_path, monkeypatch, level, status, answer):
    monkeypatch.setattr(machine, "_BATTERIES", tmp_path)
    assert do("tell battery") == "This computer has no battery."
    battery = tmp_path / "BAT0"
    battery.mkdir()
    values = {"capacity": level, "status": status, "energy_now": "25000", "power_now": "10000"}
    for name, value in values.items():
        (battery / name).write_text(value)
    assert do("tell battery") == answer


def test_networks(do, tools):
    tools.answers = {
        "nmcli -t": "no:80:Neighbor\nyes:64:School\\: Room 2\n",
        "nmcli radio": "",
        "nmcli networking": "limited\n",
    }
    assert do("wifi about") == "The Wi-Fi is School: Room 2, with 64 percent signal."
    assert do("wifi off") == "Wi-Fi is off."
    assert do("tell internet") == "There is a network, but no internet."
    with pytest.raises(ActionError, match="couldn't switch Bluetooth"):
        do("bluetooth on")


def test_a_screenshot_is_saved_with_the_pictures(do, tools, tmp_path, monkeypatch, desktop):
    tools.answers["xdg-user-dir PICTURES"] = str(tmp_path)

    def take(*command):
        tools.ran.append(command)
        Path(command[-1]).write_bytes(b"picture")

    monkeypatch.setattr(machine, "start_program", take)
    assert do("screenshot screen") == "The screenshot is in your Pictures folder."
    program, part, _, path = tools.ran[-1]
    assert (program, part) == ("xfce4-screenshooter", "-f")
    assert re.fullmatch(r"Screenshot \d{4}-\d\d-\d\d \d\d-\d\d-\d\d\.png", Path(path).name)
    assert Path(path).parent == tmp_path / "Screenshots"
    do("screenshot window")
    assert tools.ran[-1][1] == "-w"


def test_folders_and_settings(do, tools, tmp_path):
    tools.answers["xdg-user-dir DOWNLOAD"] = str(tmp_path)
    do("folder DOWNLOAD")
    assert tools.ran[-1] == f"/usr/bin/xdg-open {tmp_path}"
    do("folder trash")
    assert tools.ran[-1] == "/usr/bin/xdg-open trash:///"
    do("settings xfce4-display-settings --minimal")
    assert tools.ran[-1] == "xfce4-display-settings --minimal"


@pytest.mark.parametrize("what", ["disk", "memory", "processor", "time-on", "system"])
def test_what_it_can_tell_about_any_linux(what):
    assert re.search(r"\d", machine.tell(what))


# --- Only for people it can trust -----------------------------------------------------------


@pytest.fixture
def assistant(make_assistant, library, embedder):
    return make_assistant(embed=embedder, library=library, others=Matcher(embedder, 0.72, 0.60))


@pytest.mark.models
def test_shutting_down_asks_first_and_only_obeys_known_people(assistant):
    stranger = assistant.handle("Ana, shut down the computer")
    assert stranger.kind == "failed" and "saved voice" in stranger.message
    assert assistant.handle("yes") is None  # There was no question.
    asked = assistant.handle("Ana, shut down the computer", voice="Clent")
    assert (asked.kind, asked.message) == ("asked", "Should I shut down the computer?")
    assert assistant.test.runner.ran == []
    assert assistant.handle("no", voice="Clent").kind == "cancelled"
    assistant.handle("shut down the computer", addressed=True, how="typed")
    assert assistant.handle("yes", addressed=True, how="typed").kind == "done"
    assert assistant.test.runner.ran == ["computer.run"]


@pytest.mark.models
def test_a_stranger_cannot_say_yes_for_someone_else(assistant):
    assistant.handle("Ana, shut down the computer", voice="Clent")
    assert assistant.handle("yes").kind == "failed"
    assert assistant.test.runner.ran == []


@pytest.mark.models
@pytest.mark.parametrize(
    ("said", "target", "value"),
    [
        ("Ana, search Google for photosynthesis.", "search https://www.google.com", "photosynth"),
        ("Ana, open YouTube.", "site https://www.youtube.com", None),
        ("Ana, open a new tab.", "web ctrl+t", None),
        ("Ana, scroll down please.", "scroll 6", None),
        ("Ana, how much battery is left?", "tell battery", None),
        ("Ana, switch to Firefox.", "switch", "Firefox"),
        ("Ana, take a screenshot.", "screenshot screen", None),
        ("Ana, set the brightness to 40%.", "light {number}", 40),
        ("Ana, skip ahead thirty seconds.", "media forward {duration}", 30),
        ("Ana, what does osmosis mean?", "search https://www.merriam-webster.com", "osmosis"),
        ("Ana, close this window.", "window close", None),
        ("Ana, go to tab 3.", "web tab", 3),
    ],
)
def test_what_people_say_is_understood(assistant, said, target, value):
    match = assistant.match(said)
    assert match.decision.name == "RUN" and match.command.target.startswith(target)
    assert match.value == value or str(match.value).startswith(str(value))


def test_status_uses_available_measurements_only(do, monkeypatch, tools):
    tools.answers["nmcli networking connectivity"] = "full"
    monkeypatch.setattr(machine, "_read", lambda _: "")
    monkeypatch.setattr(machine, "_BATTERIES", Path("/nonexistent"))
    monkeypatch.setattr(
        machine.shutil,
        "disk_usage",
        lambda _: SimpleNamespace(free=3_000_000_000, total=8_000_000_000),
    )
    answer = do("tell status")
    assert "gigabytes are free" in answer and "internet works" in answer
    assert "battery" not in answer and "processor" not in answer
    assert tools.ran == ["nmcli networking connectivity"]
    with pytest.raises(ActionError, match="measurement"):
        do("tell memory")

    def unreadable(_):
        raise OSError

    monkeypatch.setattr(machine.shutil, "disk_usage", unreadable)
    tools.answers.clear()
    with pytest.raises(ActionError, match="status"):
        do("tell status")


def test_status_includes_cpu_memory_disk_uptime_and_sensors(do, monkeypatch, tmp_path):
    times = iter(["cpu 1 0 0 3 0", "cpu 2 0 0 6 0"])
    data = {
        "meminfo": "MemAvailable:  1000000 kB\nMemTotal:  2000000 kB",
        "uptime": "86520.5 90000",
        "name": "coretemp",
        "temp1_input": "51000",
        "capacity": "88",
        "status": "Charging",
    }
    (tmp_path / "BAT0").mkdir()
    for key in ("_BATTERIES", "_SENSORS"):
        monkeypatch.setattr(machine, key, tmp_path)
    monkeypatch.setattr(
        machine, "_read", lambda p: next(times) if p.name == "stat" else data[p.name]
    )
    answer = do("tell status")
    for part in (
        "25 percent busy",
        "2.0 gigabytes of memory",
        "gigabytes are free",
        "1 day and 2 minutes",
        "51 degrees",
        "88 percent and charging",
    ):
        assert part in answer


def test_graphics_status_needs_the_driver(do, tools):
    with pytest.raises(ActionError, match="NVIDIA"):
        do("tell graphics")
    tools.answers["nvidia-smi"] = "14, 1500, 4096, 53.87"
    answer = do("tell graphics")
    assert "14 percent" in answer and "1500 of 4096" in answer and "54 degrees" in answer


def test_app_status_does_not_use_titles(do, desktop):
    desktop.open.append(window("firefox", "Private notes", 3))
    assert do("window current") == "The active app is Calculator."
    assert do("app status {text}", "Firefox") == "Firefox Web Browser has 2 windows open."
    assert do("app status {text}", "Private notes") == "I don't see any open windows for that app."
    assert desktop.done == []


def test_closing_an_ambiguous_app_never_picks_one(do, desktop):
    desktop.open.append(window("brave", "Email", 3))
    with pytest.raises(ActionError, match="More than one"):
        do("quit {text}", "the browser")
    assert desktop.done == []


def test_close_this_app_reports_unsaved_work(do, desktop, monkeypatch):
    desktop.asking.add(1)
    monkeypatch.setattr("voiceassist.actions.windows._CLOSING_SECONDS", 0.01)
    with pytest.raises(ActionError, match="still open"):
        do("window close")
    assert len(desktop.open) == 2 and len(desktop.done) == 1


def test_apps_can_be_tiled_restored_and_closed(do, desktop):
    calculator, firefox = desktop.open
    do("app right {text}", "Firefox")
    do("app restore {text}", "Firefox")
    do("window close-others")
    assert desktop.open == [calculator]
    assert desktop.done == [("tile", firefox, "right"), ("restore", firefox), ("close", firefox)]


@pytest.mark.models
@pytest.mark.parametrize(
    ("said", "target", "value"),
    [
        ("give me the current status of the machine", "tell status", None),
        ("what is the status of my machine", "tell status", None),
        ("how is the system doing", "tell status", None),
        ("system status", "tell status", None),
        ("CPU usage", "tell processor", None),
        ("GPU status", "tell graphics", None),
        ("close app Firefox", "quit {text}", "Firefox"),
        ("close the application Calculator", "quit {text}", "Calculator"),
        ("close this app", "window close", None),
        ("which app is active", "window current", None),
        ("is Firefox running", "app status {text}", "Firefox"),
        ("put Calculator on the left", "app left {text}", "Calculator"),
        ("restore Firefox", "app restore {text}", "Firefox"),
    ],
)
def test_system_requests(assistant, said, target, value):
    match = assistant.match(said)
    assert match.decision.name == "RUN"
    assert (match.command.target, match.value) == (target, value)


def test_closing_by_name_or_after_a_question(make_assistant, desktop, database, library):
    from conftest import word_vectors

    assistant = make_assistant(
        runner=ActionRunner(database, desktop=desktop),
        library=library,
        others=Matcher(word_vectors, 0.72, 0.60),
    )
    assert assistant.handle("Ana, close an app").kind == "asked"
    assert not desktop.done
    assert assistant.handle("Firefox").message == "Closing Firefox Web Browser."
    assert [w.id for w in desktop.open] == [1]
    assert assistant.handle("Ana, close all other windows").kind == "asked"
    assert assistant.handle("no").kind == "cancelled"
    assert assistant.handle("Ana, close the current app").message == "Closing Calculator."
    assert not desktop.open


@pytest.mark.models
def test_asking_about_an_allowed_app_never_opens_it(assistant, commands, library):
    library.switch(library.find("app.open", "calculator"), True)
    assistant.load(commands)
    assert assistant.handle("is calculator open", voice="Clent") is None
    outcome = assistant.handle("Ana, is Calculator open?")
    assert outcome.kind == "done"
    assert outcome.match.command.target == "app status {text}"
    assert assistant.test.runner.ran == [("computer.run", "Calculator")]
