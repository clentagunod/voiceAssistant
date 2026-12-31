# Voice Assistant

Run your computer and your lessons by voice. Say "Ana, open file number 1" and your presentation
starts. Everything is understood on your own computer, without the internet.

- It opens your **files by number**, so their names are never said or saved.
- It knows **over 1,200 actions** for slides, LibreOffice, windows, the browser and the computer
  itself, and opens the apps you allow.
- It can **click, type and spell** for you, and fill in passwords from your keyring.
- It **sleeps until you call it**, using almost no power.
- It helps in class and at your desk: attendance and scores by voice, a big timer, live captions, a
  scoreboard, lesson notes, routines, reminders and more.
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

You can download these optional parts here or later on the **Models** page.

```bash
python -m voiceassist setup recognition   # obey only saved voices (27 MB)
python -m voiceassist setup gpu           # use an NVIDIA graphics card (581 MB)
python -m voiceassist setup language      # understand free wording, answer questions (1.3 GB)
python -m voiceassist setup replies       # write replies locally with Qwen3.5 0.8B (533 MB)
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
| Slideshow | "next slide", "go to slide 5", "go to the slide about chlorophyll", "black screen" |
| Apps and windows | "open calculator", "close calculator", "switch to Firefox", "window on the left" |
| Browser | "search Google for photosynthesis", "open YouTube", "new tab", "go to tab 3", "scroll down" |
| Video and music | "play a Kendrick Lamar song", "pause", "skip ahead 30 seconds", "subtitles on", "what is playing" |
| Computer | "brightness 60 percent", "turn off the wifi", "how much battery is left", "take a screenshot" |
| Power | "lock the screen", "put the computer to sleep", "shut down the computer" |
| Clicking | "show numbers", "click 4", "click Sign in", "show grid" |
| Typing | "start dictation", "type good morning", "spell capital A, B as in boy, 3", "press Control S" |
| LibreOffice | "make it bold", "insert a heart", "duplicate this slide", "sum this column" |
| Time and sound | "set a timer for 5 minutes", "show the timer", "what time is it", "volume 40 percent" |

The box in front of an action decides when it works:

- **Ticked**: right away, without the name, while Voice Recognition or `always` is on.
- **Not ticked**: only after the name.

*Say it my way* gives an action your own phrase. Your phrases are on the **Commands** page.

## Choose how it replies

On **Commands**, edit a command and enter one option per line under **Then reply**. For
“next slide” you could enter three lines.

```text
Next slide.
Moving on.
Here’s the next one.
```

Save the command. It picks a line at random each time, avoiding the previous choice when
there are alternatives. This also works in routines. A single reply stays the same.
Use `{name}` for the assistant's current name and the same `{number}`, `{duration}` or
`{text}` as in the phrase for a value you say. To make a greeting, choose **Only say the reply**.

**Qwen replies** are off by default. To try them, open **Settings → Qwen replies**.

1. Choose a reply model. The smallest is **Qwen3.5 0.8B**. Press *Download* if needed.
2. Turn on **Let Qwen write replies**. Under **Personality and tone**, try “Be warm and
   address me as Coach.” Higher **Variation** allows more variety.
3. Press **Save settings**. If listening, the assistant restarts when it is free. Try
   “Ana, introduce yourself”, “Ana, greet the class” if you added that command, or a question.

Qwen writes greetings and ordinary confirmations from the request or the result of the action.
It uses the assistant's name, your style and the **AI answers** preferences. It works offline.
Your saved lines stay in place as a fallback while Qwen loads, is busy or can't answer.
The assistant keeps confirmations that need a yes, errors, private actions, exact calculations
and machine readings out of the rewrite. Generated words can be wrong and cannot run commands.
Voice, volume, speed and beep settings still apply.

**Free wording** separately controls whether a model can help *choose* an action. Selecting
the same model for both features saves memory. Choosing different models loads both.

### Give Qwen context

Open **Settings → AI answers → Context for Qwen**. Describe the assistant's role, how you
want it to speak, or facts it should use. For example, try these two lines.

```text
You are a voice assistant who helps me control my computer. Keep your answers short and friendly.
Our team is called the Falcons. Call me Coach.
```

Press **Save settings**, then ask “Ana, what is our team called?” With **Qwen replies** or
**Free wording** on, Qwen gets this context with every question it answers. **Qwen replies**
also uses it for greetings and ordinary confirmations. It can't add commands or grant permissions.

You can enter up to 2,000 characters. Changes apply to the next question without restarting.
Clear the field and save to go back to the usual behavior. Keep private details out of the
context because Qwen may say them aloud, and profiles and backups include the text.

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

| Say | What happens |
|---|---|
| “Close an app” | It asks which one. Answer with the app name. |
| “Close Firefox” | It asks Firefox to close its windows. Unsaved changes can still prompt you. |
| “Close this app” | Closes just the current window. |
| “Close all other windows” | Asks for confirmation first and keeps the active window. |
| “What apps are running?” or “Which app is active?” | Reports apps with windows, without reading window titles. |
| “Is Firefox open?” | Checks for windows, including minimized ones. Background services have no windows. |
| “Put Calculator on the left”, “tile Firefox right”, “restore Firefox” | Arranges a named window. |

## Machine status

Say “Ana, system status” or “Ana, give me the current status of the machine”. The assistant
reports processor usage, available memory, free space on your home drive, uptime, CPU temperature,
battery and the last network status available from Linux. It skips unavailable readings.

For a shorter answer, ask for “CPU usage”, “RAM usage”, “free disk space”, “CPU temperature”,
“battery level” or “system uptime”. “GPU status” reports utilization, temperature and video
memory on NVIDIA systems with `nvidia-smi`. “Check the internet connection” requests a fresh check.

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

To delete a voice, choose it in the list and press *Delete*. It is ignored at once, and you can't
undo this: to get it back, add the voice again. To ignore someone for a while, only untick the voice.
If you delete the last voice while Voice Recognition is on, nobody can give commands until you add a
voice or choose General. History keeps the names of who said something until you delete the history.

Under the list, choose what each voice may do, for example for a student who helps you:

| This voice may do | What that means |
|---|---|
| Everything (default) | All commands. |
| Everything except passwords, typing and power | No clicking, typing, saved logins, shutting down, finding files or recording. |
| Only slides, timer and score | Nothing else. Without "Ana", anything else is ignored in silence. |

A voice that may not do everything is never typed by dictation or written into your lesson notes, and
the assistant learns nothing from it. All this only counts while Voice Recognition is on.

A single short word is harder to recognize than a whole sentence. If it often ignores you, press
*Add a voice* again with the same name, or set *How sure it must be* to Relaxed.

It is not a lock: a recording of your voice could fool it.

## Play music on YouTube

Say the assistant's name first, use **Talk**, or type the command.

- “Ana, play a Kendrick Lamar song” picks a song by that artist.
- “Ana, play Humble by Kendrick Lamar” asks for a specific song. You can also say
  “Ana, play Yesterday on YouTube”.
- “Ana, play the album Abbey Road by the Beatles” starts the album playlist at the first
  available track. If you say “Ana, play an album”, it asks which one.

Speech recognition stays on your computer. These requests send the search words to YouTube
Music over the internet. The assistant opens the match on YouTube in your usual browser.
If the browser blocks autoplay, press Play or allow autoplay for YouTube. If the lookup fails,
the assistant opens YouTube search results and tells you.

“Ana, search YouTube for …” still shows results. “Ana, play” resumes the current player.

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
| To-do list | "note: buy chalk", "what's on my list?", "number 2 is done" |
| Classes | "pick a student", "make 5 groups", "use class 7B", "show the class list" |
| Timetable | "what is my next class?", "which class is it now?", "what classes do I have on Monday?" |
| Records | "take attendance", "enter scores for quiz 3", "open the class record" |
| Texts | "insert my signature" |
| Logins | "fill in my password", "log me in to Gmail" |
| Learned | "the usual", "what have you learned?", "forget what you learned" |

Reminders and timers work while the app is running, even asleep. "Good morning" tells you the date,
the battery level, today's classes and reminders, and your list.

With a timetable, the list of the right class is used by itself, from 10 minutes before a lesson
until the next one. "Use class 7B" changes it for as long. A lesson can also offer a routine when it
begins: "It is time for 7B. Should I start class?" A "yes" is enough.

## It learns from you

- **Your own words**: if it asks "Did you mean…?" and you say "yes" twice to the same sentence, it
  stops asking. This only works after "Ana" and for exactly that sentence. Sentences with a number
  are left out.
- **Your routines**: if you do the same steps in the same order on 3 different days, such as opening
  file 1 and setting the volume, it suggests a routine. "Good morning" mentions it once. On the
  Organizer page, under *Learned*, press *Make routine* and give it a name, or *Remove* it.
- **The usual**: "Ana, the usual" tells you what you usually do around this time and asks before it
  does it. It also needs 3 different days, and looks at the last 8 weeks.

It never does anything by itself. It only learns from saved voices, the Talk button and what you
type, and everything stays on this computer. *Learned* shows all of it, and you can remove each
line. "Forget what you learned" starts from zero. *Delete history* also clears the routines and the
usual, but not your own words. To switch it off, untick *Learn from what I do* in Settings.

## In class

- **Attendance**: "take attendance", then "numbers 4 and 12 are absent", "number 7 is late",
  "everyone else is here", and "done". Students have numbers, because names are often misheard: the
  first one on your class list is number 1, and "show the class list" puts all numbers on the screen.
  Later, "Ana, number 12 is here now" corrects it, and "Ana, who is absent?" tells you the names.
- **Scores**: "enter scores for quiz 3 out of 20", then "number 12 has 18" for each paper. Say it like
  this, as "number 12, 18 points" is often heard as one number. It repeats every score aloud, so you
  notice mistakes. If the class shouldn't hear them, [use a headset](#speaker-and-microphone).
  "Scratch that" takes the last one back, "who is missing" tells which numbers have none, "numbers 13
  and 14 have 15" saves two at once, and "done" ends it.
- **Pick a student** never picks anyone twice until everyone had a turn.
- **Scoreboard**: "point for team A", "two points for team B", "show the score", "reset the score".
- **Big timer**: "show a timer for 5 minutes" puts a countdown on the projector, and "show the timer"
  does it for one that is already running. "Make the timer small" moves it to a corner, "2 more
  minutes" adds time, and "hide the timer" takes it away. It says when 1 minute is left.
- **Several steps**: "Ana, 5 minutes group work, then 3 minutes sharing". Each step gets its own
  countdown and is announced. "Next step" ends one early.
- **Find a slide**: "go to the slide about chlorophyll" looks for these words in the titles, the text
  and your notes of the slideshow. It can't find a picture that has no text.
- **Your notes**: "what is on the next slide" and "read my slide notes" are said aloud, so the class
  hears them too, unless [your headset is its speaker](#speaker-and-microphone).
- **Noise meter**: "show the noise meter" turns red when it is too loud, and "noise limit 70" changes
  when that is. It only measures loudness and keeps nothing. A headset hears mostly you, so choose a
  microphone that stands in the room.
- **Live captions**: "start the captions" writes what *you* say at the bottom of the screen until you
  say "stop the captions". Clear commands are left out, but everything else is shown, also what you
  say to one student. Nothing is saved. This needs Voice Recognition, and Hardware to keep up with
  you.
- **Lesson notes**: "take notes" writes down what *you* say, and "stop taking notes" saves it as a
  document in Documents/Lesson notes. With the AI model, it begins with a short summary. This needs
  Voice Recognition, so that no student is written down.
- **Recording**: "record my screen" makes a video with your voice, and "stop recording" saves it in
  Videos.
- **Quiz from your slides**: "Ana, make a quiz with 5 questions" writes multiple-choice questions
  about the presentation that is open. It tells you when the quiz is ready. "Open the quiz" shows
  it, and "print the quiz" then prints it. The answer key is on a page of its own at the end.

Check every question of a quiz before you use it. The AI model throws out questions that it can't
answer itself, but some mistakes stay. The quiz needs that model (see *Free wording*) and slides in
English. Hidden slides, homework and activities are left out. 5 questions take 4 to 15 seconds with
Hardware and about 20 with Software, and up to 30 are possible. They are saved in Documents/Quizzes.

Attendance and scores stay on this computer, and only voices that may do everything can use them. The
window shows "•••" instead of what was said, and neither the history nor the AI model gets any of it.
Every class has a spreadsheet in Documents/Class records with averages. It is a copy, so correct
mistakes on the *Records* tab of the Organizer. If you change the spreadsheet yourself, it is never
overwritten: the next one gets another name.

The timer, the score, the noise meter and the captions appear on the second screen, such as the
projector, or on the main one if there is no other. *Show large things on* in Settings changes that.
Click one to close it, except for the captions.

## More help

- **Reading aloud**: "read this" for selected text, "read the page" for a page, slide or document.
  Say "stop reading" in a pause, or click the circle.
- **Sums and questions**: "what is 15 percent of 240?" is calculated exactly. Other questions go to
  the AI model on your computer, which can be wrong. Under *AI answers* in Settings you choose how
  long it answers, for which grade, and your own wishes, such as "end with a question for my class".
  It reads a long answer in parts, so you can say "stop" in a pause.
- **Downloads**: "tidy my downloads" sorts the loose files into folders. It asks first, deletes
  nothing, and "undo the tidying" puts them back.

## Free wording

With *Understand my own words* in Settings, you don't have to know the phrases. Say "Ana, could you
make this writing heavier", and an AI model on your computer finds that you mean "bold". It is asked
only after the name and only if no phrase fits, and it can only choose from the Actions page. It
needs a moment after every start and wake-up. If you ask too early, it tells you.

In a test with 113 such commands that it had never seen, it found the right action for 92, and asked
"Did you mean…?" first for 26 of them. Without the model, it found 45.

## Models

The **Models** page shows every model, how much space it takes and which one is in use. *Download*
adds one, *Use* switches to it, and *Delete* frees its space again. The one in use can't be deleted.

A bar at the bottom of the window shows how far a download is, on every page. If you are in another
program when it ends, a message next to the clock tells you. A running assistant has to restart to use
a new model: press *Restart now* in that bar or on the Models page. It takes a few seconds, and the
window stays open. A timer, a dictation, a recording or a list for your class is finished first.

Only models that were tested with this app are listed. The results on a laptop with an RTX 2050:

| Understanding speech | Size | Commands it got right | Hardware | Software |
|---|---|---|---|---|
| Base | 148 MB | 86 of 100 | 0.05 seconds | 0.1 seconds |
| **Small** (from the start) | 486 MB | 90 of 100 | 0.1 seconds | 0.3 seconds |
| Large Turbo | 1.6 GB | 88 of 100 | 0.3 seconds | 4 seconds, too slow |

The times are for a typical command, and some take twice as long. Computer voices spoke 812 commands,
half of them after the name, so with your own voice it may be different. None of the models carried
out a command in 3 hours of ordinary speech. Large Turbo is not better at commands, but it is the
only one that understands Filipino.

| AI model | Size | Free wordings it understood | On the graphics card |
|---|---|---|---|
| Qwen3.5 0.8B | 533 MB | 43 of 60, and 4 wrong | 0.8 GB |
| **Qwen3.5 2B** (from the start) | 1.3 GB | 46 of 60, and 3 wrong | 1.5 GB |
| Qwen3.5 4B | 2.7 GB | 49 of 60, and 3 wrong | 3.5 GB, too much for a card with 4 GB |

- **Voices**: fourteen for the replies, women and men, American, British, Scottish and Irish. *Listen*
  plays one that is downloaded. *Jarvis* sounds like the computer in the Iron Man films, but is only
  for yourself (see [Licences](#licences)). Your own Piper voices also appear there if you put both of
  their files into `data/models/piper`.
- **Filipino**: choose Large Turbo, and set *What I speak* in Settings to *Filipino* or *English and
  Filipino*. Dictation, lesson notes and captions are then written in Filipino, and you can add your
  own Filipino phrases on the Commands page. In tests with recordings of real people, about 1 word in
  7 was wrong, and 19 of 23 own phrases were understood. The built-in commands stay English, and there
  is no Filipino voice for the replies.

## Graphics card

*Understand speech with* in Settings has two choices, measured here on a laptop with an RTX 2050:

| | Speech recognition | AI model for free wording |
|---|---|---|
| Software (processor) | 0.3 seconds | 1.6 seconds, and a minute to get ready |
| Hardware (NVIDIA) | 0.1 seconds | 0.3 seconds, and 10 seconds to get ready |

If the card can't be used, it tells you and continues with Software.

## Speaker and microphone

These are in Settings under *Voice* and *Microphone*:

- **Speaker for my voice**: choose your headset, so that the class doesn't hear the replies on the
  projector. While it isn't connected, replies are only shown. Timers, alarms and reminders then come
  from the default speaker, so that you don't miss them.
- **Beep instead of speaking**: a short high beep means that it worked, a low one that it didn't
  understand you, and two rising ones mean "Yes?". It still speaks when a beep can't say it: an
  answer, a question, or what went wrong. With *Speak replies* off, there are only beeps.
- **Ignore what is softer than**: for people who talk in the background. Press *Test* below the
  microphone, let them talk, and choose a number that is a little higher than what you see. If it is
  too close to how loud you are yourself, words of yours get lost.

A **Bluetooth headset** must be paired in the system's Bluetooth settings first. Then choose it under
*Microphone*, press *Test*, and save. While its microphone is on, its sound is only as good as a phone
call. Music returns when you stop listening. If the headset disconnects, the assistant tells you,
continues with the default microphone, and takes the headset again when it returns.

## Settings

| Setting | Meaning |
|---|---|
| Listen for commands: `name` | Reacts only after its name. Best while teaching. |
| `button` | Reacts only after you press Talk (Ctrl+Space). |
| `always` | Reacts to any sentence that clearly matches. |
| Show Talk and the command field | Adds them at the bottom of Home: give one command without the name (Ctrl+Space), or type it. Off at first. With `button`, Talk always shows. |
| Length of an answer | Short, or detailed with four to six sentences. The longer it is, the more mistakes it makes. During dictation and lesson notes it stays short. |
| Explain it for | The grade that you teach. It counts for answers and quizzes. |
| Your wishes for every answer | In your own words, but ask for English only: its Filipino is mostly wrong. |
| What I speak | English, Filipino or both, for dictation, lesson notes, captions and your own phrases. |
| Show words while I speak | Shows everything it hears on Home. Turn it off for privacy or to save power. |
| Warn before the timer ends | How many minutes are left when it says so. 0 turns this off. |
| Too loud from | Where the noise meter turns red. Try it once in your class. |
| Run at or above / Ask at or above | Raise them if it acts too easily. Lower them if it misses you. |

## Profiles

A profile is all settings under one name. For an exam, for example, it could beep instead of speaking
and listen only to you.

1. In Settings, choose everything the way you need it.
2. Press *Save as a profile…* at the top of the page, and call it "Exam".
3. Say "Ana, use the exam profile", or press *Use*.

"Ana, use the previous profile" brings back what you had before, even if you never saved it. By voice,
only someone who may do everything can change the profile.

A new microphone or model only counts from the start. The assistant then starts again by itself, which
takes a few seconds. It waits for the end of a timer, a dictation, a recording or a list for your class.
Profiles change only settings: your commands, files and class lists stay the same.

## Backup

*Save a backup…* at the end of Settings puts everything that you made into one file. *Restore a
backup…* brings it back, here or on another computer.

| In the file | Not in the file |
|---|---|
| your commands, routines, ticked actions and what it learned | your logins: enter them again on the Organizer page |
| class lists, timetable, attendance and scores | models: download them on the Models page |
| voices, profiles and all settings | the history, and with it *the usual* |
| reminders, notes, saved texts and your own apps | your files themselves: only their numbers and folders |

- Keep it safe, because it has the names and scores of your students. Only restore a file that you
  saved yourself: it also decides which programs your own apps start.
- Restoring replaces what is there. That is saved first as `data/before restoring.json`, so you can
  undo it by restoring this file.
- If the file was damaged or changed, nothing is restored. Reminders that are over don't come back.
- If a model isn't on the new computer, it tells you, and that setting stays as it is.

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
| Only for saved voices, or typed, or after Talk | clicking, typing, passwords, power, turning off Wi-Fi or Bluetooth, finding files, tidying, recording, attendance, scores |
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
python -m voiceassist voice rights Jonah slides        # or careful, or everything
python -m voiceassist voice delete Clent               # without asking; restart the window after it
python -m voiceassist action list heart                # search what it can do
python -m voiceassist action on app.open org.gnome.Calculator
python -m voiceassist config set recognition.mode voice
python -m voiceassist config set compute.device hardware
python -m voiceassist config set replies.model Qwen3.5-0.8B
python -m voiceassist config set replies.enabled on
python -m voiceassist config set answers.context "You are my classroom assistant. Call me Coach."
python -m voiceassist config set replies.instructions "Use a friendly tone."
python -m voiceassist config set replies.temperature 0.5
python -m voiceassist model list                       # what is downloaded, and what is in use
python -m voiceassist model get whisper-base.en        # then: model use, or model delete
python -m voiceassist profile use exam                 # restart the window after it
python -m voiceassist backup save                      # to Documents, or to the file you name
python -m voiceassist backup restore mine.json         # close the window first
python -m voiceassist devices                          # microphones and speakers, and their keys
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
      "replies": ["You have {duration}.", "The timer is set for {duration}."]
    },
    {
      "phrases": ["greet the class"],
      "action": "assistant.say",
      "replies": ["Welcome, everyone!", "Hello, class. I'm {name}."]
    }
  ]
}
```

Use `reply` for one line or `replies` for a list. Leave both out to use the action's usual
response, which can be silent. `assistant.say` always needs a reply, even with Qwen enabled.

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
VOICEASSIST_SOUND_TEST=1 pytest -k unplugging    # adds a silent microphone and speaker for seconds
```

`xvfb-run` comes with `sudo apt install xvfb`. It gives the tests a screen of their own, so they never
touch your windows. Tests for a part that isn't downloaded are skipped.

## Licences

Piper is GPL-3.0, and the default voice (`hfc_female`) is CC BY-NC-SA 4.0, which does not allow
commercial use. Check both before selling or distributing this app.

The other downloads: Whisper and llama.cpp are MIT, MiniLM, WeSpeaker and Qwen3.5 are Apache-2.0,
and NVIDIA's cuBLAS library is proprietary. Of the other voices, Kristin, LJ Speech, Cori and John are
in the public domain, Joe is CC0, Northern English Male is CC BY-SA 4.0, and Alba is CC BY 4.0. Jenny is
free for everyone who calls her "Jenny (Dioco)". Ryan (CC BY-NC-SA 4.0) and Alan (all rights reserved by
Mycroft AI) are not for commercial use, the recordings behind Lessac are licensed only for research, and
for Amy no licence is stated.

**Jarvis is only for yourself, so don't pass it on with this app.** Fans made this voice.
[Its page](https://huggingface.co/jgkawell/jarvis) says MIT, but the recordings are said to come from a
mobile game, so it is unclear who may allow this. Piper
[left it out of its own collection](https://huggingface.co/rhasspy/piper-voices/discussions/11) for this
reason.

`core/reference_voices.npy` was calculated from recordings of the
[LibriSpeech corpus](https://www.openslr.org/12) by Vassil Panayotov, Guoguo Chen, Daniel Povey and
Sanjeev Khudanpur, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
