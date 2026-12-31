"""The searchable list of actions in the window, and adding a phrase of your own for one."""

import pytest
from PySide6.QtCore import Qt

from voiceassist.core.commands import load_commands
from voiceassist.storage.database import SavedVoice
from voiceassist.ui.app import MainWindow
from voiceassist.ui.commands import CommandDialog

CHECK = Qt.ItemDataRole.CheckStateRole


@pytest.fixture
def window(qtbot, database):
    window = MainWindow(database)
    qtbot.addWidget(window)
    window.show()
    window.sidebar.setCurrentRow(2)
    return window


@pytest.fixture
def page(window):
    return window.actions


def shown(page):
    return [item.key for item in page.found.items]


def tick(page, key, state=Qt.CheckState.Checked):
    page.found.setData(page.found.index(shown(page).index(key), 0), state.value, CHECK)


def works(page, key):
    return page.found.index(shown(page).index(key), 2).data()


def show_group(page, group):
    page.group.setCurrentIndex(page.group.findData(group))


def test_search_filters_the_full_list_while_typing(page, qtbot):
    everything = len(shown(page))
    assert everything > 600
    counts = []
    for letter in "heart":
        qtbot.keyClick(page.search, letter)
        counts.append(len(shown(page)))
    assert counts == sorted(counts, reverse=True)
    assert shown(page) == ["office.run SymbolShapes.heart"]
    assert page.message.text() == f"1 of {everything} actions"
    page.search.clear()
    assert len(shown(page)) == everything


def test_finding_nothing_is_explained(page):
    page.search.setText("xylophone")
    assert page.empty.isVisible() and not page.table.isVisible()
    assert page.empty.text().startswith("Nothing found for “xylophone”")
    page.search.setText("timer")
    assert page.table.isVisible() and not page.empty.isVisible()


def test_groups_and_ticked_ones(page, database):
    show_group(page, "Sound")
    assert shown(page) == [f"sound.{x}" for x in ("up", "down", "set", "mute", "unmute")]
    tick(page, "sound.up")
    show_group(page, "ticked")
    assert "sound.up" in shown(page) and "sound.down" not in shown(page)
    for key in shown(page):
        tick(page, key, Qt.CheckState.Unchecked)
    page.refresh()
    assert page.empty.text() == "Nothing is ticked yet."


def test_a_tick_is_saved_and_used_at_once(page, window, database, monkeypatch):
    used = []
    monkeypatch.setattr(window.engine, "reload", lambda commands, _: used.append(commands))
    index = page.found.index(shown(page).index("office.run Bold"), 0)
    assert index.data(CHECK) is Qt.CheckState.Unchecked
    assert index.flags() & Qt.ItemFlag.ItemIsUserCheckable
    tick(page, "office.run Bold")
    assert index.data(CHECK) is Qt.CheckState.Checked
    assert database.switched_actions() == {"office.run Bold": True}
    assert len(used) == 1


@pytest.mark.parametrize(
    ("mode", "recognition", "ready", "other", "risky"),
    [
        ("name", "general", "After “Ana”", "After “Ana”", "After “Ana”, asks first"),
        ("name", "voice", "Just say it", "After “Ana”", "After “Ana”, asks first"),
        ("always", "general", "Just say it", "After “Ana”", "After “Ana”, asks first"),
        ("button", "voice", "After Talk", "After Talk", "After Talk, asks first"),
    ],
)
def test_it_says_when_each_one_works(page, database, mode, recognition, ready, other, risky):
    database.save_voice(SavedVoice("Clent", "test", b"", True))
    database.set("assistant.mode", mode)
    database.set("recognition.mode", recognition)
    page.refresh()
    assert works(page, "presentation.next") == ready
    assert works(page, "office.run Bold") == other
    assert works(page, "office.run DeletePage") == risky


def test_it_says_how_private_things_can_be_used(page, database):
    assert works(page, "computer.run key enter") == "With Voice Recognition"
    database.set("window.talk_bar", True)
    page.refresh()
    assert works(page, "computer.run key enter") == "Only typed"


def test_apps_have_a_page_of_their_own(page, menu):
    menu("calculator")
    page.refresh()
    page.search.setText("calculator")
    assert not any(key.startswith("app.open") for key in shown(page))


def test_an_action_can_get_a_phrase_of_your_own(page, window, monkeypatch, data):
    def answer(dialog):
        dialog.phrases.setPlainText("show some love")
        dialog.reply.setText("There you go.")
        dialog._try_to_save()
        return dialog.result()

    monkeypatch.setattr(CommandDialog, "exec", answer)
    assert not page.add.isEnabled()
    page.search.setText("heart")
    page.table.selectRow(0)
    page.add.click()
    assert page.message.text().startswith("Added.")
    command = load_commands(data / "commands.json")[-1]
    assert (command.phrases, command.action) == (["show some love"], "office.run")
    assert (command.target, command.reply) == ("SymbolShapes.heart", "There you go.")
    table = window.commands.table
    assert table.item(table.rowCount() - 1, 1).text() == "Insert a heart"


# --- The dialog for one command ---------------------------------------------------------------


@pytest.fixture
def dialog(window, qtbot, commands):
    dialog = CommandDialog(window, commands, None)
    qtbot.addWidget(dialog)
    dialog.phrases.setPlainText("abracadabra")
    return dialog


def choose(dialog, action):
    dialog.action.setCurrentIndex(dialog.action.findData(action))


def test_libreoffice_actions_are_found_by_typing(dialog, commands):
    choose(dialog, "office.run")
    dialog._try_to_save()
    assert dialog.problem.text() == "Choose one from the list next to “With”."
    dialog.target.setEditText("hear")  # not finished, so not one of them
    dialog._try_to_save()
    assert not dialog.result()
    completer = dialog.target.completer()
    completer.setCompletionPrefix("HEART")
    assert completer.currentCompletion() == "Insert a heart"
    dialog.target.setEditText("insert a heart")
    dialog._try_to_save()
    assert dialog.result()
    assert commands[-1].target == "SymbolShapes.heart"


def test_a_number_is_fixed_or_said(dialog, commands):
    choose(dialog, "presentation.goto")
    dialog._try_to_save()
    assert "write {number} in “abracadabra”" in dialog.problem.text()
    dialog.amount.setText("3")
    dialog._try_to_save()
    assert dialog.result()
    assert commands[-1].target == "3"


def test_editing_keeps_what_was_chosen(window, qtbot, commands):
    commands[0].action, commands[0].target = "app.open", "app-from-another-computer"
    commands[1].action, commands[1].target = "timer.start", "5 minutes"
    for index, target in ((0, "app-from-another-computer"), (1, "5 minutes")):
        dialog = CommandDialog(window, commands, index)
        qtbot.addWidget(dialog)
        dialog._try_to_save()
        assert dialog.result()
        assert commands[index].target == target


def test_multiple_replies_in_the_editor(dialog, window, qtbot, commands):
    choose(dialog, "assistant.say")
    dialog.reply.setPlainText(" Hello!  \n\n Hi!\nHello!")
    dialog._try_to_save()
    assert dialog.result()
    assert commands[-1].replies == ("Hello!", "Hi!")
    again = CommandDialog(window, commands, len(commands) - 1)
    qtbot.addWidget(again)
    assert again.reply.toPlainText() == "Hello!\nHi!"
    again.reply.setPlainText("Just one.")
    again._try_to_save()
    assert commands[-1].replies == ("Just one.",)
