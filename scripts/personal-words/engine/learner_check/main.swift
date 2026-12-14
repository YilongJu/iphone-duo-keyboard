// Runs Shared/PersonalLearner.swift with the real C engine and the shipped lexicons in WSL, with the
// steps of PersonalLearnerTests in Tests/PersonalLearnerTests.swift, and times the table work on a
// full store. XCTest of the app runs on CI only, so this checks the learner where it can run here.
import Foundation

var failures = 0
func expect(_ passed: Bool, _ name: String, _ detail: @autoclosure () -> String = "") {
    print("\(passed ? "PASS" : "FAIL")  \(name)\(passed ? "" : ": \(detail())")")
    if !passed { failures += 1 }
}

func temporaryFolder() -> URL {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("personal-learner-\(UUID().uuidString)")
    try! FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    return folder
}

func milliseconds(_ body: () -> Void) -> Double {
    let start = Date()
    body()
    return Date().timeIntervalSince(start) * 1000
}

let pinyinLexicon = TypingLexicon(resource: "lexicon-pinyin", fullCheck: false)
let englishLexicon = TypingLexicon(resource: "lexicon-english", fullCheck: false)
let settings = PersonalLearningSettings.keyboard

// Chinese: the cover of committed letters gives the store keys.
do {
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let words = PersonalLearner.chineseWords(letters: "woshixuesheng", text: "\u{6211}\u{662F}\u{5B66}\u{751F}", engine: engine)
    expect(words?.map(\.key.description) == ["zh:wo:\u{6211}", "zh:shi:\u{662F}", "zh:xuesheng:\u{5B66}\u{751F}"],
           "segment gives the keys", "\(String(describing: words?.map(\.key.description)))")
    expect(PersonalLearner.chineseWords(letters: "shoujj", text: "\u{624B}\u{673A}", engine: engine) == nil,
           "letters with a slip give no keys")
    expect(PersonalLearner.letters(of: "xi an") == "xian" && PersonalLearner.letters(of: "Xi'an") == "xian", "letters of a spelling")
}

// Chinese: picks of a word that is not the first candidate raise it, and the keyboard's first candidate follows.
do {
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let learner = PersonalLearner(settings: settings, folder: temporaryFolder())
    learner.attachChinese(engine)
    expect(engine.personalTable == nil, "an empty store sets no table")
    let before = engine.candidates(for: "shi", limit: 12)
    let target = before[3].text
    let number = engine.wordNumber(spelling: "shi", text: target)!
    for _ in 0..<4 {
        learner.learnChineseUnit(picks: [("shi", target)], first: before[0].text)
    }
    let pendingBeforeSettle = learner.chinese?.pending != nil
    learner.settleAndSave()
    let store = learner.chinese!.store
    let key = PersonalWordKey.chinese(letters: "shi", text: target)
    expect(pendingBeforeSettle && store.wordEntry(key)?.uses == 4, "four picks count", "\(String(describing: store.wordEntry(key)))")
    // A one-character word is a short word under minChars 2: the store's value times shortScale.
    let decayed = store.wordEntry(key)!.decayedCount
    let full = min(settings.chinese.store.gamma * log1p(decayed / settings.chinese.store.kappa), settings.chinese.store.cap)
    expect(decayed > 3.99 && abs((learner.chinese!.builder.wordValues[number] ?? 0) - full * settings.chinese.table.shortScale) < 1e-12,
           "short word value", "\(String(describing: learner.chinese!.builder.wordValues[number])) and \(full)")
    let after = engine.candidates(for: "shi", limit: 12)
    let rankBefore = before.firstIndex { $0.text == target }!
    let rankAfter = after.firstIndex { $0.text == target }!
    expect(rankAfter <= rankBefore && (after.first { $0.text == target }?.personal ?? 0) > 0,
           "the picked word rises", "rank \(rankBefore) -> \(rankAfter)")
    print("      \(target): rank \(rankBefore) -> \(rankAfter), personal \(after.first { $0.text == target }!.personal)")

    // A two-character word gets the full value.
    let nihao = "\u{4F60}\u{597D}"
    learner.learnChineseUnit(picks: [("nihao", nihao)], first: nihao)
    learner.learnChineseUnit(picks: [("ni hao", nihao)], first: nihao)
    learner.settleAndSave()
    let nihaoNumber = engine.wordNumber(spelling: "nihao", text: nihao)!
    let nihaoCount = learner.chinese!.store.wordEntry(.chinese(letters: "nihao", text: nihao))!.decayedCount
    expect(abs(nihaoCount - 2 * settings.chinese.store.defaultIncrement) < 1e-3
           && abs((learner.chinese!.builder.wordValues[nihaoNumber] ?? 0)
                  - settings.chinese.store.gamma * log1p(nihaoCount / settings.chinese.store.kappa)) < 1e-12,
           "first-candidate commits count defaultIncrement", "count \(nihaoCount)")
    // The pair of the last unit and the next unit's first word counts, across units.
    let pairKey = PersonalWordKey.chinese(letters: "nihao", text: nihao)
    expect(learner.chinese!.store.pairEntry(previous: pairKey, word: pairKey)?.uses == 1, "pairs across units")

    // The files come back with the same counts.
    learner.chinese!.builder.rebuild()
    let reloaded = PersonalLearner(settings: settings, folder: learner.folder)
    reloaded.attachChinese(PinyinTypingEngine(lexicon: pinyinLexicon))
    expect(reloaded.chinese!.store.wordEntry(key) == store.wordEntry(key)
           && reloaded.chinese!.builder.wordValues == learner.chinese!.builder.wordValues, "the store comes back from its file")
}

// Chinese: a take-back of the unit's text cancels it, and a mark clears the previous word.
do {
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let learner = PersonalLearner(settings: settings, folder: temporaryFolder())
    learner.attachChinese(engine)
    let women = "\u{6211}\u{4EEC}"
    learner.learnChineseUnit(picks: [("women", women)], first: women)
    // The Backward key deletes the last character of the unit's text, which cancels the unit.
    learner.locateWaitingUnit(textBeforeCursor: women)
    learner.noteDeleted(cancels: true)
    learner.settleAndSave()
    expect(learner.chinese!.store.wordEntryCount == 0, "a take-back cancels the unit")
    learner.learnChineseUnit(picks: [("women", women)], first: women)
    learner.breakChineseChain()
    learner.learnChineseUnit(picks: [("women", women)], first: women)
    learner.settleAndSave()
    expect(learner.chinese!.store.pairEntryCount == 0, "a sentence end leaves no pair")
    expect(learner.chineseWordBefore(picks: []) == typingEngineNoWord, "reads from the sentence start while the setting is off")
}

// English: typed, corrected, picked and taken back.
do {
    let engine = EnglishTypingEngine(lexicon: englishLexicon)
    let learner = PersonalLearner(settings: settings, folder: temporaryFolder())
    learner.attachEnglish(engine)
    for _ in 0..<3 {
        learner.learnEnglishWords(typed: ["hello"], shown: ["hello"], final: ["hello"], previousWord: "", rereadsWaitingWord: false)
        learner.learnEnglishWords(typed: ["wrold"], shown: ["wrold"], final: ["world"], previousWord: "hello", rereadsWaitingWord: false)
    }
    learner.learnEnglishPick("tomorrow", previousWord: "world", replacesWaitingWord: false)
    learner.settleAndSave()
    let store = learner.english!.store
    let s = settings.english.store
    expect(store.wordEntry(.english("hello"))?.decayedCount ?? 0 > 0 && store.wordEntry(.english("hello"))?.uses == 3,
           "typed words count")
    expect(store.pairEntry(previous: .english("hello"), word: .english("world"))?.uses == 3, "pairs with the word before")
    expect(store.wordEntry(.english("tomorrow"))?.uses == 1, "a strip pick counts")
    let hello = engine.wordNumber(word: "hello", text: nil)!
    expect(engine.personalTable != nil && (learner.english!.builder.wordValues[hello] ?? 0) > 0, "the engine gets the table")
    let reading = engine.readings(previousWord: "", typed: "hello", limit: 8)?.first { $0.asTyped }
    expect((reading?.personal ?? 0) > 0, "readings carry the personal part", "\(String(describing: reading))")

    // A take-back of a correction counts the typed word as a pick in place of the correction.
    learner.learnEnglishWords(typed: ["teh"], shown: ["teh"], final: ["the"], previousWord: "", rereadsWaitingWord: false)
    // The field shows "the " when the take-back starts, and the take-back removes those 4 characters.
    learner.locateWaitingUnit(textBeforeCursor: "the ")
        learner.takeBackEnglish(typed: ["teh"], removing: 4)
    learner.settleAndSave()
    let teh = store.wordEntry(.english("teh"))
    expect(store.wordEntry(.english("the")) == nil && teh?.uses == 1 && abs((teh?.decayedCount ?? 0) - s.pickIncrement) < 1e-3,
           "a take-back counts the typed word", "\(String(describing: teh))")

    // Two words read together: the new reading takes the place of the waiting first word.
    learner.learnEnglishWords(typed: ["th"], shown: ["th"], final: ["th"], previousWord: "", rereadsWaitingWord: false)
    learner.learnEnglishWords(typed: ["th", "e"], shown: ["th", "e"], final: ["the"], previousWord: "", rereadsWaitingWord: false)
    learner.settleAndSave()
    expect(store.wordEntry(.english("th")) == nil && store.wordEntry(.english("the"))?.uses == 1, "a two-word reading replaces the word")

    // A work area change gives new numbers, and the learner sets the table again.
    let supplement = TypingLexicon(resource: "supplement-ai-software", fullCheck: false)
    engine.setSupplement(supplement)
    expect(engine.personalTable == nil, "the supplement takes the table off")
    learner.englishWordNumbersChanged()
    expect(engine.personalTable != nil, "the learner sets the table again")
}

// The place of the waiting unit in the field: the keyboard calls locateWaitingUnit at the end of
// each action, noteInserted and noteDeleted for each edit, and cancels only on the delete key and
// the Backward key. Each block below plays the calls of one sequence of keys.
func englishLearner() -> (PersonalLearner, PersonalWords) {
    let learner = PersonalLearner(settings: settings, folder: temporaryFolder())
    learner.attachEnglish(EnglishTypingEngine(lexicon: englishLexicon))
    return (learner, learner.english!.store)
}
func typedWord(_ learner: PersonalLearner, _ word: String, previous: String = "", rereads: Bool = false) {
    learner.learnEnglishWords(typed: [word], shown: [word], final: [word], previousWord: previous, rereadsWaitingWord: rereads)
}
func deletes(_ learner: PersonalLearner, _ count: Int, cancels: Bool) {
    for _ in 0..<count { learner.noteDeleted(cancels: cancels) }
}

// "photo ", then "o", then Backward takes the "o" back: the count of "photo" stays.
do {
    let (learner, store) = englishLearner()
    typedWord(learner, "photo")
    learner.locateWaitingUnit(textBeforeCursor: "photo ")
    learner.noteInserted(1)
    learner.locateWaitingUnit(textBeforeCursor: "photo o")
    deletes(learner, 1, cancels: true)
    learner.settleAndSave()
    expect(store.wordEntry(.english("photo"))?.uses == 1, "a take-back of a later letter keeps the waiting word")
}

// "hello world " read together, then Backward takes "world " back: "world" goes, "hello" counts.
do {
    let (learner, store) = englishLearner()
    typedWord(learner, "hello")
    learner.locateWaitingUnit(textBeforeCursor: "hello ")
    learner.noteInserted(5)
    learner.learnEnglishWords(typed: ["hello", "world"], shown: ["hello", "world"], final: ["hello", "world"],
                              previousWord: "", rereadsWaitingWord: false)
    learner.noteInserted(1)
    learner.locateWaitingUnit(textBeforeCursor: "hello world ")
    expect(learner.charactersAfterWaitingUnit == 1, "the place of a two-word unit")
    deletes(learner, 6, cancels: true)
    expect(learner.waitingUnit?.words == [.english("hello")] && learner.charactersAfterWaitingUnit == 1,
           "the word before waits again", "\(String(describing: learner.waitingUnit)) \(String(describing: learner.charactersAfterWaitingUnit))")
    learner.settleAndSave()
    expect(store.wordEntry(.english("hello"))?.uses == 1 && store.wordEntry(.english("world")) == nil
           && store.pairEntryCount == 0, "a take-back of the second of two words read together")
}

// "hello wor", a tap on "world" in the strip, then Backward takes "ld " back.
do {
    let (learner, store) = englishLearner()
    typedWord(learner, "hello")
    learner.locateWaitingUnit(textBeforeCursor: "hello ")
    learner.noteInserted(3)
    deletes(learner, 3, cancels: false)
    learner.noteInserted(6)
    learner.learnEnglishPick("world", previousWord: "hello", replacesWaitingWord: false)
    learner.locateWaitingUnit(textBeforeCursor: "hello world ")
    deletes(learner, 3, cancels: true)
    learner.settleAndSave()
    expect(store.wordEntry(.english("world")) == nil && store.wordEntry(.english("hello"))?.uses == 1,
           "a take-back of a word completed from the strip")
}

// "teh " becomes "the ", a tap on "cat", then Backward twice: "the" settled already, so "teh" does not count.
do {
    let (learner, store) = englishLearner()
    learner.learnEnglishWords(typed: ["teh"], shown: ["teh"], final: ["the"], previousWord: "", rereadsWaitingWord: false)
    learner.locateWaitingUnit(textBeforeCursor: "the ")
    learner.learnEnglishPick("cat", previousWord: "the", replacesWaitingWord: false)
    learner.locateWaitingUnit(textBeforeCursor: "the cat ")
    deletes(learner, 4, cancels: true)
    learner.takeBackEnglish(typed: ["teh"], removing: 3)
    learner.settleAndSave()
    expect(store.wordEntry(.english("teh")) == nil && store.wordEntry(.english("cat")) == nil
           && store.wordEntry(.english("the"))?.uses == 1, "a take-back of a settled correction counts nothing twice")
}

// "form ", five deletes, "from ": only "from" counts.
do {
    let (learner, store) = englishLearner()
    typedWord(learner, "form")
    learner.locateWaitingUnit(textBeforeCursor: "form ")
    deletes(learner, 5, cancels: true)
    learner.noteInserted(4)
    typedWord(learner, "from")
    learner.locateWaitingUnit(textBeforeCursor: "from ")
    learner.settleAndSave()
    expect(store.wordEntry(.english("form")) == nil && store.wordEntry(.english("from"))?.uses == 1,
           "the delete key cancels the waiting word")
}

// "hello ", a delete of the space, and the space again: "hello" counts once.
do {
    let (learner, store) = englishLearner()
    typedWord(learner, "hello")
    learner.locateWaitingUnit(textBeforeCursor: "hello ")
    deletes(learner, 1, cancels: true)
    let rereads = learner.waitingEnglishUnitEndsAtTheCursor
    typedWord(learner, "hello", rereads: rereads)
    learner.locateWaitingUnit(textBeforeCursor: "hello ")
    learner.settleAndSave()
    expect(rereads && store.wordEntry(.english("hello"))?.uses == 1, "a word read again counts once",
           "\(rereads) \(String(describing: store.wordEntry(.english("hello"))))")
}

// "did;t ": the semicolon key commits "did", and the space reads "did;t" as "didn't".
do {
    let (learner, store) = englishLearner()
    typedWord(learner, "did")
    learner.locateWaitingUnit(textBeforeCursor: "did;")
    learner.noteInserted(1)
    learner.learnEnglishWords(typed: ["didn;t"], shown: ["did;t"], final: ["didn't"], previousWord: "", rereadsWaitingWord: false)
    learner.locateWaitingUnit(textBeforeCursor: "didn't ")
    learner.settleAndSave()
    expect(store.wordEntry(.english("did")) == nil && store.wordEntry(.english("didn't"))?.uses == 1,
           "a word with a semicolon counts once")
}

// "teh " becomes "the ", Backward, then Redo: the correction counts as before.
do {
    let (learner, store) = englishLearner()
    learner.learnEnglishWords(typed: ["teh"], shown: ["teh"], final: ["the"], previousWord: "", rereadsWaitingWord: false)
    learner.locateWaitingUnit(textBeforeCursor: "the ")
    let before = learner.waitingState
    learner.takeBackEnglish(typed: ["teh"], removing: 3)
    deletes(learner, 3, cancels: false)
    learner.noteInserted(3)
    learner.locateWaitingUnit(textBeforeCursor: "teh ")
    expect(learner.waitingUnit?.words == [.english("teh")], "the take-back waits as a pick")
    deletes(learner, 3, cancels: false)
    learner.noteInserted(3)
    learner.restore(before)
    learner.locateWaitingUnit(textBeforeCursor: "the ")
    expect(learner.charactersAfterWaitingUnit == 1, "the unit of the Redo key has its place")
    learner.settleAndSave()
    expect(store.wordEntry(.english("teh")) == nil
           && abs((store.wordEntry(.english("the"))?.decayedCount ?? 0) - settings.english.store.correctedIncrement) < 1e-3,
           "Redo brings back the correction's count")
}

// A Chinese unit: the delete key into its text cancels it, a delete after a later character does not.
do {
    let learner = PersonalLearner(settings: settings, folder: temporaryFolder())
    learner.attachChinese(PinyinTypingEngine(lexicon: pinyinLexicon))
    let women = "\u{6211}\u{4EEC}"
    learner.learnChineseUnit(picks: [("women", women)], first: women)
    learner.locateWaitingUnit(textBeforeCursor: women)
    learner.noteInserted(1)
    deletes(learner, 1, cancels: true)
    expect(learner.waitingUnit != nil, "a delete of a later mark keeps the unit")
    deletes(learner, 1, cancels: true)
    learner.settleAndSave()
    expect(learner.chinese!.store.wordEntryCount == 0 && learner.chinesePrevious == nil, "a delete into the text cancels the unit")
}

// An engine with the same lexicon files keeps the numbers; a supplement gives new numbers.
do {
    let first = EnglishTypingEngine(lexicon: englishLexicon)
    let second = EnglishTypingEngine(lexicon: TypingLexicon(resource: "lexicon-english", fullCheck: false))
    let learner = PersonalLearner(settings: settings, folder: temporaryFolder())
    learner.attachEnglish(first)
    for _ in 0..<3 { typedWord(learner, "hello") }
    learner.settleAndSave()
    let values = learner.english!.builder.wordValues
    learner.attachEnglish(second)
    expect(first.numbering == second.numbering && second.personalTable != nil
           && learner.english!.builder.wordValues == values, "a new engine of the same files gets the table")
    second.setSupplement(TypingLexicon(resource: "supplement-ai-software", fullCheck: false))
    expect(second.numbering != first.numbering, "a supplement changes the numbering", second.numbering)
    learner.englishWordNumbersChanged()
    expect(second.personalTable != nil, "the table comes back after the supplement")
}

// A store loads only when its language is attached, and in the background when the keyboard asks.
do {
    let folder = temporaryFolder()
    try! Data("broken".utf8).write(to: folder.appendingPathComponent(PersonalLearner.chineseFileName))
    let learner = PersonalLearner(settings: settings, folder: folder)
    learner.worksInBackground = true
    learner.attachEnglish(EnglishTypingEngine(lexicon: englishLexicon))
    let waitsAtFirst = learner.english == nil
    let deadline = Date().addingTimeInterval(20)
    while learner.english == nil && Date() < deadline { RunLoop.main.run(until: Date().addingTimeInterval(0.01)) }
    expect(waitsAtFirst && learner.english != nil, "the English file loads in the background, and the broken Chinese file waits")
    typedWord(learner, "hello")
    learner.settleAndSave()
    learner.waitForSaves()
    expect(FileManager.default.fileExists(atPath: folder.appendingPathComponent(PersonalLearner.englishFileName).path),
           "the background save writes the file")
}

// The fix counts file.
do {
    let folder = temporaryFolder()
    let url = folder.appendingPathComponent("fixes.plist")
    let fixes = [PersonalWordKey.chinese(letters: "shi", text: "\u{4E8B}").serialized: 3]
    try! PersonalLearner.saveFixes(fixes, to: url)
    expect((try? PersonalLearner.loadFixes(url)) == fixes, "fix counts come back")
    try! Data("broken".utf8).write(to: url)
    var threw = false
    do { _ = try PersonalLearner.loadFixes(url) } catch { threw = "\(error)".contains("is broken") }
    expect(threw, "a broken fix file throws")
}

// Timing of the table work on a full store (capacity 20000 words, 40000 pairs), with synthetic
// word numbers 0..<20000 of the Pinyin lexicon.
do {
    var store = settings.chinese.store
    store.minUses = 1
    let words = PersonalWords(settings: store)
    var keys: [PersonalWordKey] = []
    for index in 0..<20000 { keys.append(.chinese(letters: "a", text: "w\(index)")) }
    var generator = SystemRandomNumberGenerator()
    var fill = 0.0
    fill = milliseconds {
        var previous: PersonalWordKey?
        for step in 0..<60000 {
            let key = step < 20000 ? keys[step] : keys[Int.random(in: 0..<20000, using: &generator)]
            words.commit([key], previous: previous, increment: 1)
            words.settle()
            previous = key
        }
    }
    let numbers = Dictionary(uniqueKeysWithValues: keys.enumerated().map { ($1.serialized, UInt32($0)) })
    var builder: PersonalTableBuilder!
    let rebuild = milliseconds {
        builder = PersonalTableBuilder(store: words, rules: settings.chinese.table, numberOf: { numbers[$0.serialized] },
                                       backgroundLogProbability: { _ in -10 })
    }
    var wordKeys: [PersonalWordKey] = []
    var pairKeys: [(previous: PersonalWordKey, word: PersonalWordKey)] = []
    let listWords = milliseconds { wordKeys = words.wordKeys }
    let listPairs = milliseconds { pairKeys = words.pairKeys }
    let wordValues = milliseconds { for key in wordKeys { _ = words.wordValue(key) { -10 } } }
    let pairValues = milliseconds { for pair in pairKeys { _ = words.pairValue(previous: pair.previous, word: pair.word) } }
    print(String(format: "TIME  parts of a rebuild: word keys %.1f ms, pair keys %.1f ms, word values %.1f ms, pair values %.1f ms",
                 listWords, listPairs, wordValues, pairValues))
    let unit = milliseconds {
        builder.learn([keys[5], keys[6]], previous: keys[4], increments: [1, 1], fixed: [false, false])
    }
    let languageSettings = PersonalLanguageSettings(store: store, table: settings.chinese.table, personalWeight: 0,
                                                    predictionWeight: 0)
    var table: PersonalTable?
    let rebuildAgain = milliseconds { builder.rebuild() }
    var engineTable: (words: [UInt32: Double], pairs: [PersonalWordPair: Double])!
    let snapshot = milliseconds { engineTable = builder.engineTable() }
    let build = milliseconds { table = PersonalLearner.personalTable(engineTable, languageSettings) }
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let apply = milliseconds { engine.setPersonalTable(table) }
    let plain = PinyinTypingEngine(lexicon: pinyinLexicon)
    let withoutTable = milliseconds { for _ in 0..<20 { _ = plain.candidates(for: "woshixuesheng", limit: 52) } } / 20
    let withTable = milliseconds { for _ in 0..<20 { _ = engine.candidates(for: "woshixuesheng", limit: 52) } } / 20
    let fileURL = temporaryFolder().appendingPathComponent("store.plist")
    let saved = try! PersonalWords(settings: store, fileURL: fileURL)
    for key in keys.prefix(20000) { saved.commit([key], previous: nil, increment: 1); saved.settle() }
    var write: (() throws -> Void)!
    let prepare = milliseconds { write = saved.preparedSave() }
    print(String(format: "TIME  preparedSave on the calling thread %.1f ms", prepare))
    let save = milliseconds { try! write() }
    let size = (try! FileManager.default.attributesOfItem(atPath: fileURL.path)[.size] as! NSNumber).intValue
    let load = milliseconds { _ = try! PersonalWords(settings: store, fileURL: fileURL) }
    print(String(format: "TIME  later full rebuild %.1f ms; engineTable %.1f ms", rebuildAgain, snapshot))
    print(String(format: "TIME  fill 60000 commits %.0f ms; %d words %d pairs; first full rebuild %.1f ms; one unit %.3f ms; "
                 + "PersonalTable %.1f ms; setPersonalTable %.1f ms; candidates %.2f ms without and %.2f ms with the table; "
                 + "save %.0f ms (%d bytes); load %.0f ms",
                 fill, builder.wordValues.count, builder.pairValues.count, rebuild, unit, build, apply,
                 withoutTable, withTable, save, size, load))
}

print(failures == 0 ? "all checks passed" : "\(failures) checks failed")
exit(failures == 0 ? 0 : 1)
