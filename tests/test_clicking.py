"""Clicking by voice. What the desktop says about a window is made up here, and nothing is really
clicked. test_desktop.py does both on a virtual screen.
"""

import json

import pytest

from conftest import FakeDesktop, make_computer, window
from voiceassist import accessibility
from voiceassist.actions import screen
from voiceassist.actions.display import Marks
from voiceassist.actions.errors import ActionError, NeedsYes

PAGE = [
    ("Read more", "link", (10, 400, 90, 20)),
    ("Home", "link", (10, 10, 80, 20)),
    ("Sign in", "button", (700, 10, 80, 30)),
    ("Email", "field", (200, 200, 300, 30)),
    ("Password", "password", (200, 250, 300, 30)),
    ("Send message", "button", (200, 300, 120, 30)),
    ("Read more", "link", (10, 500, 90, 20)),
    ("", "button", (750, 495, 30, 30)),
]


class Page:
    """What can be clicked in the window in use."""

    def __init__(self):
        self.things, self.focused, self.reads = list(PAGE), "", 0

    def read(self, *_command, **_):
        self.reads += 1
        if self.things is None:
            return None
        return json.dumps(
            [
                {"name": name, "kind": kind, "box": box, "is_focused": name == self.focused}
                for name, kind, box in self.things
            ]
        )


@pytest.fixture
def page(monkeypatch):
    page = Page()
    monkeypatch.setattr(screen, "run_tool", page.read)
    return page


@pytest.fixture
def desktop(menu):
    menu("firefox", GenericName="Web Browser", Categories="WebBrowser;")
    desktop = FakeDesktop(window("firefox", "News"))
    desktop.screen = lambda: (1000, 600)
    desktop.pointer = lambda: (30, 40)
    return desktop


@pytest.fixture
def shown():
    """What was drawn on the screen."""
    return []


@pytest.fixture
def do(database, desktop, page, shown):
    database.set("clicking.enabled", True)
    computer = make_computer(database, desktop, show=shown.append)
    return lambda target, value=None: computer.run(target, value)


def clicked(desktop):
    """Where it clicked and how, and forget about it."""
    done, desktop.done = desktop.done, []
    return done


def at(name, *click):
    """Moving the mouse to the middle of this thing, and then the click."""
    x, y, width, height = next(box for n, _, box in PAGE if n == name)
    return [("move", x + width // 2, y + height // 2), *([("click", *click)] if click else [])]


def test_it_is_off_until_the_user_wants_it(database, desktop, page):
    computer = make_computer(database, desktop)
    for target, value in (("click numbers", None), ("click left {text}", "OK"), ("click left", 0)):
        with pytest.raises(ActionError, match="Turn on “Click by voice” in Settings"):
            computer.run(target, value)
    assert page.reads == 0 and desktop.done == []


def test_everything_gets_a_number_and_can_be_clicked(do, desktop, shown):
    assert do("click numbers") == ""
    marks = [(mark.label, mark.name) for mark in shown[0].marks]
    names = ["Home", "Sign in", "Email", "Password", "Send message", "Read more", "Read more", ""]
    assert marks == [(str(i), name) for i, name in enumerate(names, start=1)]
    do("click left {number}", 2)
    assert clicked(desktop) == at("Sign in", 1, 1)
    assert shown[1:] == [Marks()]  # The numbers are gone, because the page may be another one now.
    with pytest.raises(ActionError, match="Say “show numbers” first"):
        do("click left {number}", 2)


def test_each_way_to_click(do, desktop):
    for target, click in (
        ("click double {number}", (1, 2)),
        ("click right {number}", (3, 1)),
        ("click hover {number}", ()),
    ):
        do("click numbers")
        do(target, 1)
        assert clicked(desktop) == at("Home", *click)
    do("click right")
    assert clicked(desktop) == [("move", 30, 40), ("click", 3, 1)]
    do("click numbers")
    with pytest.raises(ActionError, match="There is no number 99"):
        do("click left {number}", 99)


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("sign in", "Sign in"),
        ("the Sign In button", "Sign in"),
        ("sign inn", "Sign in"),
        ("on the email field", "Email"),
        ("password", "Password"),
        ("the password box", "Password"),
        ("home link", "Home"),
    ],
)
def test_things_are_found_by_their_name(do, desktop, said, name):
    do("click left {text}", said)
    assert clicked(desktop) == at(name, 1, 1)


def test_several_with_the_same_name_get_numbers(do, desktop, shown):
    with pytest.raises(ActionError, match="There are 2 of them. Say “click” and a number"):
        do("click left {text}", "read more")
    assert [mark.name for mark in shown[-1].marks] == ["Read more", "Read more"]
    do("click left {number}", 2)
    assert clicked(desktop) == [("move", 55, 510), ("click", 1, 1)]


def test_what_is_not_there_is_not_clicked(do, desktop, page):
    with pytest.raises(ActionError, match="I don't see “Log out” here"):
        do("click left {text}", "Log out")
    page.things = None
    with pytest.raises(ActionError, match="can't read this page yet. Say “restart the browser”"):
        do("click numbers")
    desktop.open[:] = [window("some-game")]
    with pytest.raises(ActionError, match="can't read this window. Say “show grid”"):
        do("click left {text}", "Start")
    assert desktop.done == []


@pytest.mark.parametrize("how", ["left", "double"])
def test_buttons_that_cannot_be_taken_back_ask_first(do, desktop, how):
    with pytest.raises(NeedsYes, match="Should I click “Send message”") as question:
        do(f"click {how} {{text}}", "send message")
    assert desktop.done == []
    question.value.go_on()
    assert clicked(desktop) == at("Send message", 1, 2 if how == "double" else 1)
    do("click hover {text}", "send message")  # Nothing happens to it.
    assert clicked(desktop) == at("Send message")


@pytest.mark.parametrize(
    ("name", "kind", "asks"),
    [
        ("Delete", "button", True),
        ("Pay now", "button", True),
        ("Empty trash", "menu item", True),
        ("Delete account", "link", True),
        ("How to delete old photos in five steps", "link", False),
        ("Post office", "field", False),
        ("Sender", "button", False),
    ],
)
def test_what_counts_as_dangerous(do, page, name, kind, asks):
    page.things = [(name, kind, (10, 10, 50, 20))]
    if asks:
        with pytest.raises(NeedsYes):
            do("click left {text}", name)
    else:
        do("click left {text}", name)


def test_the_page_may_have_moved_meanwhile(do, desktop, page, shown):
    do("click numbers")
    page.things = [(name, kind, (x, y + 300, w, h)) for name, kind, (x, y, w, h) in PAGE]
    do("click left {number}", 1)
    assert clicked(desktop) == [("move", 50, 320), ("click", 1, 1)]
    page.things = list(PAGE)
    do("click numbers")
    page.things = [thing for thing in PAGE if thing[0] != "Sign in"]
    with pytest.raises(ActionError, match="That isn't there any more"):
        do("click left {number}", 2)
    assert desktop.done == [] and shown[-1] == Marks()


def test_numbers_belong_to_the_window_they_were_drawn_for(do, desktop):
    do("click numbers")
    desktop.open.insert(0, window("calculator", number=2))
    do("click left {number}", 1)
    assert desktop.open[0].kind == "firefox"


def test_the_grid_reaches_every_place(do, desktop, page, shown):
    page.things = None  # a window that tells nothing
    do("click grid")
    assert shown[-1].is_grid and len(shown[-1].marks) == 60
    assert shown[-1].marks[0].box == (0, 0, 100, 100)
    do("click zoom {number}", 12)
    assert len(shown[-1].marks) == 20 and shown[-1].marks[0].box == (100, 100, 20, 25)
    do("click left {number}", 20)
    assert clicked(desktop) == [("move", 190, 187), ("click", 1, 1)]
    with pytest.raises(ActionError, match="Say “show numbers” first"):
        do("click zoom {number}", 1)
    page.things = list(PAGE)
    do("click numbers")
    with pytest.raises(ActionError, match="Say “show grid” first"):
        do("click zoom {number}", 1)


def test_the_grid_asks_first_as_well(do, desktop):
    do("click grid")
    do("click zoom {number}", 33)
    with pytest.raises(NeedsYes, match="Should I click “Send message”") as question:
        do("click left {number}", 1)
    assert desktop.done == []
    question.value.go_on()
    assert clicked(desktop) == at("Send message", 1, 1)


def test_hiding_the_numbers(do, shown):
    do("click hide")
    assert shown == []
    do("click numbers")
    do("click hide")
    assert shown[-1] == Marks()


def test_moving_the_mouse(do, desktop):
    for target, value, place in (
        ("mouse up", None, (30, 0)),
        ("mouse right {number}", 100, (130, 40)),
        ("mouse down", None, (30, 80)),
    ):
        do(target, value)
        assert clicked(desktop) == [("move", *place)]


def test_pressing_is_about_keys_numbers_or_buttons(do, desktop):
    do("press {text}", "control S")
    assert clicked(desktop) == [("press", "ctrl+s")]
    do("press {text}", "sign in")
    assert clicked(desktop) == at("Sign in", 1, 1)
    do("click numbers")
    do("press {text}", "number one")
    assert clicked(desktop) == at("Home", 1, 1)
    do("press {text}", "1")
    assert clicked(desktop) == [("press", "1")]


def test_nonsense_from_a_program_is_no_reason_to_break(do, monkeypatch):
    for answer in ("not json", '[{"name": "OK"}]', '{"a": 1}', ""):
        monkeypatch.setattr(screen, "run_tool", lambda *_, _answer=answer, **__: _answer)
        with pytest.raises(ActionError, match="can't read this page yet"):
            do("click numbers")


# --- The accessibility service of the desktop -------------------------------------------------


@pytest.fixture
def service(monkeypatch):
    """Stands in for the switch of the desktop."""

    class Service:
        is_on, switched = False, 0

        def run(self, *command, **_):
            if "get-property" in command:
                return f"b {str(self.is_on).lower()}\n"
            self.is_on, self.switched = command[-1] == "true", self.switched + 1
            return ""

    service = Service()
    monkeypatch.setattr(accessibility, "run_tool", service.run)
    return service


def test_the_service_is_only_on_while_clicking_is(database, service):
    accessibility.apply(database)
    assert service.switched == 0
    database.set("clicking.enabled", True)
    accessibility.apply(database)
    accessibility.apply(database)
    assert service.is_on and service.switched == 1
    database.set("clicking.enabled", False)
    accessibility.apply(database)
    assert not service.is_on


def test_someone_who_needs_the_service_keeps_it(database, service):
    service.is_on = True
    for on in (True, False):
        database.set("clicking.enabled", on)
        accessibility.apply(database)
    assert service.is_on and service.switched == 0
