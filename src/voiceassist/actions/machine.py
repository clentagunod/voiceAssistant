"""The computer itself: power, screen, networks, folders, settings, and what it can tell."""

import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

from voiceassist.actions.errors import ActionError
from voiceassist.actions.files import desktop_open
from voiceassist.core.numbers import say_duration
from voiceassist.system import run_tool, start_program, wait_for

_BACKLIGHTS = Path("/sys/class/backlight")
_BATTERIES = Path("/sys/class/power_supply")
_SENSORS = Path("/sys/class/hwmon")
_LOWEST_LIGHT = 5  # percent; at 0 some screens are black
_LIGHT_STEP = 10
_SESSION = (
    *("org.freedesktop.login1", "/org/freedesktop/login1/session/auto"),
    "org.freedesktop.login1.Session",
)
_SCREENSHOT = "xfce4-screenshooter"
_SCREENSHOT_SECONDS = 5
_PARTS = {"screen": "-f", "window": "-w", "area": "-r"}
_LOGOUT = "xfce4-session-logout"
_SENSOR_NAMES = {"k10temp", "coretemp", "zenpower", "cpu_thermal"}
_GIGABYTE = 1_000_000_000
_MODES = {"power-saver": "Saving power.", "balanced": "Balanced.", "performance": "Full power."}


def power(how: str) -> str:
    """halt, reboot, logout, suspend or lock. The desktop does it, so that programs with unsaved
    work can still ask what to do with it."""
    if how == "lock":
        _start(*(["xflock4"] if shutil.which("xflock4") else ["loginctl", "lock-session"]))
        return ""
    if shutil.which(_LOGOUT):
        _start(_LOGOUT, f"--{how}")
    elif how == "logout":
        raise ActionError("I can't log you out on this desktop.")
    else:
        _start("systemctl", {"halt": "poweroff"}.get(how, how))
    return "" if how == "suspend" else "Goodbye."


def light(change: str, percent: int | None = None) -> str:
    """The brightness of the built-in screen: up, down, max, min, or a number."""
    screen = next(iter(sorted(_BACKLIGHTS.glob("*"))), None)
    if screen is None:
        raise ActionError("I can't change the brightness of this screen.")
    most, now = (int(_read(screen / name) or 0) for name in ("max_brightness", "brightness"))
    before = round(100 * now / most) if most else 0
    if percent is None:
        steps = {"up": before + _LIGHT_STEP, "down": before - _LIGHT_STEP, "max": 100, "min": 0}
        percent = steps[change]
    percent = min(100, max(_LOWEST_LIGHT, percent))
    value = str(round(most * percent / 100))
    _run(
        *("busctl", "call", *_SESSION, "SetBrightness", "ssu", "backlight", screen.name, value),
        problem="I couldn't change the brightness.",
    )
    return f"Brightness {percent} percent."


def wifi(what: str) -> str:
    if what == "about":
        for line in _wifi_networks():
            is_used, name, signal = line
            if is_used:
                return f"The Wi-Fi is {name}, with {signal} percent signal."
        return "There is no Wi-Fi connection."
    _run("nmcli", "radio", "wifi", what, problem="I couldn't switch the Wi-Fi.")
    return f"Wi-Fi is {what}."


def bluetooth(what: str) -> str:
    _run("bluetoothctl", "power", what, problem="I couldn't switch Bluetooth.")
    return f"Bluetooth is {what}."


def quiet(what: str) -> str:
    """Whether notifications are kept away."""
    _run(
        *("xfconf-query", "-c", "xfce4-notifyd", "-p", "/do-not-disturb"),
        *("-n", "-t", "bool", "-s", "true" if what == "on" else "false"),
        problem="I can't do that on this desktop.",
    )
    return "No notifications for now." if what == "on" else "Notifications are back."


def energy(mode: str) -> str:
    _run("powerprofilesctl", "set", mode, problem="This computer doesn't have that mode.")
    return _MODES[mode]


def screenshot(part: str) -> str:
    """Of the screen, the window in use, or an area that is chosen with the mouse."""
    if not shutil.which(_SCREENSHOT):
        raise ActionError(f"Screenshots need the program {_SCREENSHOT}.")
    folder = known_folder("PICTURES") / "Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"Screenshot {datetime.now():%Y-%m-%d %H-%M-%S}.png"
    _start(_SCREENSHOT, _PARTS[part], "-s", str(path))
    if part == "area":
        return "Drag the mouse over the part that you want."
    if not wait_for(lambda: path.is_file() and path.stat().st_size, _SCREENSHOT_SECONDS):
        raise ActionError("I couldn't take the screenshot.")
    return "The screenshot is in your Pictures folder."


def open_folder(name: str) -> str:
    """One of the desktop's own folders, such as DOWNLOAD, or "home" or "trash"."""
    places = {"home": str(Path.home()), "trash": "trash:///"}
    desktop_open(places.get(name) or str(known_folder(name)))
    return ""


def known_folder(name: str) -> Path:
    """What the desktop uses for DOCUMENTS, PICTURES and so on, in every language."""
    found = Path((run_tool("xdg-user-dir", name) or "").strip() or Path.home())
    if not found.is_dir():
        raise ActionError("I can't find that folder.")
    return found


def open_settings(command: str) -> str:
    """One of the desktop's own windows for settings. `command` is from the list."""
    program, *options = command.split()
    if not shutil.which(program):
        raise ActionError("That isn't installed on this computer.")
    _start(program, *options)
    return ""


# --- What it can tell -----------------------------------------------------------------------


def tell(what: str) -> str:
    return _measurement(what) or "This computer has no battery."


def _measurement(what: str) -> str:
    """An empty reading means this machine has no battery."""
    try:
        return _ANSWERS[what]()
    except (OSError, ValueError, IndexError, OverflowError):
        raise ActionError("I can't read that measurement right now.") from None


def _status() -> str:
    """A snapshot with whatever this machine can measure. Don't start a network check."""
    parts = []
    for what in ("processor", "memory", "disk", "time-on", "temperature", "battery"):
        try:
            report = _measurement(what)
        except ActionError:
            continue
        if report:
            parts.append(report)
    state = (run_tool("nmcli", "networking", "connectivity", seconds=1) or "").strip()
    if state in _CONNECTIONS:
        parts.append(_CONNECTIONS[state])
    if not parts:
        raise ActionError("I couldn't read the computer's status.")
    return " ".join(parts)


def _graphics() -> str:
    output = run_tool(
        "nvidia-smi",
        "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
        "--format=csv,noheader,nounits",
        seconds=2,
    )
    if not output:
        raise ActionError("I can't read the graphics card. This needs the NVIDIA driver.")
    cards = []
    for line in output.splitlines():
        busy, used, total, temperature = (round(float(field)) for field in line.split(","))
        cards.append(
            f"The graphics card is {busy} percent busy at {temperature} degrees Celsius, "
            f"using {used} of {total} megabytes of video memory."
        )
    return " ".join(cards)


def battery() -> str:
    """How full it is, or "" without one."""
    for supply in sorted(_BATTERIES.glob("BAT*")):
        level, status = _read(supply / "capacity"), _read(supply / "status")
        if not level:
            continue
        answer = f"The battery is at {level} percent"
        if status == "Charging":
            return f"{answer} and charging."
        if status != "Discharging":
            return f"{answer} and plugged in."
        left = _seconds_left(supply)
        return f"{answer}. {say_duration(left)} left." if left else f"{answer}."
    return ""


def _seconds_left(supply: Path) -> int:
    """From what is in the battery and what is used now, in steps of five minutes."""
    for full, use in (("energy_now", "power_now"), ("charge_now", "current_now")):
        amount, rate = (int(_read(supply / name) or 0) for name in (full, use))
        if amount and rate:
            return round(amount / rate * 12) * 300
    return 0


def _disk() -> str:
    disk = shutil.disk_usage(Path.home())
    return f"{disk.free // _GIGABYTE} of {disk.total // _GIGABYTE} gigabytes are free on disk."


def _memory() -> str:
    text = _read(Path("/proc/meminfo"))
    fields = dict(re.findall(r"^(MemAvailable|MemTotal):\s+(\d+)", text, re.MULTILINE))
    free, total = (int(fields.get(name, "")) * 1024 for name in ("MemAvailable", "MemTotal"))
    return f"{free / _GIGABYTE:.1f} of {total / _GIGABYTE:.1f} gigabytes of memory are free."


def _processor() -> str:
    before = _processor_times()
    time.sleep(0.5)
    idle, total = (b - a for a, b in zip(before, _processor_times(), strict=True))
    if not 0 <= idle <= total or not total:
        raise ActionError("I can't measure the processor load right now.")
    return f"The processor is {round(100 * (1 - idle / total))} percent busy."


def _processor_times() -> tuple[int, int]:
    """How long it was idle, and all of the time."""
    times = [int(part) for part in _read(Path("/proc/stat")).splitlines()[0].split()[1:9]]
    return times[3] + times[4], sum(times)


def _temperature() -> str:
    for sensor in sorted(_SENSORS.glob("*")):
        if _read(sensor / "name") in _SENSOR_NAMES and (value := _read(sensor / "temp1_input")):
            return f"The processor is at {round(int(value) / 1000)} degrees Celsius."
    raise ActionError("I can't measure the temperature of this computer.")


def _time_on() -> str:
    seconds = int(float(_read(Path("/proc/uptime")).split()[0]))
    days, rest = divmod(seconds, 86400)
    duration = say_duration(rest // 60 * 60)
    if days:
        unit = "day" if days == 1 else "days"
        duration = f"{days} {unit}" + (f" and {duration}" if duration else "")
    return f"The computer has been on for {duration or 'less than a minute'}."


_CONNECTIONS = {
    "full": "The internet works.",
    "limited": "There is a network, but no internet.",
    "portal": "The network wants you to sign in first.",
    "none": "There is no internet connection.",
}


def _internet() -> str:
    state = (run_tool("nmcli", "networking", "connectivity", "check") or "").strip()
    if state not in _CONNECTIONS:
        raise ActionError("I can't tell whether the internet works.")
    return _CONNECTIONS[state]


def _address() -> str:
    address = next(iter((run_tool("hostname", "-I") or "").split()), "")
    return f"The address is {address}." if address else "This computer isn't in a network."


def _system() -> str:
    names = dict(re.findall(r'^(\w+)="?([^"\n]*)', _read(Path("/etc/os-release")), re.MULTILINE))
    return f"This is {names.get('PRETTY_NAME', 'Linux')}, with {os.cpu_count()} processor threads."


_ANSWERS = {
    "status": _status,
    "graphics": _graphics,
    "battery": battery,
    "disk": _disk,
    "memory": _memory,
    "processor": _processor,
    "temperature": _temperature,
    "time-on": _time_on,
    "internet": _internet,
    "address": _address,
    "system": _system,
}


def _wifi_networks() -> list[tuple[bool, str, str]]:
    """Whether each one is used, its name, and its signal in percent."""
    listed = run_tool(
        *("nmcli", "-t", "-f", "ACTIVE,SIGNAL,SSID", "device", "wifi", "list", "--rescan", "no")
    )
    found = []
    for line in (listed or "").splitlines():
        active, _, rest = line.partition(":")
        signal, _, name = rest.partition(":")
        found.append((active == "yes", name.replace("\\:", ":") or "hidden", signal))
    return found


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _run(*command: str, problem: str) -> str:
    result = run_tool(*command)
    if result is None:
        raise ActionError(problem)
    return result


def _start(*command: str) -> None:
    try:
        start_program(*command)
    except OSError:
        raise ActionError("I couldn't do that on this computer.") from None
