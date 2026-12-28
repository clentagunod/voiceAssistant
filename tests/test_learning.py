"""What it learns: the user's own words, and what they usually do."""

import time
from datetime import datetime, timedelta

import pytest

from conftest import FakeDesktop, FakeRunner, make_computer, word_vectors
from test_pages import ORGANIZER, answer, rows
from voiceassist.actions.learning import Learning, Wording
from voiceassist.actions.library import Library
from voiceassist.actions.routines import ROUTINES, Routine
from voiceassist.core.assistant import Notice
from voiceassist.core.matcher import Decision, Matcher
from voiceassist.storage.database import Database
from voiceassist.storage.shelf import Shelf
from voiceassist.ui import organizer
from voiceassist.ui.app import MainWindow
from voiceassist.ui.organizer import EntryDialog

NOW = datetime(2026, 12, 28, 9, 0)  # a Monday
OPEN, LOUD = "open file number 1", "set the volume to 60 percent"
TIMER = "set a timer for 5 minutes"
ACTIONS = {OPEN: "file.open", LOUD: "sound.set", TIMER: "timer.start"}
ODD = "Ana, put the presentation on."  # It has to ask what this means.
MEANS = "open the presentation"


class Runner(FakeRunner):
    """Really carries out what is about habits, and writes down the rest."""

    def __init__(self, database):
        super().__init__()
        self._computer = make_computer(database, FakeDesktop(), abilities=self.abilities)

    def run(self, command, value=None):
        if command.target.startswith("habit "):
            return self._computer.run(command.target, value)
        return super().run(command, value)


@pytest.fixture
def start(make_assistant, menu, monkeypatch):
    """Starts an assistant on this database, as after a restart."""
    menu("calculator", Exec="gnome-calculator %U")
    monkeypatch.setattr("conftest.FakeRunner", lambda: runner)
    runner = None

    def start(database):
        nonlocal runner
        runner = Runner(database)
        return make_assistant(library=Library(database), others=Matcher(word_vectors, 0.72, 0.60))

    return start


@pytest.fixture
def assistant(start, database):
    return start(database)


@pytest.fixture
def learning(database):
    return Learning(database, lambda: NOW)


def say(assistant, text, voice="Clent"):
    outcome = assistant.handle(text, voice=voice)
    return outcome and outcome.kind


def teach(assistant, text=ODD, times=2, voice="Clent"):
    for _ in range(times):
        assert say(assistant, text, voice) == "asked"
        assert say(assistant, "Yes.", voice) == "done"


def did(database, *steps, days_ago=0, at=NOW, minutes=1, who="Clent", actions=ACTIONS):
    """These steps were said on that day, with some minutes between them."""
    begin = at - timedelta(days=days_ago)
    for count, step in enumerate(steps):
        when = (begin + timedelta(minutes=count * minutes)).isoformat(" ")
        with database._connection as connection:
            connection.execute(
                "INSERT INTO history (at, heard, phrase, score, outcome, voice, how, action) "
                "VALUES (?, ?, ?, 1, 'done', ?, 'voice', ?)",
                (when, step, step, who, actions[step]),
            )


def did_on_days(database, *steps, days=3, **details):
    for day in range(1, days + 1):
        did(database, *steps, days_ago=day, **details)


# --- The user's own words -------------------------------------------------------------------


def test_after_two_yeses_it_stops_asking(assistant, start, database, data):
    teach(assistant)
    assert Notice(f"From now on, “put the presentation on.” means “{MEANS}”.") in (
        assistant.test.events
    )
    assert say(assistant, ODD) == "done"
    assert assistant.test.runner.ran == ["file.open"] * 3
    assert database.history(1)[0].phrase == MEANS
    again = Database(data / "voiceassist.db")
    assert say(start(again), "Ana, please put the presentation on") == "done"
    again.close()


def test_one_yes_is_not_enough(assistant):
    teach(assistant, times=1)
    assert say(assistant, ODD) == "asked"


def test_without_the_name_nothing_happens(assistant, database):
    database.set("assistant.mode", "always")
    assistant.load([*assistant._own])
    teach(assistant)
    ran = len(assistant.test.runner.ran)
    assert say(assistant, "Put the presentation on.") is None
    assert len(assistant.test.runner.ran) == ran


def test_a_no_teaches_nothing(assistant, learning):
    teach(assistant, times=1)
    assert say(assistant, ODD) == "asked"
    assert say(assistant, "No.") == "cancelled"
    assert learning.wordings.all() == []
    teach(assistant, times=1)
    assert say(assistant, ODD) == "asked"


def test_strangers_teach_nothing(assistant, learning):
    teach(assistant, times=3, voice="")
    assert learning.wordings.all() == []


def test_the_talk_button_and_the_keyboard_teach_too(assistant, learning):
    for how in ("typed", "talk"):
        assistant.handle("put the presentation on", addressed=True, how=how)
        assistant.handle("yes", addressed=True, how=how)
    assert [wording.said for wording in learning.known()] == ["put the presentation on"]


@pytest.mark.parametrize("said", ["Ana, go one slide further.", "Ana, put file 2 on the wall"])
def test_sentences_with_a_number_are_left_out(assistant, learning, said):
    for _ in range(2):
        say(assistant, said)
        say(assistant, "Yes.")
    learning.confirm(said, "whatever")
    assert learning.wordings.all() == []


def test_a_similar_sentence_is_not_the_same(assistant, learning):
    learning.wordings.add(Wording("put the presentation on", MEANS, 2))
    assert assistant.match("Put the presentation on!").decision is Decision.RUN
    for other in ("put the presentation off", "put the presentation on paper"):
        assert assistant.match(other).decision is not Decision.RUN


def test_what_is_dangerous_still_asks(assistant, learning):
    learning.wordings.add(Wording("good night machine", "shut down the computer", 5))
    assert say(assistant, "Ana, good night machine.") == "asked"
    assert assistant.test.speaker.said[-1] == "Should I shut down the computer?"
    assert assistant.test.runner.ran == []


def test_a_phrase_that_is_gone_means_nothing(assistant, learning):
    learning.wordings.add(Wording("put the presentation on", "a phrase from last year", 2))
    assert say(assistant, ODD) == "asked"


def test_real_phrases_come_first(assistant, learning):
    learning.wordings.add(Wording("next slide", "last slide", 9))
    assert assistant.match("next slide").command.action == "presentation.next"


def test_another_meaning_begins_anew(learning):
    assert not learning.confirm("the big picture", "maximize")
    assert not learning.confirm("the big picture", "zoom in")
    assert learning.confirm("The big picture!", "zoom in")
    assert learning.known() == [Wording("the big picture", "zoom in", 2)]


def test_the_least_used_makes_room(learning, assistant):
    for count in range(100):
        name = f"{chr(97 + count // 26)}{chr(97 + count % 26)} thing"
        learning.wordings.add(Wording(name, MEANS, 3 if count else 2))
    learning.confirm("put the presentation on", MEANS)
    said = [entry.value.said for entry in learning.wordings.all()]
    assert len(said) == 100
    assert "aa thing" not in said and "put the presentation on" in said
    say(assistant, "Ana, ab thing")
    assert max(learning.known(), key=lambda w: w.times).said == "ab thing"


# --- Routines -------------------------------------------------------------------------------


def test_three_days_make_a_suggestion(database, learning):
    did_on_days(database, OPEN, LOUD, TIMER, days=2)
    assert learning.suggestion() is None
    did(database, OPEN, LOUD, TIMER, days_ago=3)
    habit = learning.suggestion()
    assert habit.phrases == (OPEN, LOUD, TIMER) and habit.days == 3
    assert str(habit) == f"{OPEN}, {LOUD} and {TIMER}"


def test_other_words_for_the_same_step_count(database, learning):
    own = {**ACTIONS, MEANS: "file.open 1"}
    did_on_days(database, OPEN, LOUD, days=2)
    did(database, MEANS, LOUD, days_ago=3, actions=own)
    assert learning.suggestion().days == 3


def test_what_is_no_routine(database, learning):
    slides = {OPEN: "file.open", "close the presentation": "presentation.close", "next": "x"}
    did_on_days(database, OPEN, "close the presentation", OPEN, "next", actions=slides)
    assert learning.suggestion() is None  # opened and closed, again and again
    did_on_days(database, LOUD, TIMER, minutes=4)  # too far apart
    did_on_days(database, TIMER, LOUD, who="")  # nobody knows who that was
    for days_ago in (57, 58, 59):  # a routine from another time
        did(database, OPEN, TIMER, days_ago=days_ago)
    for number in (1, 2, 3):  # never the same file
        step = f"open file number {number}"
        did(database, step, TIMER, days_ago=number, actions={**ACTIONS, step: "file.open"})
    assert learning.suggestion() is None


def test_a_settled_suggestion_does_not_come_back(database, learning):
    did_on_days(database, OPEN, LOUD, TIMER)
    learning.settle(learning.suggestion())
    assert learning.suggestion() is None  # nor a part of it


def test_a_routine_that_exists_is_not_suggested(database, learning):
    did_on_days(database, OPEN, LOUD)
    Shelf(database, ROUTINES, Routine).add(Routine("Start class", [LOUD, OPEN.title(), "next"]))
    assert learning.suggestion() is None


# --- The usual ------------------------------------------------------------------------------


def test_the_usual_asks_and_then_does_it(assistant, database):
    did_on_days(database, OPEN, LOUD, at=datetime.now())
    assert say(assistant, "Ana, the usual.") == "asked"
    assert assistant.test.speaker.said[-1] == (
        "You usually open file number 1 and set the volume to 60 percent around now. Should I?"
    )
    assert assistant.test.runner.ran == []
    assert say(assistant, "Yes.") == "done"
    assert assistant.test.runner.ran == [("file.open", 1), ("sound.set", 60)]
    # The steps count as well, or the habit would be forgotten the more it is used.
    assert [e.action for e in reversed(database.history(3))] == [
        "file.open",
        "sound.set",
        "computer.run habit usual",
    ]
    assert {e.voice for e in database.history(3)} == {"Clent"}


def test_without_a_habit_it_says_so(assistant, database):
    did_on_days(database, OPEN, at=datetime.now() - timedelta(hours=5))
    assert say(assistant, "Ana, the usual.") == "failed"
    assert assistant.test.speaker.said[-1] == (
        "I don't know yet what you usually do around this time."
    )


def test_the_same_day_of_the_week_counts_most(database, learning):
    did_on_days(database, LOUD, days=5)
    assert learning.usual().phrases == (LOUD,)
    for week in (1, 2, 3):
        did(database, TIMER, days_ago=7 * week)
    assert learning.usual().phrases == (TIMER,)


def test_the_time_around_midnight(database):
    did_on_days(database, LOUD, at=datetime(2026, 12, 28, 23, 40))
    assert Learning(database, lambda: datetime(2026, 12, 29, 0, 10)).usual().phrases == (LOUD,)


def test_a_routine_can_be_the_usual_but_not_a_step(database, learning):
    start = {"start class": "computer.run routine 1", TIMER: "timer.start"}
    did_on_days(database, "start class", TIMER, actions=start)
    assert str(learning.usual()) == f"start class and {TIMER}"
    assert learning.suggestion() is None


# --- Talking about it -------------------------------------------------------------------------


def test_it_tells_what_it_learned(assistant, database):
    assert say(assistant, "Ana, what have you learned?") == "done"
    assert assistant.test.speaker.said[-1].startswith("Nothing yet.")
    teach(assistant)
    did_on_days(database, "volume 60 percent", TIMER, actions={**ACTIONS, **_SHORT})
    say(assistant, "Ana, what have you learned about me?")
    assert assistant.test.speaker.said[-1] == (
        "I know that “put the presentation on” means “open the presentation”. "
        "You often say “volume 60 percent” and set a timer for 5 minutes. I can make that a "
        "routine. You find it on the Organizer page, under Learned."
    )


_SHORT = {"volume 60 percent": "sound.set"}


def test_the_briefing_mentions_a_suggestion_once(database):
    computer = make_computer(database, FakeDesktop())
    did_on_days(database, OPEN, LOUD, at=datetime.now())
    assert "You often open file number 1 and" in computer.run("day briefing", None)
    assert "You often" not in computer.run("day briefing", None)


def test_forgetting_asks_and_begins_anew(assistant, database):
    teach(assistant)
    did_on_days(database, OPEN, LOUD, at=datetime.now())
    assert say(assistant, "Ana, forget what you learned.") == "asked"
    assert assistant.test.speaker.said[-1] == "Should I forget what I learned about you?"
    say(assistant, "Yes.")
    learning = Learning(database)
    assert learning.wordings.all() == [] and learning.suggestion() is learning.usual() is None
    assert len(database.history()) > 6  # That is another button.
    assert say(assistant, ODD) == "asked"


def test_it_gives_one_example_of_many_wordings(learning):
    learning.wordings.add(Wording("make it pitch black", "black screen", 2))
    learning.wordings.add(Wording("put the presentation on", MEANS, 7))
    assert learning.report() == (
        "I know 2 of your own wordings. For example, “put the presentation on” means “open the "
        "presentation”."
    )


def test_strangers_cannot_make_it_forget(assistant, learning):
    teach(assistant)
    assert say(assistant, "Ana, forget what you learned.", voice="") == "failed"
    assert learning.known()


def test_switched_off_it_neither_learns_nor_uses_anything(assistant, database, learning):
    teach(assistant)
    did_on_days(database, OPEN, LOUD, at=NOW)
    database.set("learning.enabled", False)
    teach(assistant, times=3)  # It keeps asking.
    assert learning.wordings.all()[0].value.times == 2
    assert learning.suggestion() is learning.usual() is None
    say(assistant, "Ana, what have you learned?")
    assert assistant.test.speaker.said[-1].startswith("I'm not learning.")


def test_a_full_history_takes_no_time(database, learning):
    others = "next slide", "close the presentation"
    known = {**ACTIONS, **{step: f"presentation.{step}" for step in others}}
    day = [OPEN, LOUD, TIMER, *others * 44, OPEN, LOUD, TIMER, *others * 43]
    entries = [
        ((NOW - timedelta(days=ago, minutes=-count)).isoformat(" "), step, known[step])
        for ago in range(56, 0, -1)
        for count, step in enumerate(day)
    ]
    assert len(entries) > 10_000
    with database._connection as connection:
        connection.executemany(
            "INSERT INTO history (at, heard, phrase, score, outcome, voice, action) "
            "VALUES (?, '', ?, 1, 'done', 'Clent', ?)",
            entries,
        )
    best = 1.0
    for _ in range(3):
        begin = time.thread_time()
        assert learning.suggestion().days > 50
        best = min(best, time.thread_time() - begin)
    assert best < 0.1


# --- The page ---------------------------------------------------------------------------------


@pytest.fixture
def page(qtbot, database, menu, monkeypatch):
    menu("calculator", Exec="gnome-calculator %U")
    monkeypatch.setattr(organizer, "confirm", lambda *_: True)
    did_on_days(database, OPEN, LOUD, at=datetime.now())
    wordings = Learning(database).wordings
    wordings.add(Wording("put the presentation on", MEANS, 4))
    wordings.add(Wording("make it pitch black", "black screen"))
    window = MainWindow(database)
    qtbot.addWidget(window)
    window.show()
    window.sidebar.setCurrentRow(ORGANIZER)
    page = window.organizer
    page.tabs.setCurrentWidget(page.learned)
    yield page


def test_the_page_shows_everything_it_learned(page):
    assert rows(page.learned.table) == [
        ["A new routine?", f"{OPEN}, {LOUD}", "On 3 days"],
        ["put the presentation on", MEANS, "Learned"],
        ["make it pitch black", "black screen", "One more “yes” to go"],
    ]
    tab = page.learned
    assert not tab.add.isVisible() and not tab.edit.isVisible()
    assert not tab.make.isEnabled() and not tab.remove.isEnabled()
    tab.table.selectRow(1)
    assert not tab.make.isEnabled() and tab.remove.isEnabled()
    tab._edit()  # A double click on it does nothing.


def test_everything_can_be_removed(page, assistant):
    tab = page.learned
    assert say(assistant, ODD) == "done"
    for _ in range(3):
        tab.table.selectRow(0)
        tab.remove.click()
    assert rows(tab.table) == [] and "Nothing yet." in tab.empty.text() and tab.empty.isVisible()
    assert say(assistant, ODD) == "asked"


def test_a_suggestion_becomes_a_routine(page, database, monkeypatch):
    shelf, tab = Shelf(database, ROUTINES, Routine), page.learned
    monkeypatch.setattr(EntryDialog, "exec", lambda _: 0)  # Cancel
    tab.table.selectRow(0)
    tab.make.click()
    assert shelf.all() == [] and tab.learning.suggestion()

    page.tabs.setCurrentWidget(tab)
    seen = []

    def name_it(dialog):
        seen.append(dialog.fields["Do this\n(one step per line)"].toPlainText())
        dialog.fields["When I say"].setText("Begin my class")

    answer(monkeypatch, EntryDialog, name_it)
    tab.table.selectRow(0)
    tab.make.click()
    assert seen == [f"{OPEN}\n{LOUD}"]
    assert shelf.get(1) == Routine("Begin my class", [OPEN, LOUD])
    assert page.tabs.currentWidget() is page.routines
    page.tabs.setCurrentWidget(tab)
    assert len(rows(tab.table)) == 2


def test_the_page_tells_if_learning_is_off(page, database):
    database.set("learning.enabled", False)
    page.refresh()
    assert "switched off" in page.learned.problem.text()
    assert len(rows(page.learned.table)) == 2  # They can still be removed.


# --- With the real model for meaning -----------------------------------------------------------


@pytest.mark.models
def test_the_new_phrases_get_in_nobodys_way(database, menu, make_assistant, embedder):
    a = make_assistant(embedder, library=Library(database), others=Matcher(embedder, 0.72, 0.60))
    for said, target in (
        ("The usual, please.", "habit usual"),
        ("What do I usually do now?", "habit usual"),
        ("What did you learn about me?", "habit report"),
        ("Forget everything you learned.", "habit forget"),
        ("Bring back the usual view", "PresentationView"),
    ):
        match = a.match(said)
        assert match.decision is not Decision.IGNORE, said
        if target.startswith("habit"):
            assert (match.decision, match.command.target) == (Decision.RUN, target), said
        else:
            assert not match.command.target.startswith("habit"), said
    for said in ("as usual the plants need water", "what have we learned about plants today"):
        assert a.handle(said, voice="Clent") is None, said
    # The AI model's list is full, so these are not on it.
    titles = [choice.title for choice in a._library.choices(a._own)]
    assert not [title for title in titles if "learned" in title or "usually" in title]
