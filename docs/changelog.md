# Changelog

This file lists what changed in each TestFlight build, the newest build first. Each entry names
the build number, the commit, and the upload time in UTC. An entry says what a person notices
on the phone first, and then what changed behind it.

The app shows this file on its page "What's new". An entry is written before its build, so the
build holds its own entry. The line with the commit and the upload time follows after the upload.

## Build 96

**What you notice**

- On the iPhone keyboard, a slide up or down on A to J and on Z types a new symbol. The old
  symbols repeated the number row, where a slide on a digit key already types them.
- The new symbols: A `~`, S `\`, D `<`, F `>`, G the backtick, H `[`, J `]` and Z `_`. K, L and
  the keys from X to M keep their symbols.
- In Chinese mode, a slide on S types the list comma 、, and D and F type the title marks 《 and 》.

**Behind it**

- The layout check (scripts/keyboard-preview/check_layout.py) now fails when a slide symbol
  repeats the upper symbol of a two-character key in the same layer.
- In CI, each half of the English and the domain typing evaluation cases runs in its own job, so
  every job ends within its 120 minutes.

Commit `85f7151`, uploaded 2026-12-19 10:41 UTC.

## Build 95

**What you notice**

- The prediction strip keeps its word buttons and changes only their words as you type. Each
  key press does less work, so typing in English can feel a little quicker.

**Behind it**

- The strip used to build a new button and label for every word at every key press. On the
  GitHub simulator that work took about a third of the typing time of the typing evaluation.
  A tap still selects nothing when the words changed after the finger came down.
- The screenshot job in CI now has 60 minutes instead of 40.

Commit `1d2160e`, uploaded 2026-12-15 20:22 UTC.

## Build 94

**What you notice**

- In English, the words you use move up in the prediction strip a little more often. On 8 test
  writers, the first strip word after one letter is right 31.5 percent of the time, up from
  30.9 percent in build 93. The right word is among the first 5 strip words 56.8 percent of the
  time, up from 55.8 percent.

**Behind it**

- The English word counts now use the blended formula that Chinese uses: a word's own uses mix
  with how common the word is in general. Build 93 added a fixed bonus for each word's uses. The
  real engine checked both methods on 8 development writers, and the blended formula ranks
  higher at every strip size from 1 to 5.
- Every unit test now has a time limit of 5 minutes, and the language model test has 45
  minutes. A test that hangs fails by name, and the run keeps the test result bundle.
- The typing evaluation now runs each of its 6 tests in its own CI job, side by side. Each test
  types thousands of cases and took more than 30 minutes, so the full test run passed its
  90-minute limit and looked like a hang.

Commit `bc10b92`, uploaded 2026-12-15 17:34 UTC.

## Build 93

**What you notice**

- The candidates learn the words you use. In Chinese, a word you pick moves up the next time you
  type its letters, also inside a longer sentence. In English, the words you type, keep and pick
  from the strip rank higher in corrections and predictions.
- A take-back teaches the keyboard too. When you take back a correction, the word you typed
  counts, and the correction does not. When you undo a pick or delete a word you just typed, it
  does not count.
- With auto language on, you can pick an English word from the Chinese candidate row. A tap or a
  number key types it with no space before it, as in "我用python". The space key still puts a
  space before and after the word.
- Fields that turn autocorrection off, such as address fields, and fields for a password, a user
  name or a code teach the keyboard nothing.
- Hold either shift key and press the backspace to delete a whole word. In English the word goes
  with the spaces and marks after it, so "Hello, world! " becomes "Hello, ". In Chinese, waiting
  Pinyin letters lose the letters of their last character, so "nihao" becomes "ni". Typed Chinese
  text loses its last word. Keep both keys down to go on word by word. The chord leaves shift and
  caps lock as they were. A tap on shift works too: after the tap turns shift on, the next
  backspace deletes a word and turns shift off. The backspace shows a filled icon whenever a
  press deletes a word. Automatic capitals and caps lock leave the backspace deleting one
  character.

**Behind it**

- The keyboard keeps a count of each word and word pair you commit, one store for Chinese and one
  for English. A count loses half its weight after 2000 counted words. Each store keeps the 2000
  words with the highest counts and 4000 word pairs, about 15 MB for both. The counts raise the
  word's score inside the typing engine.
- The rules and numbers come from the benchmark in `scripts/personal-words`, which replays the
  typing of 32 Chinese and 24 English writers. Chinese mixes your own share of a word into the
  dictionary's share (mu 3000, at most 4 points of log probability). In that benchmark the first
  Chinese candidate was right 84.4% of the time, up from 81.0%, and every writer gained. English
  adds 0.75 times the log of 1 plus the count over 3, from the second use of a word. English
  word errors fell from 2.14% to 2.10%, and the top 3 predictions held the next word 0.9 points
  more often.
- A Chinese pick counts 1 and a first candidate 0.5. English counts 1 for a word as typed, 0.5
  for a correction and 1 for a pick.
- A count waits for your next commit, so an undo or a delete can still cancel it. The keyboard
  updates the words of each commit at once, and every value every 200 commits.
- The counts stay on the phone, in the keyboard's own folder, and out of backups. They go to the
  file after every 20 commits and when the keyboard closes. Each language's file loads in the
  background the first time you type that language.
- The old memory of your last 4 picks per letters stays on, as the benchmark measured it.
- The shift chord finds a word with the system's word boundaries, the same ones a text view of
  iOS uses to move by words. A held chord deletes a word every 0.25 seconds after the usual 0.45
  second wait, and goes back to single characters when shift lifts. The chord takes back no
  correction, and a delete of a word you just typed cancels its count.

Commit `e4b3338`, uploaded 2026-12-14 21:38 UTC.

## Build 92

**What you notice**

- With auto language on, an English word inside a Chinese sentence goes in as typed. Type "wo",
  space, "python", space, "xie", space, and the field shows "我 python 写". While you type the
  word, the candidate row shows your letters first, and the Chinese candidates follow them.
- The keyboard puts a space between a Chinese character and the English word after it. The
  space you type after the word stays, and a mark such as a comma goes right after the word.
- The keyboard stays in Chinese mode, so the next letters are Pinyin again.
- A word of one Pinyin syllable, such as "she" for 设, stays Chinese. So do the first letters of a
  dictionary word, such as "nh" for 你好.

**Behind it**

- Inside a sentence that the keyboard types in Chinese, each run of letters typed after an empty
  Pinyin buffer is one word. `AutoLanguageDetector.wordIsEnglish` reads it with the letter model,
  leaned toward Chinese. A word whose letters split into Pinyin syllables becomes English at log
  odds of -1.4 or less, and another word at -1.35 or less.
- The study in `scripts/auto-language/word-in-chinese` chose the thresholds on the dev half. On
  the test half, 0% of Pinyin clauses, 0.2% of single Pinyin words and 2.8% of clause initials
  such as "whqn" become English. 91% of the English words of software text become English, and
  80% of a hand list of English words that people type in Chinese text. Short words such as
  "pdf", "cpu" and "demo" stay Chinese.

Commit `d88c85a`, uploaded 2026-12-11 08:16 UTC.

## Build 91

**What you notice**

- The keyboard no longer crashes when an app such as Chrome resets its text field. Before, the
  keyboard could stop, restart and stop again many times in a row: build 89 logged 89 crashes.
- On the closed phone and on other iPhones, the top row no longer shows the WPM number or the Cut
  key, so the strip of emoji and predicted words is wider: 6.25 of the 10 key units in place of
  4.5, or 7 while the Redo key is hidden. Select All, Copy and Paste stay. The open phone and the
  iPad keep the WPM number and Cut.

**Behind it**

- UIKit declares the proxy's `documentIdentifier` as a `UUID`, but the proxy returns nil while an
  app resets its document. Swift's bridge stopped the keyboard on that nil. The keyboard now reads
  the identifier through Objective-C (`DocumentIdentifier`), and a field without one gets a fixed
  identifier that stands for no field.
- The compact layout's top row in `Shared/keyboard-layout.json` drops `typingSpeed` and `cut`,
  and the prediction strip takes their 1.75 key units. The layout check allows the typing speed
  in the wide layout only.
- The two crash reports from the phone (build 89, iOS 27.3, Chrome) both stop in
  `UUID._unconditionallyBridgeFromObjectiveC`, called while UIKit resets the document state. The
  two memory reports of the same hour show other processes stopped, not the keyboard.

Commit `7037c03`, uploaded 2026-12-10 21:06 UTC.

## Build 90

**What you notice**

- With auto language on, "btw" and other English chat abbreviations stay English at the first
  space or mark, after an English or a Chinese sentence: btw, brb, fyi, idk, imo, tbh, lol, lmao,
  omg, nvm, smh, thx, tldr, ttyl, wtf, pls, plz, hmm, asap, afaik, iirc, fwiw and a few more.
- Dr, Mr, Mrs, Ms, Sr, Ltd and etc stay English too.

**Behind it**

- The letter model reads many of these words as Pinyin initials: "btw " scored as Pinyin even
  after an English sentence. A fixed list now keeps them English at the first space or mark.
- Short letters that are also common Pinyin initials, such as "jr" (就如) or "ty", are not in the
  list. No first word of a Pinyin sentence in the benchmark is in it.

Commit `e648d0d`, uploaded 2026-12-09 20:02 UTC.

## Build 89

**What you notice**

- On the iPad and the open phone, the language key 中/A sits right of the space bar, between the
  space bar and the key that hides the keyboard. The bottom row reads: globe, .?123, space bar,
  中/A, hide keyboard, and the return key in a field with an action.
- The narrow phone layout keeps its order.

**Behind it**

- This build is the first from the branch `main`, which now holds the auto language work of the
  branch `explore/auto-language`.
- The split layout divides the bottom row at the space bar, so the language key sits in its
  right half.

Commit `19e3411`, uploaded 2026-12-07 04:28 UTC.

## Build 88

**What you notice**

- With auto language on, a sentence that starts in Chinese now switches back to English while
  you type, once the letters are clearly English. "tha" is enough, and many words switch after
  about 4 letters. The letters stay in the field as you typed them, with a capital where the
  field asks for one, and the keyboard types English from there.
- A comma, question mark, exclamation mark, semicolon or colon right after the first word
  chooses the language as a space does. "ok," after a Chinese sentence stays English, and "wo,"
  at the start of an English sentence becomes 我，. A period does not choose, so "Dr." and "Jr."
  stay English.
- In a field of capitals, the letters that switch back come out in capitals, and the shift key
  shows the field's capitals at once.
- The Backward key after a mark that chose Chinese brings back the typed letters without the mark.
- The keyboard moves the letters to the other language at most once before the first space, so
  it does not switch back and forth while you type. The first space or mark makes the choice
  that stays.

**Behind it**

- The switch back uses the letter 4-gram model with the lean toward Chinese, at log odds of
  -3.68 or less from 2 letters on. On the benchmark's dev half, 0.49% of Pinyin sentences would
  switch early by mistake and 61.7% of English sentences switch before their first space. On the
  test half the numbers are 0.16% and 61.2%. The rest still switch at the first space.
- `scripts/auto-language/context/english_early_threshold.py` sets the threshold.

Commit `77b20a8`, uploaded 2026-12-06 20:38 UTC.

## Build 87

**What you notice**

- The logo at the lower right is gone. In a field without an action, the space bar is two keys
  longer, and the key that hides the keyboard ends the bottom row. The newline key at the end of
  the home row types the line break.
- In a field with an action, such as search or send, the blue return key comes back at the end
  of the row.

**Behind it**

- The return key has no width in such a field, and the space bar before it takes its two key
  units. The bottom row takes its new widths at once when the field changes, so a tap right
  after the change finds the keys where they are drawn.
- The preview page `docs/keyboard-preview.html` draws the current layout again, with the colors,
  corners, edges and font sizes of the phone. Its icons are the closest Lucide icons, because a
  web page cannot use the phone's SF Symbols.

Commit `ab29dee`, uploaded 2026-12-06 19:44 UTC.

## Build 86

**What you notice**

- On the iPad and the open phone, the letter and digit keys are a little wider. The left column
  gives up the room: the backquote key, Tab, Caps Lock and the left Shift are narrower.
- In a field without an action, such as a note or a chat box that sends with its own button,
  the key at the lower right shows the app's logo. The newline key at the end of the home row
  types the line break. The logo has no key shape and does nothing when tapped.
- In a field with an action, such as search or send, the blue key at the lower right comes back.
- The narrow phone layout has no separate newline key, so its return key stays.

**Behind it**

- Letters are 1.04 key units wide and digits 0.94. The backquote key goes from 1.0 to 0.6 units,
  Tab from 1.35 to 0.95, Caps Lock from 1.75 to 1.39 and the left Shift from 2.3 to 1.9. Comma,
  period and slash stay as wide as a letter, and every row still fills 13.5 units.
- The new widths keep the digit and symbol keys beside each letter, so the engine repairs the
  same slips such as "2hat" for "what".
- `scripts/app-icon/make_key_logo.py` draws the logo from the app icon into `Shared`, because the
  keyboard cannot read the app's icon.

Commit `8aaaba7`, uploaded 2026-12-06 18:01 UTC.

## Build 85

**What you notice**

- One backspace after a correction of a word with a capital inside, such as "pyTorch", "iPhone"
  or "GPU", keeps the word as typed from then on. A word whose only capital is its first letter
  still needs two take-backs.
- The keyboard of the field "Try Duo Keyboard" in the app shows its bottom row in full.
- In other apps the gap under the keyboard stays. iOS 26 and later draws that frame around every
  keyboard from another maker, and a keyboard cannot change it.

**Behind it**

- The fixes come from the branch `lm/chinese-reranker`, and this build holds auto language from
  `explore/auto-language` too.
- The keyboard of the app's field now fills the height that iOS gives the field's input view,
  above the safe area. Before, the keyboard had a fixed height and ran off the screen when iOS
  gave the field less room.

Commit `b2b0477`, uploaded 2026-12-06 16:01 UTC.

## Build 84

**What you notice**

- The app has a new switch "Auto language" under "Typing". The switch is off until you turn it on.
- With the switch on, each sentence starts in the language you typed last. Letters that look like
  Pinyin switch the keyboard to Chinese. The candidate row shows Chinese after a few letters, and
  the first space commits a candidate. Letters that look like English stay English.
- The space bar shows "English · auto" or "拼音 · auto".
- A tap on the language key switches the sentence by hand, and the letters typed so far move with
  it. The sentence keeps that language until . ? ! or a line break.
- A long press on the language key locks the language, and the space bar shows "locked". A second
  long press hands the choice back to the keyboard.
- A wrong Chinese commit comes back with the Backward key. The letters return, and a tap on the
  language key puts them in as English.
- The keyboard chooses only at the start of a sentence: in an empty field, or after . ? ! 。？！ or a
  line break. Text typed in the middle of a sentence keeps the language of that sentence.

**Behind it**

- The detector is the letter 4-gram model of the benchmark in `scripts/auto-language`. The app
  holds its two files, 147 KB in all.
- On the benchmark's test half, the model caught 98.1% of Pinyin sentences at the first space.
  It switched 1.13% of English sentences by mistake.
- The language typed last leans the next sentence by ln 4 in log odds. The lean decides only close
  calls such as "he", and clear letters keep their language.
- This build comes from the branch `explore/auto-language`.

Commit `7e96924`, uploaded 2026-12-06 10:44 UTC.

## Build 83

**What you notice**

- A lone "i" before a period stays in lower case, so "i.e." and a list item "i." come out as
  typed. Before a space, a comma or a question mark, "i" still becomes "I".
- The app has a page "Kept words" under "Typing". The page lists the words that the keyboard
  never corrects, and the words taken back once. Tap a word to change it, swipe to delete it,
  tap the plus button to add one, or delete all of them.
- The page shows the keyboard's words only while Duo Keyboard has Full Access. Without Full
  Access, iOS does not let the keyboard write to the store that the app reads.
- The command `duo:forget` is gone. The page "Kept words" deletes words one by one or all at once.
- The switch "AI and software words" under "Typing" takes the place of the command `duo:work`.
  The keyboard reads the switch each time it appears. The switch starts on. If you turned the
  words off with `duo:work`, turn the switch off once.
- The app is shorter. The speed test of small language models is gone: the download buttons,
  the Core ML runs, and the commands `duo:speed` and `duo:speedreset`. The display measurements,
  the button "Run language model test" and the field with the system-selected keyboard are gone
  too. The field "Try Duo Keyboard" stays, and `duo:lm` in the keyboard still runs the test.

**Behind it**

- The kept words move from the keyboard's own store to the store of the app group the first
  time the keyboard runs with Full Access. Words kept by earlier builds stay kept.
- If "i" is on the list after its correction was taken back twice, delete it on the page, so
  "i" becomes "I" again before a space.

Commit `76fa787`, uploaded 2026-12-06 10:44 UTC.

## Build 82

Commit `469f57e`, uploaded 2026-12-01 06:19 UTC.

**What you notice**

- The keyboard keeps a typed "ai" as typed, in any capitals. The language model changed it to
  "api" after texts such as "use the", "an" and "the new", to "air" after "the", and to "aid"
  after "call the". The engine alone changed "ai work" to "a work" and "the ai is" to "the air is".

**Behind it**

- The step `WordsKeptAsTyped` drops each reading that loses a typed "ai" before the engine's
  choice and the model's choice. The list holds the one word "ai".
- `scripts/ai-word-check` types 69 sentences with "ai" and shows the readings of "ai" after 15
  texts. `scripts/lm-rerank/rerank.py` has the same step.

## Build 81

Commit `9aaeeab`, uploaded 2026-11-30 06:44 UTC.

**What you notice**

- The keyboard gives the next word no capital after "etc.", "e.g.", "eg.", "i.e.", "ie.",
  "et al.", "vs.", "cf.", "approx.", "incl.", "esp." and "viz.", and after two or more periods,
  as in "wait... and".
- A backspace right after a tap on a predicted word or an emoji is a plain delete. It takes the
  space after the word, so you can add a letter, as the "s" of "cats". The Backward key takes
  the tap back.
- A backspace right after an autocorrection still brings back the typed word. The tap pauses
  that only until the next autocorrection.
- The app has a section "Typing" with the switch "Backspace takes back a correction". It is on
  by default. Off, a backspace right after an autocorrection deletes one character, and the
  Backward key takes the correction back. The keyboard reads the switch at each backspace.
- The proofreader of whole sentences (Apple's on-device model) reads English sentences of two
  words or more, where it needed three before. Chinese text still needs four characters.

## Build 80

Commit `b6cc405`, uploaded 2026-11-30 06:26 UTC.

**What you notice**

- In Chinese mode the space bar types a space again while no Pinyin letters wait. Only a tap
  types a prediction of the candidate row, as in English. While letters wait, the space bar
  still types the first candidate.
- A lone "j" before a space becomes "I", because the j key sits right below the i key. A "J."
  before a period stays, as an initial. One backspace right after the change brings the "j" back.
- A word becomes kept only at the second take-back of its correction. A take-back is one
  backspace or the Backward key right after the correction. The first take-back leaves the word
  as typed that once, and the space bar says "thst for now, once more keeps it". The second says
  "Kept thst", and the keyboard never corrects a kept word again.
- This build empties the kept words of the earlier builds once, which kept a word at its first
  take-back.
- `duo:forget` and a space forget every kept word.
- The language model test has a line that names the kept words.

**Behind it**

- The engine corrects "thst" to "that" and "whst" to "what", with and without the word before.
  A kept word skips the engine, so a kept "thst" stays as typed.
- A benchmark of phrases of 2 to 8 characters in the candidate row
  ([zh-phrase-benchmark-results.md](zh-phrase-benchmark-results.md)) found no gain over the single
  characters, so the row keeps them.

## Build 79

Commit `9ac248f`, uploaded 2026-11-30 04:45 UTC.

**What you notice**

- In Chinese mode the predictions show in the candidate row, in the same look as the Pinyin
  candidates: the same row, font and spacing, without lines between the characters.
- The space bar types the first prediction, as it types the first candidate while Pinyin
  letters wait. The space bar types a space only while the row shows no prediction, as while
  the model loads.
- No candidate is blue any more, neither a Pinyin candidate nor a prediction. All of them have
  the color of the text.
- The English prediction strip stays as it was.

## Build 78

Commit `b9bcdfd`, uploaded 2026-11-30 03:22 UTC.

**What you notice**

- In Chinese mode, the prediction strip shows 10 characters that the Chinese model finds most
  likely after the text before the cursor, while no Pinyin letters wait. A tap types the
  character, and the strip then shows the characters after it.
- The strip shows them also at the start of an empty field.
- The letters `duolm` and the return key start the language model test in Chinese mode, where
  the colon of "duo:lm" cannot be typed.
- The lines of the test give the time of each model's last load, also when the keyboard freed
  that model at a switch of language.
- The test has a line for the Chinese predictions: their count and the time of each.

**Behind it**

- A benchmark chose the predictions ([zh-prediction-benchmark-results.md](zh-prediction-benchmark-results.md)).
  A simulated typist wrote 2,750 test clauses one word at a time and tapped a prediction whenever
  one started the rest of the clause. With 4 to 7 shown items, single characters saved 17.5% of
  the key presses. On the dev clauses, whole words of the dictionary saved less, and the
  dictionary's most frequent words without the model saved 4.3%.
- The C scorer has a new entry point for the next-character numbers of the Chinese model.

## Build 77

Commit `ff48210`, uploaded 2026-11-30 01:43 UTC.

**What you notice**

- In Chinese mode, a Chinese language model picks the first Pinyin candidate. The model reads
  the text before the letters and chooses among the typing engine's 8 best readings of all the
  letters.
- The candidates show at once in the engine's order. When the model picks another reading, the
  row shows again a moment later, with the model's reading first and the engine's reading second.
- The keyboard keeps one language model in memory. A switch to Chinese frees the English model
  and loads the Chinese one, and a switch to English does the reverse.
- The language model test (`duo:lm`) has lines for the Chinese model: its load time, the
  memory before and after the load, and the time of each request.

**Behind it**

- The model is Wenzhong2.0-GPT2-110M (Apache-2.0) with a full fine-tune for this task, option B
  of [zh-lm-benchmark.md](zh-lm-benchmark.md). On the 21,040 test cases of the benchmark, the
  first candidate is the intended text in 58.6% of cases with the model, against 51.0% with the
  engine alone.
- The rule is c = engine score + 0.5 × model log probability. The model's reading leads when its
  c is higher than the c of the engine's first reading.
- The model reads one id per character of its vocabulary. The keyboard cuts the text as the
  benchmark did, and the C scorer has a new entry point for token ids. On 1,053 benchmark
  requests the scorer gives the benchmark's numbers within 0.000005, and the same choice in all.
- The model file is 80.5 MB. It runs on the GPU, like the English model.

## Build 76

Commit `ece47f2`, uploaded 2026-11-23 09:33 UTC.

**What you notice**

- The top row has a Backward key, right of the typing speed. One press takes your last action
  back: the last typed word, the last deletes, a correction, a tapped word or emoji, a picked
  Chinese candidate, a paste, or a key that replaced all the text after Select All.
- A Redo key shows right of the Backward key after you used the Backward key. One press makes
  the action again. The Redo key hides when the list of actions to make again is empty.
- New typing or a delete empties that list, so the Redo key hides again.
- The Backward key takes a correction back and keeps the space: "the " becomes "teh " again.
- In Chinese mode, the Backward key after a picked candidate brings the Pinyin letters and
  their candidates back.
- Select All of the open phone has the width of Cut, Copy and Paste.
- The symbol of the Backward key is gray while the keyboard has no action to take back.
- A move of the cursor, a change of the text by the app, and another text field end the list
  of actions. The Backward key then shows "Nothing to undo" on the space bar.
- On the closed phone, the prediction strip is 0.75 key units narrower: 5.25 of 10, before 6.

**Behind it**

- iOS gives a keyboard no call for the undo of the app, so the keyboard keeps its own steps
  ([edit-history.md](edit-history.md)). The keyboard edits the field only when the text before
  the cursor still ends with the text that the step takes out.
- The typed characters of one word are one step, with the spaces and marks after the word.
  The deletes in a row are one step.
- While the Redo key is hidden, the prediction strip has the width of the Redo key too. On the
  open phone the strip keeps its 8.9 key units, and has 8.13 while the Redo key shows.
- The layout check has two new rules: the order of the typing speed, the Backward key, the
  Redo key and the strip, and one width for the small keys of the top row.

## Build 75

Commit `a8f8a02`, uploaded 2026-11-22 07:53 UTC.

**What you notice**

- The Duo Keyboard app has a page "What's new". The button is below "Open Settings".
- The page lists what changed in each build, the newest build first, and marks the build that
  is installed.

**Behind it**

- The page shows the file `docs/changelog.md`, which now ships in the app.
- An entry is written before its build from now on, so each build shows its own entry.

## Build 74

Commit `cba11ef`, uploaded 2026-11-20 18:43 UTC.

**What you notice**

- Shift and caps lock work in Chinese mode. A Pinyin letter typed with one of them shows as
  a capital in the field.
- The candidates stay the same: "NiHao" still offers 你好.
- The return key and the newline key leave the letters with their capitals, as "NiHao".

**Behind it**

- The keyboard kept every Pinyin letter in lower case. The letters now keep their case, and
  the typing engine reads them without their capitals.

## Build 73

Commit `f043a6b`, uploaded 2026-11-20 17:23 UTC.

**What you notice**

- The Pinyin letters that you type show in the text field, underlined, while you type them.
  A picked candidate takes their place. The return key and the newline key leave them as
  plain letters.
- A candidate that covers the first letters only leaves the other letters in the field,
  underlined, for the next pick.
- A tap at another place of the field ends the word. The letters stay as plain text.
- Chinese knows about 30,000 more names of singers, actors and athletes. "yaoxiaotang" gives
  姚晓棠, and "gaorui" gives 高睿 as the second candidate, after 高锐.
- Letters right after an emoji, without a space, are a word of their own. They get their
  predicted words, their emoji and their correction, as the letters after a space do.

**Behind it**

- The letters are marked text, the system's way to show text that a keyboard still composes.
  The keyboards azooKey and Hamster show their letters the same way.
- An app whose field does not take marked text can show the letters in another way. No such
  app is known yet, and no app has been tried.
- The names come from Wikidata: the people with an article in the Chinese Wikipedia and an
  occupation such as singer, actor or athlete, 40,064 names of 2 to 4 Chinese characters
  ([pinyin-modern-words.md](pinyin-modern-words.md)). A name that sounds like a more likely
  word follows that word.
- A word that you ask for goes into `scripts/pinyin-dictionary/requested-words.tsv` and then
  into the lexicon.
- The lexicon file is 92 MB. GitHub refuses a file of 100 MB, so the room for more words is
  small.

## Build 72

Commit `c20cb62`, uploaded 2026-11-20 12:37 UTC.

**What you notice**

- Chinese offers many more names and terms of the last years. "xianyanbao" gives 显眼包,
  "dongyuhui" gives 董宇辉, and "tangping" gives 躺平 before 烫平.
- First letters reach new words: "tlp" gives 特朗普.
- Many more words show an emoji: 4,868 English words and 3,169 Chinese words, where 328 and
  264 did. A word still shows two emoji at the most, so the strip keeps its words.
- New emoji up to Emoji 17 show, such as 🫡 for "salute" and 🧋 for 奶茶.
- "don;t" becomes "don't" at the space. The same holds for every contraction typed with the
  semicolon key in place of the apostrophe key beside it, as "it;s", "I;m" and "isn;t".
- A semicolon that you type on purpose stays, with or without a space after it.

**Behind it**

- The Chinese lexicon holds 469,402 more words, from the Wanxiang word lists, and gives
  21,482 words a higher probability ([pinyin-modern-words.md](pinyin-modern-words.md)). Of
  497 names and terms from 2015 to 2025, the engine offers 468, where it offered 376. 29 are
  still not offered, such as 班味 and 国补.
- The lexicon file is 90 MB, where it was 50 MB. On the PC the Chinese engine takes 22 ms per
  case, where it took 18 ms.
- The emoji come from the Unicode annotations of each emoji, with pinned choices and deny
  lists ([emoji-suggestions.md](emoji-suggestions.md)). By word counts of English text, about
  15% of typed words now show an emoji, where 3% did.
- The semicolon key ends a word, so the keyboard never saw "don;t" as one word, and the
  proofreader fixed it later. The keyboard now reads the letters around a semicolon as one
  word, and the engine reads the semicolon as the apostrophe
  (`scripts/semicolon-slip-check/README.md`). With the language model step, 1,195 of 1,224
  such slips of the test half come out right.
- The engine reads a semicolon between letters only as the apostrophe. "he;lo" does not
  become "hello".

## Build 71

Commit `90eacd8`, uploaded 2026-11-20 09:28 UTC.

**What you notice**

- "thst" and "whst" become "that" and "what" also when you go on typing. Build 70 fixed the
  word at the space, and it sometimes put "thst" back at the space after the next word.
- More words with "s" typed for "a" get their correction, such as "ssid" for "said" and "ssme"
  for "same".
- A correctly typed word that the keyboard does not know is changed a little more often. A
  delete right after the change brings the word back, and the keyboard then keeps it.

**Behind it**

- The typing engine read "thst" as "that" before. The language model reads the typed letters,
  and it rated the typed text too high. The typed text replaced the correction at a lead of 4.
- Typed text with a word outside the lexicon now needs a lead of 12 to replace a correction.
  Typed text of known words still needs a lead of 4.
- A measurement on the PC chose the lead 12 (`scripts/a-slip-check/README.md`). All 22 test
  sentences are right, where 18 were right. Of 1,134 words with "s" for "a", 1,021 are right,
  where 966 were right. Of 973 clean dev cases, 953 are right, where 957 were right.
- The engine alone gets 1,048 of the 1,134 words right, so the model step still breaks some.

## Build 70

Commit `0f9fcf3`, uploaded 2026-11-20 04:47 UTC.

**What you notice**

- The candidate row of Chinese no longer shows the typed Pinyin letters at its left end. The
  candidates start at the left end, so the row holds more of them. The return key and the
  newline key still type the letters as they are.
- Whole syllables with the start of one more syllable offer the words that complete them.
  "mingt" offers 明天 and 命题 first, and the space bar types 明天.
- In a longer run of letters, such a word shows at the end of the second candidate. The first
  candidate still leaves the last letters for the next word.

**Behind it**

- The words come from the Pinyin dictionary, with the most frequent word first. The text
  before the cursor does not change their order.
- A pick of such a word is remembered under the typed letters. After a pick of 命题 for
  "mingt", the same letters give 命题 first.
- No place of the keyboard shows the typed Pinyin letters now. The candidates are the only
  sign of them.
- Letters that end in a whole syllable get no completed word. "mingti" gives 命题 first and
  does not offer 明天.

## Build 69

Commit `8e04041`, uploaded 2026-11-18 18:27 UTC.

**What you notice**

- The newline key shows the same symbol as a return key that types a line break. In a field
  without an action the two keys do the same, so they look the same.
- In a field with an action, the return key shows the action, and the newline key keeps the
  symbol of the line break.

## Build 68

Commit `5031aad`, uploaded 2026-11-18 17:25 UTC.

**What you notice**

- The open phone's layout has the return key in the lower right corner, with the width of two
  letter keys. The return key shows the field's action, such as send or search.
- A newline key has the return key's former place, at the right end of the row of "a" to "l"
  and of the fourth row of the symbol layers. The newline key always types a line break and
  never does the field's action.
- Select All of the open phone is twice as wide. The typing speed beside it has the width of
  Cut, so the number sits close to Select All.
- The closed phone's layout is unchanged.

**Behind it**

- In a field without an action, the newline key types "\n". In a field with an action, the key
  types the Unicode character LINE SEPARATOR (U+2028), because such a field reads "\n" as the
  request for its action.
- No test on the phone has shown yet how each app shows and sends the line separator.
- With Pinyin letters waiting, the newline key puts the letters in the text and adds no line
  break, as the return key does.
- The layout check has a new rule: every layer of the wide layout has exactly one newline key.

## Build 67

Commit `ade3caa`, uploaded 2026-11-18 09:57 UTC.

**What you notice**

- The open phone's layout has no arrow keys. A held space bar still moves the cursor left and
  right. No key moves the cursor up or down.
- Comma, period and slash of the letters are as wide as a letter key. The shift key at the
  right is wider.
- The space bar of the bottom row is longer: 7.2 key units in place of 6.5 in the letters, and
  8.3 in place of 7.6 in the symbol layers.
- The lower right corner is empty, with room for two keys of the width of a letter key. A touch
  there does nothing.
- In the symbol layers, the forward delete key is twice as wide.
- The typing speed is steadier. A tap on a predicted word after a pause no longer shows a
  number that is too high, and a delete of older text no longer holds the number at 0.

**Behind it**

- The typing speed counts one change per action: the characters that went in less those that
  came out. A tapped word counts with all its characters. The proofreader's fix counts only
  with the characters that it adds.
- A delete takes the latest counted characters out of the count. A delete of text from before
  the last 10 seconds changes nothing.
- The first action of a run of typing starts the clock and counts no character.
- Pinyin letters keep a run going, although they wait outside the text.
- The lines of a test's report, as after "duo:lm", do not count.
- The closed phone's layout is unchanged. It never had arrow keys.

## Build 66

Commit `6ec01c3`, uploaded 2026-11-18 09:29 UTC.

**What you notice**

- Select All is a small key with an icon: three lines of text in a dashed frame. The key has
  the width of Cut, Copy and Paste.
- The room that became free shows your typing speed: a number with "WPM" below it. After a few
  seconds of typing at 5 characters per second, the number is 60.
- The number counts what goes into the text. A tapped predicted word counts with all its
  characters, a delete takes one character out, and pasted text does not count.
- The number stays while you pause. A dash shows before the first number.

**Behind it**

- One word is 5 characters. The speed covers the last 10 seconds of a run of typing, and a
  pause of more than 3 seconds ends a run. A run gives a number once it is 2 seconds long.
- The image model gpt-image made four candidates for the icon. `scripts/select-all-icon` holds
  the prompts, the chosen candidate and a sheet of all four.
- A touch on the typing speed presses no key, so a finger that misses Select All does not
  select all the text.
- Chinese text gives a low number, because the speed counts characters.

## Build 65

Commit `25eb14b`, uploaded 2026-11-18 08:41 UTC.

**What you notice**

- The predicted words of the strip come in a new order. The order mixes two values of each
  word: the language model's value at a share of 0.7, and the typing engine's value at a share
  of 0.3. Build 64 used the model's value alone.
- A predicted word takes the capitals that you typed. After "I use py" the strip shows
  "python". Build 64 showed "Python", because the model picked the form. A word of the work
  area keeps its preferred capitals, as "PyTorch".

**Behind it**

- The benchmark of the predicted words chose these two settings
  ([prediction-strip-benchmark-results.md](prediction-strip-benchmark-results.md)). The numbers
  below are saved key presses with 4 to 7 shown words, the counts of the open phone, on the dev
  halves of the benchmark.

  | Word order | Saved key presses |
  | --- | --- |
  | Engine alone (build 62) | 47.4% |
  | Model alone, model's form (builds 63 and 64) | 54.2% |
  | Model and engine mixed, typed capitals (build 65) | 56.7% |

  The more of the engine's value the mix holds, up to the share 0.3, the more key presses the
  strip saves. The benchmark's exact choice gives 57.0% on the dev halves and on the test
  halves. Build 65 is 0.25 points below it, because two details of the choice need changes of
  the engine.
- The benchmark's scripts and result files are in `scripts/prediction-strip/benchmark/`.

## Build 64

Commit `aa19e0e`, uploaded 2026-11-18 07:57 UTC.

**What you notice**

- The Chinese candidates and the proofreader's fix of a sentence show in the place of the
  prediction strip, between Select All and Cut. Before, they covered the whole top row.
- Select All, Cut, Copy and Paste stay in view and react while the candidates show.
- A finger on a predicted word, an emoji or a candidate starts the ripple of a key press at the
  finger's place.

**Behind it**

- The keyboard's process has one language model for all its view controllers. On 2026-11-17
  iOS stopped the keyboard at its memory limit of about 177 MB. The likely cause is one model
  per view controller, and no measurement has confirmed it.
- The report of "duo:lm" has a new line "memory now". The line gives the footprint, the count
  of loaded models and the count of keyboards alive in the process.

## Build 63

Commit `3e72dea`, uploaded 2026-11-18 07:24 UTC.

**What you notice**

- The language model orders the predicted words of the strip. After each space the strip
  shows the engine's order for a moment, and then the model's order takes its place.
- The first word of a field keeps the engine's order.
- On an iPad, Select All starts at the left edge of the keyboard.

**Behind it**

- The keyboard asks the model once per word for the log probability of every token. The new
  file `Shared/word-table-smollm2.bin` maps each word form to its first token.
- A unit test loads the real model in the simulator and orders words with it.

## Build 62

Commit `a8907a2`, uploaded 2026-11-18 05:25 UTC.

**What you notice**

- The top row has a prediction strip between Select All and Cut. The strip shows the emoji of
  the word before the cursor, and then up to 20 predicted words from the typing engine.
- A tap on a predicted word puts the word in place of the typed letters and adds a space. One
  delete brings the typed letters back. Taps chain from one predicted word to the next.
- The Home key and the End key left the top row. Cut, Copy and Paste are small keys at the
  right.
