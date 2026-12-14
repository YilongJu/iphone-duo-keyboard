import XCTest

@testable import DuoKeyboard

/// The letter 4-gram model of the auto language mode (`AutoLanguageDetector`) against the numbers
/// of the benchmark in scripts/auto-language. export_letter_model.py wrote the vectors from the
/// same model files that the app ships.
final class AutoLanguageDetectorTests: XCTestCase {
    private static let detector = AutoLanguageDetector.bundled()

    func testTheSwiftModelGivesTheRatiosOfTheBenchmark() throws {
        let url = try XCTUnwrap(Bundle(for: AutoLanguageDetectorTests.self).url(forResource: "auto-language-vectors", withExtension: "tsv"))
        let lines = try String(contentsOf: url, encoding: .utf8).split(separator: "\n").filter { !$0.hasPrefix("#") }
        XCTAssertEqual(lines.count, 315)
        for line in lines {
            let fields = line.split(separator: "\t", omittingEmptySubsequences: false)
            XCTAssertEqual(fields.count, 2, "\(line)")
            let prefix = String(fields[0])
            let expected = try XCTUnwrap(Double(fields[1]))
            let ratio = try XCTUnwrap(Self.detector.logRatio(prefix), prefix)
            XCTAssertEqual(ratio, expected, accuracy: 1e-6, prefix)
        }
    }

    func testTheThresholdsAreTheOnesOfTheStudy() {
        XCTAssertEqual(AutoLanguageDetector.showThreshold, 4.1496, accuracy: 1e-3)
        XCTAssertEqual(AutoLanguageDetector.lean, log(4.0), accuracy: 1e-12)
        XCTAssertLessThan(AutoLanguageDetector.commitThreshold, AutoLanguageDetector.showThreshold)
    }

    func testTheLeanDecidesOnlyTheCloseCalls() {
        let detector = Self.detector
        // "he " is close to even, so the language before decides it.
        XCTAssertFalse(detector.commitsChinese("he ", previousWasChinese: false))
        XCTAssertTrue(detector.commitsChinese("he ", previousWasChinese: true))
        // Clear letters keep their language with either lean.
        for previous in [false, true] {
            XCTAssertTrue(detector.commitsChinese("nihao ", previousWasChinese: previous))
            XCTAssertFalse(detector.commitsChinese("the quick ", previousWasChinese: previous))
            XCTAssertFalse(detector.commitsChinese("you ", previousWasChinese: previous))
        }
    }

    func testClearEnglishInASentenceThatStartedInChineseSwitchesBackFromTwoLetters() {
        let detector = Self.detector
        XCTAssertEqual(AutoLanguageDetector.englishShowThreshold, -3.6755, accuracy: 1e-4)
        XCTAssertLessThan(AutoLanguageDetector.englishShowThreshold, AutoLanguageDetector.commitThreshold)
        // One letter never switches, and "th" is not clearly English yet.
        XCTAssertFalse(detector.showsEnglish("t", previousWasChinese: true))
        XCTAssertFalse(detector.showsEnglish("th", previousWasChinese: true))
        XCTAssertTrue(detector.showsEnglish("tha", previousWasChinese: true))
        // Pinyin letters stay Pinyin.
        for letters in ["ni", "nihao", "wo", "zhong", "xian"] {
            XCTAssertFalse(detector.showsEnglish(letters, previousWasChinese: true), letters)
        }
    }

    func testEnglishChatAbbreviationsStayEnglishAtTheFirstSpace() {
        let detector = Self.detector
        // The letter model reads these as Pinyin initials, so the list keeps them English.
        for word in ["btw", "brb", "fyi", "lmao", "nvm", "smh", "thx", "tldr", "ttyl", "wtf", "plz", "hmm"] {
            for previous in [false, true] {
                XCTAssertFalse(detector.commitsChinese(word + " ", previousWasChinese: previous), "\(word) \(previous)")
            }
        }
        // Pinyin initials that are also short English stay with the model.
        XCTAssertTrue(detector.commitsChinese("jr ", previousWasChinese: false))
        XCTAssertTrue(detector.commitsChinese("nihao ", previousWasChinese: false))
    }

    func testAWordInsideAChineseSentenceIsEnglishOnlyWhenTheLettersSayItClearly() {
        let detector = Self.detector
        let engine = PinyinEngine(dictionaryText: testDictionary)
        func english(_ word: String) -> Bool {
            detector.wordIsEnglish(
                word, isOneSyllable: engine.isOneSyllable(word), parsesAsPinyin: engine.parsesAsPinyin(word),
                readsAsFirstLetters: engine.readsAsFirstLetters(word))
        }
        for word in ["python", "iphone", "github", "deadline", "meeting"] {
            XCTAssertTrue(english(word), word)
        }
        // Pinyin, a single letter, and the first letters of a dictionary word stay Chinese. The
        // full dictionary's "she" (设) reads as English to the letter model, and it stays Chinese
        // as one syllable. The test dictionary holds "men" as its one-syllable case.
        for word in ["nihao", "zhongguo", "women", "xian", "p", "nh", "men"] {
            XCTAssertFalse(english(word), word)
        }
    }

    func testPinyinLettersParseWithAnUnfinishedLastSyllable() {
        let engine = PinyinEngine(dictionaryText: testDictionary)
        XCTAssertTrue(engine.parsesAsPinyin("nihao"))
        XCTAssertTrue(engine.parsesAsPinyin("nih"))
        XCTAssertTrue(engine.parsesAsPinyin("xi'an"))
        XCTAssertFalse(engine.parsesAsPinyin("python"))
        XCTAssertFalse(engine.parsesAsPinyin(""))
        XCTAssertTrue(engine.readsAsFirstLetters("nh"))
        XCTAssertFalse(engine.readsAsFirstLetters("py"))
    }

    func testTextOutsideTheModelGivesNoOdds() {
        XCTAssertNil(Self.detector.logRatio("abc1"))
        XCTAssertNil(Self.detector.logOdds("^a", previousWasChinese: false))
        XCTAssertFalse(Self.detector.commitsChinese("ni-hao ", previousWasChinese: true))
    }

    func testASentenceStartsAfterAMarkOrALineBreak() {
        XCTAssertTrue(AutoLanguageDetector.startsSentence(after: ""))
        XCTAssertTrue(AutoLanguageDetector.startsSentence(after: "Hi. "))
        XCTAssertTrue(AutoLanguageDetector.startsSentence(after: "Really?"))
        XCTAssertTrue(AutoLanguageDetector.startsSentence(after: "\u{4F60}\u{597D}\u{3002}"))
        XCTAssertTrue(AutoLanguageDetector.startsSentence(after: "line\n"))
        XCTAssertFalse(AutoLanguageDetector.startsSentence(after: "hello "))
        XCTAssertFalse(AutoLanguageDetector.startsSentence(after: "\u{4F60}\u{597D}"))
    }

    func testAFileThatIsNotAModelIsRefused() {
        XCTAssertThrowsError(try LetterModel(data: Data("nope, not a model".utf8))) { error in
            XCTAssertEqual(error as? LetterModel.ReadError, .notAModel)
        }
        var cut = Data("CNG1".utf8)
        cut.append(contentsOf: [4, 8, 28, 0])
        XCTAssertThrowsError(try LetterModel(data: cut)) { error in
            XCTAssertEqual(error as? LetterModel.ReadError, .truncated)
        }
    }
}

/// The auto language mode in the keyboard: the language of each sentence comes from its letters,
/// a tap on the language key fixes one sentence, and a long press locks the language.
@MainActor
final class AutoLanguageKeyboardTests: XCTestCase {
    private var keyboardView: KeyboardView!
    private var document: FakeDocument!
    private var controller: KeyboardTextController!
    private var autoOn = true
    private static let lockedKey = "autoLanguageLocked"

    override func setUp() {
        super.setUp()
        UserDefaults.standard.removeObject(forKey: Self.lockedKey)
    }

    override func tearDown() {
        UserDefaults.standard.removeObject(forKey: Self.lockedKey)
        super.tearDown()
    }

    private func makeController(before: String = "") {
        keyboardView = KeyboardView()
        document = FakeDocument(before: before)
        controller = KeyboardTextController(
            keyboardView: keyboardView, document: document, spellChecker: FakeSpellChecker(),
            pinyinEngine: { PinyinEngine(dictionaryText: testDictionary) })
        controller.autoLanguageIsOn = { [unowned self] in self.autoOn }
    }

    private func type(_ text: String) {
        for character in text {
            controller.keyboardView(keyboardView, insert: String(character))
        }
    }

    func testPinyinLettersShowChineseBeforeTheSpaceAndCommitAtTheSpace() {
        makeController()
        type("nih")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "nih")
        // At the fourth letter the letters look like Pinyin, and they move into the Pinyin buffer.
        type("a")
        XCTAssertTrue(controller.chineseMode)
        XCTAssertEqual(controller.pinyinBuffer, "niha")
        XCTAssertEqual(document.markedText, "niha")
        type("o ")
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}")
    }

    func testTheFirstSpaceSwitchesShortPinyin() {
        makeController()
        type("wo")
        XCTAssertFalse(controller.chineseMode)
        type(" ")
        XCTAssertTrue(controller.chineseMode)
        XCTAssertEqual(document.text, "\u{6211}")
    }

    func testEnglishStaysEnglish() {
        makeController()
        type("the quick you ")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "the quick you ")
        makeController()
        type("you ")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "you ")
    }

    func testTheLanguageBeforeLeansTheNextSentence() {
        makeController()
        type("nihao ")
        type(".")
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}\u{3002}")
        // After a Chinese sentence, "he" stays Pinyin.
        type("he ")
        XCTAssertTrue(controller.chineseMode)
        makeController()
        type("he ")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "he ")
    }

    func testClearEnglishSwitchesBackAfterAChineseSentence() {
        makeController()
        type("nihao ")
        type(".")
        type("you ")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}\u{3002}you ")
    }

    /// Types a Chinese sentence and its mark, so the next sentence starts in Chinese mode with no
    /// switch by hand.
    private func typeAChineseSentence() {
        type("nihao ")
        type(".")
        XCTAssertTrue(controller.chineseMode)
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}\u{3002}")
    }

    func testEnglishLettersInASentenceThatStartedInChineseSwitchBackBeforeTheSpace() {
        makeController()
        typeAChineseSentence()
        type("th")
        XCTAssertTrue(controller.chineseMode)
        XCTAssertEqual(controller.pinyinBuffer, "th")
        // At the third letter the letters are clearly English: they go into the field as typed.
        type("a")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(controller.pinyinBuffer, "")
        XCTAssertEqual(document.markedText, "")
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}\u{3002}tha")
        type("nks ")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}\u{3002}thanks ")
    }

    func testLettersThatSwitchBackGetTheCapitalThatTheFieldAsksFor() {
        makeController()
        document.autocapitalizationType = .sentences
        type("nihao ")
        type("\n")
        XCTAssertTrue(controller.chineseMode)
        type("thank")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertTrue(document.text.hasSuffix("\nThank"), document.text)
    }

    func testASwitchBackInAFieldOfCapitalsGivesCapitalsAndTheShift() {
        makeController()
        document.autocapitalizationType = .allCharacters
        typeAChineseSentence()
        type("th")
        // Chinese mode has no automatic shift.
        XCTAssertEqual(keyboardView.shiftState, .off)
        type("a")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}\u{3002}THA")
        // English mode shows the automatic shift of the field at once.
        XCTAssertEqual(keyboardView.shiftState, .on)
    }

    func testTheLettersMoveAtMostOnceBeforeTheFirstSpace() {
        makeController()
        typeAChineseSentence()
        type("tha")
        XCTAssertFalse(controller.chineseMode)
        for _ in 0..<3 { controller.keyboardViewDeleteBackward(keyboardView) }
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}\u{3002}")
        // "nih" looks like Pinyin, but the sentence already moved once, so the letters stay
        // English until the first space chooses.
        type("nih")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(controller.pinyinBuffer, "")
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}\u{3002}nih")
    }

    func testBtwStaysEnglishInEitherLanguage() {
        makeController()
        type("btw ")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "btw ")
        makeController()
        typeAChineseSentence()
        type("btw,")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}\u{3002}btw,")
    }

    func testAPeriodAfterAnAbbreviationKeepsItEnglish() {
        makeController()
        type("dr.")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "dr.")
    }

    func testAMarkDecidesTheLanguageAsASpaceDoes() {
        // English letters at the start of a sentence that started in Chinese stay English.
        makeController()
        typeAChineseSentence()
        type("ok,")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "\u{4F60}\u{597D}\u{3002}ok,")
        // Pinyin letters at the start of a sentence that started in English become Chinese.
        makeController()
        type("wo")
        XCTAssertFalse(controller.chineseMode)
        type(",")
        XCTAssertTrue(controller.chineseMode)
        XCTAssertEqual(document.text, "\u{6211}\u{FF0C}")
    }

    func testATapOnTheLanguageKeyFixesTheSentenceUntilItsEnd() {
        makeController()
        type("niha")
        XCTAssertTrue(controller.chineseMode)
        // The tap puts the letters into the field as typed, and the sentence stays English.
        controller.keyboardView(keyboardView, edit: .toggleLanguage)
        XCTAssertFalse(controller.chineseMode)
        type("o ")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "nihao ")
        // The sentence mark ends the override, and the next sentence is chosen again.
        type(". nihao ")
        XCTAssertTrue(controller.chineseMode)
        XCTAssertEqual(document.text, "nihao. \u{4F60}\u{597D}")
    }

    func testATapMovesEnglishLettersIntoThePinyinBuffer() {
        makeController()
        type("ni")
        XCTAssertFalse(controller.chineseMode)
        controller.keyboardView(keyboardView, edit: .toggleLanguage)
        XCTAssertTrue(controller.chineseMode)
        XCTAssertEqual(controller.pinyinBuffer, "ni")
        XCTAssertEqual(document.text, "ni")
        XCTAssertEqual(document.markedText, "ni")
    }

    func testBackwardAndATapTurnAWrongChineseCommitIntoEnglish() {
        makeController()
        type("wo ")
        XCTAssertEqual(document.text, "\u{6211}")
        // The Backward key brings the letters back, and a tap on the language key puts them in as typed.
        controller.keyboardView(keyboardView, edit: .undo)
        XCTAssertEqual(document.text, "wo")
        controller.keyboardView(keyboardView, edit: .toggleLanguage)
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "wo")
        XCTAssertEqual(controller.pinyinBuffer, "")
    }

    func testALongPressLocksTheLanguageAndASecondOneUnlocksIt() {
        makeController()
        controller.keyboardView(keyboardView, edit: .lockLanguage)
        XCTAssertTrue(controller.autoLanguageLocked)
        XCTAssertEqual(keyboardView.spaceCaption, "English \u{00B7} locked")
        type("nihao ")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "nihao ")
        controller.keyboardView(keyboardView, edit: .lockLanguage)
        XCTAssertFalse(controller.autoLanguageLocked)
        XCTAssertEqual(keyboardView.spaceCaption, "English \u{00B7} auto")
        type(". nihao ")
        XCTAssertTrue(controller.chineseMode)
    }

    func testWithTheSettingOffTheKeyboardKeepsItsLanguage() {
        autoOn = false
        makeController()
        type("nihao ")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "nihao ")
        controller.keyboardView(keyboardView, edit: .lockLanguage)
        XCTAssertFalse(controller.autoLanguageLocked)
    }

    func testTextInsideASentenceIsNotChosenAgain() {
        makeController(before: "hello ")
        type("nihao ")
        XCTAssertFalse(controller.chineseMode)
        XCTAssertEqual(document.text, "hello nihao ")
    }

    func testADeleteKeepsTheSentenceLettersInStep() {
        makeController()
        type("nihx")
        controller.keyboardViewDeleteBackward(keyboardView)
        type("a")
        XCTAssertTrue(controller.chineseMode)
        XCTAssertEqual(controller.pinyinBuffer, "niha")
    }

    func testAnEnglishWordInsideAChineseSentenceGoesInAsTypedWithSpaces() {
        makeController()
        type("wo ")
        XCTAssertEqual(document.text, "\u{6211}")
        type("python")
        XCTAssertEqual(controller.pinyinBuffer, "python")
        type(" ")
        // The keyboard stays in Chinese mode, so the next letters are Pinyin again.
        XCTAssertTrue(controller.chineseMode)
        XCTAssertEqual(document.text, "\u{6211} python ")
        type("ni ")
        XCTAssertEqual(document.text, "\u{6211} python \u{4F60}")
    }

    func testATapOnTheEnglishWordTypesItWithNoSpaceBefore() {
        makeController()
        type("wo python")
        XCTAssertEqual(keyboardView.candidateWords.first, "python")
        controller.keyboardView(keyboardView, didSelectCandidateAt: 0)
        XCTAssertTrue(controller.chineseMode)
        XCTAssertEqual(document.text, "\u{6211}python")
        type("ni ")
        XCTAssertEqual(document.text, "\u{6211}python\u{4F60}")
    }

    func testAMarkEndsAnEnglishWordInsideAChineseSentence() {
        makeController()
        type("wo python,")
        // The mark types the first candidate, as a tap does, so no space goes before the word.
        XCTAssertEqual(document.text, "\u{6211}python\u{FF0C}")
        XCTAssertTrue(controller.chineseMode)
    }

    func testPinyinWordsInsideAChineseSentenceStayChinese() {
        makeController()
        // "men" is an English-looking spelling of a Pinyin syllable, and "nh" is the first
        // letters of 你好.
        type("wo men ")
        XCTAssertEqual(document.text, "\u{6211}\u{4EEC}")
        type("nh ")
        XCTAssertEqual(document.text, "\u{6211}\u{4EEC}\u{4F60}\u{597D}")
    }

    func testADeleteKeepsTheEnglishWordInStep() {
        makeController()
        type("wo pythonx")
        controller.keyboardViewDeleteBackward(keyboardView)
        type(" ")
        XCTAssertEqual(document.text, "\u{6211} python ")
    }

    func testTheWordCheckNeedsTheAutoLanguageMode() {
        autoOn = false
        makeController()
        controller.keyboardView(keyboardView, edit: .toggleLanguage)
        XCTAssertTrue(controller.chineseMode)
        type("wo python ")
        // Without the word check, the space after letters with no candidate types the letters
        // alone, with no space before or after them.
        XCTAssertEqual(document.text, "\u{6211}python")
    }
}
