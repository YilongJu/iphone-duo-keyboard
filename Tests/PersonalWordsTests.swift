import Foundation
import XCTest

// scripts/personal-words/store/run_check.sh compiles this file in WSL with
// -D PERSONAL_WORDS_CHECK, beside Shared/PersonalWords.swift, so it has no app module there.
#if !PERSONAL_WORDS_CHECK
@testable import DuoKeyboard
#endif

/// Replays Tests/personal-words-vectors.tsv, which scripts/personal-words/store/make_vectors.py
/// wrote from the Python store, against `PersonalWords`. The header of make_vectors.py describes
/// the lines.
enum PersonalWordsVectorReplay {
    struct Result {
        var cases = 0
        var checks = 0
        var failures: [String] = []
    }

    static func run(_ text: String) -> Result {
        var result = Result()
        var store: PersonalWords?
        for (number, rawLine) in text.split(separator: "\n", omittingEmptySubsequences: false).enumerated() {
            let line = rawLine.hasSuffix("\r") ? rawLine.dropLast() : rawLine
            if line.isEmpty || line.hasPrefix("#") { continue }
            let fields = line.split(separator: "\t", omittingEmptySubsequences: false).map(String.init)
            let place = "line \(number + 1)"
            func fail(_ message: String) { result.failures.append("\(place): \(message) [\(line)]") }
            func compare(_ actual: Double?, _ expected: String, _ what: String) {
                result.checks += 1
                if let message = mismatch(actual, expected, what) { fail(message) }
            }
            if fields[0] == "case" {
                guard fields.count == 18, let settings = settings(fields) else { fail("bad case line"); store = nil; continue }
                store = PersonalWords(settings: settings)
                result.cases += 1
                continue
            }
            guard let store else { fail("no case before this line"); continue }
            switch fields[0] {
            case "commit":
                guard fields.count >= 4, let increment = Double(fields[2]) else { fail("bad commit line"); continue }
                let words = fields[3...].map { key($0)! }
                store.commit(words, previous: optionalKey(fields[1]), increment: increment)
            case "settle":
                store.settle()
            case "cancel":
                store.cancel()
            case "takeback":
                guard fields.count == 3 else { fail("bad takeback line"); continue }
                store.takeBack(typed: key(fields[1])!, previous: optionalKey(fields[2]))
            case "word":
                guard fields.count == 6, let word = key(fields[1]), let background = Double(fields[2]) else {
                    fail("bad word line"); continue
                }
                let entry = store.wordEntry(word)
                compare(entry?.decayedCount, fields[3], "decayed count")
                compare(entry.map { Double($0.uses) }, fields[4], "uses")
                compare(store.wordValue(word, backgroundLogProbability: { background }), fields[5], "value")
            case "pair":
                guard fields.count == 6, let previous = key(fields[1]), let word = key(fields[2]) else {
                    fail("bad pair line"); continue
                }
                let entry = store.pairEntry(previous: previous, word: word)
                compare(entry?.decayedCount, fields[3], "decayed count")
                compare(entry.map { Double($0.uses) }, fields[4], "uses")
                compare(store.pairValue(previous: previous, word: word), fields[5], "value")
            case "store":
                guard fields.count == 7 else { fail("bad store line"); continue }
                compare(Double(store.tick), fields[1], "tick")
                compare(Double(store.wordEntryCount), fields[2], "word entries")
                compare(Double(store.pairEntryCount), fields[3], "pair entries")
                compare(store.mass(.chinese), fields[4], "Chinese mass")
                compare(store.mass(.english), fields[5], "English mass")
                compare(store.pending == nil ? 0 : 1, fields[6], "pending")
            default:
                fail("unknown line")
            }
        }
        return result
    }

    /// Nil when `actual` matches `expected` ("-" for none) to a relative 1e-9.
    private static func mismatch(_ actual: Double?, _ expected: String, _ what: String) -> String? {
        if expected == "-" { return actual.map { "\(what): expected none, got \($0)" } }
        guard let want = Double(expected) else { return "\(what): bad number \(expected)" }
        guard let actual else { return "\(what): expected \(expected), got none" }
        return abs(actual - want) > 1e-9 * max(1, abs(want)) ? "\(what): expected \(expected), got \(actual)" : nil
    }

    static func key(_ text: String) -> PersonalWordKey? {
        let parts = text.split(separator: ":", omittingEmptySubsequences: false).map(String.init)
        if parts.count == 3, parts[0] == "zh" { return .chinese(letters: parts[1], text: parts[2]) }
        if parts.count == 2, parts[0] == "en" { return .english(parts[1]) }
        return nil
    }

    private static func optionalKey(_ text: String) -> PersonalWordKey? {
        text == "-" ? nil : key(text)!
    }

    private static func settings(_ f: [String]) -> PersonalWordsSettings? {
        guard let mode = PersonalWordsSettings.Mode(rawValue: f[2]) else { return nil }
        let numbers = f[3...].map { Double($0) }
        guard !numbers.contains(where: { $0 == nil }) else { return nil }
        let n = numbers.map { $0! }
        return PersonalWordsSettings(mode: mode, gamma: n[0], mu: n[1], kappa: n[2], gammaPair: n[3], kappaPair: n[4],
                                     lambda: n[5], beta: n[6], halfLife: n[7], minUses: Int(n[8]), cap: n[9],
                                     capacity: Int(n[10]), pickIncrement: n[11], defaultIncrement: n[12],
                                     typedIncrement: n[13], correctedIncrement: n[14])
    }
}

final class PersonalWordsTests: XCTestCase {
    private let hello = PersonalWordKey.english("hello")
    private let world = PersonalWordKey.english("world")
    private let ai = PersonalWordKey.english("ai")
    private let the = PersonalWordKey.english("the")
    private let nihao = PersonalWordKey.chinese(letters: "nihao", text: "你好")

    private func countSettings(halfLife: Double = 0, minUses: Int = 1, capacity: Int = 100) -> PersonalWordsSettings {
        PersonalWordsSettings(mode: .count, gamma: 1, kappa: 1, halfLife: halfLife, minUses: minUses, cap: 100,
                              capacity: capacity)
    }

    private func settled(_ store: PersonalWords, _ words: [PersonalWordKey], previous: PersonalWordKey? = nil,
                         increment: Double = 1) {
        store.commit(words, previous: previous, increment: increment)
        store.settle()
    }

    func testTheSwiftStoreGivesTheNumbersOfThePythonStore() throws {
        let url = try XCTUnwrap(Bundle(for: PersonalWordsTests.self).url(forResource: "personal-words-vectors",
                                                                          withExtension: "tsv"))
        let result = PersonalWordsVectorReplay.run(try String(contentsOf: url, encoding: .utf8))
        XCTAssertEqual(result.cases, 16)
        XCTAssertGreaterThan(result.checks, 20000)
        XCTAssertEqual(result.failures, [], result.failures.prefix(10).joined(separator: "\n"))
    }

    func testKeysKeepTheLanguageTheLettersAndLowerCaseEnglish() {
        XCTAssertEqual(PersonalWordKey.english("Hello"), hello)
        XCTAssertNotEqual(PersonalWordKey.chinese(letters: "hao", text: "好"), PersonalWordKey.chinese(letters: "hao", text: "号"))
        XCTAssertNotEqual(PersonalWordKey.chinese(letters: "a", text: "a"), PersonalWordKey.english("a"))
        XCTAssertEqual(PersonalWordKey(serialized: nihao.serialized), nihao)
        XCTAssertEqual(PersonalWordKey(serialized: hello.serialized), hello)
        XCTAssertNil(PersonalWordKey(serialized: "fr\u{1F}bonjour"))
    }

    func testACountLosesHalfItsWeightAfterHalfLifeTicks() throws {
        let store = PersonalWords(settings: countSettings(halfLife: 4))
        settled(store, [hello], increment: 2)
        settled(store, [world, ai, the])
        XCTAssertEqual(store.tick, 4)
        XCTAssertEqual(try XCTUnwrap(store.wordEntry(hello)).decayedCount, 1, accuracy: 1e-12)
        settled(store, [hello], increment: 1)
        // The use lands at tick 4 on the old count 1, then the tick rises to 5.
        XCTAssertEqual(store.tick, 5)
        XCTAssertEqual(try XCTUnwrap(store.wordEntry(hello)).decayedCount, (1 + 1) * pow(2, -0.25), accuracy: 1e-12)
        XCTAssertEqual(store.wordEntry(hello)?.uses, 2)

        let noDecay = PersonalWords(settings: countSettings(halfLife: 0))
        settled(noDecay, [hello], increment: 2)
        settled(noDecay, [world, ai, the, world, ai, the])
        XCTAssertEqual(noDecay.wordEntry(hello)?.decayedCount, 2)
    }

    func testAWordHasNoValueBeforeMinUses() {
        let store = PersonalWords(settings: countSettings(minUses: 3))
        for uses in 1...3 {
            settled(store, [hello])
            let value = store.wordValue(hello, backgroundLogProbability: { XCTFail("mode count reads no background"); return 0 })
            if uses < 3 { XCTAssertNil(value) } else { XCTAssertEqual(value!, log1p(3.0), accuracy: 1e-12) }
        }
        settled(store, [world], previous: hello)
        XCTAssertNil(store.pairValue(previous: hello, word: world))
    }

    func testValuesStopAtTheCap() {
        var settings = countSettings()
        settings.gamma = 10
        settings.gammaPair = 10
        settings.cap = 2
        let store = PersonalWords(settings: settings)
        settled(store, [hello, world])
        XCTAssertEqual(store.wordValue(hello, backgroundLogProbability: { -3 }), 2)
        XCTAssertEqual(store.pairValue(previous: hello, word: world), 2)

        settings.mode = .mdi
        settings.gamma = 1
        let mdi = PersonalWords(settings: settings)
        settled(mdi, [hello])
        // A word that the background rates very low reaches the cap with no overflow.
        XCTAssertEqual(mdi.wordValue(hello, backgroundLogProbability: { -800 }), 2)
        XCTAssertEqual(mdi.wordValue(hello, backgroundLogProbability: { -1 })!, log1p(1 / (100 * exp(-1.0))), accuracy: 1e-12)
    }

    func testTheStoreDropsTheLowestDecayedCountAboveTheCapacity() {
        let store = PersonalWords(settings: countSettings(halfLife: 1, capacity: 2))
        settled(store, [hello], increment: 4)  // tick 0
        settled(store, [world], increment: 1)  // tick 1
        settled(store, [ai], increment: 1)     // tick 2: hello 1, world 0.5, ai 1
        XCTAssertNil(store.wordEntry(world))
        XCTAssertNotNil(store.wordEntry(hello))
        XCTAssertNotNil(store.wordEntry(ai))
        settled(store, [the], increment: 1)    // tick 3: hello 0.5 and ai 0.5 tie, the older update goes
        XCTAssertNil(store.wordEntry(hello))
        XCTAssertEqual(store.wordKeys, [ai, the])
        XCTAssertEqual(store.wordEntryCount, 2)

        // Pairs keep twice the capacity.
        let pairs = PersonalWords(settings: countSettings(capacity: 1))
        settled(pairs, [hello, world, ai, the])
        XCTAssertEqual(pairs.pairEntryCount, 2)
        XCTAssertEqual(pairs.wordEntryCount, 1)
    }

    func testTheMassIsTheSumOfTheDecayedCounts() {
        let settings = PersonalWordsSettings(mode: .interpolate, halfLife: 3, minUses: 1, capacity: 3)
        let store = PersonalWords(settings: settings)
        let words = [hello, world, ai, the, nihao, PersonalWordKey.chinese(letters: "hao", text: "好")]
        for step in 0..<60 {
            settled(store, [words[(step * 7) % words.count]], increment: Double(step % 3 + 1))
            for language in PersonalWordKey.Language.allCases {
                let sum = store.wordKeys.filter { $0.language == language }.map { store.wordEntry($0)!.decayedCount }
                    .reduce(0, +)
                XCTAssertEqual(store.mass(language), sum, accuracy: 1e-9)
            }
        }
        for word in store.wordKeys {
            let value = store.wordValue(word, backgroundLogProbability: { -1 })!
            XCTAssertEqual(value, log(store.wordEntry(word)!.decayedCount / store.mass(word.language)), accuracy: 1e-12)
        }
    }

    func testACountReachesTheStoreOnlyWhenItSettles() {
        let store = PersonalWords(settings: countSettings())
        store.commit([hello, world], previous: the, increment: 1)
        XCTAssertNil(store.wordEntry(hello))
        XCTAssertEqual(store.tick, 0)
        store.settle()
        XCTAssertEqual(store.wordEntry(hello)?.uses, 1)
        XCTAssertEqual(store.pairEntry(previous: the, word: hello)?.uses, 1)
        XCTAssertEqual(store.pairEntry(previous: hello, word: world)?.uses, 1)
        XCTAssertEqual(store.tick, 2)
        store.settle()  // nothing pending
        XCTAssertEqual(store.tick, 2)

        store.commit([ai], previous: world, increment: 1)
        XCTAssertEqual(store.cancel(), PersonalWords.PendingCommit(words: [ai], previous: world, increment: 1))
        store.settle()
        XCTAssertNil(store.wordEntry(ai))
        XCTAssertNil(store.pairEntry(previous: world, word: ai))
        XCTAssertEqual(store.tick, 2)
    }

    func testATakeBackRecordsTheTypedWordInsteadOfTheCorrection() {
        var settings = countSettings()
        settings.pickIncrement = 2.5
        settings.correctedIncrement = 0.75
        let store = PersonalWords(settings: settings)
        let typed = PersonalWordKey.english("wrold")
        store.commit([world], previous: the, increment: settings.correctedIncrement)
        store.takeBack(typed: typed, previous: the)
        XCTAssertEqual(store.pending, PersonalWords.PendingCommit(words: [typed], previous: the, increment: 2.5))
        store.settle()
        XCTAssertNil(store.wordEntry(world))
        XCTAssertNil(store.pairEntry(previous: the, word: world))
        XCTAssertEqual(store.wordEntry(typed), PersonalWords.EntryState(decayedCount: 2.5, uses: 1))
        XCTAssertEqual(store.pairEntry(previous: the, word: typed)?.uses, 1)
    }

    private func temporaryFile() throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("PersonalWordsTests-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        return folder.appendingPathComponent("personal-words.plist")
    }

    func testTheStoreComesBackFromItsFileWithTheSameNumbers() throws {
        let url = try temporaryFile()
        let settings = PersonalWordsSettings(mode: .interpolate, halfLife: 5, minUses: 1, capacity: 4)
        let empty = try PersonalWords(settings: settings, fileURL: url)
        XCTAssertEqual(empty.wordEntryCount, 0)
        XCTAssertEqual(empty.tick, 0)

        let store = try PersonalWords(settings: settings, fileURL: url)
        settled(store, [nihao, hello], increment: 3)
        settled(store, [world, ai], previous: hello, increment: 1)
        settled(store, [the, nihao], previous: ai, increment: 0.5)
        try store.save()

        let loaded = try PersonalWords(settings: settings, fileURL: url)
        XCTAssertEqual(loaded.tick, store.tick)
        XCTAssertEqual(loaded.wordKeys, store.wordKeys)
        XCTAssertEqual(loaded.pairKeys.map { [$0.previous, $0.word] }, store.pairKeys.map { [$0.previous, $0.word] })
        // The same operations on both stores give the same numbers, drops included.
        for next in [hello, PersonalWordKey.english("ok"), the] {
            for copy in [store, loaded] { settled(copy, [next], previous: the, increment: 1) }
            XCTAssertEqual(loaded.wordKeys, store.wordKeys)
            for language in PersonalWordKey.Language.allCases { XCTAssertEqual(loaded.mass(language), store.mass(language)) }
            for word in store.wordKeys {
                XCTAssertEqual(loaded.wordEntry(word), store.wordEntry(word))
                XCTAssertEqual(loaded.wordValue(word, backgroundLogProbability: { -2 }),
                               store.wordValue(word, backgroundLogProbability: { -2 }))
            }
            for pair in store.pairKeys {
                XCTAssertEqual(loaded.pairValue(previous: pair.previous, word: pair.word),
                               store.pairValue(previous: pair.previous, word: pair.word))
            }
        }

        // A smaller capacity in the settings drops entries at load.
        var small = settings
        small.capacity = 2
        XCTAssertEqual(try PersonalWords(settings: small, fileURL: url).wordEntryCount, 2)
    }

    func testABrokenFileStopsTheLoad() throws {
        let url = try temporaryFile()
        let settings = countSettings()
        try Data("not a store".utf8).write(to: url)
        XCTAssertThrowsError(try PersonalWords(settings: settings, fileURL: url)) { error in
            guard case PersonalWordsError.brokenFile = error else { return XCTFail("\(error)") }
        }

        try FileManager.default.removeItem(at: url)
        let fresh = try PersonalWords(settings: settings, fileURL: url)
        settled(fresh, [hello, world])
        try fresh.save()
        let good = try Data(contentsOf: url)

        try good.prefix(good.count / 2).write(to: url)
        XCTAssertThrowsError(try PersonalWords(settings: settings, fileURL: url))

        var plist = try XCTUnwrap(PropertyListSerialization.propertyList(from: good, format: nil) as? [String: Any])
        plist["version"] = 2
        try PropertyListSerialization.data(fromPropertyList: plist, format: .binary, options: 0).write(to: url)
        XCTAssertThrowsError(try PersonalWords(settings: settings, fileURL: url)) { error in
            XCTAssertTrue("\(error)".contains("version 2"), "\(error)")
        }

        plist["version"] = 1
        plist["wordCounts"] = [1.0]
        try PropertyListSerialization.data(fromPropertyList: plist, format: .binary, options: 0).write(to: url)
        XCTAssertThrowsError(try PersonalWords(settings: settings, fileURL: url)) { error in
            XCTAssertTrue("\(error)".contains("different lengths"), "\(error)")
        }
    }
}
