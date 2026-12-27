"""Tells what is in the window in use, through the desktop's accessibility service.

/usr/bin/python3 -I accessibility.py things <number of the program>

prints what can be clicked: [{"name": …, "kind": …, "box": [x, y, width, height], "is_focused": …}].

/usr/bin/python3 -I accessibility.py text <number of the program>

prints the paragraphs of the page or document in it, from the visible part on: ["…", "…"].
"""

import json
import sys
from collections.abc import Iterator
from itertools import islice
from typing import Any

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi  # noqa: E402 - only after its version was chosen

_KINDS = {
    "LINK": "link",
    "PUSH_BUTTON": "button",
    "TOGGLE_BUTTON": "button",
    "ENTRY": "field",
    "TEXT": "field",
    "SPIN_BUTTON": "field",
    "PASSWORD_TEXT": "password",
    "CHECK_BOX": "checkbox",
    "RADIO_BUTTON": "choice",
    "COMBO_BOX": "list",
    "SLIDER": "slider",
    "PAGE_TAB": "tab",
    "MENU": "menu",
    "MENU_ITEM": "menu item",
    "CHECK_MENU_ITEM": "menu item",
    "RADIO_MENU_ITEM": "menu item",
    "LIST_ITEM": "item",
    "TREE_ITEM": "item",
    "TABLE_CELL": "item",
    "ICON": "item",
}
_ROLES = {getattr(Atspi.Role, name): kind for name, kind in _KINDS.items()}
_TO_FILL_IN = {"field", "password"}
_PATIENCE_MS = 800  # for one answer of a program
_MOST = 400  # things
_MOST_STEPS = 5000
_MOST_CHILDREN = 500
_SMALLEST = 4  # pixels
_LONGEST_NAME = 200

_DOCUMENTS = {
    getattr(Atspi.Role, f"DOCUMENT_{kind}")
    for kind in ("WEB", "FRAME", "TEXT", "PRESENTATION", "SPREADSHEET", "EMAIL")
}
_EMBEDDED = "\ufffc"  # stands in a text for something else, such as a link or a whole paragraph
_ONE_PARAGRAPH = {Atspi.Role.PARAGRAPH, Atspi.Role.HEADING, Atspi.Role.LINK}
_IN_A_LINE = {Atspi.Role.LINK, Atspi.Role.STATIC, Atspi.Role.LABEL}
_NOT_READ = {role for role, kind in _ROLES.items() if kind not in ("link", "item")} | {
    *(Atspi.Role.TOOL_BAR, Atspi.Role.MENU_BAR, Atspi.Role.IMAGE, Atspi.Role.SCROLL_BAR)
}
_AROUND_THE_PAGE = {"navigation", "banner", "contentinfo", "complementary", "search"}
_MOST_PARAGRAPHS = 500

Box = tuple[int, int, int, int]


def find(program: int) -> Iterator[dict[str, Any]]:
    for window in _windows(program):
        area = _box(window)
        for thing in _things(window)[:_MOST]:
            box = _box(thing)
            if min(box[2:]) >= _SMALLEST and _is_inside(box, area):
                kind = _ROLES[thing.get_role()]
                yield {
                    "name": _name(thing, kind)[:_LONGEST_NAME],
                    "kind": kind,
                    "box": box,
                    "is_focused": kind in _TO_FILL_IN and _is(thing, "FOCUSED"),
                }


def read(program: int) -> list[str]:
    window = next(iter(_windows(program)), None)
    page = window and _page(window)
    if not page:
        return []
    paragraphs, area = list(islice(_paragraphs(page), _MOST_PARAGRAPHS)), _box(window)
    seen = (i for i, (thing, _) in enumerate(paragraphs) if _is_inside(_box(thing), area))
    return [text for _, text in paragraphs[next(seen, 0) :]]


def _page(window: Any) -> Any:
    """The main part of a website, a document, or the largest text field."""
    document, text, longest = None, None, 0
    for thing in _everything(window):
        role = thing.get_role()
        if role in _DOCUMENTS and document is None:
            document = thing
        if _landmark(thing) == "main":
            return thing
        if document is None and role == Atspi.Role.TEXT and (inside := thing.get_text_iface()):
            length = Atspi.Text.get_character_count(inside)
            text, longest = (thing, length) if length > longest else (text, longest)
    return document or text


def _paragraphs(thing: Any) -> Iterator[tuple[Any, str]]:
    line, is_one = "", thing.get_role() in _ONE_PARAGRAPH
    for part in _contents(thing):
        if isinstance(part, str):
            line += part
        elif is_one or part.get_role() in _IN_A_LINE:
            line += "".join(text for _, text in _paragraphs(part))
        elif part.get_role() not in _NOT_READ and _landmark(part) not in _AROUND_THE_PAGE:
            if line.strip():
                yield thing, line
            line = ""
            yield from _paragraphs(part)
    if line.strip():
        yield thing, line


def _contents(thing: Any) -> list[Any]:
    """Its text, with other things where they belong."""
    text = thing.get_text_iface()
    whole = Atspi.Text.get_text(text, 0, -1) if text else _EMBEDDED * _MOST_CHILDREN
    if _EMBEDDED not in whole:
        return [whole]
    # The plain parts of a text are children too, but not embedded ones.
    children = iter(c for c in _children(thing) if not text or c.get_role() != Atspi.Role.STATIC)
    first, *others = whole.split(_EMBEDDED)
    contents: list[Any] = [first]
    for after in others:
        contents += [part for part in (next(children, ""), after) if part]
    return contents


def _landmark(thing: Any) -> str:
    if thing.get_role() != Atspi.Role.LANDMARK:
        return ""
    return (thing.get_attributes() or {}).get("xml-roles", "")


def _windows(program: int) -> list[Any]:
    """The window in use, and open menus. While a menu has the keyboard, only that one."""
    desktop = Atspi.get_desktop(0)
    apps = [app for app in _children(desktop) if app.get_process_id() == program]
    showing = [window for app in apps for window in _children(app) if _is(window, "SHOWING")]
    in_front = [w for w in showing if _is(w, "ACTIVE") or w.get_role() == Atspi.Role.WINDOW]
    return in_front or showing[-1:]


def _things(window: Any) -> list[Any]:
    search, every = window.get_collection_iface(), Atspi.CollectionMatchType.ALL
    if search:
        rule = Atspi.MatchRule.new(
            *(Atspi.StateSet.new([Atspi.StateType.SHOWING]), every, {}, every),
            *(list(_ROLES), Atspi.CollectionMatchType.ANY, [], every, False),
        )
        if found := search.get_matches(rule, Atspi.CollectionSortOrder.CANONICAL, 0, True):
            return found
    return [thing for thing in _everything(window) if thing.get_role() in _ROLES]


def _everything(top: Any) -> Iterator[Any]:
    """For programs that offer no search. What is hidden is left out with all that it contains."""
    waiting, steps = [top], 0
    while waiting and steps < _MOST_STEPS:
        thing, steps = waiting.pop(), steps + 1
        yield thing
        waiting += [child for child in _children(thing)[::-1] if _is(child, "SHOWING")]


def _children(thing: Any) -> list[Any]:
    count = min(thing.get_child_count(), _MOST_CHILDREN)
    return [child for i in range(count) if (child := thing.get_child_at_index(i))]


def _is(thing: Any, state: str) -> bool:
    return thing.get_state_set().contains(getattr(Atspi.StateType, state))


def _box(thing: Any) -> Box:
    component = thing.get_component_iface()
    if not component:
        return 0, 0, 0, 0
    area = component.get_extents(Atspi.CoordType.SCREEN)
    return area.x, area.y, area.width, area.height


def _is_inside(box: Box, area: Box) -> bool:
    """Whether its middle is. Some programs also list what is scrolled out of sight."""
    x, y = box[0] + box[2] // 2, box[1] + box[3] // 2
    return area[0] <= x < area[0] + area[2] and area[1] <= y < area[1] + area[3]


def _name(thing: Any, kind: str) -> str:
    if name := thing.get_name():
        return name
    if kind in _TO_FILL_IN:
        for relation in thing.get_relation_set():
            if relation.get_relation_type() == Atspi.RelationType.LABELLED_BY:
                return relation.get_target(0).get_name() or ""
        about = thing.get_attributes() or {}
        if hint := about.get("placeholder-text") or about.get("placeholder"):
            return hint
    return thing.get_description() or ""


if __name__ == "__main__":
    Atspi.init()
    Atspi.set_timeout(_PATIENCE_MS, _PATIENCE_MS)
    what, number = sys.argv[1], int(sys.argv[2])
    print(json.dumps(read(number) if what == "text" else list(find(number))))
