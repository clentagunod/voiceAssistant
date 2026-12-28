"""Models: downloading, choosing and deleting them, in the window and in the terminal."""

import hashlib
import json
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from conftest import MODELS as MODELS_FOLDER
from conftest import FakeSpeaker
from voiceassist import models
from voiceassist.model_list import (
    BASIC,
    CHOSEN_BY,
    LANGUAGE,
    MODELS,
    PARTS,
    VOICE,
    ModelFile,
    as_size,
)
from voiceassist.models import (
    DownloadCancelled,
    ModelError,
    bytes_left,
    delete_model,
    download_models,
    missing_models,
)
from voiceassist.paths import models_dir
from voiceassist.runtime import build_assistant, missing_for_start, remove_model, use_model
from voiceassist.ui.app import MainWindow

BASE, SMALL, TURBO = "whisper-base.en", "whisper-small.en", "whisper-large-v3-turbo"
HFC, JOE = "en_US-hfc_female-medium", "en_US-joe-medium"
CONTENT = bytes(range(256)) * 4096  # 1 MB, four blocks


class Server:
    """Serves files, and can break off after some bytes."""

    def __init__(self):
        self.files, self.asked, self.breaks_after = {}, [], None
        self.can_go_on = True
        self.may_answer = threading.Event()
        self.may_answer.set()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - the library's name
                outer.asked.append((self.path, self.headers.get("Range")))
                outer.may_answer.wait(10)
                content = outer.files[self.path]
                start = 0
                if outer.can_go_on and (wanted := self.headers.get("Range")):
                    start = int(wanted.removeprefix("bytes=").rstrip("-"))
                self.send_response(206 if start else 200)
                self.send_header("Content-Length", str(len(content) - start))
                self.end_headers()
                self.wfile.write(content[start : outer.breaks_after])

            def log_message(self, *_):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def offer(self, path, content=CONTENT, checksum=""):
        self.files[f"/{path}"] = content
        checksum = checksum or hashlib.sha256(content).hexdigest()
        return ModelFile(path, f"{self.address}/{path}", len(content), checksum)


@pytest.fixture
def server():
    server = Server()
    yield server
    server.http.shutdown()
    server.http.server_close()


@pytest.fixture
def folder(data, tmp_path, monkeypatch):
    """A private folder. It comes after `data`, which would use the real one."""
    folder = tmp_path / "models"
    monkeypatch.setenv("VOICEASSIST_MODELS", str(folder))
    return folder


@pytest.fixture
def small(server, folder, monkeypatch):
    """The real list, but with tiny files. What the default settings need is already here."""
    program = server.offer("language/program", b"program")
    tiny = []
    for model in MODELS:
        place = {VOICE: "piper", LANGUAGE: "language"}.get(model.job, model.key)
        files = (server.offer(f"{place}/{model.key}.onnx", model.key.encode() * 20_000),)
        if model.job == LANGUAGE:
            files = (program, *files)
        tiny.append(replace(model, files=files))
        monkeypatch.setitem(PARTS, model.key, files)
    monkeypatch.setitem(PARTS, BASIC, (server.offer("basic/file.bin"),))
    for module in ("model_list", "models", "cli"):
        monkeypatch.setattr(f"voiceassist.{module}.MODELS", tuple(tiny))
    download_models(folder, BASIC, SMALL, HFC)
    server.asked.clear()
    return server


# --- Downloads ------------------------------------------------------------------------------


@pytest.fixture
def part(server, monkeypatch):
    """One file to download, as the part "tool"."""
    monkeypatch.setitem(PARTS, "tool", (server.offer("tool/file.bin"),))
    return server


def test_a_broken_download_goes_on_where_it_stopped(part, folder):
    part.breaks_after = 700_000
    with pytest.raises(ModelError, match=r"tool/file\.bin.*goes on from there"):
        download_models(folder, "tool")
    here = (folder / "tool/file.bin.part").stat().st_size
    assert 0 < here <= 700_000 and bytes_left(folder, "tool") == len(CONTENT) - here
    part.breaks_after = None
    news = []
    download_models(folder, "tool", progress=lambda *what: news.append(what))
    assert part.asked[-1] == ("/tool/file.bin", f"bytes={here}-")
    assert (folder / "tool/file.bin").read_bytes() == CONTENT
    assert news[0][1] > here and news[-1] == ("tool/file.bin", len(CONTENT), len(CONTENT))
    assert [f.name for f in (folder / "tool").iterdir()] == ["file.bin"]


def test_a_server_that_starts_over_is_no_problem(part, folder):
    part.breaks_after = 700_000
    with pytest.raises(ModelError):
        download_models(folder, "tool")
    part.breaks_after, part.can_go_on = None, False
    download_models(folder, "tool")
    assert (folder / "tool/file.bin").read_bytes() == CONTENT


def test_a_damaged_file_is_never_used_and_starts_over(server, folder, monkeypatch):
    monkeypatch.setitem(PARTS, "tool", (server.offer("tool/file.bin", checksum="0" * 64),))
    with pytest.raises(ModelError, match="damaged"):
        download_models(folder, "tool")
    assert list((folder / "tool").iterdir()) == []


def test_cancelling_leaves_nothing(part, folder):
    seen = []
    with pytest.raises(DownloadCancelled):
        download_models(
            folder, "tool", progress=lambda *w: seen.append(w), is_cancelled=lambda: bool(seen)
        )
    assert list((folder / "tool").iterdir()) == []


def test_two_downloads_of_the_same_file_take_turns(part, folder):
    waits = [threading.Thread(target=download_models, args=(folder, "tool")) for _ in range(3)]
    for thread in waits:
        thread.start()
    for thread in waits:
        thread.join(10)
    assert len(part.asked) == 1  # The others found it already here.
    assert missing_models(folder, "tool") == []


def test_waiting_for_another_download_can_be_cancelled(part, folder):
    with models._turn, pytest.raises(DownloadCancelled):
        download_models(folder, "tool", is_cancelled=lambda: True)
    assert part.asked == []


def test_a_full_disk_is_noticed_before_the_download(part, folder, monkeypatch):
    monkeypatch.setattr(models.shutil, "disk_usage", lambda _: SimpleNamespace(free=50_000_000))
    with pytest.raises(ModelError, match="needs 0.0 GB, and 0.1 GB is free"):
        download_models(folder, "tool")
    assert part.asked == []


# --- The list -------------------------------------------------------------------------------


def test_every_model_has_its_own_files_and_a_real_address():
    for model in MODELS:
        assert model.about.endswith(".") and model.files and PARTS[model.key] == model.files
        for file in model.files:
            assert file.url.startswith("https://") and len(file.sha256) == 64 and file.size > 0
            assert "/resolve/main/" not in file.url  # A fixed version, not the newest one.
    own = [file.path for model in MODELS for file in model.files if "llama.cpp" not in file.path]
    assert len(own) == len(set(own))


def test_the_defaults_are_on_the_list(database):
    for job, setting in CHOSEN_BY.items():
        assert database.get(setting) in [model.key for model in MODELS if model.job == job]


@pytest.mark.parametrize(("size", "text"), [(148_000_000, "148 MB"), (1_622_000_000, "1.6 GB")])
def test_sizes_are_readable(size, text):
    assert as_size(size) == text


# --- Choosing and deleting ------------------------------------------------------------------


def test_no_test_can_change_the_real_models(database):
    assert models_dir() == MODELS_FOLDER
    with pytest.raises(AssertionError, match="wanted to change the models"):
        remove_model(database, "recognition")


def test_the_chosen_models_are_needed_for_the_start(small, folder, database):
    assert missing_for_start(database) == []
    with pytest.raises(ModelError, match="Large Turbo is not downloaded yet"):
        use_model(database, TURBO)
    download_models(folder, TURBO, JOE)
    use_model(database, TURBO)
    use_model(database, JOE)
    assert (database.get("whisper.model"), database.get("voice.model")) == (TURBO, JOE)
    remove_model(database, SMALL)
    remove_model(database, HFC)
    assert missing_for_start(database) == []
    (folder / TURBO / f"{TURBO}.onnx").unlink()  # by hand
    assert [file.path for file in missing_for_start(database)] == [f"{TURBO}/{TURBO}.onnx"]


@pytest.mark.parametrize(
    ("key", "setting", "value"),
    [
        (SMALL, "", None),
        (HFC, "voice.enabled", False),  # It is still loaded, for a word now and then.
        ("Qwen3.5-2B", "language.enabled", True),
        ("gpu", "compute.device", "hardware"),
    ],
)
def test_what_is_in_use_stays(small, folder, database, key, setting, value):
    if setting:
        database.set(setting, value)
    download_models(folder, key)
    with pytest.raises(ModelError, match="in use"):
        remove_model(database, key)
    assert missing_models(folder, key) == []


def test_deleting_frees_the_space_but_keeps_what_others_need(small, folder, database):
    download_models(folder, "Qwen3.5-0.8B", "Qwen3.5-2B", "recognition")
    remove_model(database, "Qwen3.5-0.8B")
    assert {f.name for f in (folder / "language").iterdir()} == {"program", "Qwen3.5-2B.onnx"}
    remove_model(database, "Qwen3.5-2B")
    remove_model(database, "recognition")
    assert {f.name for f in folder.iterdir()} == {"basic", SMALL, "piper"}


def test_a_download_that_was_given_up_can_be_deleted(part, folder):
    part.breaks_after = 700_000
    with pytest.raises(ModelError):
        download_models(folder, "tool")
    delete_model(folder, "tool")
    assert list(folder.iterdir()) == []


@pytest.mark.models
def test_the_assistant_starts_with_the_chosen_model(database, monkeypatch):
    made = []

    class Listener:
        def __init__(self, folder, *_, **__):
            made.append(folder.name)

    monkeypatch.setattr("voiceassist.audio.transcriber.Transcriber", Listener)
    monkeypatch.setattr("voiceassist.runtime.missing_for_start", lambda _: [])
    database.set("whisper.model", BASE)
    with build_assistant(database, speak=False):
        assert made == [BASE]


# --- The page -------------------------------------------------------------------------------


@pytest.fixture
def page(qtbot, small, database, monkeypatch):
    monkeypatch.setattr("voiceassist.ui.models.graphics_card", lambda: "NVIDIA X 1")
    window = MainWindow(database)
    qtbot.addWidget(window)
    window.show()
    window.sidebar.setCurrentRow([*range(window.sidebar.count())][-3])
    assert window.stack.currentWidget() is window.models
    return window.models


def offers(card):
    """What can be clicked, and what it says."""
    buttons = (card.listen, card.use, card.delete, card.download, card.cancel)
    said = [card.state.text()] if card.state.isVisible() else []
    return said + [button.text() for button in buttons if button.isVisible()]


def click(qtbot, button):
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)


def test_download_use_and_delete(qtbot, page, folder, database, monkeypatch):
    turbo, small = page.cards[TURBO], page.cards[SMALL]
    assert offers(turbo) == ["Download (0 MB)"] and offers(small) == ["In use"]
    click(qtbot, turbo.download)
    qtbot.waitUntil(lambda: offers(turbo) == ["Use", "Delete"], timeout=5000)
    assert page.message.text() == "Large Turbo is ready."
    click(qtbot, turbo.use)
    assert database.get("whisper.model") == TURBO
    assert offers(turbo) == ["In use"] and offers(small) == ["Use", "Delete"]
    monkeypatch.setattr("voiceassist.ui.models.confirm", lambda *_: False)
    click(qtbot, small.delete)
    assert (folder / SMALL).is_dir()
    monkeypatch.setattr("voiceassist.ui.models.confirm", lambda *_: True)
    click(qtbot, small.delete)
    assert not (folder / SMALL).exists()
    assert offers(small) == ["Download (0 MB)"] and page.message.text() == "Deleted Small."


def test_a_running_assistant_keeps_its_models(qtbot, page, folder, database):
    engine = page._engine
    download_models(folder, TURBO)
    page.refresh()
    engine._running, engine.models = True, {SMALL, HFC}
    click(qtbot, page.cards[TURBO].use)
    assert page.message.text() == "To use Large Turbo, turn the assistant off and start it again."
    assert offers(page.cards[TURBO]) == ["In use after a restart"]
    assert offers(page.cards[SMALL]) == ["In use until a restart", "Use"]
    engine.finished.emit()
    assert offers(page.cards[TURBO]) == ["In use"]
    assert offers(page.cards[SMALL]) == ["Use", "Delete"]


def test_a_download_can_be_cancelled_in_the_window(qtbot, page, small, folder):
    small.may_answer.clear()
    card = page.cards[TURBO]
    click(qtbot, card.download)
    assert offers(card) == ["Cancel"] and card.progress.format() == "Waiting…"
    click(qtbot, card.cancel)
    small.may_answer.set()
    qtbot.waitUntil(lambda: offers(card) == ["Download (0 MB)"], timeout=5000)
    assert page.message.text() == "" and not card.progress.isVisible()
    assert list((folder / TURBO).iterdir()) == []


def test_a_failed_download_is_explained_and_goes_on_later(qtbot, page, small):
    card = page.cards[TURBO]
    small.breaks_after = 300_000
    click(qtbot, card.download)
    qtbot.waitUntil(lambda: "goes on from there" in page.message.text(), timeout=5000)
    assert page.message.objectName() == "error"
    small.breaks_after = None
    click(qtbot, card.download)
    qtbot.waitUntil(lambda: offers(card) == ["Use", "Delete"], timeout=5000)
    assert small.asked[-1][1].startswith("bytes=")


def test_using_an_ai_model_switches_free_wording_on(qtbot, page, folder, database):
    download_models(folder, "Qwen3.5-0.8B", "Qwen3.5-2B")
    page.refresh()
    tiny, normal = page.cards["Qwen3.5-0.8B"], page.cards["Qwen3.5-2B"]
    assert offers(normal) == ["Use", "Delete"]  # It is the default, but switched off.
    click(qtbot, tiny.use)
    assert database.get("language.enabled") and database.get("language.model") == "Qwen3.5-0.8B"
    assert offers(tiny) == ["In use"] and offers(normal) == ["Use", "Delete"]


def test_a_part_that_is_needed_but_gone_says_so(page, database):
    database.set("compute.device", "hardware")
    page.refresh()
    assert offers(page.cards["gpu"]) == ["Needed", "Download (0 MB)"]


def test_the_graphics_card_library_is_only_offered_with_a_card(page, monkeypatch):
    assert page.cards["gpu"].isVisible()
    monkeypatch.setattr("voiceassist.ui.models.graphics_card", lambda: "")
    page.refresh()
    assert not page.cards["gpu"].isVisible()


def test_own_voice_files_can_be_used_but_never_deleted(qtbot, page, folder, database):
    for name in ("my-voice.onnx", "my-voice.onnx.json", "without-notes.onnx"):
        (folder / "piper" / name).touch()
    page.refresh()
    card = page.cards["my-voice"]
    assert "without-notes" not in page.cards
    qtbot.waitUntil(lambda: offers(card) == ["Listen", "Use"])
    click(qtbot, card.use)
    assert database.get("voice.model") == "my-voice" and offers(card) == ["In use", "Listen"]
    assert missing_for_start(database) == []
    (folder / "piper" / "my-voice.onnx").unlink()
    page.refresh()
    assert "my-voice" not in page.cards


def test_listening_to_a_voice(qtbot, page, folder, database, monkeypatch):
    download_models(folder, JOE)
    page.refresh()
    speaker = FakeSpeaker()
    monkeypatch.setattr("voiceassist.ui.models.load_voice", lambda _voice, _chosen: speaker)
    card = page.cards[JOE]
    with qtbot.waitSignal(card.sample.done):
        click(qtbot, card.listen)
        assert not card.listen.isEnabled()
    assert speaker.said and card.listen.isEnabled()

    def broken(_voice, _chosen):
        raise OSError("no sound card")

    monkeypatch.setattr("voiceassist.ui.models.load_voice", broken)
    with qtbot.waitSignal(card.sample.done):
        click(qtbot, card.listen)
    assert page.message.text() == "This voice can't be played: no sound card"


def test_home_offers_a_chosen_model_that_is_gone(page, folder, database):
    download_models(folder, TURBO)
    use_model(database, TURBO)
    (folder / TURBO / f"{TURBO}.onnx").unlink()
    page.window().sidebar.setCurrentRow(0)
    assert page.window().home.download.isVisible()


# --- The terminal ---------------------------------------------------------------------------


def test_models_in_the_terminal(small, run, folder):
    code, out, _ = run("model", "list")
    assert code == 0 and f"* {SMALL} (0 MB)" in out
    assert f"  {TURBO} (0 MB, not downloaded)" in out
    assert run("model", "use", TURBO)[2] == "Error: Large Turbo is not downloaded yet\n"
    assert "Done." in run("model", "get", TURBO)[1]
    assert run("model", "get", TURBO)[1] == "All models are already here.\n"
    assert "Large Turbo is used" in run("model", "use", TURBO)[1]
    assert "in use" in run("model", "delete", TURBO)[2]
    assert run("model", "delete", SMALL)[1] == "Deleted Small.\n"
    listed = {row["key"]: row for row in json.loads(run("model", "list", "--json")[1])}
    assert listed[TURBO]["used"] and not listed[SMALL]["here"]
    assert "Unknown model “x”" in run("model", "delete", "x")[2]


def test_setup_gets_what_the_settings_ask_for(small, run, folder):
    assert run("setup")[1] == "All models are already here.\n"
    run("config", "set", "language.model", "Qwen3.5-4B")
    assert "Done." in run("setup", "language")[1]
    assert missing_models(folder, "Qwen3.5-4B") == []
    assert missing_models(folder, "Qwen3.5-2B") != []
    assert "Unknown part “x”" in run("setup", "x")[2]
    assert "must be one of" in run("config", "set", "whisper.model", "whisper-huge")[2]
