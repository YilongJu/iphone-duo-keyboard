import Foundation

/// The personal word counts in the keyboard: one store per language, its file, the table that the
/// typing engine of the language uses, and the commits that teach the store
/// (docs/personal-word-counts-design.md). `KeyboardTextController` reports the commits, and this
/// class turns them into store keys by the rules of the benchmark's simulation
/// (Shared/PersonalLearning.swift).
///
/// Each language has its own store and file, because each benchmark measured a store of one
/// language: a shared store would let English words move the ticks of the Chinese decay, and the
/// reverse. The files stay in the keyboard's own container and out of the phone's backups, so the
/// counts never leave the device.
final class PersonalLearner {
    let settings: PersonalLearningSettings
    let folder: URL

    private let chineseFileURL: URL
    private let englishFileURL: URL
    private let chineseFixesURL: URL
    private let englishFixesURL: URL

    /// Nil until the engine of the language is attached and the language's file is loaded.
    private(set) var chinese: PersonalLanguageLearner?
    private(set) var english: PersonalLanguageLearner?
    private var pinyinEngine: PinyinTypingEngine?
    private var englishEngine: EnglishTypingEngine?
    /// The files that gave the word numbers of each builder (`PinyinTypingEngine.numbering`,
    /// `EnglishTypingEngine.numbering`). An engine with the same value takes the builder's numbers
    /// as they are, so a new keyboard controller does not compute the table again.
    private var chineseNumbering: String?
    private var englishNumbering: String?
    /// True while the file of the language loads.
    private var loadsChinese = false
    private var loadsEnglish = false

    /// The last lexicon word of the last Chinese unit. A mark that ends a sentence, an English word
    /// or plain letters, an emoji, and a commit that does not spell its text clear it, as the
    /// benchmark clears the previous word (scripts/personal-words/bench_zh/README.md, step 5).
    private(set) var chinesePrevious: (key: PersonalWordKey, number: UInt32)?

    /// True loads each file, builds each new personal table and writes the stores on background
    /// queues, so the load of a large store (about 220 ms for a full store in the WSL check), the
    /// sort of a large table (about 20 ms) and its encoding (about 130 ms) do not hold up a key
    /// press or the keyboard's start and end. A language learns nothing until its file is loaded.
    /// False does all of it at once, as the unit tests and the WSL checks need. The keyboard sets
    /// true before it attaches an engine.
    var worksInBackground = false
    /// The writes of both stores, in order.
    private let saveQueue = DispatchQueue(label: "PersonalLearner.save", qos: .utility)
    /// Per language (Chinese 0, English 1): rises with each new table, so a table built in the
    /// background for an older state never reaches the engine.
    private var tableVersions = [0, 0]

    static let chineseFileName = "personal-words-zh.plist"
    static let englishFileName = "personal-words-en.plist"
    static let chineseFixesFileName = "personal-word-fixes-zh.plist"
    static let englishFixesFileName = "personal-word-fixes-en.plist"
    static let fixesFileVersion = 1

    /// The stores live in `folder`, which the call creates when it is missing. Each store loads
    /// when the engine of its language is attached, so a person who types one language never
    /// loads the other. A missing file gives an empty store. A broken file stops the process (the
    /// project's rule: crash early), with the path and the reason in the message.
    init(settings: PersonalLearningSettings, folder: URL) {
        settings.validate()
        self.settings = settings
        self.folder = folder
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        } catch {
            fatalError("the folder of the personal word counts \(folder.path) cannot be made: \(error)")
        }
        chineseFileURL = folder.appendingPathComponent(Self.chineseFileName)
        englishFileURL = folder.appendingPathComponent(Self.englishFileName)
        chineseFixesURL = folder.appendingPathComponent(Self.chineseFixesFileName)
        englishFixesURL = folder.appendingPathComponent(Self.englishFixesFileName)
    }

    /// The folder of the keyboard: Application Support of the process's own container, left out of
    /// the phone's backups.
    static func keyboardFolder() -> URL {
        guard let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else {
            fatalError("this process has no Application Support folder")
        }
        var folder = support.appendingPathComponent("PersonalWords", isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try folder.setResourceValues(values)
        } catch {
            fatalError("the folder of the personal word counts \(folder.path) cannot be made: \(error)")
        }
        return folder
    }

    // MARK: Engines

    /// Uses `engine` for the Chinese words and table. A later engine takes the place of an earlier
    /// one, as when iOS makes a new keyboard controller. The first call loads the Chinese file.
    func attachChinese(_ engine: PinyinTypingEngine) {
        pinyinEngine = engine
        chinesePrevious = nil
        guard let chinese else {
            load(chinese: true)
            return
        }
        let lookups = Self.chineseLookups(engine)
        if chineseNumbering == engine.numbering {
            chinese.builder.replaceLookups(numberOf: lookups.numberOf, backgroundLogProbability: lookups.logProbability)
        } else {
            chinese.builder.renumber(numberOf: lookups.numberOf, backgroundLogProbability: lookups.logProbability)
            chineseNumbering = engine.numbering
        }
        applyChineseTable()
    }

    /// Uses `engine` for the English words and table. A later engine takes the place of an earlier
    /// one. The first call loads the English file.
    func attachEnglish(_ engine: EnglishTypingEngine) {
        englishEngine = engine
        guard let english else {
            load(chinese: false)
            return
        }
        let lookups = Self.englishLookups(engine)
        if englishNumbering == engine.numbering {
            english.builder.replaceLookups(numberOf: lookups.numberOf, backgroundLogProbability: lookups.logProbability)
        } else {
            english.builder.renumber(numberOf: lookups.numberOf, backgroundLogProbability: lookups.logProbability)
            englishNumbering = engine.numbering
        }
        applyEnglishTable()
    }

    /// The English engine changed its supplement, which took its table off and may have changed
    /// the numbers of the supplement's words (`EnglishTypingEngine.setSupplement`).
    func englishWordNumbersChanged() {
        guard let englishEngine else { return }
        attachEnglish(englishEngine)
    }

    private static func chineseLookups(_ engine: PinyinTypingEngine)
        -> (numberOf: (PersonalWordKey) -> UInt32?, logProbability: (UInt32) -> Double) {
        ({ key in
            precondition(key.language == .chinese, "the Chinese store holds the English key \(key)")
            return engine.wordNumber(spelling: key.letters, text: key.text)
        }, { number in
            guard let value = engine.wordLogProbability(number) else {
                preconditionFailure("the Pinyin word number \(number) names no word")
            }
            return Double(value)
        })
    }

    private static func englishLookups(_ engine: EnglishTypingEngine)
        -> (numberOf: (PersonalWordKey) -> UInt32?, logProbability: (UInt32) -> Double) {
        ({ key in
            precondition(key.language == .english, "the English store holds the Chinese key \(key)")
            return engine.wordNumber(word: key.text, text: nil)
        }, { number in
            guard let value = engine.wordLogProbability(number) else {
                preconditionFailure("the English word number \(number) names no word")
            }
            return Double(value)
        })
    }

    /// Loads the store and the fix counts of a language, on a background queue with
    /// `worksInBackground`, and then makes its learner for the engine attached last.
    private func load(chinese isChinese: Bool) {
        if isChinese {
            guard !loadsChinese else { return }
            loadsChinese = true
        } else {
            guard !loadsEnglish else { return }
            loadsEnglish = true
        }
        let storeSettings = isChinese ? settings.chinese.store : settings.english.store
        let fileURL = isChinese ? chineseFileURL : englishFileURL
        let fixesURL = isChinese ? chineseFixesURL : englishFixesURL
        let read: () -> (store: PersonalWords, fixes: [String: Int]) = {
            do {
                return (try PersonalWords(settings: storeSettings, fileURL: fileURL), try Self.loadFixes(fixesURL))
            } catch {
                fatalError("\(error)")
            }
        }
        guard worksInBackground else {
            let loaded = read()
            finishLoading(chinese: isChinese, store: loaded.store, fixes: loaded.fixes)
            return
        }
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let loaded = read()
            DispatchQueue.main.async {
                self?.finishLoading(chinese: isChinese, store: loaded.store, fixes: loaded.fixes)
            }
        }
    }

    private func finishLoading(chinese isChinese: Bool, store: PersonalWords, fixes: [String: Int]) {
        if isChinese {
            loadsChinese = false
            guard let engine = pinyinEngine else { preconditionFailure("the Chinese file loads only for an engine") }
            let lookups = Self.chineseLookups(engine)
            let builder = PersonalTableBuilder(store: store, rules: settings.chinese.table, fixes: fixes,
                                               numberOf: lookups.numberOf, backgroundLogProbability: lookups.logProbability)
            let learner = PersonalLanguageLearner(settings: settings.chinese, builder: builder)
            learner.onSettle = { [unowned self] in self.settled(chinese: true) }
            chinese = learner
            chineseNumbering = engine.numbering
            applyChineseTable()
        } else {
            loadsEnglish = false
            guard let engine = englishEngine else { preconditionFailure("the English file loads only for an engine") }
            let lookups = Self.englishLookups(engine)
            let builder = PersonalTableBuilder(store: store, rules: settings.english.table, fixes: fixes,
                                               numberOf: lookups.numberOf, backgroundLogProbability: lookups.logProbability)
            let learner = PersonalLanguageLearner(settings: settings.english, builder: builder)
            learner.onSettle = { [unowned self] in self.settled(chinese: false) }
            english = learner
            englishNumbering = engine.numbering
            applyEnglishTable()
        }
    }

    private func applyChineseTable() {
        guard let chinese, let pinyinEngine else { return }
        apply(chinese, settings.chinese, slot: 0) { pinyinEngine.setPersonalTable($0) }
    }

    private func applyEnglishTable() {
        guard let english, let englishEngine else { return }
        apply(english, settings.english, slot: 1) { englishEngine.setPersonalTable($0) }
    }

    private func apply(_ learner: PersonalLanguageLearner, _ settings: PersonalLanguageSettings, slot: Int,
                       set: @escaping (PersonalTable?) -> Void) {
        tableVersions[slot] += 1
        let table = learner.builder.engineTable()
        guard worksInBackground else {
            set(Self.personalTable(table, settings))
            return
        }
        let version = tableVersions[slot]
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let built = Self.personalTable(table, settings)
            DispatchQueue.main.async {
                guard let self, self.tableVersions[slot] == version else { return }
                set(built)
            }
        }
    }

    /// The engine's table of a builder's table (`PersonalTableBuilder.engineTable`), or nil for an
    /// empty table, so an empty store gives the results of an engine without a table bit for bit.
    static func personalTable(_ table: (words: [UInt32: Double], pairs: [PersonalWordPair: Double]),
                              _ settings: PersonalLanguageSettings) -> PersonalTable? {
        guard !table.words.isEmpty else { return nil }
        let mode: PersonalTable.Mode = settings.store.mode == .interpolate
            ? .interpolate(lambda: Float(settings.store.lambda), beta: Float(settings.store.beta)) : .additive
        var pairs: [PersonalTable.Pair: Float] = [:]
        for (pair, value) in table.pairs {
            pairs[PersonalTable.Pair(previous: pair.previous, word: pair.word)] = Float(value)
        }
        return PersonalTable(words: table.words.mapValues { Float($0) }, pairs: pairs, mode: mode,
                             predictionWeight: Float(settings.predictionWeight))
    }

    private func settled(chinese isChinese: Bool) {
        if isChinese {
            applyChineseTable()
            if let chinese, chinese.unsavedUnits >= settings.saveEvery { saveChinese() }
        } else {
            applyEnglishTable()
            if let english, english.unsavedUnits >= settings.saveEvery { saveEnglish() }
        }
    }

    // MARK: Chinese commits

    /// A finished unit of Pinyin: the candidates committed since the letters were last empty, in
    /// order, as (spelling, text), and the first candidate that the keyboard showed for all the
    /// letters. The words of the unit come from `duo_pinyin_segment`. A unit whose letters do not
    /// spell its text, as after a slip or a word completed from part of a syllable, teaches
    /// nothing and clears the previous word.
    func learnChineseUnit(picks: [(spelling: String, word: String)], first: String) {
        guard let chinese else { preconditionFailure("attach the Chinese engine before a Chinese commit") }
        precondition(!picks.isEmpty, "a unit needs at least one pick")
        english?.settle()
        guard let words = chineseWords(picks) else {
            chinese.commit(nil)
            chinesePrevious = nil
            return
        }
        let text = picks.map(\.word).joined()
        let keys = words.map(\.key)
        if let plan = ChineseUnitRules.plan(words: keys, first: first, text: text, rules: settings.chineseRules,
                                            store: settings.chinese.store) {
            chinese.commit(.init(words: keys, previous: chinesePrevious?.key, increments: plan.increments,
                                 fixed: plan.fixed, text: text))
        } else {
            chinese.commit(nil)
        }
        chinesePrevious = words.last
    }

    /// The word number that the Pinyin engine reads after, for the letters that wait after `picks`,
    /// the candidates committed so far in the unit: the last lexicon word of the picks, or of the
    /// last unit before any pick. `typingEngineNoWord` while `readsAfterPreviousWord` is false.
    func chineseWordBefore(picks: [(spelling: String, word: String)]) -> UInt32 {
        guard settings.readsAfterPreviousWord else { return typingEngineNoWord }
        if picks.isEmpty { return chinesePrevious?.number ?? typingEngineNoWord }
        return chineseWords(picks)?.last?.number ?? typingEngineNoWord
    }

    /// Clears the previous Chinese word: a mark that ends a sentence, an English word, plain
    /// letters, an emoji or a move to another place came between.
    func breakChineseChain() {
        chinesePrevious = nil
    }

    /// The lexicon words of the picks: the cover of all their letters and text, or, when that
    /// fails, the covers of the picks one by one. Nil when a pick has no cover.
    private func chineseWords(_ picks: [(spelling: String, word: String)]) -> [(key: PersonalWordKey, number: UInt32)]? {
        guard let pinyinEngine else { preconditionFailure("attach the Chinese engine first") }
        let letters = picks.map { Self.letters(of: $0.spelling) }
        if let all = Self.chineseWords(letters: letters.joined(), text: picks.map(\.word).joined(), engine: pinyinEngine) {
            return all
        }
        var words: [(key: PersonalWordKey, number: UInt32)] = []
        for (spelling, pick) in zip(letters, picks) {
            guard let part = Self.chineseWords(letters: spelling, text: pick.word, engine: pinyinEngine) else { return nil }
            words += part
        }
        return words
    }

    /// The letters a to z of a candidate's spelling, without the spaces between syllables and the
    /// apostrophes, in lower case.
    static func letters(of spelling: String) -> String {
        String(spelling.lowercased().filter { $0.isASCII && $0.isLetter })
    }

    /// The lexicon words of committed letters and text (`duo_pinyin_segment`) with their store keys,
    /// or nil when no cover of lexicon words spells the text with exactly these letters.
    static func chineseWords(letters: String, text: String, engine: PinyinTypingEngine)
        -> [(key: PersonalWordKey, number: UInt32)]? {
        guard !letters.isEmpty, !text.isEmpty, letters.allSatisfy({ $0.isASCII && $0.isLowercase && $0.isLetter }),
              let segment = engine.segment(letters: letters, text: text) else { return nil }
        let letterArray = Array(letters)
        let characters = Array(text)
        var words: [(key: PersonalWordKey, number: UInt32)] = []
        var letterStart = 0
        var characterStart = 0
        for word in segment {
            let spelling = String(letterArray[letterStart..<word.end])
            // The segment gives the end of each word in the letters. The length of its text is the
            // one whose word number is the segment's number.
            var length = 0
            for candidate in 1...max(characters.count - characterStart, 1) where characterStart + candidate <= characters.count {
                let piece = String(characters[characterStart..<(characterStart + candidate)])
                if engine.wordNumber(spelling: spelling, text: piece) == word.number {
                    length = candidate
                    break
                }
            }
            precondition(length > 0, "no text of \(text) fits the word \(word.number) of the cover of \(letters)")
            let piece = String(characters[characterStart..<(characterStart + length)])
            words.append((.chinese(letters: spelling, text: piece), word.number))
            letterStart = word.end
            characterStart += length
        }
        precondition(letterStart == letterArray.count && characterStart == characters.count,
                     "the cover of \(letters) does not spell all of \(text)")
        return words
    }

    // MARK: English commits

    /// The store key of an English word: its lower-case text, or nil for a word with a character
    /// other than a letter or an apostrophe.
    static func englishKey(_ word: String) -> PersonalWordKey? {
        guard !word.isEmpty, word.allSatisfy({ $0.isLetter || $0 == "'" }) else { return nil }
        return .english(word)
    }

    /// A finished English word, as the correction left it. `typed` holds the typed words of the
    /// span that the correction read, `shown` the words that the field showed before the
    /// correction, and `final` the words after it, without a comma that took the place of a letter.
    /// `previousWord` is the lower-case word before the span, or an empty string.
    ///
    /// A word left as typed counts `typedIncrement`, a corrected word `correctedIncrement`. When the
    /// span holds the word before (two words read together), that word waits as the last word of
    /// the waiting unit, and the new reading takes its place. `rereadsWaitingWord` is true when
    /// the span's word is the last word of the waiting unit read again, as after a delete of the
    /// space behind it (`waitingEnglishUnitEndsAtTheCursor` before the correction): that word goes
    /// out of the waiting unit, so it counts once. A word with a semicolon whose first part the
    /// semicolon key committed takes that first part out of the waiting unit in the same way.
    func learnEnglishWords(typed: [String], shown: [String], final: [String], previousWord: String,
                           rereadsWaitingWord: Bool) {
        guard let english else { preconditionFailure("attach the English engine before an English commit") }
        precondition(!final.isEmpty && !shown.isEmpty, "an English commit needs words")
        chinese?.settle()
        if shown.count == 1, let waiting = english.pending, let last = waiting.words.last {
            let firstPart = shown[0].firstIndex(of: ";").flatMap { Self.englishKey(String(shown[0][..<$0])) }
            if rereadsWaitingWord || firstPart == last { english.dropLastWaitingWord() }
        }
        let keys = final.map(Self.englishKey)
        guard !keys.contains(where: { $0 == nil }) else {
            english.commit(nil)
            return
        }
        let store = settings.english.store
        let increments: [Double]
        if typed.count == final.count {
            increments = zip(typed, final).map {
                $0.lowercased() == $1.lowercased() ? store.typedIncrement : store.correctedIncrement
            }
        } else {
            increments = Array(repeating: store.correctedIncrement, count: final.count)
        }
        let words = keys.map { $0! }
        let text = final.joined(separator: " ")
        if shown.count == 2, let waiting = english.pending, let earlier = Self.englishKey(shown[0]),
           waiting.words.last == earlier {
            english.cancel()
            // A reading that keeps the first word as it was leaves the waiting unit's text in the
            // field, so a delete into the new word lets that unit wait again.
            let keepsFirst = final.count >= 2 && final[0].lowercased() == shown[0].lowercased()
            english.commit(.init(words: Array(waiting.words.dropLast()) + words, previous: waiting.previous,
                                 increments: Array(waiting.increments.dropLast()) + increments,
                                 fixed: Array(waiting.fixed.dropLast()) + Array(repeating: false, count: words.count),
                                 text: text, earlier: keepsFirst ? waiting : nil,
                                 earlierDistance: keepsFirst ? text.count - final[0].count : 0))
            return
        }
        english.commit(.init(words: words, previous: previousWord.isEmpty ? nil : Self.englishKey(previousWord),
                             increments: increments, fixed: Array(repeating: false, count: words.count), text: text))
    }

    /// A word picked from the prediction strip: `pickIncrement`. `replacesWaitingWord` is true when
    /// the pick takes the place of typed letters that are the last word of the waiting unit, as
    /// after a delete of the space behind it.
    func learnEnglishPick(_ word: String, previousWord: String, replacesWaitingWord: Bool) {
        guard let english else { preconditionFailure("attach the English engine before an English commit") }
        chinese?.settle()
        if replacesWaitingWord { english.dropLastWaitingWord() }
        guard let key = Self.englishKey(word) else {
            english.commit(nil)
            return
        }
        english.commit(.init(words: [key], previous: previousWord.isEmpty ? nil : Self.englishKey(previousWord),
                             increments: [settings.english.store.pickIncrement], fixed: [true], text: word))
    }

    /// True while an English unit waits and its text ends right at the cursor.
    var waitingEnglishUnitEndsAtTheCursor: Bool {
        english?.pending != nil && placeIsKnown && charactersAfterWaitingUnit == 0
    }

    /// A take-back of an English correction, which will take `removing` characters out of the
    /// field and bring back the typed words. Call it before the field changes. When the waiting
    /// unit is the correction's unit, its text ends inside the removed characters, and the typed
    /// words wait in its place as the person's pick. Otherwise the correction's counts have
    /// settled already, or it taught nothing, and the typed words teach nothing either, so no
    /// word counts twice.
    func takeBackEnglish(typed: [String], removing: Int) {
        guard let english, english.pending != nil, placeIsKnown else { return }
        guard let after = charactersAfterWaitingUnit, after <= removing else { return }
        let keys = typed.map(Self.englishKey)
        guard !typed.isEmpty, !keys.contains(where: { $0 == nil }) else {
            english.cancel()
            return
        }
        english.takeBack(typed: keys.map { $0! }, text: typed.joined(separator: " "))
    }

    // MARK: The place of the waiting unit in the field

    /// The count of characters between the end of the waiting unit's text and the cursor, or nil
    /// while the place is unknown: no unit waits, the field did not show the unit's text, or the
    /// cursor moved. Negative: an edit took out the end of the text, as a correction does right
    /// before it puts the word in again.
    private(set) var charactersAfterWaitingUnit: Int?
    /// The `waitingVersion` whose unit `charactersAfterWaitingUnit` follows.
    private var locatedVersion = 0

    /// True when `charactersAfterWaitingUnit` follows the unit that waits now. A unit that started
    /// to wait during the action that runs has its place found at the end of the action.
    private var placeIsKnown: Bool {
        locatedVersion == waitingVersion && charactersAfterWaitingUnit != nil
    }

    /// The unit that waits for the next commit, in either language. At most one waits, because
    /// each commit settles the waiting unit of the other language.
    var waitingUnit: PersonalLanguageLearner.Unit? {
        precondition(chinese?.pending == nil || english?.pending == nil, "a unit waits in both languages")
        return chinese?.pending ?? english?.pending
    }

    /// Rises each time a unit starts to wait, in either language.
    private var waitingVersion: Int {
        (chinese?.pendingVersion ?? 0) + (english?.pendingVersion ?? 0)
    }

    /// Finds the place of a unit that started to wait since the last call: the last place in
    /// `textBeforeCursor`, the committed text before the cursor, where the unit's text ends. The
    /// keyboard calls it at the end of each action of the person.
    func locateWaitingUnit(textBeforeCursor: String) {
        guard waitingVersion != locatedVersion else { return }
        locatedVersion = waitingVersion
        charactersAfterWaitingUnit = waitingUnit.flatMap { Self.charactersAfter($0.text, in: textBeforeCursor) }
    }

    /// The count of characters after the last place of `text` in `before`, or nil when `before`
    /// does not hold it. Case is ignored, because a key does not hold the field's capitals.
    static func charactersAfter(_ text: String, in before: String) -> Int? {
        guard !text.isEmpty, let range = before.range(of: text, options: [.backwards, .caseInsensitive]) else { return nil }
        return before.distance(from: range.upperBound, to: before.endIndex)
    }

    /// The keyboard put `count` characters in at the cursor.
    func noteInserted(_ count: Int) {
        if placeIsKnown, let after = charactersAfterWaitingUnit { charactersAfterWaitingUnit = after + count }
    }

    /// The keyboard takes one character out before the cursor. With `cancels` (the delete key or
    /// the Backward key), a delete into the waiting unit's text cancels the unit. A unit of two
    /// words read together whose first word stays in the field lets the unit before it wait again.
    func noteDeleted(cancels: Bool) {
        guard placeIsKnown, let after = charactersAfterWaitingUnit else { return }
        guard after <= 0, cancels else {
            charactersAfterWaitingUnit = after - 1
            return
        }
        let dropped = cancelWaitingUnit()
        charactersAfterWaitingUnit = nil
        if let english, let earlier = dropped?.earlier.first, let dropped {
            let earlierAfter = dropped.earlierDistance + after - 1
            if earlierAfter >= 0 {
                english.replacePending(earlier)
                charactersAfterWaitingUnit = earlierAfter
            }
        }
        locatedVersion = waitingVersion
    }

    /// Drops the waiting unit and returns it. A dropped Chinese unit gives the previous word back
    /// to the word before it.
    @discardableResult
    private func cancelWaitingUnit() -> PersonalLanguageLearner.Unit? {
        if let dropped = chinese?.cancel() {
            chinesePrevious = dropped.previous.flatMap { key in
                pinyinEngine?.wordNumber(spelling: key.letters, text: key.text).map { (key, $0) }
            }
            return dropped
        }
        return english?.cancel()
    }

    /// An edit took out text that the keyboard cannot place, such as a selection, or the cursor
    /// moved: the waiting unit's place is unknown from now on. With `cancels`, the edit took out
    /// the waiting unit's text too, as a delete of all the text after Select All does.
    func loseWaitingUnitPlace(cancels: Bool) {
        if cancels { cancelWaitingUnit() }
        locatedVersion = waitingVersion
        charactersAfterWaitingUnit = nil
    }

    // MARK: Take-back and redo

    /// The waiting units and the previous Chinese word at one moment, so the Redo key can bring
    /// back the state after a step that the Backward key took back.
    struct WaitingState {
        fileprivate let chinese: PersonalLanguageLearner.Unit?
        fileprivate let english: PersonalLanguageLearner.Unit?
        fileprivate let chinesePrevious: (key: PersonalWordKey, number: UInt32)?
    }

    var waitingState: WaitingState {
        WaitingState(chinese: chinese?.pending, english: english?.pending, chinesePrevious: chinesePrevious)
    }

    /// Brings back the waiting units and the previous Chinese word of `state`, in the place of the
    /// waiting units now. Nothing settles. The keyboard finds the units' place at the end of the step.
    func restore(_ state: WaitingState) {
        chinese?.replacePending(state.chinese)
        english?.replacePending(state.english)
        chinesePrevious = state.chinesePrevious
        // A unit that waits again needs its place found, also when it is the same unit.
        locatedVersion = waitingVersion - 1
    }

    // MARK: Settle and save

    /// Settles the waiting units and writes both stores, as when the keyboard goes away. Without
    /// `worksInBackground` the call returns when the files are written. With it the writes run
    /// on the background queue, and on iOS the process asks for the time to finish them
    /// (`ProcessInfo.performExpiringActivity`), so the keyboard does not wait for them as it goes.
    func settleAndSave() {
        chinese?.settle()
        english?.settle()
        if let chinese, chinese.unsavedUnits > 0 { save(chinese, fixesURL: chineseFixesURL) }
        if let english, english.unsavedUnits > 0 { save(english, fixesURL: englishFixesURL) }
        guard worksInBackground else { return }
        #if os(iOS)
        let queue = saveQueue
        ProcessInfo.processInfo.performExpiringActivity(withReason: "Write the personal word counts") { expired in
            guard !expired else { return }
            queue.sync {}
        }
        #endif
    }

    /// Waits until the writes on the background queue are done.
    func waitForSaves() {
        saveQueue.sync {}
    }

    private func saveChinese() {
        guard let chinese else { return }
        save(chinese, fixesURL: chineseFixesURL)
    }

    private func saveEnglish() {
        guard let english else { return }
        save(english, fixesURL: englishFixesURL)
    }

    /// Writes a store and its fix counts: on the background queue with `worksInBackground`, and at
    /// once otherwise. A store that cannot be written stops the process (crash early), with the
    /// reason.
    private func save(_ learner: PersonalLanguageLearner, fixesURL: URL) {
        let write = learner.store.preparedSave()
        let fixes = learner.builder.fixes
        let path = folder.path
        let work = {
            do {
                try write()
                try Self.saveFixes(fixes, to: fixesURL)
            } catch {
                fatalError("the personal word counts cannot be written to \(path): \(error)")
            }
        }
        learner.markSaved()
        if worksInBackground {
            saveQueue.async(execute: work)
        } else {
            saveQueue.sync(execute: work)
        }
    }

    // MARK: Fix counts file

    private struct FixesFile: Codable {
        var version: Int
        var keys: [String]
        var counts: [Int]
    }

    /// The fix counts of a file (binary plist, version 1), or none for a missing file. A file that
    /// cannot be read or breaks a rule of the format throws `PersonalWordsError.brokenFile`.
    static func loadFixes(_ url: URL) throws -> [String: Int] {
        guard FileManager.default.fileExists(atPath: url.path) else { return [:] }
        func broken(_ reason: String) -> PersonalWordsError { .brokenFile(path: url.path, reason: reason) }
        let file: FixesFile
        do {
            file = try PropertyListDecoder().decode(FixesFile.self, from: Data(contentsOf: url))
        } catch {
            throw broken("\(error)")
        }
        guard file.version == fixesFileVersion else {
            throw broken("version \(file.version), and this keyboard reads version \(fixesFileVersion)")
        }
        guard file.keys.count == file.counts.count else { throw broken("the fix arrays have different lengths") }
        var fixes: [String: Int] = [:]
        for (key, count) in zip(file.keys, file.counts) {
            guard PersonalWordKey(serialized: key) != nil else { throw broken("bad fix key \(key.debugDescription)") }
            guard count >= 1 else { throw broken("fix key \(key.debugDescription) has count \(count)") }
            guard fixes[key] == nil else { throw broken("fix key \(key.debugDescription) twice") }
            fixes[key] = count
        }
        return fixes
    }

    static func saveFixes(_ fixes: [String: Int], to url: URL) throws {
        let keys = fixes.keys.sorted { $0.utf8.lexicographicallyPrecedes($1.utf8) }
        let encoder = PropertyListEncoder()
        encoder.outputFormat = .binary
        try encoder.encode(FixesFile(version: fixesFileVersion, keys: keys, counts: keys.map { fixes[$0]! }))
            .write(to: url, options: .atomic)
    }
}
