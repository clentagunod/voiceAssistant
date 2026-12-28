# Recordings of ordinary speech

`talk_*.opus` are twenty short pieces of people reading from English books. None of them speaks to
the assistant, but an older version heard a command in every one of them. `test_hearing.py` makes
sure that this never happens again.

`misleading_phrases.txt` is a list of expected phrases that makes Whisper write such commands.

`filipino_*.opus` are six pieces of people reading in Filipino. The model for English hears the name
in most of them, but isn't sure about it. That stays so with changes of the sound that nobody can
hear, which move other recordings across the limit. `phrase.opus` is a short Filipino phrase, for
`test_filipino.py`.

The English ones come from LibriSpeech (dev-clean), by Vassil Panayotov, Guoguo Chen, Daniel Povey
and Sanjeev Khudanpur, <https://www.openslr.org/12>, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes: cut into pieces of at most
8 seconds and compressed as Opus.

The Filipino ones come from FLEURS (fil_ph, dev) by Google, with the same licence:
<https://huggingface.co/datasets/google/fleurs>. It is described in "FLEURS: Few-shot Learning
Evaluation of Universal Representations of Speech" by Alexis Conneau and others. Changes: cut into
pieces of at most 5 seconds and compressed as Opus.
