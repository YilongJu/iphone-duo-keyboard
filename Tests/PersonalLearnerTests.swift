import UIKit
import XCTest

@testable import DuoKeyboard

/// The personal word counts in the keyboard: the learner with the real typing engines and
/// lexicons, and the commits of `KeyboardTextController` that teach it. The learner steps also run
/// in WSL (scripts/personal-words/engine/learner_check/main.swift).
@MainActor
final class PersonalLearnerTests: XCTestCase {
    private static let pinyinLexicon = TypingLexicon(resource: "lexicon-pinyin", fullCheck: false)
    private static let englishLexicon = TypingLexicon(resource: "lexicon-english", fullCheck: false)
    private static let dictionaryText = PinyinEngine.bundledDictionaryText()
    private let settings = PersonalLearningSettings.keyboard

    private func temporaryFolder() throws -> URL {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("PersonalLearnerTests-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        return folder
    }

    // MARK: The learner

    func testTheCoverOfCommittedLettersGivesTheStoreKeys() {
        let engine = PinyinTypingEngine(lexicon: Self.pinyinLexicon)
        let words = PersonalLearner.chineseWords(letters: "woshixuesheng", text: "\u{6211}\u{662F}\u{5B66}\u{751F}", engine: engine)
        XCTAssertEqual(words?.map(\.key.description), ["zh:wo:\u{6211}", "zh:shi:\u{662F}", "zh:xuesheng:\u{5B66}\u{751F}"])
        XCTAssertNil(PersonalLearner.chineseWords(letters: "shoujj", text: "\u{624B}\u{673A}", engine: engine),
                     "letters with a slip do not spell the text")
        XCTAssertEqual(PersonalLearner.letters(of: "Xi'an"), "xian")
        XCTAssertEqual(PersonalLearner.letters(of: "ni hao"), "nihao")
    }

    func testPicksOfAChineseWordRaiseIt() throws {
        // Mode count with short words under minChars 2, so the value has the closed form below.
        var settings = self.settings
        settings.chinese.store.mode = .count
        settings.chinese.store.gamma = 0.5
        settings.chinese.store.kappa = 1
        settings.chinese.store.minUses = 2
        settings.chinese.store.cap = 1
        settings.chinese.table.minChars = 2
        settings.chinese.table.shortScale = 0.5
        let engine = PinyinTypingEngine(lexicon: Self.pinyinLexicon)
        let learner = PersonalLearner(settings: settings, folder: try temporaryFolder())
        learner.attachChinese(engine)
        XCTAssertNil(engine.personalTable, "an empty store sets no table")
        let before = engine.candidates(for: "shi", limit: 12)
        let target = before[3].text
        for _ in 0..<4 { learner.learnChineseUnit(picks: [("shi", target)], first: before[0].text) }
        XCTAssertNotNil(learner.chinese?.pending, "the last unit waits for the next commit")
        learner.settleAndSave()
        let key = PersonalWordKey.chinese(letters: "shi", text: target)
        let entry = try XCTUnwrap(learner.chinese?.store.wordEntry(key))
        XCTAssertEqual(entry.uses, 4)
        // A one-character word is short under minChars 2, so it gets shortScale of the store's value.
        let number = try XCTUnwrap(engine.wordNumber(spelling: "shi", text: target))
        let full = min(settings.chinese.store.gamma * log1p(entry.decayedCount / settings.chinese.store.kappa),
                       settings.chinese.store.cap)
        XCTAssertEqual(try XCTUnwrap(learner.chinese?.builder.wordValues[number]), full * settings.chinese.table.shortScale,
                       accuracy: 1e-12)
        let after = engine.candidates(for: "shi", limit: 12)
        XCTAssertLessThanOrEqual(try XCTUnwrap(after.firstIndex { $0.text == target }), 3)
        XCTAssertGreaterThan(try XCTUnwrap(after.first { $0.text == target }).personal, 0)
    }

    func testTheStoreComesBackFromItsFile() throws {
        let folder = try temporaryFolder()
        let learner = PersonalLearner(settings: settings, folder: folder)
        learner.attachChinese(PinyinTypingEngine(lexicon: Self.pinyinLexicon))
        learner.attachEnglish(EnglishTypingEngine(lexicon: Self.englishLexicon))
        let nihao = "\u{4F60}\u{597D}"
        learner.learnChineseUnit(picks: [("nihao", nihao)], first: nihao)
        learner.learnEnglishWords(typed: ["hello"], shown: ["hello"], final: ["hello"], previousWord: "", rereadsWaitingWord: false)
        learner.settleAndSave()
        XCTAssertTrue(FileManager.default.fileExists(atPath: folder.appendingPathComponent(PersonalLearner.chineseFileName).path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: folder.appendingPathComponent(PersonalLearner.englishFileName).path))
        let reloaded = PersonalLearner(settings: settings, folder: folder)
        reloaded.attachChinese(PinyinTypingEngine(lexicon: Self.pinyinLexicon))
        reloaded.attachEnglish(EnglishTypingEngine(lexicon: Self.englishLexicon))
        let key = PersonalWordKey.chinese(letters: "nihao", text: nihao)
        XCTAssertEqual(reloaded.chinese?.store.wordEntry(key), learner.chinese?.store.wordEntry(key))
        XCTAssertEqual(reloaded.english?.store.wordEntry(.english("hello")), learner.english?.store.wordEntry(.english("hello")))
    }

    func testTheFixCountsFileComesBackAndABrokenFileThrows() throws {
        let url = try temporaryFolder().appendingPathComponent("fixes.plist")
        let fixes = [PersonalWordKey.chinese(letters: "shi", text: "\u{4E8B}").serialized: 3]
        try PersonalLearner.saveFixes(fixes, to: url)
        XCTAssertEqual(try PersonalLearner.loadFixes(url), fixes)
        try Data("broken".utf8).write(to: url)
        XCTAssertThrowsError(try PersonalLearner.loadFixes(url)) { error in
            guard case PersonalWordsError.brokenFile = error else { return XCTFail("\(error)") }
        }
    }

    func testEnglishWordsCountByHowTheyCameOut() throws {
        let engine = EnglishTypingEngine(lexicon: Self.englishLexicon)
        let learner = PersonalLearner(settings: settings, folder: try temporaryFolder())
        learner.attachEnglish(engine)
        let s = settings.english.store
        learner.learnEnglishWords(typed: ["hello"], shown: ["hello"], final: ["hello"], previousWord: "", rereadsWaitingWord: false)
        learner.learnEnglishWords(typed: ["wrold"], shown: ["wrold"], final: ["world"], previousWord: "hello", rereadsWaitingWord: false)
        learner.learnEnglishPick("tomorrow", previousWord: "world", replacesWaitingWord: false)
        learner.settleAndSave()
        let store = try XCTUnwrap(learner.english?.store)
        XCTAssertEqual(try XCTUnwrap(store.wordEntry(.english("hello"))).decayedCount, s.typedIncrement, accuracy: 1e-2)
        XCTAssertEqual(try XCTUnwrap(store.wordEntry(.english("world"))).decayedCount, s.correctedIncrement, accuracy: 1e-2)
        XCTAssertEqual(try XCTUnwrap(store.wordEntry(.english("tomorrow"))).decayedCount, s.pickIncrement, accuracy: 1e-2)
        XCTAssertEqual(store.pairEntry(previous: .english("hello"), word: .english("world"))?.uses, 1)
        XCTAssertNil(store.wordEntry(.english("wrold")))

        // A take-back of a correction counts the typed word as a pick, in place of the correction.
        learner.learnEnglishWords(typed: ["teh"], shown: ["teh"], final: ["the"], previousWord: "", rereadsWaitingWord: false)
        // The field shows "the " when the take-back starts, and the take-back removes those 4 characters.
        learner.locateWaitingUnit(textBeforeCursor: "the ")
        learner.takeBackEnglish(typed: ["teh"], removing: 4)
        learner.settleAndSave()
        XCTAssertNil(store.wordEntry(.english("the")))
        XCTAssertEqual(try XCTUnwrap(store.wordEntry(.english("teh"))).decayedCount, s.pickIncrement, accuracy: 1e-2)

        // Two words read together: the new reading takes the place of the waiting first word.
        learner.learnEnglishWords(typed: ["th"], shown: ["th"], final: ["th"], previousWord: "", rereadsWaitingWord: false)
        learner.learnEnglishWords(typed: ["th", "e"], shown: ["th", "e"], final: ["the"], previousWord: "", rereadsWaitingWord: false)
        learner.settleAndSave()
        XCTAssertNil(store.wordEntry(.english("th")))
        XCTAssertEqual(store.wordEntry(.english("the"))?.uses, 1)
    }

    func testTheLearnerSetsTheEnglishTableAgainAfterTheSupplementChanges() throws {
        let engine = EnglishTypingEngine(lexicon: Self.englishLexicon)
        let learner = PersonalLearner(settings: settings, folder: try temporaryFolder())
        learner.attachEnglish(engine)
        for _ in 0..<3 { learner.learnEnglishWords(typed: ["hello"], shown: ["hello"], final: ["hello"], previousWord: "", rereadsWaitingWord: false) }
        learner.settleAndSave()
        XCTAssertNotNil(engine.personalTable)
        engine.setSupplement(TypingLexicon(resource: "supplement-ai-software", fullCheck: false))
        XCTAssertNil(engine.personalTable)
        learner.englishWordNumbersChanged()
        XCTAssertNotNil(engine.personalTable)
    }

    // MARK: The personal weight of the model rules

    func testThePersonalWeightAddsThePersonalPartToTheChineseRule() {
        var rule = ChineseRerankRule(weight: 0.5, margin: 0)
        XCTAssertEqual(rule, ChineseRerankRule.bundled, "personal weight 0 keeps the rule of the benchmark")
        XCTAssertEqual(rule.choose(engineScores: [0, -1], logProbabilities: [0, 0], personalParts: [0, 2]), 0)
        rule.personalWeight = 1
        XCTAssertEqual(rule.choose(engineScores: [0, -1], logProbabilities: [0, 0], personalParts: [0, 2]), 1)
        XCTAssertEqual(rule.choose(engineScores: [0, -1], logProbabilities: [0, 0]), 0, "no parts, no personal term")
    }

    func testThePersonalWeightAddsThePersonalPartToTheEnglishRule() {
        var rule = KeyboardLanguageModel.rule
        let reading = EnglishReading(text: "hello", score: -3, slipCost: 0, asTyped: true, chosen: true, personal: 2)
        let score = CandidateScore(logProbability: -2, spaceAfter: -1)
        let plain = rule.combined(reading, score)
        rule.personalWeight = 0.5
        XCTAssertEqual(rule.combined(reading, score), plain + 1, accuracy: 1e-12)
    }

    // MARK: The commits of the keyboard

    private var keyboardView: KeyboardView!
    private var document: FakeDocument!
    private var controller: KeyboardTextController!
    private var learner: PersonalLearner!
    private var decoder: PinyinTypingEngine!

    /// A controller in Chinese mode with the bundled dictionary and typing engine, and a learner
    /// with both engines. The English corrections come from `FakeSpellChecker`.
    private func makeController(chinese: Bool) throws {
        keyboardView = KeyboardView()
        document = FakeDocument(before: "", after: "")
        learner = PersonalLearner(settings: settings, folder: try temporaryFolder())
        learner.attachEnglish(EnglishTypingEngine(lexicon: Self.englishLexicon))
        let decoder = PinyinTypingEngine(lexicon: Self.pinyinLexicon)
        self.decoder = decoder
        controller = KeyboardTextController(
            keyboardView: keyboardView, document: document, spellChecker: FakeSpellChecker(),
            pinyinEngine: {
                let engine = PinyinEngine(dictionaryText: PersonalLearnerTests.dictionaryText)
                engine.decoder = decoder
                return engine
            })
        controller.personalLearner = learner
        if chinese { controller.keyboardView(keyboardView, edit: .toggleLanguage) }
    }

    private func type(_ text: String) {
        for character in text {
            controller.keyboardView(keyboardView, insert: String(character))
        }
    }

    func testAPickedCandidateCountsAsAPickAtTheNextCommit() throws {
        try makeController(chinese: true)
        type("shi")
        // A one-character candidate of all the letters among the first 9, other than the first.
        let row = PinyinEngine(dictionaryText: Self.dictionaryText)
        row.decoder = decoder
        let shown = Array(row.candidates(for: "shi").prefix(9))
        let index = try XCTUnwrap(shown.indices.dropFirst().first { shown[$0].consumedLetters == 3 && shown[$0].word.count == 1 })
        let target = shown[index].word
        // A number key picks the candidate at its place.
        type(String(index + 1))
        XCTAssertEqual(document.text, target)
        let key = PersonalWordKey.chinese(letters: "shi", text: target)
        XCTAssertNil(learner.chinese?.store.wordEntry(key), "the pick waits for the next commit")
        type("wo ")
        let entry = try XCTUnwrap(learner.chinese?.store.wordEntry(key))
        XCTAssertEqual(entry.decayedCount, settings.chinese.store.pickIncrement, accuracy: 1e-2)
        // The first candidate of the next unit counts with defaultIncrement once the keyboard goes away.
        let woText = String(document.text.dropFirst(target.count))
        controller.cancelPendingEdits()
        let woKey = PersonalWordKey.chinese(letters: "wo", text: woText)
        let wo = try XCTUnwrap(learner.chinese?.store.wordEntry(woKey))
        XCTAssertEqual(wo.decayedCount, settings.chinese.store.defaultIncrement, accuracy: 1e-2)
        XCTAssertEqual(learner.chinese?.store.pairEntry(previous: key, word: woKey)?.uses, 1,
                       "the pair across the two units counts")
    }

    func testTheBackwardKeyCancelsTheWaitingUnit() throws {
        try makeController(chinese: true)
        type("nihao ")
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}")
        controller.keyboardView(keyboardView, edit: .undo)
        XCTAssertEqual(controller.pinyinBuffer, "nihao")
        controller.cancelPendingEdits()
        XCTAssertEqual(learner.chinese?.store.wordEntryCount, 0)
    }

    func testAMarkThatEndsASentenceLeavesNoPair() throws {
        try makeController(chinese: true)
        type("nihao ")
        type(".")
        type("nihao ")
        controller.cancelPendingEdits()
        let nihao = PersonalWordKey.chinese(letters: "nihao", text: "\u{4F60}\u{597D}")
        XCTAssertEqual(learner.chinese?.store.wordEntry(nihao)?.uses, 2)
        XCTAssertEqual(learner.chinese?.store.pairEntryCount, 0)
    }

    func testAFieldWithoutAutocorrectionTeachesNothing() throws {
        try makeController(chinese: true)
        document.allowsAutocorrection = false
        type("nihao wo ")
        controller.cancelPendingEdits()
        XCTAssertEqual(learner.chinese?.store.wordEntryCount, 0)
        try makeController(chinese: false)
        document.allowsAutocorrection = false
        type("hello world ")
        controller.cancelPendingEdits()
        XCTAssertEqual(learner.english?.store.wordEntryCount, 0)
    }

    func testEnglishWordsCountAsTypedOrCorrectedAndATakeBackAsAPick() throws {
        try makeController(chinese: false)
        controller.backspaceTakesBackCorrection = { true }
        type("hello teh ")
        // The two words are read together, so "hello" waits with the correction.
        XCTAssertEqual(document.text, "hello the ")
        let store = try XCTUnwrap(learner.english?.store)
        XCTAssertNil(store.wordEntry(.english("hello")))
        // The backspace takes the correction back, and the typed word counts as a pick.
        controller.keyboardViewDeleteBackward(keyboardView)
        XCTAssertEqual(document.text, "hello teh")
        controller.cancelPendingEdits()
        XCTAssertEqual(try XCTUnwrap(store.wordEntry(.english("hello"))).decayedCount,
                       settings.english.store.typedIncrement, accuracy: 1e-2)
        XCTAssertNil(store.wordEntry(.english("the")))
        XCTAssertEqual(try XCTUnwrap(store.wordEntry(.english("teh"))).decayedCount,
                       settings.english.store.pickIncrement, accuracy: 1e-2)
        XCTAssertEqual(store.pairEntry(previous: .english("hello"), word: .english("teh"))?.uses, 1)
    }

    func testAWordOfTheStripCountsAsAPick() throws {
        try makeController(chinese: false)
        type("hello wor")
        controller.keyboardView(keyboardView, didSelectPredictedWord: "world")
        XCTAssertEqual(document.text, "hello world ")
        controller.cancelPendingEdits()
        let store = try XCTUnwrap(learner.english?.store)
        XCTAssertEqual(try XCTUnwrap(store.wordEntry(.english("world"))).decayedCount,
                       settings.english.store.pickIncrement, accuracy: 1e-2)
        XCTAssertEqual(store.pairEntry(previous: .english("hello"), word: .english("world"))?.uses, 1)
    }

    // MARK: Deletes, take-backs and fields that teach nothing

    /// The texts of the Chinese words in the store.
    private func chineseTexts() throws -> [String] {
        try XCTUnwrap(learner.chinese?.store).serializedWordKeys.compactMap { PersonalWordKey(serialized: $0)?.text }
    }

    /// The number key of the first of the first 9 candidates of `letters` that covers `consumed` letters.
    private func numberKey(letters: String, consumed: Int) throws -> (key: String, word: String) {
        let row = PinyinEngine(dictionaryText: Self.dictionaryText)
        row.decoder = decoder
        let shown = Array(row.candidates(for: letters).prefix(9))
        let index = try XCTUnwrap(shown.indices.first { shown[$0].consumedLetters == consumed })
        return (String(index + 1), shown[index].word)
    }

    func testTheDeleteKeyCancelsTheWaitingWord() throws {
        try makeController(chinese: false)
        type("form ")
        for _ in 0..<5 { controller.keyboardViewDeleteBackward(keyboardView) }
        type("from ")
        controller.cancelPendingEdits()
        let store = try XCTUnwrap(learner.english?.store)
        XCTAssertNil(store.wordEntry(.english("form")))
        XCTAssertEqual(store.wordEntry(.english("from"))?.uses, 1)
    }

    func testShiftWithTheBackspaceCancelsTheWaitingWord() throws {
        try makeController(chinese: false)
        type("form ")
        controller.keyboardViewDeleteWordBackward(keyboardView)
        XCTAssertEqual(document.text, "")
        type("from ")
        controller.cancelPendingEdits()
        let store = try XCTUnwrap(learner.english?.store)
        XCTAssertNil(store.wordEntry(.english("form")))
        XCTAssertEqual(store.wordEntry(.english("from"))?.uses, 1)
    }

    func testAWordReadAgainAfterADeleteOfItsSpaceCountsOnce() throws {
        try makeController(chinese: false)
        type("hello ")
        controller.keyboardViewDeleteBackward(keyboardView)
        type(" ")
        XCTAssertEqual(document.text, "hello ")
        controller.cancelPendingEdits()
        XCTAssertEqual(learner.english?.store.wordEntry(.english("hello"))?.uses, 1)
    }

    func testTheBackwardKeyOnALaterLetterKeepsTheWaitingWord() throws {
        try makeController(chinese: false)
        type("photo o")
        controller.keyboardView(keyboardView, edit: .undo)
        XCTAssertEqual(document.text, "photo ")
        controller.cancelPendingEdits()
        XCTAssertEqual(learner.english?.store.wordEntry(.english("photo"))?.uses, 1)
    }

    func testTheBackwardKeyCancelsTheSecondOfTwoWordsReadTogether() throws {
        try makeController(chinese: false)
        type("hello world ")
        controller.keyboardView(keyboardView, edit: .undo)
        XCTAssertEqual(document.text, "hello ")
        controller.cancelPendingEdits()
        let store = try XCTUnwrap(learner.english?.store)
        XCTAssertEqual(store.wordEntry(.english("hello"))?.uses, 1, "the first word is still in the field")
        XCTAssertNil(store.wordEntry(.english("world")))
        XCTAssertEqual(store.pairEntryCount, 0)
    }

    func testTheBackwardKeyCancelsAWordCompletedFromTheStrip() throws {
        try makeController(chinese: false)
        type("hello wor")
        controller.keyboardView(keyboardView, didSelectPredictedWord: "world")
        controller.keyboardView(keyboardView, edit: .undo)
        XCTAssertEqual(document.text, "hello wor")
        controller.cancelPendingEdits()
        let store = try XCTUnwrap(learner.english?.store)
        XCTAssertNil(store.wordEntry(.english("world")))
        XCTAssertEqual(store.wordEntry(.english("hello"))?.uses, 1)
    }

    func testRedoBringsBackTheCountOfTheCorrection() throws {
        try makeController(chinese: false)
        type("teh ")
        XCTAssertEqual(document.text, "the ")
        controller.keyboardView(keyboardView, edit: .undo)
        XCTAssertEqual(document.text, "teh ")
        controller.keyboardView(keyboardView, edit: .redo)
        XCTAssertEqual(document.text, "the ")
        controller.cancelPendingEdits()
        let store = try XCTUnwrap(learner.english?.store)
        XCTAssertNil(store.wordEntry(.english("teh")))
        XCTAssertEqual(try XCTUnwrap(store.wordEntry(.english("the"))).decayedCount,
                       settings.english.store.correctedIncrement, accuracy: 1e-2)
    }

    func testAFieldForAPasswordTeachesNothing() throws {
        try makeController(chinese: false)
        document.allowsLearning = false
        type("sunshinedog ")
        controller.cancelPendingEdits()
        XCTAssertEqual(learner.english?.store.wordEntryCount, 0)
    }

    func testTheBackwardKeyOnALetterKeepsTheEarlierPick() throws {
        try makeController(chinese: true)
        type("nihao")
        let pick = try numberKey(letters: "nihao", consumed: 2)
        type(pick.key)
        XCTAssertEqual(controller.pinyinBuffer, "hao")
        type("m")
        controller.keyboardView(keyboardView, edit: .undo)
        XCTAssertEqual(controller.pinyinBuffer, "hao")
        type(" ")
        controller.cancelPendingEdits()
        XCTAssertTrue(try chineseTexts().contains { $0.contains(pick.word) }, "the pick before the letter counts")
    }

    func testDeletedPicksDoNotCount() throws {
        try makeController(chinese: true)
        type("womenshi")
        let pick = try numberKey(letters: "womenshi", consumed: 5)
        type(pick.key)
        XCTAssertEqual(controller.pinyinBuffer, "shi")
        // The letters go, then the picked text.
        for _ in 0..<(3 + pick.word.count) { controller.keyboardViewDeleteBackward(keyboardView) }
        XCTAssertEqual(document.text, "")
        type("tamen ")
        controller.cancelPendingEdits()
        XCTAssertFalse(try chineseTexts().contains(pick.word))
        XCTAssertEqual(learner.chinese?.store.pairEntryCount, 0)
    }
}
