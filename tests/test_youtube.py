"""Music requests through the assistant, with a stand-in for the public catalog and browser."""

from unittest.mock import Mock

import pytest

from voiceassist.actions import web, youtube
from voiceassist.core.matcher import Decision

VIDEO = "abcdefgh1_-"
OTHER = "abcdefgh2_-"
LIST = "OLAK5uy_example-1"


@pytest.fixture
def catalog(monkeypatch):
    music = Mock()
    music.search.return_value = [{"videoId": VIDEO}]
    music.get_search_suggestions.return_value = []
    music.get_album.return_value = {"audioPlaylistId": LIST, "tracks": [{"videoId": VIDEO}]}

    def lookup(python, flag, script, kind, *, send, seconds):
        assert flag == "-I" and script.endswith("/youtube.py") and seconds > 0
        return youtube.find(music, kind, send)

    monkeypatch.setattr(web, "run_tool", lookup)
    music.opened = []
    monkeypatch.setattr(web.Web, "open", lambda self, address: music.opened.append(address))
    return music


@pytest.mark.parametrize(
    "phrase",
    [
        "play a Kendrick Lamar song",
        "play a song by Kendrick Lamar",
        "play music by Kendrick Lamar",
        "play a Kendrick Lamar song on YouTube",
        "play me a Kendrick Lamar song on YouTube",
    ],
)
def test_a_song_by_the_artist(teacher, catalog, phrase):
    catalog.search.return_value = [
        {"videoId": OTHER, "artists": [{"name": "A cover band"}]},
        {"videoId": VIDEO, "artists": [{"name": "KENDRICK LAMAR"}]},
    ]
    teacher.say(f"Ana, {phrase}.")
    assert catalog.search.call_args.args == ("Kendrick Lamar",)
    assert catalog.search.call_args.kwargs["filter"] == "songs"
    assert catalog.opened == [f"https://www.youtube.com/watch?v={VIDEO}&autoplay=1"]
    catalog.get_search_suggestions.assert_not_called()


def test_misheard_artist_can_be_recovered_from_a_suggestion(teacher, catalog):
    catalog.search.side_effect = [
        [{"videoId": OTHER, "artists": [{"name": "Another artist"}]}],
        [{"videoId": VIDEO, "artists": [{"name": "Kendrick Lamar"}]}],
    ]
    catalog.get_search_suggestions.return_value = ["kinder lamar songs"]
    teacher.say("Ana, play a Kindr Klimar song.")
    catalog.get_search_suggestions.assert_called_once_with("Kindr Klimar")
    assert catalog.search.call_args.args == ("kinder lamar songs",)
    assert catalog.opened == [f"https://www.youtube.com/watch?v={VIDEO}&autoplay=1"]


def test_an_unrelated_suggestion_does_not_play(teacher, catalog):
    catalog.search.return_value = [{"videoId": OTHER, "artists": [{"name": "Someone Else"}]}]
    catalog.get_search_suggestions.return_value = ["someone else"]
    teacher.say("Ana, play a song by Adele.")
    assert catalog.opened == ["https://www.youtube.com/results?search_query=Adele%20song"]


@pytest.mark.parametrize(
    ("phrase", "query"),
    [
        ("play Humble by Kendrick Lamar", "Humble by Kendrick Lamar"),
        ("play the song Not Like Us", "Not Like Us"),
        ("please play Let It Be on YouTube", "Let It Be"),
        ("play Yesterday on You Tube", "Yesterday"),
    ],
)
def test_a_specific_song(teacher, catalog, phrase, query):
    catalog.search.return_value = [
        {"videoId": OTHER, "isAvailable": False},
        {"videoId": "something&list=unexpected"},
        {"videoId": VIDEO},
    ]
    teacher.say(f"Ana, {phrase}.")
    assert catalog.search.call_args.args == (query,)
    assert catalog.search.call_args.kwargs["filter"] == "songs"
    assert catalog.opened == [f"https://www.youtube.com/watch?v={VIDEO}&autoplay=1"]


@pytest.mark.parametrize(
    ("phrase", "query"),
    [
        ("play the album DAMN by Kendrick Lamar", "DAMN by Kendrick Lamar"),
        ("play Kendrick Lamar's album DAMN", "DAMN by Kendrick Lamar"),
        ("play DAMN album by Kendrick Lamar", "DAMN by Kendrick Lamar"),
        ("play album Abbey Road on YouTube", "Abbey Road"),
        ("play the Abbey Road album", "Abbey Road"),
    ],
)
def test_album_starts_with_the_first_available_track(teacher, catalog, phrase, query):
    catalog.search.return_value = [
        {"type": "Single", "browseId": "single"},
        {"type": "Album", "browseId": "album"},
    ]
    catalog.get_album.return_value["tracks"] = [
        {"videoId": None},
        {"videoId": VIDEO},
        {"videoId": OTHER},
    ]
    teacher.say(f"Ana, {phrase}.")
    assert catalog.search.call_args.args == (query,)
    assert catalog.search.call_args.kwargs["filter"] == "albums"
    catalog.get_album.assert_called_once_with("album")
    assert catalog.opened == [f"https://www.youtube.com/watch?v={VIDEO}&list={LIST}&autoplay=1"]


def test_missing_title_prompts_before_searching(teacher, catalog):
    teacher.say("Ana, play an album.")
    assert teacher.speaker.said[-1] == "Which album?"
    catalog.search.assert_not_called()
    catalog.search.return_value = [{"browseId": "album", "playlistId": LIST}]
    del catalog.get_album.return_value["audioPlaylistId"]
    teacher.say("Abbey Road")
    assert catalog.search.call_args.args == ("Abbey Road",)
    assert f"&list={LIST}" in catalog.opened[0]


@pytest.mark.parametrize("failure", ["empty", "bad playlist", "timeout"])
def test_unavailable_music_falls_back_to_search(teacher, catalog, monkeypatch, failure):
    if failure == "timeout":
        monkeypatch.setattr(web, "run_tool", lambda *args, **kwargs: None)
    elif failure == "bad playlist":
        catalog.search.return_value = [{"browseId": "album"}]
        catalog.get_album.return_value["audioPlaylistId"] = "list&v=wrong"
    else:
        catalog.search.return_value = []
    teacher.say("Ana, play the album A & B.")
    assert catalog.opened == ["https://www.youtube.com/results?search_query=A%20%26%20B%20album"]
    assert "search results" in teacher.speaker.said[-1]


@pytest.mark.parametrize(
    ("phrase", "target"),
    [
        ("play", "media Play"),
        ("play the music", "media Play"),
        ("play next song", "media Next"),
        ("play the previous song", "media Previous"),
        ("play the video faster", "web greater"),
        ("play the slideshow", "Presentation"),
        ("play the slide show from this slide", "PresentationCurrentSlide"),
        ("play Kahoot", "site https://kahoot.it"),
        ("play a song from Adele on Spotify", "search https://open.spotify.com/search/{text}"),
        ("play Hello on Spotify", "search https://open.spotify.com/search/{text}"),
        ("play me the album 21 on Spotify", "search https://open.spotify.com/search/{text}"),
        ("search YouTube for music", "search https://www.youtube.com/results?search_query={text}"),
    ],
)
def test_specific_commands_keep_their_meaning(teacher, phrase, target):
    match = teacher.assistant.match(phrase)
    assert match.decision is Decision.RUN and match.command.target == target


def test_only_a_direct_and_allowed_request_may_search(teacher, catalog):
    teacher.say("Play a Kendrick Lamar song")
    teacher.say("Ana, play a Kendrick Lamar song", by="Jonah")  # slides only
    teacher.say("Ana, don't play the full album Abbey Road.")
    teacher.say("Ana, display the album Blue.")
    catalog.search.assert_not_called()
    assert catalog.opened == []
