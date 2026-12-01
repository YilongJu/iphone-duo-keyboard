import XCTest

@testable import DuoKeyboard

/// A typed "ai" stays as typed (`WordsKeptAsTyped`), after the engine and after the model.
@MainActor
final class WordsKeptAsTypedTests: XCTestCase {
    private static let engine = EnglishTypingEngine(lexicon: TypingLexicon(resource: "lexicon-english", fullCheck: false))
    private static let storeName = "WordsKeptAsTypedTests"

    private var keyboardView: KeyboardView!
    private var document: FakeDocument!
    private var controller: KeyboardTextController!

    override func setUp() {
        super.setUp()
        UserDefaults().removePersistentDomain(forName: Self.storeName)
    }

    override func tearDown() {
        UserDefaults().removePersistentDomain(forName: Self.storeName)
        super.tearDown()
    }

    private func makeController(before: String, favoring word: String?) {
        keyboardView = KeyboardView()
        document = FakeDocument(before: before, after: "")
        let reranker = word.map {
            EnglishReranker(scorer: FakeScorer(answer: FakeScorer.favoring($0)), rule: KeyboardLanguageModel.rule)
        }
        let spellChecker = EngineSpellChecker(
            engine: Self.engine, reranker: reranker, store: UserDefaults(suiteName: Self.storeName)!)
        controller = KeyboardTextController(
            keyboardView: keyboardView, document: document, spellChecker: spellChecker,
            pinyinEngine: { PinyinEngine(dictionaryText: testDictionary) })
    }

    private func type(_ text: String) {
        for character in text {
            controller.keyboardView(keyboardView, insert: String(character))
        }
    }

    func testTheModelCannotTurnAiIntoAnotherWord() {
        for other in ["api", "air", "aid"] {
            makeController(before: "use the ", favoring: other)
            type("ai ")
            XCTAssertEqual(document.text, "use the ai ", other)
        }
    }

    func testTheEngineAloneKeepsAiInATwoWordReading() throws {
        // The engine by itself reads "ai work" as "a work".
        let readings = try XCTUnwrap(Self.engine.readings(previousWord: "does", typed: "ai work", limit: 8))
        XCTAssertEqual(readings.first { $0.chosen }?.text, "a work")
        let kept = WordsKeptAsTyped.keeping(readings, typed: "ai work")
        XCTAssertEqual(kept.first { $0.chosen }?.text, "ai work")
        XCTAssertTrue(kept.allSatisfy { $0.text.split(separator: " ").contains("ai") }, "\(kept.map { $0.text })")
    }

    func testTypedSentencesKeepAiWithoutAModel() {
        makeController(before: "", favoring: nil)
        type("how does ai work ")
        XCTAssertEqual(document.text, "how does ai work ")
        makeController(before: "", favoring: nil)
        type("the ai is good ")
        XCTAssertEqual(document.text, "the ai is good ")
    }

    func testAiTypedInCapitalsStays() {
        makeController(before: "use the ", favoring: "api")
        type("AI ")
        XCTAssertEqual(document.text, "use the AI ")
    }

    func testOtherWordsStillGetCorrected() {
        makeController(before: "", favoring: nil)
        type("teh air ")
        XCTAssertEqual(document.text, "the air ")
    }

    func testReadingsWithoutAiAreLeftAlone() {
        func reading(_ text: String, typed: Bool = false, chosen: Bool = false) -> EnglishReading {
            EnglishReading(text: text, score: 0, slipCost: 0, asTyped: typed, chosen: chosen)
        }
        let readings = [reading("teh", typed: true), reading("the", chosen: true), reading("ten")]
        XCTAssertEqual(WordsKeptAsTyped.keeping(readings, typed: "teh"), readings)
        // A reading must hold "ai" as often as the typed span does.
        let twice = [reading("ai ai", typed: true, chosen: true), reading("ai a"), reading("air ai")]
        XCTAssertEqual(WordsKeptAsTyped.keeping(twice, typed: "ai ai").map { $0.text }, ["ai ai"])
    }
}
