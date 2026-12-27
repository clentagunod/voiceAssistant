# Voice Assistant

Run your computer and your lessons by voice. Say "Ana, open file number 1" and your presentation
starts. Everything is understood on your own computer, without the internet.

- It opens your **files by number**, so their names are never said or saved.
- It knows **over 1,200 actions** for slides, LibreOffice, windows, the browser and the computer
  itself, and opens the apps you allow.
- It can **click, type and spell** for you, and fill in passwords from your keyring.
- It **sleeps until you call it**, using almost no power.
- It helps in class and at your desk: routines, reminders, a scoreboard, lesson notes and more.
- It can obey **only the voices you save**, and those don't need to say its name.

## Install

Made for Linux Mint 22 with the Xfce desktop, where it was tested. On other desktops, some computer
actions such as settings and screenshots don't work.

```bash
sudo apt install libxcb-cursor0 libportaudio2 libreoffice python3-uno ffmpeg
conda env create -f environment.yml    # needs Miniconda
conda activate voiceassist
python -m voiceassist setup    # downloads the voice models once (650 MB)
python -m voiceassist doctor   # checks that everything works
```

Three parts are optional. Download them here, or later with the buttons in Settings:

```bash
python -m voiceassist setup recognition   # obey only saved voices (27 MB)
python -m voiceassist setup gpu           # use an NVIDIA graphics card (581 MB)
python -m voiceassist setup language      # understand free wording, answer questions (1.3 GB)
```

Keep Python at 3.12: LibreOffice's Python bridge on these systems only works with that version.
After changing dependencies in `pyproject.toml`, run `conda env update -f environment.yml`.

## Start

```bash
conda activate voiceassist
python main.py
```

1. **Files**: press *Add files* and choose your presentation. It becomes file 1.
2. **Home**: click the circle and say "Ana, open file number 1", then "Ana, next slide".
3. **Actions**: search for anything else, and see what to say for it.
4. **Settings**: save your voice, so that it obeys only you and you can leave out "Ana".

The circle shows what it is doing: grey is off, blue-grey with a moon is asleep, teal is listening,
brighter teal is hearing you, amber is working, blue is speaking, and red is a problem.

**Shrink** (Ctrl+M) leaves only a small circle on screen, above your slideshow. Drag it anywhere, or
click it to bring the window back. The icon next to the clock shows the same colors.

If it isn't sure what you said, it asks "Did you mean…?". Answer yes or no.

## What you can say

The **Actions** page lists everything, with a search box. Some examples:

| | Say, for example |
|---|---|
| Files | "open file number 1", "close file 1", "switch to file 2", "find my files from last week" |
| Slideshow | "next slide", "go to slide 5", "skip two slides", "black screen" |
| Apps and windows | "open calculator", "close calculator", "switch to Firefox", "window on the left" |
| Browser | "search Google for photosynthesis", "open YouTube", "new tab", "go to tab 3", "scroll down" |
| Video and music | "pause", "skip ahead 30 seconds", "subtitles on", "what is playing" |
| Computer | "brightness 60 percent", "turn off the wifi", "how much battery is left", "take a screenshot" |
| Power | "lock the screen", "put the computer to sleep", "shut down the computer" |
| Clicking | "show numbers", "click 4", "click Sign in", "show grid" |
| Typing | "start dictation", "type good morning", "spell capital A, B as in boy, 3", "press Control S" |
| LibreOffice | "make it bold", "insert a heart", "duplicate this slide", "sum this column" |
| Time and sound | "set a timer for 5 minutes", "what time is it", "volume 40 percent", "mute" |

The box in front of an action decides when it works:

- **Ticked**: right away, without the name, while Voice Recognition or `always` is on.
- **Not ticked**: only after the name.

*Say it my way* gives an action your own phrase. Your phrases are on the **Commands** page.

## Files by number

Each file on the **Files** page has a number. Only the number is said, shown and saved in the
history. The name appears nowhere but on that page, where *Hide the names* covers it too.

- Presentations start as a slideshow. Everything else opens with its usual program, or with the one
  you choose with *Edit*. Folders and websites can have a number as well.
- If LibreOffice asks something first, such as the password of a presentation, answer it on the
  screen. The slideshow then starts by itself.
- A number stays with its file when you remove others.
- "Find my files from last week" searches the folders that you added here, and answers with numbers.
  Say "open result 1", or "keep result 1" to give it a number of its own.

While a file is open, the number also works for these. Without the name, "close file number 1" is
understood more reliably than the shorter "close file 1":

| Say | What happens |
|---|---|
| "close file 1", "exit file 1", or "close the file" for the one in front | It closes, also during its slideshow. "Exit" alone only ends the slideshow |
| "switch to file 1" | It comes to the front |
| "minimize file 1", "maximize file 1" | It is hidden, or fills the screen |
| "save file 1" | It is saved, like with Ctrl+S |

- Nothing is forced. If the program asks about unsaved changes, the file stays open until you answer
  on the screen.
- In a program with tabs, only the tab of that file closes. A file behind another tab can't be seen,
  so go to its tab first.
- A browser doesn't tell which page is in which tab. For websites it asks before it closes the tab
  in front.

## Apps

It opens only the apps that are ticked on the **Apps** page, and only those that work here are
listed. With *Add app or project*, an app opens with a file or folder: name it "my project", choose
Visual Studio Code and your folder, then say "Ana, open my project".

"Close", "switch to", "minimize" and "maximize" work with the same names: "close calculator", "switch
to my project". Closing your project leaves the other windows of Visual Studio Code open. Apps that
are not ticked can be closed as well, but only after the name: "Ana, close Firefox".

## Sleep and wake

Say "stop listening", or click the circle. It falls asleep, and only calling its name wakes it: "Ana",
or right away "Ana, next slide". Asleep, it only checks whether a sentence begins with its name, and
keeps nothing else. In a quiet room this takes about 1% of one processor core.

- *Turn off* on Home stops it completely, and so does "Ana, turn yourself off".
- *Start with the computer* in Settings starts it asleep, next to the clock, when you log in.
- *Keep running when I close it* leaves it next to the clock when you close the window.

## Obey only your voice

1. Open **Settings**, find *Voice recognition*, and press *Add a voice*.
2. Type a name, such as "Clent", and read the sentences aloud. Do this in the room and with the
   microphone that you teach with.
3. Press *Test* to see whether it knows you. Let someone else try, too.
4. Under *Who can give commands*, choose **Voice Recognition** and save.

| Who can give commands | What happens |
|---|---|
| General (default) | It listens to anyone, by the rules under *Listen for commands*. |
| Voice Recognition | It listens only to the saved voices that are ticked. They can just say "next slide". Everyone else is ignored, even after "Ana", and their words are neither shown nor saved. |

Save as many voices as you like. Only numbers that describe a voice are kept, never a recording.

A single short word is harder to recognize than a whole sentence. If it often ignores you, press
*Add a voice* again with the same name, or set *How sure it must be* to Relaxed.

It is not a lock: a recording of your voice could fool it.

## Browser and clicking

Websites and searches open in the browser that you normally use. To click by voice, turn on *Click by
voice* in Settings, and then close and reopen your browser and other programs once.

1. "Show numbers" puts a number on everything that can be clicked. "Hide numbers" removes them.
2. "Click 4" presses it. If you know its name, just say "click Sign in".
3. For a program that can't be read, "show grid" covers the screen with numbers. "Zoom in on 23"
   makes the grid finer there.

Chrome, Brave and Edge can only be read if the assistant started them ("Ana, open the browser") or
restarted them ("Ana, restart the browser"). Firefox can always be read.

It asks first before it presses something like Send, Pay or Delete.

## Typing, spelling and passwords

- **"Start dictation"** types everything you say into the window in front. "New line", "new
  paragraph" and "scratch that" work, and "stop dictation" ends it.
- **"Start spelling"** types letters: "capital A", "B as in boy", "3", "underscore". A letter is small
  unless you say "capital". What you spell is never saved or given to the AI model, and it is only
  spoken if you say "read it back".
- **"Insert my signature"** types a text that you saved on the Organizer page.
- **"Fill in my password"** types a password that you saved there. It is kept in the computer's
  keyring, and typed only into a password field in the window of that login.

"B as in boy" is much safer than "B", which sounds like D or P. People nearby can hear what you spell,
so a saved login is the better way for passwords.

## Organizer

| Tab | What you can say |
|---|---|
| Routines | "start class": one sentence does several steps, such as opening file 1 and starting a timer |
| Reminders | "remind me at 3 PM to submit the grades", "remind me every weekday at 7 to check attendance", "wake me up at 6", "snooze" |
| Notes and to-do | "note: buy chalk", "what's on my list?", "number 2 is done" |
| Classes | "pick a student", "make 5 groups", "use class 7B" |
| Texts | "insert my signature" |
| Logins | "fill in my password", "log me in to Gmail" |

Reminders and timers work while the app is running, even asleep. "Good morning" tells you the date,
the battery level, today's reminders and your list.

## In class

- **Pick a student** never picks anyone twice until everyone had a turn.
- **Scoreboard**: "point for team A", "two points for team B", "show the score", "reset the score".
- **Lesson notes**: "take notes" writes down what *you* say, and "stop taking notes" saves it as a
  document in Documents/Lesson notes. With the AI model, it begins with a short summary. This needs
  Voice Recognition, so that no student is written down.
- **Recording**: "record my screen" makes a video with your voice, and "stop recording" saves it in
  Videos.

## More help

- **Reading aloud**: "read this" for selected text, "read the page" for a page, slide or document.
  Say "stop reading" in a pause, or click the circle.
- **Sums and questions**: "what is 15 percent of 240?" is calculated exactly. Other questions go to
  the AI model on your computer, which can be wrong.
- **Downloads**: "tidy my downloads" sorts the loose files into folders. It asks first, deletes
  nothing, and "undo the tidying" puts them back.

## Free wording

With *Understand my own words* in Settings, you don't have to know the phrases. Say "Ana, could you
make this writing heavier", and an AI model on your computer finds that you mean "bold". It is asked
only after the name and only if no phrase fits, and it can only choose from the Actions page. It
needs a moment after every start and wake-up. If you ask too early, it tells you.

In a test with 113 such commands that it had never seen, it found the right action for 92, and asked
"Did you mean…?" first for 26 of them. Without the model, it found 45.

## Graphics card

*Understand speech with* in Settings has two choices, measured here on a laptop with an RTX 2050:

| | Speech recognition | AI model for free wording |
|---|---|---|
| Software (processor) | 0.6 seconds | 1.6 seconds, and a minute to get ready |
| Hardware (NVIDIA) | 0.1 seconds | 0.3 seconds, and 10 seconds to get ready |

If the card can't be used, it tells you and continues with Software.

## Bluetooth headset

1. Pair the headset in the system's Bluetooth settings.
2. In Settings, choose it under *Microphone*, press *Test*, and save.

While its microphone is on, its sound is only as good as a phone call. Music returns when you stop
listening. If the headset disconnects, the assistant tells you, continues with the default
microphone, and takes the headset again when it returns.

## Settings

| Setting | Meaning |
|---|---|
| Listen for commands: `name` | Reacts only after its name. Best while teaching. |
| `button` | Reacts only after you press Talk (Ctrl+Space). |
| `always` | Reacts to any sentence that clearly matches. |
| Show words while I speak | Shows everything it hears on Home. Turn it off for privacy or to save power. |
| Run at or above / Ask at or above | Raise them if it acts too easily. Lower them if it misses you. |

## History and log

**History** shows what it heard, who said it, what it did and what it answered. If it often mishears a
command, add what it heard as another phrase on the Commands page.

*Download log* saves everything as a table for LibreOffice Calc or Excel, as text or as JSON: time,
speaker, how the command was given, the words, the closest phrase, how well it matched, the action,
the result, the reply and the seconds it took. File names, dictated text, spelled letters and
passwords are never in it.

## What it refuses, and what it asks

| | |
|---|---|
| Asks first | shutting down, restarting, sleeping, logging out, closing all windows, closing a website by its number, tidying Downloads, deleting or printing in LibreOffice, buttons such as Send, Pay and Delete |
| Only for saved voices, or typed, or after Talk | clicking, typing, passwords, power, turning off Wi-Fi or Bluetooth, finding files, tidying, recording |
| Never | deleting files, running terminal commands or macros, opening apps that you did not tick |

## Use the terminal

```bash
python -m voiceassist run                              # listen; Ctrl+C stops
python -m voiceassist test "neck slide" --dry-run      # show the match, do nothing
python -m voiceassist file add ~/water.pptx            # gives it the next number
python -m voiceassist file list
python -m voiceassist history --export log.csv         # or .txt or .json
python -m voiceassist voice add Clent                  # save a voice
python -m voiceassist voice test                       # show who it hears, do nothing
python -m voiceassist action list heart                # search what it can do
python -m voiceassist action on app.open org.gnome.Calculator
python -m voiceassist config set recognition.mode voice
python -m voiceassist config set compute.device hardware
python -m voiceassist devices
python -m voiceassist --help
```

## Your own commands as a file

The Commands page saves your phrases in `data/commands.json`. You can edit it by hand:

```json
{
  "commands": [
    {
      "phrases": ["open our lesson today", "start the lesson"],
      "action": "file.open",
      "target": "1",
      "reply": "Opening today's lesson."
    },
    {
      "phrases": ["they get {duration}"],
      "action": "timer.start",
      "reply": "You have {duration}."
    }
  ]
}
```

Leave out `reply` for a silent command.

| Action | Target |
|---|---|
| `file.open` | the number of a file, or none and `{number}` in every phrase |
| `presentation.next`, `.previous`, `.first`, `.last`, `.blank`, `.resume`, `.close` | none |
| `presentation.goto`, `.skip`, `.back`, `sound.set` | a number, or none and `{number}` in every phrase |
| `timer.start` | a time such as `5 minutes`, or none and `{duration}` in every phrase |
| `timer.left`, `timer.cancel`, `clock.time`, `clock.date` | none |
| `sound.up`, `.down`, `.mute`, `.unmute` | none |
| `computer.run`, `office.run` | a command from `python -m voiceassist action list` |
| `app.open` | an app from the same list; opens only if you ticked it |
| `assistant.say`, `.stop`, `.wake`, `.off` | none |

## How it works

```
asleep:    microphone → its name? → awake

listening: microphone → speech detector → saved voice? → Whisper → matcher → action → Piper voice
                                                                      ↓          ↑
                                                           AI model, if no phrase fits
```

| Folder | Contents |
|---|---|
| `src/voiceassist/core/` | assistant logic, matching, free text, dates, spelling, voice recognition, AI model, settings |
| `src/voiceassist/audio/` | microphones, Bluetooth, waking by name, Whisper, graphics card, voice |
| `src/voiceassist/actions/` | everything it can do: files, apps, browser, windows, clicking, typing, LibreOffice, class |
| `src/voiceassist/helpers/` | small programs for the system's own Python: reading windows, keyring, selected text |
| `src/voiceassist/storage/` | SQLite: settings, voices, history, lists; the log file |
| `src/voiceassist/ui/` | the window, the icon next to the clock, the numbers and the board on screen |
| `data/` | your commands, models, database |

- **Another computer command or website**: add a line to `actions/computer_commands.tsv`.
  `actions/listed.py` explains the format.
- **Another LibreOffice command**: add a line to `actions/office_commands.tsv`.
- **Another setting**: add it to `core/settings.py`.

All of them then appear in the window.

## Develop

```bash
ruff check . && ruff format --check .
QT_QPA_PLATFORM=offscreen pytest
VOICEASSIST_IMPRESS_TEST=1 xvfb-run -a pytest tests/test_impress.py    # real LibreOffice
VOICEASSIST_SCREEN_TEST=1 xvfb-run -a pytest tests/test_desktop.py     # real windows and keys
VOICEASSIST_SOUND_TEST=1 pytest tests/test_microphones.py    # adds a silent microphone for seconds
```

`xvfb-run` comes with `sudo apt install xvfb`. It gives the tests a screen of their own, so they never
touch your windows. Tests for a part that isn't downloaded are skipped.

## Licences

Piper is GPL-3.0, and the default voice (`hfc_female`) is CC BY-NC-SA 4.0, which does not allow
commercial use. Check both before selling or distributing this app.

The other downloads: Whisper small.en, Whisper tiny.en and llama.cpp are MIT, MiniLM, WeSpeaker and
Qwen3.5 are Apache-2.0, and NVIDIA's cuBLAS library is proprietary.

`core/reference_voices.npy` was calculated from recordings of the
[LibriSpeech corpus](https://www.openslr.org/12) by Vassil Panayotov, Guoguo Chen, Daniel Povey and
Sanjeev Khudanpur, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
