# Recordings of ordinary speech

Twenty short pieces of people reading from books. None of them speaks to the assistant, but an
older version heard a command in every one of them. `test_hearing.py` makes sure that this never
happens again.

`misleading_phrases.txt` is a list of expected phrases that makes Whisper write such commands.

They come from LibriSpeech (dev-clean), by Vassil Panayotov, Guoguo Chen, Daniel Povey and Sanjeev
Khudanpur, <https://www.openslr.org/12>, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes: cut into pieces of at most
8 seconds and compressed as Opus.
