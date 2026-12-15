import Foundation

// The learning rules and the store-to-table step of the personal word counts
// (docs/personal-word-counts-design.md). The rules copy the benchmark's simulation in
// scripts/personal-words/bench_zh/simulate.py (Personal, learn_unit, fixed_words), so the keyboard
// learns and ranks the way the benchmark measured. Tests/personal-table-vectors.tsv holds the
// tables of simulate.py on random event streams (scripts/personal-words/store/make_table_vectors.py),
// and Tests/PersonalLearningTests.swift checks this file against them.
//
// This file needs only Foundation and Shared/PersonalWords.swift, so the parity check compiles it
// in WSL. Shared/PersonalLearner.swift connects it to the typing engine and the keyboard.

/// The rules of the step from the store to the personal table: which store entries get a value in
/// the table, and how often every value is computed again (simulate.py `Personal._gate` and
/// `rebuild_every`). Pair values pass unchanged.
struct PersonalTableRules: Equatable {
    /// A word with fewer characters (Unicode scalars, as Python counts them) is a short word.
    /// 1: no word is short.
    var minChars: Int
    /// The factor on the value of a short word, from 0 to 1. 0 removes the value. Mode
    /// interpolate takes 0 or 1 only, because there a value is a log probability.
    var shortScale: Double
    /// True: a short word that was a fixed word at least once gets its full value, whatever
    /// `shortScale` says.
    var shortFixedFull: Bool
    /// A word gets a value only after it was a fixed word this many times. The fix counts live
    /// beside the store and outlive an entry that the capacity drops.
    var minFixes: Int
    /// Every this many learned units, every table value is computed again from the store, because
    /// decay changes every value a little at each tick. Between two such rebuilds, a learned unit
    /// computes the values of its own words and pairs only.
    var rebuildEvery: Int

    /// Stops the program on a rule that the table step cannot use.
    func validate(mode: PersonalWordsSettings.Mode) {
        precondition(minChars >= 1, "minChars must be 1 or more")
        precondition(shortScale >= 0 && shortScale <= 1, "shortScale must be from 0 to 1")
        precondition(mode != .interpolate || shortScale == 0 || shortScale == 1,
                     "mode interpolate takes shortScale 0 or 1 only")
        precondition(minFixes >= 0, "minFixes must be 0 or more")
        precondition(rebuildEvery >= 1, "rebuildEvery must be 1 or more")
    }
}

/// The rules of what a committed unit of Pinyin teaches the store (simulate.py `learn_unit`).
struct ChineseLearningRules: Equatable {
    enum IncrementBy: String, Equatable {
        /// Every word of a unit with a pick gets `pickIncrement`.
        case unit
        /// Only the fixed words of a unit with a pick get `pickIncrement`, and the other words
        /// get `defaultIncrement`.
        case word
    }

    /// False: a unit whose first candidate was right teaches the store nothing.
    var countFirst: Bool
    var incrementBy: IncrementBy
}

/// The settings of one language: its store, its table step, and how the ranking uses the
/// personal part.
struct PersonalLanguageSettings: Equatable {
    var store: PersonalWordsSettings
    var table: PersonalTableRules
    /// `personalWeight` of the re-ranking rule: the model rule adds `personalWeight * p`, where
    /// `p` is the personal part of a reading.
    var personalWeight: Double
    /// `personal_prediction_weight` of the engine: the share of the personal value in the order of
    /// the predicted words of the strip.
    var predictionWeight: Double

    func validate() {
        store.validate()
        table.validate(mode: store.mode)
        precondition(personalWeight.isFinite, "personalWeight must be finite")
        precondition(predictionWeight.isFinite && predictionWeight >= 0, "predictionWeight must be finite and at least 0")
    }
}

/// Every setting of the personal word counts, in one place. `keyboard` holds the values that the
/// keyboard uses. The benchmark in scripts/personal-words is still tuning them, so a change of a
/// value here is all a new result needs.
struct PersonalLearningSettings: Equatable {
    var chinese: PersonalLanguageSettings
    var chineseRules: ChineseLearningRules
    /// `use_previous` of the benchmark: true reads Pinyin after the word before the letters
    /// (`duo_pinyin_readings_after`), so the engine scores the pair of that word and the first
    /// word of a reading. False reads from the sentence start, as before the store.
    var readsAfterPreviousWord: Bool
    /// `old_memory` of the benchmark: true keeps `PinyinEngine.learnedWords`, the last 4 picks
    /// per typed letters, whose words lead the candidate list.
    var keepsOldPinyinMemory: Bool
    var english: PersonalLanguageSettings
    /// The store of a language goes to its file after this many settled units, and when the
    /// keyboard goes away.
    var saveEvery: Int

    func validate() {
        chinese.validate()
        english.validate()
        precondition(saveEvery >= 1, "saveEvery must be 1 or more")
    }

    /// The values of the keyboard: the leaders of the development sweeps of the benchmark
    /// (build/personal-words/bench_zh/results/dev-edge.md and
    /// build/personal-words/bench_en/results/sweep-dev-capacity.md). In English the real engine
    /// on 8 development persons puts mode mdi with gamma 0.5 ahead of mode count at every strip
    /// size from 1 to 5 (scripts/personal-words/run_stage_b_mdi_en.sh). The capacity of 2000 words
    /// keeps the memory of both stores near 15 MB (scripts/store-memory) and loses at most 0.1
    /// percentage points of accuracy against 20000 words in either language.
    static let keyboard = PersonalLearningSettings(
        chinese: PersonalLanguageSettings(
            store: PersonalWordsSettings(
                mode: .mdi, gamma: 1, mu: 3000, kappa: 1, gammaPair: 1, kappaPair: 1, lambda: 0.1, beta: 0.5,
                halfLife: 2000, minUses: 1, cap: 4, capacity: 2000, pickIncrement: 1, defaultIncrement: 0.5,
                typedIncrement: 1, correctedIncrement: 0.5),
            table: PersonalTableRules(minChars: 1, shortScale: 1, shortFixedFull: false, minFixes: 0, rebuildEvery: 200),
            personalWeight: 0,
            // The Chinese strip shows the model's predictions and never asks the engine for words.
            predictionWeight: 0),
        chineseRules: ChineseLearningRules(countFirst: true, incrementBy: .unit),
        readsAfterPreviousWord: false,
        keepsOldPinyinMemory: true,
        english: PersonalLanguageSettings(
            store: PersonalWordsSettings(
                mode: .mdi, gamma: 0.5, mu: 100, kappa: 1, gammaPair: 1, kappaPair: 1, lambda: 0.1, beta: 0.5,
                halfLife: 2000, minUses: 2, cap: 5, capacity: 2000, pickIncrement: 1, defaultIncrement: 0.5,
                typedIncrement: 1, correctedIncrement: 0.5),
            // The English benchmark has no table rules, so these leave every value as the store gives it.
            table: PersonalTableRules(minChars: 1, shortScale: 1, shortFixedFull: false, minFixes: 0, rebuildEvery: 200),
            personalWeight: 0,
            predictionWeight: 1),
        saveEvery: 20)
}

/// A word pair of the personal table by word numbers. Shared/PersonalLearner.swift turns it into
/// `PersonalTable.Pair`.
struct PersonalWordPair: Hashable {
    let previous: UInt32
    let word: UInt32
}

/// The personal table of one language, kept up to date from the store (simulate.py `Personal`):
/// the word numbers and word pairs with their values.
///
/// The builder owns the store's counting: `learn` commits and settles the words of a unit at once.
/// The keyboard holds a unit back until the next commit (`PersonalLanguageLearner`), so a
/// take-back or a delete can still cancel it.
final class PersonalTableBuilder {
    let store: PersonalWords
    let rules: PersonalTableRules
    /// The word number of a store key, or nil for a word that the lexicon does not hold.
    private var numberOf: (PersonalWordKey) -> UInt32?
    /// The background log probability of a word number (`duo_word_log_probability`), for mode mdi.
    private var backgroundLogProbability: (UInt32) -> Double
    /// Word numbers by serialized key, and the key of each number. A lexicon change empties them.
    private var numbers: [String: UInt32?] = [:]
    private var keyOfNumber: [UInt32: String] = [:]

    /// The table: word number to value.
    private(set) var wordValues: [UInt32: Double] = [:]
    private(set) var pairValues: [PersonalWordPair: Double] = [:]
    /// Serialized store key to the count of units in which the word was a fixed word.
    private(set) var fixes: [String: Int]
    /// Learned units since the builder started.
    private(set) var units = 0

    init(store: PersonalWords, rules: PersonalTableRules, fixes: [String: Int] = [:],
         numberOf: @escaping (PersonalWordKey) -> UInt32?, backgroundLogProbability: @escaping (UInt32) -> Double) {
        rules.validate(mode: store.settings.mode)
        for (key, count) in fixes {
            precondition(PersonalWordKey(serialized: key) != nil && count >= 1, "bad fix count \(count) for \(key)")
        }
        self.store = store
        self.rules = rules
        self.fixes = fixes
        self.numberOf = numberOf
        self.backgroundLogProbability = backgroundLogProbability
        rebuild()
    }

    /// Takes new word numbers, after a change of the lexicon (an English supplement on or off) or of
    /// the engine, and computes every value again.
    func renumber(numberOf: @escaping (PersonalWordKey) -> UInt32?,
                  backgroundLogProbability: @escaping (UInt32) -> Double) {
        self.numberOf = numberOf
        self.backgroundLogProbability = backgroundLogProbability
        numbers = [:]
        keyOfNumber = [:]
        rebuild()
    }

    /// Takes the lookups of another engine whose lexicon files give the same word numbers, as when
    /// iOS makes a new keyboard controller with its own engine. The numbers and values stay.
    func replaceLookups(numberOf: @escaping (PersonalWordKey) -> UInt32?,
                        backgroundLogProbability: @escaping (UInt32) -> Double) {
        self.numberOf = numberOf
        self.backgroundLogProbability = backgroundLogProbability
    }

    /// The word number of a serialized key. Only a key that the cache lacks is parsed.
    private func number(_ serialized: String) -> UInt32? {
        if let known = numbers[serialized] { return known }
        guard let key = PersonalWordKey(serialized: serialized) else {
            preconditionFailure("the store holds the bad key \(serialized.debugDescription)")
        }
        let found = numberOf(key)
        if let found {
            if let other = keyOfNumber[found], other != serialized {
                preconditionFailure("the word number \(found) belongs to two keys \(other.debugDescription) and \(serialized.debugDescription)")
            }
            keyOfNumber[found] = serialized
        }
        numbers[serialized] = found
        return found
    }

    /// Counts one unit. `words` are the lexicon words of the unit in order, `previous` the word
    /// before the first of them or nil, and `increments` and `fixed` hold one entry per word.
    /// Words with different increments go to the store as consecutive commits, each with the word
    /// before it as the previous word. Then the unit's words and pairs get new values, or, every
    /// `rebuildEvery` units, every entry does.
    func learn(_ words: [PersonalWordKey], previous: PersonalWordKey?, increments: [Double], fixed: [Bool]) {
        precondition(!words.isEmpty, "a unit needs at least one word")
        precondition(words.count == increments.count && words.count == fixed.count,
                     "words, increments and fixed differ in length")
        for (word, wasFixed) in zip(words, fixed) where wasFixed {
            fixes[word.serialized, default: 0] += 1
        }
        var start = 0
        var last = previous
        while start < words.count {
            var end = start + 1
            while end < words.count, increments[end] == increments[start] { end += 1 }
            store.commit(Array(words[start..<end]), previous: last, increment: increments[start])
            store.settle()
            last = words[end - 1]
            start = end
        }
        units += 1
        if units % rules.rebuildEvery == 0 {
            rebuild()
        } else {
            var before = previous?.serialized
            for word in words {
                let serialized = word.serialized
                updateWord(serialized)
                if let before { updatePair(before, serialized) }
                before = serialized
            }
        }
    }

    /// Every value again from the store, for every entry the store holds.
    func rebuild() {
        wordValues = [:]
        pairValues = [:]
        for key in store.serializedWordKeys { updateWord(key) }
        for pair in store.serializedPairKeys {
            guard let separator = pair.firstIndex(of: PersonalWordKey.pairSeparator) else {
                preconditionFailure("the store holds the bad pair key \(pair.debugDescription)")
            }
            updatePair(String(pair[..<separator]), String(pair[pair.index(after: separator)...]))
        }
    }

    private func updateWord(_ key: String) {
        guard let number = number(key) else { return }
        let backgroundLogProbability = self.backgroundLogProbability
        wordValues[number] = store.wordValue(serialized: key) { backgroundLogProbability(number) }
            .flatMap { gate(key, $0) }
    }

    private func updatePair(_ previous: String, _ word: String) {
        guard let previousNumber = number(previous), let wordNumber = number(word) else { return }
        pairValues[PersonalWordPair(previous: previousNumber, word: wordNumber)] =
            store.pairValue(serializedPrevious: previous, serializedWord: word)
    }

    /// The table rules on the value that the store gives. `key` is a serialized key, whose text
    /// follows its last U+001F.
    private func gate(_ key: String, _ value: Double) -> Double? {
        let fixCount = fixes[key] ?? 0
        if fixCount < rules.minFixes { return nil }
        guard let separator = key.lastIndex(of: PersonalWordKey.fieldSeparator) else {
            preconditionFailure("the store holds the bad key \(key.debugDescription)")
        }
        if key[key.index(after: separator)...].unicodeScalars.count < rules.minChars {
            if rules.shortFixedFull && fixCount >= 1 { return value }
            if rules.shortScale == 0 { return nil }
            if rules.shortScale != 1 { return value * rules.shortScale }
        }
        return value
    }

    /// The table in the engine's form (Engine/duo_engine.h): every pair word is also a word, with
    /// 0 (additive modes) or -infinity (mode interpolate) when it has no value of its own.
    func engineTable() -> (words: [UInt32: Double], pairs: [PersonalWordPair: Double]) {
        var words = wordValues
        let filler = store.settings.mode == .interpolate ? -Double.infinity : 0
        for pair in pairValues.keys where words[pair.word] == nil { words[pair.word] = filler }
        return (words, pairValues)
    }
}

/// What a committed unit of Pinyin teaches the store (simulate.py `learn_unit` and `fixed_words`).
enum ChineseUnitRules {
    /// Per word of the committed text: true when the first candidate had another text at the
    /// word's characters. A shorter first candidate counts as another text. `words` are the texts
    /// of the lexicon words that spell `text` in order.
    static func fixedWords(_ words: [String], first: String, text: String) -> [Bool] {
        let firstScalars = Array(first.unicodeScalars)
        let textScalars = Array(text.unicodeScalars)
        var fixed: [Bool] = []
        var start = 0
        for word in words {
            let wordScalars = Array(word.unicodeScalars)
            let end = start + wordScalars.count
            precondition(end <= textScalars.count && Array(textScalars[start..<end]) == wordScalars,
                         "the words of \(text) do not spell it")
            let shown = start < firstScalars.count ? Array(firstScalars[start..<min(end, firstScalars.count)]) : []
            fixed.append(shown != wordScalars)
            start = end
        }
        precondition(start == textScalars.count, "the words of \(text) do not cover it")
        return fixed
    }

    /// The increments and fixed marks of the words of a unit, or nil when the unit teaches the
    /// store nothing (`countFirst` false and the first candidate was right). `first` is the first
    /// candidate that the keyboard showed for all the letters, and `text` the committed text.
    static func plan(words: [PersonalWordKey], first: String, text: String, rules: ChineseLearningRules,
                     store: PersonalWordsSettings) -> (increments: [Double], fixed: [Bool])? {
        if first == text {
            guard rules.countFirst else { return nil }
            return (Array(repeating: store.defaultIncrement, count: words.count),
                    Array(repeating: false, count: words.count))
        }
        let fixed = fixedWords(words.map(\.text), first: first, text: text)
        switch rules.incrementBy {
        case .unit:
            return (Array(repeating: store.pickIncrement, count: words.count), fixed)
        case .word:
            return (fixed.map { $0 ? store.pickIncrement : store.defaultIncrement }, fixed)
        }
    }
}

/// One language's learning in the keyboard: a committed unit waits until the next commit, so a
/// take-back or a delete can still cancel it, and then reaches the store and the table.
final class PersonalLanguageLearner {
    /// A unit of committed words whose counts have not reached the store yet.
    struct Unit: Equatable {
        let words: [PersonalWordKey]
        let previous: PersonalWordKey?
        let increments: [Double]
        let fixed: [Bool]
        /// The text that the commit put into the field. The keyboard finds the unit's place in the
        /// field by it (`PersonalLearner.locateWaitingUnit`).
        let text: String
        /// The waiting unit that this unit took the place of, when a reading of two words read the
        /// last word of that unit again and kept it as it was: none or one unit. A delete into this
        /// unit's text lets the earlier unit wait again, because its text is still in the field.
        let earlier: [Unit]
        /// The count of characters from the end of the earlier unit's text to the end of this text.
        let earlierDistance: Int

        init(words: [PersonalWordKey], previous: PersonalWordKey?, increments: [Double], fixed: [Bool], text: String,
             earlier: Unit? = nil, earlierDistance: Int = 0) {
            precondition(!words.isEmpty && words.count == increments.count && words.count == fixed.count,
                         "a unit needs words with one increment and one fixed mark each")
            for increment in increments {
                precondition(increment.isFinite && increment > 0, "an increment must be finite and above 0")
            }
            precondition(earlier == nil || earlierDistance > 0, "an earlier unit ends before this unit's text ends")
            self.words = words
            self.previous = previous
            self.increments = increments
            self.fixed = fixed
            self.text = text
            self.earlier = earlier.map { [$0] } ?? []
            self.earlierDistance = earlierDistance
        }
    }

    let settings: PersonalLanguageSettings
    let builder: PersonalTableBuilder
    var store: PersonalWords { builder.store }
    private(set) var pending: Unit? {
        didSet { if pending != nil { pendingVersion += 1 } }
    }
    /// Rises each time a unit starts to wait, so the keyboard sees that it must find the new unit
    /// in the field.
    private(set) var pendingVersion = 0
    /// Units settled since the last save.
    private(set) var unsavedUnits = 0
    /// Runs after a settled unit changed the table.
    var onSettle: () -> Void = {}

    init(settings: PersonalLanguageSettings, builder: PersonalTableBuilder) {
        precondition(builder.store.settings == settings.store && builder.rules == settings.table,
                     "the builder has other settings than the learner")
        self.settings = settings
        self.builder = builder
    }

    /// A commit: the waiting unit settles, and `unit` waits in its place. Nil commits text that
    /// teaches nothing, which still settles the waiting unit.
    func commit(_ unit: Unit?) {
        settle()
        pending = unit
    }

    /// Moves the waiting unit into the store and the table.
    func settle() {
        guard let unit = pending else { return }
        pending = nil
        builder.learn(unit.words, previous: unit.previous, increments: unit.increments, fixed: unit.fixed)
        unsavedUnits += 1
        onSettle()
    }

    /// Drops the waiting unit and returns it.
    @discardableResult
    func cancel() -> Unit? {
        defer { pending = nil }
        return pending
    }

    /// Puts `unit` in the place of the waiting unit without settling either, as when the Redo key
    /// brings back the state of the counts after a step.
    func replacePending(_ unit: Unit?) {
        pending = unit
    }

    /// Takes the last word out of the waiting unit, and drops a unit of one word: a new reading
    /// read that word again, as after a delete of the space behind it.
    func dropLastWaitingWord() {
        guard let unit = pending else { return }
        guard unit.words.count > 1 else {
            pending = nil
            return
        }
        pending = Unit(words: Array(unit.words.dropLast()), previous: unit.previous,
                       increments: Array(unit.increments.dropLast()), fixed: Array(unit.fixed.dropLast()), text: unit.text)
    }

    /// A take-back of an English correction whose unit waits, as `PersonalWords.takeBack`: the
    /// waiting correction goes, and the typed words wait in its place with `pickIncrement`. A typed
    /// word that the correction left as it was keeps its increment, as "hello" when "hello teh"
    /// became "hello the". When the waiting unit holds more words than the take-back brings back,
    /// its first words stay as they were.
    func takeBack(typed: [PersonalWordKey], text: String) {
        precondition(!typed.isEmpty, "a take-back brings back at least one word")
        guard let dropped = cancel() else { preconditionFailure("a take-back of a correction needs its waiting unit") }
        let kept = max(dropped.words.count - typed.count, 0)
        var words = Array(dropped.words.prefix(kept))
        var increments = Array(dropped.increments.prefix(kept))
        var fixed = Array(dropped.fixed.prefix(kept))
        // The words that the take-back brings back stand for these words of the correction.
        let replaced: [Int] = dropped.words.count >= typed.count ? Array(dropped.words.indices.suffix(typed.count)) : []
        for (offset, word) in typed.enumerated() {
            if !replaced.isEmpty, dropped.words[replaced[offset]] == word {
                let index = replaced[offset]
                words.append(word)
                increments.append(dropped.increments[index])
                fixed.append(dropped.fixed[index])
            } else {
                words.append(word)
                increments.append(settings.store.pickIncrement)
                fixed.append(true)
            }
        }
        pending = Unit(words: words, previous: dropped.previous, increments: increments, fixed: fixed, text: text)
    }

    func markSaved() {
        unsavedUnits = 0
    }
}
