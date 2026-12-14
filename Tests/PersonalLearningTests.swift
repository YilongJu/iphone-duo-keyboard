import Foundation
import XCTest

// scripts/personal-words/store/run_table_check.sh compiles this file in WSL with
// -D PERSONAL_WORDS_CHECK, beside Shared/PersonalWords.swift and Shared/PersonalLearning.swift, so it
// has no app module there.
#if !PERSONAL_WORDS_CHECK
@testable import DuoKeyboard
#endif

/// Replays Tests/personal-table-vectors.tsv, which scripts/personal-words/store/make_table_vectors.py
/// wrote from the benchmark's simulation (simulate.py and sim.py), against `PersonalTableBuilder` and
/// `ChineseUnitRules`. The header of make_table_vectors.py describes the lines.
enum PersonalTableVectorReplay {
    struct Result {
        var cases = 0
        var units = 0
        var checks = 0
        var failures: [String] = []
    }

    static func run(_ text: String) -> Result {
        var result = Result()
        var lines = text.split(separator: "\n", omittingEmptySubsequences: false).map {
            $0.hasSuffix("\r") ? String($0.dropLast()) : String($0)
        }
        lines.removeAll { $0.isEmpty || $0.hasPrefix("#") }
        var builder: PersonalTableBuilder?
        var chineseRules: ChineseLearningRules?
        var storeSettings: PersonalWordsSettings?
        var numbers: [String: UInt32] = [:]
        var logProbabilities: [UInt32: Double] = [:]
        var index = 0
        func fail(_ message: String) { result.failures.append("line \(index + 2): \(message) [\(lines[index])]") }
        while index < lines.count {
            let fields = lines[index].split(separator: "\t", omittingEmptySubsequences: false).map(String.init)
            switch fields[0] {
            case "case":
                guard fields.count == 26, let parsed = settings(fields) else {
                    fail("bad case line")
                    return result
                }
                storeSettings = parsed.store
                chineseRules = parsed.chinese
                numbers = [:]
                logProbabilities = [:]
                let store = PersonalWords(settings: parsed.store)
                // The lexicon lines follow the case line, and the closures read the dictionaries then.
                builder = PersonalTableBuilder(
                    store: store, rules: parsed.table,
                    numberOf: { numbers[$0.serialized] },
                    backgroundLogProbability: { logProbabilities[$0]! })
                result.cases += 1
            case "word":
                guard fields.count == 4, let key = PersonalWordsVectorReplay.key(fields[2]) else {
                    fail("bad word line")
                    return result
                }
                if fields[1] != "-" {
                    let number = UInt32(fields[1])!
                    numbers[key.serialized] = number
                    logProbabilities[number] = Double(fields[3])!
                }
            case "unit":
                guard let builder, let chineseRules, let storeSettings, fields.count >= 5 else {
                    fail("bad unit line")
                    return result
                }
                let words = fields[4...].map { PersonalWordsVectorReplay.key($0)! }
                let previous = fields[1] == "-" ? nil : PersonalWordsVectorReplay.key(fields[1])!
                if let plan = ChineseUnitRules.plan(words: words, first: fields[2], text: fields[3], rules: chineseRules,
                                                    store: storeSettings) {
                    builder.learn(words, previous: previous, increments: plan.increments, fixed: plan.fixed)
                }
                result.units += 1
            case "enword":
                guard let builder, fields.count == 4, let increment = Double(fields[2]),
                      let word = PersonalWordsVectorReplay.key(fields[3]) else {
                    fail("bad enword line")
                    return result
                }
                let previous = fields[1] == "-" ? nil : PersonalWordsVectorReplay.key(fields[1])!
                builder.learn([word], previous: previous, increments: [increment], fixed: [false])
                result.units += 1
            case "table":
                guard let builder, fields.count == 3, let wordCount = Int(fields[1]), let pairCount = Int(fields[2]) else {
                    fail("bad table line")
                    return result
                }
                let table = builder.engineTable()
                var expectedWords: [UInt32: Double] = [:]
                var expectedPairs: [PersonalWordPair: Double] = [:]
                for offset in stride(from: 1, through: wordCount + pairCount, by: 1) {
                    let row = lines[index + offset].split(separator: "\t").map(String.init)
                    if offset <= wordCount {
                        expectedWords[UInt32(row[1])!] = value(row[2])
                    } else {
                        expectedPairs[PersonalWordPair(previous: UInt32(row[1])!, word: UInt32(row[2])!)] = value(row[3])
                    }
                }
                result.checks += 1
                if Set(table.words.keys) != Set(expectedWords.keys) {
                    fail("words \(table.words.keys.sorted()) and expected \(expectedWords.keys.sorted())")
                } else if Set(table.pairs.keys) != Set(expectedPairs.keys) {
                    fail("pairs \(table.pairs.count) and expected \(expectedPairs.count)")
                } else {
                    for (number, want) in expectedWords where !close(table.words[number]!, want) {
                        fail("word \(number): \(table.words[number]!) and expected \(want)")
                    }
                    for (pair, want) in expectedPairs where !close(table.pairs[pair]!, want) {
                        fail("pair \(pair): \(table.pairs[pair]!) and expected \(want)")
                    }
                }
                index += wordCount + pairCount
            default:
                fail("unknown line")
                return result
            }
            index += 1
        }
        return result
    }

    private static func value(_ text: String) -> Double {
        text == "-inf" ? -.infinity : Double(text)!
    }

    /// True when the two values match to a relative 1e-9.
    private static func close(_ actual: Double, _ want: Double) -> Bool {
        if want.isInfinite || actual.isInfinite { return actual == want }
        return abs(actual - want) <= 1e-9 * max(1, abs(want))
    }

    private static func settings(_ f: [String])
        -> (store: PersonalWordsSettings, table: PersonalTableRules, chinese: ChineseLearningRules)? {
        guard let mode = PersonalWordsSettings.Mode(rawValue: f[3]) else { return nil }
        let n = f[4...18].map { Double($0) }
        guard !n.contains(where: { $0 == nil }), let minChars = Int(f[19]), let shortScale = Double(f[20]),
              let minFixes = Int(f[22]), let rebuildEvery = Int(f[23]),
              let incrementBy = ChineseLearningRules.IncrementBy(rawValue: f[25]) else { return nil }
        let v = n.map { $0! }
        let store = PersonalWordsSettings(
            mode: mode, gamma: v[0], mu: v[1], kappa: v[2], gammaPair: v[3], kappaPair: v[4], lambda: v[5], beta: v[6],
            halfLife: v[7], minUses: Int(v[8]), cap: v[9], capacity: Int(v[10]), pickIncrement: v[11],
            defaultIncrement: v[12], typedIncrement: v[13], correctedIncrement: v[14])
        let table = PersonalTableRules(minChars: minChars, shortScale: shortScale, shortFixedFull: f[21] == "1",
                                       minFixes: minFixes, rebuildEvery: rebuildEvery)
        return (store, table, ChineseLearningRules(countFirst: f[24] == "1", incrementBy: incrementBy))
    }
}

final class PersonalLearningTests: XCTestCase {
    private let ni = PersonalWordKey.chinese(letters: "ni", text: "\u{4F60}")
    private let hao = PersonalWordKey.chinese(letters: "hao", text: "\u{597D}")
    private let nihao = PersonalWordKey.chinese(letters: "nihao", text: "\u{4F60}\u{597D}")
    private let shijie = PersonalWordKey.chinese(letters: "shijie", text: "\u{4E16}\u{754C}")
    private let hello = PersonalWordKey.english("hello")
    private let world = PersonalWordKey.english("world")
    private let wrold = PersonalWordKey.english("wrold")

    private func storeSettings(halfLife: Double = 0, minUses: Int = 1) -> PersonalWordsSettings {
        PersonalWordsSettings(mode: .count, gamma: 1, mu: 100, kappa: 1, gammaPair: 1, kappaPair: 1, lambda: 0.1,
                              beta: 0.5, halfLife: halfLife, minUses: minUses, cap: 100, capacity: 100,
                              pickIncrement: 2, defaultIncrement: 0.5, typedIncrement: 1, correctedIncrement: 0.75)
    }

    private func rules(minChars: Int = 1, shortScale: Double = 1, shortFixedFull: Bool = false, minFixes: Int = 0,
                       rebuildEvery: Int = 200) -> PersonalTableRules {
        PersonalTableRules(minChars: minChars, shortScale: shortScale, shortFixedFull: shortFixedFull,
                           minFixes: minFixes, rebuildEvery: rebuildEvery)
    }

    /// A builder whose word numbers are the places of the keys in `keys`, from 1 on, with log probability -5.
    private func builder(_ settings: PersonalWordsSettings, _ rules: PersonalTableRules,
                         keys: [PersonalWordKey]) -> PersonalTableBuilder {
        let numbers = Dictionary(uniqueKeysWithValues: keys.enumerated().map { ($1.serialized, UInt32($0 + 1)) })
        return PersonalTableBuilder(store: PersonalWords(settings: settings), rules: rules,
                                    numberOf: { numbers[$0.serialized] }, backgroundLogProbability: { _ in -5 })
    }

    func testTheSwiftTableGivesTheTablesOfThePythonSimulation() throws {
        let url = try XCTUnwrap(Bundle(for: PersonalLearningTests.self).url(forResource: "personal-table-vectors",
                                                                             withExtension: "tsv"))
        let result = PersonalTableVectorReplay.run(try String(contentsOf: url, encoding: .utf8))
        XCTAssertEqual(result.cases, 51)
        XCTAssertGreaterThan(result.checks, 3000)
        XCTAssertEqual(result.failures, [], result.failures.prefix(10).joined(separator: "\n"))
    }

    func testTheKeyboardSettingsAreValid() {
        PersonalLearningSettings.keyboard.validate()
        // The benchmark found a personal weight above 0 harmful in the model rule of both languages.
        XCTAssertEqual(PersonalLearningSettings.keyboard.chinese.personalWeight, 0)
        XCTAssertEqual(PersonalLearningSettings.keyboard.english.personalWeight, 0)
    }

    func testAFixedWordIsAWordWhoseCharactersTheFirstCandidateDidNotShow() {
        let text = "\u{4F60}\u{597D}\u{4E16}\u{754C}"
        XCTAssertEqual(ChineseUnitRules.fixedWords(["\u{4F60}\u{597D}", "\u{4E16}\u{754C}"], first: text, text: text),
                       [false, false])
        XCTAssertEqual(ChineseUnitRules.fixedWords(["\u{4F60}\u{597D}", "\u{4E16}\u{754C}"],
                                                   first: "\u{4F60}\u{53F7}\u{4E16}\u{754C}", text: text), [true, false])
        // A shorter first candidate shows no characters at the place of the last word.
        XCTAssertEqual(ChineseUnitRules.fixedWords(["\u{4F60}", "\u{597D}"], first: "\u{4F60}", text: "\u{4F60}\u{597D}"),
                       [false, true])
    }

    func testTheIncrementsOfAUnitFollowCountFirstAndIncrementBy() {
        let settings = storeSettings()
        let words = [nihao, shijie]
        let text = "\u{4F60}\u{597D}\u{4E16}\u{754C}"
        let wrong = "\u{4F60}\u{53F7}\u{4E16}\u{754C}"
        let byUnit = ChineseLearningRules(countFirst: true, incrementBy: .unit)
        XCTAssertEqual(ChineseUnitRules.plan(words: words, first: text, text: text, rules: byUnit, store: settings)?.increments,
                       [0.5, 0.5])
        XCTAssertEqual(ChineseUnitRules.plan(words: words, first: wrong, text: text, rules: byUnit, store: settings)?.increments,
                       [2, 2])
        let byWord = ChineseLearningRules(countFirst: false, incrementBy: .word)
        XCTAssertNil(ChineseUnitRules.plan(words: words, first: text, text: text, rules: byWord, store: settings))
        let plan = ChineseUnitRules.plan(words: words, first: wrong, text: text, rules: byWord, store: settings)
        XCTAssertEqual(plan?.increments, [2, 0.5])
        XCTAssertEqual(plan?.fixed, [true, false])
    }

    func testShortWordsGetTheShortScaleUnlessTheyWereFixed() {
        let table = builder(storeSettings(), rules(minChars: 2, shortScale: 0.5, shortFixedFull: true), keys: [ni, hao, nihao])
        table.learn([ni, hao], previous: nil, increments: [1, 1], fixed: [true, false])
        table.learn([ni, hao], previous: nil, increments: [1, 1], fixed: [false, false])
        table.learn([nihao], previous: nil, increments: [1], fixed: [false])
        let full = log1p(2.0)
        XCTAssertEqual(table.wordValues[1]!, full, accuracy: 1e-12, "a short word fixed once keeps its full value")
        XCTAssertEqual(table.wordValues[2]!, 0.5 * full, accuracy: 1e-12)
        XCTAssertEqual(table.wordValues[3]!, log1p(1.0), accuracy: 1e-12, "a word of two characters is not short")
        // The pair of the two short words passes unchanged.
        XCTAssertEqual(table.pairValues[PersonalWordPair(previous: 1, word: 2)]!, log1p(2.0), accuracy: 1e-12)
    }

    func testAWordHasNoValueBeforeMinFixes() {
        let table = builder(storeSettings(), rules(minFixes: 2), keys: [nihao])
        table.learn([nihao], previous: nil, increments: [1], fixed: [true])
        XCTAssertNil(table.wordValues[1])
        table.learn([nihao], previous: nil, increments: [1], fixed: [false])
        XCTAssertNil(table.wordValues[1])
        table.learn([nihao], previous: nil, increments: [1], fixed: [true])
        XCTAssertNotNil(table.wordValues[1])
        XCTAssertEqual(table.fixes[nihao.serialized], 2)
    }

    func testUntouchedValuesDecayOnlyAtARebuild() {
        let table = builder(storeSettings(halfLife: 2), rules(rebuildEvery: 3), keys: [nihao, shijie])
        table.learn([nihao], previous: nil, increments: [1], fixed: [false])
        let first = table.wordValues[1]!
        table.learn([shijie], previous: nil, increments: [1], fixed: [false])
        XCTAssertEqual(table.wordValues[1], first, "a unit computes the values of its own words only")
        table.learn([shijie], previous: nil, increments: [1], fixed: [false])
        XCTAssertLessThan(table.wordValues[1]!, first, "the third unit rebuilds every value")
        XCTAssertEqual(table.wordValues[1]!, log1p(pow(2.0, -1.5)), accuracy: 1e-12)
    }

    func testAWordOutsideTheLexiconCountsButHasNoTableEntry() {
        let table = builder(storeSettings(), rules(), keys: [hello])
        table.learn([hello, wrold], previous: nil, increments: [1, 1], fixed: [false, false])
        XCTAssertEqual(table.store.wordEntry(wrold)?.uses, 1)
        XCTAssertEqual(Set(table.wordValues.keys), [1])
        XCTAssertTrue(table.pairValues.isEmpty)
    }

    func testThePairWordGetsZeroOrMinusInfinityInTheEngineTable() {
        // Under minChars 6 with shortScale 0, "world" has no value of its own, and its pair keeps one.
        var settings = storeSettings()
        let additive = builder(settings, rules(minChars: 6, shortScale: 0), keys: [hello, world])
        additive.learn([hello, world], previous: nil, increments: [1, 1], fixed: [false, false])
        XCTAssertNil(additive.wordValues[2])
        XCTAssertNotNil(additive.engineTable().pairs[PersonalWordPair(previous: 1, word: 2)])
        XCTAssertEqual(additive.engineTable().words[2], 0)

        settings.mode = .interpolate
        let interpolate = builder(settings, rules(minChars: 6, shortScale: 0), keys: [hello, world])
        interpolate.learn([hello, world], previous: nil, increments: [1, 1], fixed: [false, false])
        XCTAssertEqual(interpolate.engineTable().words[2], -.infinity)
    }

    func testRenumberComputesTheTableWithTheNewNumbers() {
        let table = builder(storeSettings(), rules(), keys: [hello, world])
        table.learn([hello, world], previous: nil, increments: [1, 1], fixed: [false, false])
        table.renumber(numberOf: { $0 == self.world ? 7 : nil }, backgroundLogProbability: { _ in -5 })
        XCTAssertEqual(Set(table.wordValues.keys), [7])
        XCTAssertTrue(table.pairValues.isEmpty)
    }

    private func learner(_ keys: [PersonalWordKey]) -> PersonalLanguageLearner {
        let settings = storeSettings()
        let rules = rules()
        let language = PersonalLanguageSettings(store: settings, table: rules, personalWeight: 0, predictionWeight: 1)
        return PersonalLanguageLearner(settings: language, builder: builder(settings, rules, keys: keys))
    }

    func testAUnitWaitsForTheNextCommit() {
        let learning = learner([hello, world])
        var settled = 0
        learning.onSettle = { settled += 1 }
        learning.commit(.init(words: [hello], previous: nil, increments: [1], fixed: [false], text: "hello"))
        XCTAssertNil(learning.store.wordEntry(hello))
        learning.commit(nil)
        XCTAssertEqual(learning.store.wordEntry(hello)?.uses, 1)
        XCTAssertEqual(settled, 1)
        XCTAssertEqual(learning.unsavedUnits, 1)
        learning.markSaved()
        XCTAssertEqual(learning.unsavedUnits, 0)
    }

    func testAWordReadAgainLeavesTheWaitingUnitAndTheRedoStateComesBack() {
        let learning = learner([hello, world, nihao])
        let versionBefore = learning.pendingVersion
        learning.commit(.init(words: [hello, world], previous: nil, increments: [1, 0.75], fixed: [false, false],
                              text: "hello world"))
        XCTAssertEqual(learning.pendingVersion, versionBefore + 1, "a new waiting unit raises the version")
        // The last word read again leaves the unit, and the first word still waits.
        learning.dropLastWaitingWord()
        XCTAssertEqual(learning.pending?.words, [hello])
        XCTAssertEqual(learning.pending?.increments, [1])
        learning.dropLastWaitingWord()
        XCTAssertNil(learning.pending, "a unit of one word goes")
        // The Redo key puts a unit back without settling the one that waits.
        let unit = PersonalLanguageLearner.Unit(words: [nihao], previous: nil, increments: [1], fixed: [false],
                                                text: "\u{4F60}\u{597D}")
        learning.commit(.init(words: [world], previous: hello, increments: [1], fixed: [false], text: "world"))
        learning.replacePending(unit)
        learning.settle()
        XCTAssertNil(learning.store.wordEntry(world))
        XCTAssertEqual(learning.store.wordEntry(nihao)?.uses, 1)
    }

    func testATakeBackOfACorrectionCountsTheTypedWordAsAPick() {
        let learning = learner([hello, world])
        learning.commit(.init(words: [world], previous: hello, increments: [0.75], fixed: [false], text: "world"))
        learning.takeBack(typed: [wrold], text: "wrold")
        learning.settle()
        XCTAssertNil(learning.store.wordEntry(world))
        XCTAssertEqual(learning.store.wordEntry(wrold)?.decayedCount, 2)
        XCTAssertEqual(learning.store.pairEntry(previous: hello, word: wrold)?.uses, 1)

        // A two-word unit keeps its first word when the take-back brings back the last one only.
        learning.commit(.init(words: [hello, world], previous: nil, increments: [1, 0.75], fixed: [false, false],
                              text: "hello world"))
        learning.takeBack(typed: [wrold], text: "wrold")
        XCTAssertEqual(learning.pending?.words, [hello, wrold])
        XCTAssertEqual(learning.pending?.increments, [1, 2])

        // A take-back of two words keeps the increment of the word that the correction left as it was.
        learning.cancel()
        learning.commit(.init(words: [hello, world], previous: nil, increments: [1, 0.75], fixed: [false, false],
                              text: "hello world"))
        learning.takeBack(typed: [hello, wrold], text: "hello wrold")
        XCTAssertEqual(learning.pending?.increments, [1, 2])
        XCTAssertEqual(learning.pending?.fixed, [false, true])
    }
}
