"""The long list of actions: what is on it, what is allowed, and how it joins the own commands."""

import re

import pytest

from conftest import word_vectors
from voiceassist.actions.apps import installed_apps, open_app
from voiceassist.actions.catalog import ACTIONS
from voiceassist.actions.library import Library
from voiceassist.actions.office import office_commands
from voiceassist.core.commands import Command
from voiceassist.core.matcher import Matcher
from voiceassist.core.numbers import TEXT, example
from voiceassist.core.text import normalize

# --- LibreOffice: only what is on the hand-checked list -------------------------------------


def test_office_list_is_complete_and_clear():
    commands = office_commands().values()
    assert len(commands) > 800
    for command in commands:
        assert re.fullmatch(r"[A-Za-z][\w.\-?:;={}&%]*", command.target), command.target
        assert command.label and command.group
        assert ("{number}" in command.target) == all("{number}" in p for p in command.phrases)


@pytest.mark.parametrize(
    "forbidden",
    [
        "Macro",
        "(?<!Super)(?<!Sub)Script",
        "Basic(?!Shapes)",
        "Quit",
        "CloseDoc",
        "CloseWin",
        "Extension",
        "Remote",
    ]
    + ["OpenUrl", "Signature", "SignPDF", "Redact", "DevelopmentTools", "SafeMode", "Password"],
)
def test_office_list_has_nothing_dangerous(forbidden):
    assert [t for t in office_commands() if re.search(forbidden, t)] == []


def test_deleting_printing_and_sending_ask_first():
    asks = {target for target, command in office_commands().items() if command.asks_first}
    risky = r"Delete(?!PrintArea)|Print(?!erSetup|Preview|Layout)|Send(?!To)"
    risky = {target for target in office_commands() if re.match(risky, target)}
    assert risky <= asks
    assert {"Delete", "DeletePage", "Print", "PrintDefault", "Reload", "SendMail"} <= asks


def test_office_commands_become_libreoffice_steps():
    commands = office_commands()
    assert commands["ShowRuler=off"].steps() == [".uno:ShowRuler"]
    assert commands["ShowRuler=off"].wanted is False
    assert commands["ShowRuler=on"].wanted is True
    assert commands["Bold"].wanted is None
    fill = commands["FillStyle?FillStyle:short=1;FillColor?FillColor:long=16711680"]
    assert fill.steps() == [
        ".uno:FillStyle?FillStyle:short=1",
        ".uno:FillColor?FillColor:long=16711680",
    ]
    size = commands["FontHeight?FontHeight.Height:float={number}"]
    assert size.steps(24) == [".uno:FontHeight?FontHeight.Height:float=24"]
    assert commands["SymbolShapes.heart"].drawn_at_once and not commands["Bold"].drawn_at_once


# --- Apps: read from the menu, opened without a shell ---------------------------------------


def test_apps_come_from_the_menu(menu):
    menu("calculator", Exec="gnome-calculator --mode=basic %U")
    menu("hidden", NoDisplay="true")
    menu("tool", Terminal="true")
    menu("other", OnlyShowIn="KDE;")
    menu("gone", TryExec="/no/such/program")
    menu("broken", Exec='x "unfinished')
    apps = installed_apps()
    assert list(apps) == ["calculator"]
    assert apps["calculator"].command == ("gnome-calculator", "--mode=basic")


def test_app_shortcuts_are_listed_unless_they_only_repeat_the_app(menu):
    shortcuts = (
        "Actions=private;same;\n"
        "[Desktop Action private]\nName=New Private Window\nExec=firefox -private-window %u\n"
        "[Desktop Action same]\nName=New Window\nExec=firefox"
    )
    menu("firefox", shortcuts)
    apps = installed_apps()
    assert list(apps) == ["firefox", "firefox:private"]
    assert apps["firefox:private"].title == "Firefox: New Private Window"
    assert apps["firefox:private"].command == ("firefox", "-private-window")


def test_the_users_own_menu_entry_wins(menu, tmp_path, monkeypatch):
    shared = tmp_path / "shared" / "applications"
    shared.mkdir(parents=True)
    (shared / "calculator.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Old\nExec=old"
    )
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "shared"))
    menu("calculator", Name="Mine")
    assert installed_apps()["calculator"].name == "Mine"


def test_apps_start_without_a_shell(menu, monkeypatch):
    menu("evil", Exec='evil "; rm -rf $HOME"')
    started = []
    monkeypatch.setattr("subprocess.Popen", lambda args, **k: started.append((args, k)))
    open_app(installed_apps()["evil"])
    arguments, options = started[0]
    assert arguments == ("evil", "; rm -rf $HOME")
    assert not options.get("shell")


def test_app_names_are_shortened_only_when_that_is_clear(menu, database):
    menu("chrome", Name="Google Chrome", GenericName="Web Browser")
    menu("firefox", Name="Firefox Web Browser", GenericName="Web Browser")
    library = Library(database)
    assert "open chrome" in library.find("app.open", "chrome").phrases
    firefox = library.find("app.open", "firefox").phrases
    assert "open firefox" in firefox and "open web browser" not in firefox


# --- Joining the user's own commands --------------------------------------------------------


def test_every_phrase_belongs_to_one_action(library):
    owners = {}
    for item in library.items:
        said = [phrase.replace(TEXT, "xyz") for phrase in (*item.phrases, *item.casual)]
        for phrase in set(map(normalize, map(example, said))):
            assert owners.setdefault(phrase, item.key) == item.key, phrase
        assert item.action in ACTIONS and item.title


def by_action(commands, action, target=""):
    return next((c for c in commands if (c.action, c.target) == (action, target)), None)


def test_built_in_phrases_join_the_users_own_command(library, commands):
    before = [command.to_dict() for command in commands]
    following = by_action(library.ready(commands), "presentation.next")
    assert following.phrases[:2] == ["next", "next slide"]
    assert "next page" in following.phrases
    assert following.reply == "Next slide."
    assert [command.to_dict() for command in commands] == before  # their own list never changes


def test_the_users_own_phrases_win(library):
    commands = [Command(["Next page!"], "assistant.say", reply="Turn over.")]
    both = [*library.ready(commands), *library.others(commands)]
    owners = [c.action for c in both if any(normalize(p) == "next page" for p in c.phrases)]
    assert owners == ["assistant.say"]


def test_a_website_wins_over_an_app_with_the_same_name_that_is_not_allowed(menu, database):
    menu("youtube", Name="YouTube")
    library = Library(database)
    commands = library.others([])
    owners = [c.target for c in commands if "open youtube" in c.phrases]
    assert owners == ["site https://www.youtube.com"]
    app = library.find("app.open", "youtube")
    assert by_action(commands, "app.open", "youtube").phrases == ["start youtube"]
    library.switch(app, True)  # From now on the app is meant.
    assert "open youtube" in by_action(library.ready([]), "app.open", "youtube").phrases


def test_switching_moves_an_action_between_the_lists(library, commands):
    bold = library.find("office.run", "Bold")
    assert by_action(library.ready(commands), "office.run", "Bold") is None
    assert "make it bold" in by_action(library.others(commands), "office.run", "Bold").phrases
    library.switch(bold, True)
    assert by_action(library.ready(commands), "office.run", "Bold").phrases == list(bold.phrases)
    assert by_action(library.others(commands), "office.run", "Bold").phrases == list(bold.casual)


def test_casual_words_always_need_the_name(library, commands):
    louder = library.find("sound.up")
    library.switch(louder, True)
    assert "louder" not in by_action(library.ready(commands), "sound.up").phrases
    assert by_action(library.others(commands), "sound.up").phrases == list(louder.casual)


def test_switches_are_remembered(library, database):
    app = library.find("app.open", "calculator")
    assert not library.may_open("calculator")
    library.switch(app, True)
    assert Library(database).may_open("calculator")
    library.switch(app, False)
    assert not Library(database).may_open("calculator")
    assert not library.may_open("not-installed")


def test_an_allowed_app_can_also_be_closed_and_arranged(library, database):
    def about_the_app(commands):
        return {c.target: c.phrases for c in commands if c.target.endswith(" calculator")}

    assert about_the_app([*library.ready([]), *library.others([])]) == {}
    library.switch(library.find("app.open", "calculator"), True)
    assert about_the_app(library.ready([])) == {}  # not before the list is made again
    library.reload()
    assert about_the_app(library.ready([])) == {
        "app close calculator": ["close calculator", "exit calculator", "quit calculator"],
        "app front calculator": ["switch to calculator", "bring up calculator"],
        "app minimize calculator": ["minimize calculator", "hide calculator"],
        "app maximize calculator": ["maximize calculator"],
    }
    close = library.find("computer.run", "app close calculator")
    assert (close.title, close.is_app) == ("Close Calculator", False)
    # It can be switched off by itself, and then it needs the name.
    library.switch(close, False)
    library.reload()
    assert "app close calculator" not in about_the_app(library.ready([]))
    assert "app close calculator" in about_the_app(library.others([]))
    assert library.may_open("calculator")
    chosen = {choice.command.target for choice in library.choices([])}
    assert "calculator" in chosen and not any(t.startswith("app ") for t in chosen)


def test_only_risky_actions_have_a_question(library):
    assert (
        library.question(Command(["x"], "office.run", "DeletePage"))
        == "Should I delete this slide?"
    )
    assert library.question(Command(["x"], "office.run", "Bold")) == ""
    assert library.question(Command(["x"], "file.open", "1")) == ""


# --- Searching ------------------------------------------------------------------------------


def found(library, text):
    return [item.key for item in library.search(text)]


def test_search_looks_at_titles_phrases_and_groups(library):
    assert len(library.search("")) == len(library.items)
    assert "office.run SymbolShapes.heart" in found(library, "Heart")
    assert "presentation.first" in found(library, "beginning")  # only in a phrase
    assert "timer.start" in found(library, "clock timer")  # one in the group, one in the title
    assert found(library, "heart xylophone") == []
    assert {"app.open calculator", "office.run InsertSpreadsheet"} < set(found(library, "calcul"))


def test_search_puts_the_best_first(library):
    results = found(library, "cut")
    assert results[:2] == ["office.run Cut", "office.run Substract"]  # in their titles
    # "The slide is cut off" has the word, and "shortcuts" only the letters.
    assert results.index("office.run ZoomPage") < results.index("office.run ConfigureDialog")


def test_search_understands_any_slide_number(library):
    assert "presentation.goto" in found(library, "slide 12")
    assert "presentation.next" not in found(library, "slide 12")


# --- The assistant with the library ---------------------------------------------------------


@pytest.fixture
def assistant(make_assistant, library):
    return make_assistant(library=library, others=Matcher(word_vectors, 0.72, 0.60))


@pytest.mark.parametrize(
    ("said", "ran"),
    [
        ("Ana, go to slide 5", ("presentation.goto", 5)),
        ("Ana, slide twelve please", ("presentation.goto", 12)),
        ("Ana, go to the third slide", ("presentation.goto", 3)),
        ("Ana, skip two slides", ("presentation.skip", 2)),
        ("Ana, set a timer for one and a half minutes", ("timer.start", 90)),
        ("Ana, back to the beginning", "presentation.first"),
        ("Ana, next page", "presentation.next"),
        ("Ana, exit", "presentation.close"),
        ("Ana, volume up", "sound.up"),
        ("Ana, make it bold", "office.run"),
        ("Ana, font size 24", ("office.run", 24)),
        ("Ana, open calculator", "app.open"),
    ],
)
def test_new_commands_are_understood(assistant, said, ran):
    assistant.handle(said)
    assert assistant.test.runner.ran == [ran]


@pytest.mark.parametrize("said", ["Ana, exit", "Ana, text", "Ana, nest", "Ana, exist"])
def test_other_single_words_never_change_the_slide(assistant, said):
    assistant.handle(said)
    assert "presentation.next" not in assistant.test.runner.ran


def test_without_the_name_only_ready_actions_run(assistant, library, commands):
    assert assistant.handle("next page", voice="Clent").kind == "done"
    assert assistant.handle("make it bold", voice="Clent") is None
    assert assistant.handle("volume up", voice="Clent") is None
    library.switch(library.find("office.run", "Bold"), True)
    assistant.load(commands)
    assert assistant.handle("make it bold", voice="Clent").kind == "done"
    assert assistant.test.runner.ran == ["presentation.next", "office.run"]


def test_risky_actions_wait_for_a_yes(assistant):
    assert assistant.handle("Ana, delete this slide").message == "Should I delete this slide?"
    assert assistant.test.runner.ran == []
    assistant.handle("no")
    assert assistant.test.runner.ran == []
    assistant.handle("Ana, delete this slide")
    assistant.handle("yes")
    assert assistant.test.runner.ran == ["office.run"]


def test_question_repeats_the_number(assistant):
    assistant._matcher.run_score = assistant._matcher.ask_score = 0.5
    assistant._matcher.run_score = 1.0
    assert assistant.handle("Ana, go to slid 7").message == "Did you mean: go to slide 7?"
    assistant.handle("yes")
    assert assistant.test.runner.ran == [("presentation.goto", 7)]


@pytest.mark.parametrize(
    ("said", "question", "answer", "ran"),
    [
        ("set a timer", "For how many minutes?", "five", ("timer.start", 300)),
        ("start a timer", "For how many minutes?", "ten minutes please", ("timer.start", 600)),
        ("set a timer", "For how many minutes?", "Thirty seconds.", ("timer.start", 30)),
        ("go to slide", "Which number?", "slide seven", ("presentation.goto", 7)),
        ("go to slide", "Which number?", "Too.", ("presentation.goto", 2)),
        ("set the text size", "Which number?", "24", ("office.run", 24)),
    ],
)
def test_a_missing_number_is_asked_for(assistant, said, question, answer, ran):
    assert assistant.handle(f"Ana, {said}").message == question
    assert assistant.test.runner.ran == []  # above all, "set a timer" must not stop the timer
    assert assistant.handle(answer).kind == "done"
    assert assistant.test.runner.ran == [ran]


@pytest.mark.parametrize(
    ("answer", "ran"),
    [
        ("no", []),
        ("yes", []),  # that is no number
        ("next slide", ["presentation.next"]),
        ("go to slide 5", [("presentation.goto", 5)]),
        ("skip two slides", [("presentation.skip", 2)]),
    ],
)
def test_other_answers_never_set_the_timer(assistant, answer, ran):
    assistant.handle("Ana, set a timer")
    assistant.handle(answer)
    assert assistant.test.runner.ran == ran


def test_going_back_a_slide_needs_no_number(assistant):
    assistant.handle("Ana, go back a slide")
    assert assistant.test.runner.ran == ["presentation.previous"]


def test_what_was_done_is_said_unless_the_user_chose_a_reply(assistant, commands):
    assistant.test.runner.run = lambda *_: "Slide 5."
    assert assistant.handle("Ana, go to slide 5").message == "Slide 5."
    commands.append(
        Command(["show picture {number}"], "presentation.goto", reply="Look at picture {number}.")
    )
    assistant.load(commands)
    assert assistant.handle("Ana, show picture 5").message == "Look at picture 5."


def test_time_is_up_is_said_even_when_replies_are_off(assistant, database, commands):
    database.set("voice.enabled", False)
    assistant.load(commands)
    assistant.handle("Ana, next page")
    assistant.test.runner.reminder = lambda: "Time is up!"
    assert assistant._remind()
    assert assistant.test.speaker.said == ["Time is up!"]


# --- With the real matching model -----------------------------------------------------------


@pytest.fixture
def real(make_assistant, library, embedder):
    return make_assistant(embedder, library=library, others=Matcher(embedder, 0.72, 0.60))


@pytest.mark.models
@pytest.mark.parametrize(
    ("said", "ran"),
    [
        ("Ana, back to the beginning.", "presentation.first"),
        ("Ana, proceed to next page.", "presentation.next"),
        ("Ana, go to slide 5.", ("presentation.goto", 5)),
        ("Ana, exit.", "presentation.close"),
        ("Ana, set a timer for ten minutes.", ("timer.start", 600)),
        ("Ana, what time is it?", "clock.time"),
        ("Ana, volume 40 percent.", ("sound.set", 40)),
        ("Ana, open the calculator.", "app.open"),
        ("Ana, draw a heart.", "office.run"),
        ("Ana, go back a slide.", "presentation.previous"),
    ],
)
def test_the_new_commands_with_the_real_model(real, said, ran):
    real.handle(said)
    assert real.test.runner.ran == [ran]


@pytest.mark.models
@pytest.mark.parametrize("said", ["exit", "text", "nest", "exist", "neck", "annex"])
def test_single_words_never_go_to_the_next_slide(real, said):
    real.handle(f"Ana, {said}.")
    real.handle(said, voice="Clent")
    assert "presentation.next" not in real.test.runner.ran


@pytest.mark.models
def test_a_lecture_is_never_interrupted(real):
    """In Voice Recognition the teacher needs no name, so all of these reach the matcher."""
    lecture = """
        Close the presentation with a thank you.
        Let us go back to what we said about the leaves.
        The next slide in my story is about water.
        Time is the first thing you need for this experiment.
        How much time is left before the bell rings, class?
        The volume is five cubic centimeters.
        Exit through the back door when the bell rings.
        You have five minutes to finish your work.
        Skip the questions you cannot answer.
        The last page of your book has the answers.
        Continue reading until page twenty.
        Write your names at the beginning of the paper.
        The screen is black because the projector is off.
        Show me your homework.
        Turn it up side down and look again.
    """
    for sentence in lecture.strip().splitlines():
        assert real.handle(sentence.strip(), voice="Clent") is None, sentence
    assert real.test.runner.ran == []
