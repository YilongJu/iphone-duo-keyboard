import XCTest

@testable import DuoKeyboard

/// The list of kept words (`KeptWords`), which the app's page Kept words changes and the
/// keyboard reads.
@MainActor
final class KeptWordsTests: XCTestCase {
    private static let sharedSuite = "KeptWordsTests.shared"
    private static let localSuite = "KeptWordsTests.local"
    private var shared: UserDefaults!
    private var local: UserDefaults!

    override func setUp() {
        super.setUp()
        shared = UserDefaults(suiteName: Self.sharedSuite)!
        local = UserDefaults(suiteName: Self.localSuite)!
        shared.removePersistentDomain(forName: Self.sharedSuite)
        local.removePersistentDomain(forName: Self.localSuite)
    }

    override func tearDown() {
        shared.removePersistentDomain(forName: Self.sharedSuite)
        local.removePersistentDomain(forName: Self.localSuite)
        super.tearDown()
    }

    private func checker(keptWordStore: UserDefaults?) -> EngineSpellChecker {
        EngineSpellChecker(
            engine: EnglishTypingEngine(lexicon: TypingLexicon(resource: "lexicon-english", fullCheck: false)),
            reranker: nil, store: local, keptWordStore: keptWordStore)
    }

    func testASecondTakeBackKeepsAWord() {
        let list = KeptWords(store: shared)
        list.learn("Thst")
        XCTAssertEqual(list.words, [])
        XCTAssertEqual(list.takenBackOnce, ["thst"])
        list.learn("thst")
        XCTAssertEqual(list.words, ["thst"])
        XCTAssertEqual(list.takenBackOnce, [])
        XCTAssertTrue(list.contains("THST"))
    }

    func testAWordWithACapitalInsideIsKeptAtTheFirstTakeBack() {
        let list = KeptWords(store: shared)
        list.learn("pyTorch")
        XCTAssertEqual(list.words, ["pytorch"])
        XCTAssertEqual(list.takenBackOnce, [])
        // A capital at the first letter only still waits for the second take-back.
        list.learn("Whst")
        XCTAssertEqual(list.words, ["pytorch"])
        XCTAssertEqual(list.takenBackOnce, ["whst"])
    }

    func testTheAppAddsChangesAndDeletesWords() {
        let list = KeptWords(store: shared)
        list.learn("whst")
        list.add("whst")
        list.add("pytorch")
        XCTAssertEqual(list.words, ["pytorch", "whst"])
        // A word the person adds is no longer waiting for its second take-back.
        XCTAssertEqual(list.takenBackOnce, [])
        list.replace("pytorch", with: "jax")
        XCTAssertEqual(list.words, ["jax", "whst"])
        list.remove("whst")
        XCTAssertEqual(list.words, ["jax"])
        list.learn("teh")
        XCTAssertEqual(list.removeAll(), 1)
        XCTAssertEqual(list.words, [])
        XCTAssertEqual(list.takenBackOnce, [])
    }

    func testAWordOfTheListIsOneWordWithoutSpaces() {
        XCTAssertEqual(KeptWords.word(from: "  Thst \n"), "thst")
        XCTAssertEqual(KeptWords.word(from: "don;t"), "don;t")
        XCTAssertNil(KeptWords.word(from: "   "))
        XCTAssertNil(KeptWords.word(from: "two words"))
    }

    func testTheKeyboardReadsAWordThatTheAppAddedWhileItRuns() {
        let checker = checker(keptWordStore: shared)
        XCTAssertFalse(checker.keeps("thst"))
        // The app writes to the shared store, apart from the checker.
        KeptWords(store: shared).add("thst")
        XCTAssertTrue(checker.keeps("thst"))
        XCTAssertEqual(checker.keptWords, ["thst"])
    }

    func testTheWordsOfTheKeyboardsOwnStoreMoveToTheSharedStore() {
        local.set(1, forKey: "englishKeptWordsReset")
        local.set(["thst"], forKey: "englishKeptWords")
        local.set(["teh"], forKey: "englishTakenBackOnce")
        shared.set(["whst"], forKey: "englishKeptWords")
        let checker = checker(keptWordStore: shared)
        XCTAssertEqual(checker.keptWords, ["thst", "whst"])
        XCTAssertEqual(KeptWords(store: shared).takenBackOnce, ["teh"])
        XCTAssertNil(local.stringArray(forKey: "englishKeptWords"))
        XCTAssertNil(local.stringArray(forKey: "englishTakenBackOnce"))
        // A take-back counts in the shared store.
        checker.learn("teh")
        XCTAssertEqual(KeptWords(store: shared).words, ["teh", "thst", "whst"])
    }

    func testWithoutASharedStoreTheWordsStayInTheKeyboardsOwnStore() {
        local.set(1, forKey: "englishKeptWordsReset")
        let checker = checker(keptWordStore: nil)
        checker.learn("thst")
        checker.learn("thst")
        XCTAssertEqual(local.stringArray(forKey: "englishKeptWords"), ["thst"])
        XCTAssertNil(shared.stringArray(forKey: "englishKeptWords"))
    }
}
