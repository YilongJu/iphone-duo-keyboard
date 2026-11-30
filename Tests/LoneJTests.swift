import XCTest

@testable import DuoKeyboard

/// A lone "j" right before a space becomes "I" (`KeyboardTextLogic.readingLoneJAsI`).
@MainActor
final class LoneJTests: XCTestCase {
    private var keyboardView: KeyboardView!
    private var document: FakeDocument!
    private var controller: KeyboardTextController!

    private func makeController(before: String) {
        keyboardView = KeyboardView()
        document = FakeDocument(before: before, after: "")
        controller = KeyboardTextController(
            keyboardView: keyboardView, document: document, spellChecker: FakeSpellChecker(),
            pinyinEngine: { PinyinEngine(dictionaryText: testDictionary) })
    }

    private func type(_ text: String) {
        for character in text {
            controller.keyboardView(keyboardView, insert: String(character))
        }
    }

    func testALoneJBeforeASpaceBecomesI() {
        makeController(before: "then ")
        type("j ")
        XCTAssertEqual(document.text, "then I ")
        makeController(before: "")
        type("j think ")
        XCTAssertEqual(document.text, "I think ")
    }

    func testACapitalJBeforeASpaceBecomesI() {
        // The keyboard types the first letter of a sentence as a capital by itself.
        makeController(before: "Done. ")
        type("J ")
        XCTAssertEqual(document.text, "Done. I ")
    }

    func testAJInsideAWordOrBeforeAMarkStays() {
        makeController(before: "")
        type("jam ")
        XCTAssertEqual(document.text, "jam ")
        makeController(before: "")
        type("J. ")
        XCTAssertEqual(document.text, "J. ")
    }

    func testABackspaceRightAfterTheChangeBringsTheJBackAndKeepsIt() {
        makeController(before: "then ")
        type("j ")
        controller.keyboardViewDeleteBackward(keyboardView)
        XCTAssertEqual(document.text, "then j")
        type(" j ")
        XCTAssertEqual(document.text, "then j j ")
    }

    /// The English checker of the bundle, with a settings store of its own.
    private func engineChecker(suite: String, empty: Bool = true) -> (EngineSpellChecker, UserDefaults) {
        let store = UserDefaults(suiteName: suite)!
        if empty { store.removePersistentDomain(forName: suite) }
        let checker = EngineSpellChecker(
            engine: EnglishTypingEngine(
                lexicon: TypingLexicon(resource: "lexicon-english", fullCheck: false),
                wordTable: WordTable(resource: EngineSpellChecker.wordTableResource)),
            reranker: nil, store: store)
        return (checker, store)
    }

    func testASecondTakeBackKeepsAWordUntilTheForgetCommand() {
        let suite = "LoneJTests.kept"
        let (checker, store) = engineChecker(suite: suite)
        defer { store.removePersistentDomain(forName: suite) }
        keyboardView = KeyboardView()
        document = FakeDocument(before: "", after: "")
        controller = KeyboardTextController(
            keyboardView: keyboardView, document: document, spellChecker: checker,
            pinyinEngine: { PinyinEngine(dictionaryText: testDictionary) })
        type("thst ")
        XCTAssertEqual(document.text, "that ")
        // The first take-back brings "thst" back and leaves it as typed this once.
        controller.keyboardViewDeleteBackward(keyboardView)
        XCTAssertEqual(document.text, "thst")
        XCTAssertEqual(keyboardView.spaceCaption, "thst for now, once more keeps it")
        XCTAssertEqual(checker.keptWords, [])
        type(" ")
        XCTAssertEqual(document.text, "thst ")
        // The next "thst" is corrected again, and a second take-back keeps it.
        type("\nthst ")
        XCTAssertEqual(document.text, "thst \nthat ")
        controller.keyboardViewDeleteBackward(keyboardView)
        XCTAssertEqual(keyboardView.spaceCaption, "Kept thst")
        XCTAssertEqual(checker.keptWords, ["thst"])
        XCTAssertTrue(controller.keptWordsLine().contains("1 words stay as typed after a correction was taken back: thst"))
        type(" thst ")
        XCTAssertEqual(document.text, "thst \nthst thst ")
        // The command forgets the kept words, and the next "thst" is corrected again.
        type("\nduo:forget ")
        XCTAssertEqual(checker.keptWords, [])
        XCTAssertNil(store.stringArray(forKey: "englishKeptWords"))
        XCTAssertNil(store.stringArray(forKey: "englishTakenBackOnce"))
        type("thst ")
        XCTAssertEqual(document.text, "thst \nthst thst \nduo:forget that ")
    }

    func testTheCheckerEmptiesTheKeptWordsOfEarlierBuildsOnce() {
        let suite = "LoneJTests.reset"
        let store = UserDefaults(suiteName: suite)!
        store.removePersistentDomain(forName: suite)
        defer { store.removePersistentDomain(forName: suite) }
        // A store of an earlier build: kept words and no mark of the reset.
        store.set(["thst", "whst"], forKey: "englishKeptWords")
        let (first, _) = engineChecker(suite: suite, empty: false)
        XCTAssertEqual(first.keptWords, [])
        XCTAssertEqual(store.integer(forKey: "englishKeptWordsReset"), 1)
        // After the reset, kept words stay.
        first.learn("teh")
        first.learn("teh")
        let (second, _) = engineChecker(suite: suite, empty: false)
        XCTAssertEqual(second.keptWords, ["teh"])
    }

    func testTheRuleReadsTheLastWordOnly() {
        XCTAssertEqual(KeyboardTextLogic.readingLoneJAsI("that j", typedWord: "j", followedBySpace: true), "that I")
        XCTAssertEqual(KeyboardTextLogic.readingLoneJAsI("j", typedWord: "j", followedBySpace: false), "j")
        XCTAssertEqual(KeyboardTextLogic.readingLoneJAsI("jo", typedWord: "jo", followedBySpace: true), "jo")
        XCTAssertEqual(KeyboardTextLogic.readingLoneJAsI("that", typedWord: "j", followedBySpace: true), "that")
    }
}
