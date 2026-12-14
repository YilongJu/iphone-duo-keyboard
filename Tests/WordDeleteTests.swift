import UIKit
import XCTest

@testable import DuoKeyboard

/// Shift with the backspace: a finger on a shift key and a finger on the backspace together
/// delete the word before the cursor, or in Chinese the Pinyin letters of the last character.
@MainActor
final class WordDeleteTests: XCTestCase {
    private var keyboardView: KeyboardView!
    private var document: FakeDocument!
    private var controller: KeyboardTextController!

    private func makeController(before: String = "", chinese: Bool = false) {
        keyboardView = KeyboardView()
        document = FakeDocument(before: before)
        controller = KeyboardTextController(
            keyboardView: keyboardView, document: document, spellChecker: FakeSpellChecker(),
            pinyinEngine: { PinyinEngine(dictionaryText: testDictionary) })
        if chinese { controller.keyboardView(keyboardView, edit: .toggleLanguage) }
    }

    private func type(_ text: String) {
        for character in text {
            controller.keyboardView(keyboardView, insert: String(character))
        }
    }

    private func deleteWord() {
        controller.keyboardViewDeleteWordBackward(keyboardView)
    }

    // MARK: The word rule

    func testTheWordRuleTakesTheLastWordWithTheSpacesAndMarksAfterIt() {
        XCTAssertEqual(KeyboardTextLogic.wordDeleteLength(before: ""), 0)
        XCTAssertEqual(KeyboardTextLogic.wordDeleteLength(before: "hello world"), 5)
        XCTAssertEqual(KeyboardTextLogic.wordDeleteLength(before: "hello world "), 6)
        XCTAssertEqual(KeyboardTextLogic.wordDeleteLength(before: "Hello, world! "), 7)
        XCTAssertEqual(KeyboardTextLogic.wordDeleteLength(before: "I don't"), 5)
        // A line break goes alone, and the delete stops at a line break.
        XCTAssertEqual(KeyboardTextLogic.wordDeleteLength(before: "one\n"), 1)
        XCTAssertEqual(KeyboardTextLogic.wordDeleteLength(before: "one\ntwo"), 3)
        XCTAssertEqual(KeyboardTextLogic.wordDeleteLength(before: "one\n  "), 2)
        // Chinese text loses a dictionary word.
        XCTAssertEqual(KeyboardTextLogic.wordDeleteLength(before: "\u{6211}\u{4EEC}\u{53BB}\u{516C}\u{56ED}\u{3002}"), 3)
    }

    // MARK: English

    func testTheChordDeletesTheWordBeforeTheCursor() {
        makeController(before: "Hello, world! ")
        deleteWord()
        XCTAssertEqual(document.text, "Hello, ")
        deleteWord()
        XCTAssertEqual(document.text, "")
        // A further chord on an empty field changes nothing.
        deleteWord()
        XCTAssertEqual(document.text, "")
    }

    func testTheChordTakesBackNoCorrection() {
        makeController()
        type("teh ")
        XCTAssertEqual(document.text, "the ")
        deleteWord()
        XCTAssertEqual(document.text, "")
    }

    func testTheBackwardKeyBringsTheDeletedWordBack() {
        makeController(before: "good morning")
        deleteWord()
        XCTAssertEqual(document.text, "good ")
        controller.keyboardView(keyboardView, edit: .undo)
        XCTAssertEqual(document.text, "good morning")
    }

    // MARK: Chinese

    func testTheChordDeletesThePinyinLettersOfTheLastCharacter() {
        makeController(chinese: true)
        type("nihao")
        deleteWord()
        XCTAssertEqual(controller.pinyinBuffer, "ni")
        XCTAssertEqual(document.markedText, "ni")
        deleteWord()
        XCTAssertEqual(controller.pinyinBuffer, "")
        XCTAssertEqual(document.text, "")
        // An apostrophe goes with the syllable after it.
        makeController(chinese: true)
        type("xi'an")
        deleteWord()
        XCTAssertEqual(controller.pinyinBuffer, "xi")
        // The start of a syllable goes as one character.
        makeController(chinese: true)
        type("nihaozh")
        deleteWord()
        XCTAssertEqual(controller.pinyinBuffer, "nihao")
        // A capital stays on the letters that stay.
        makeController(chinese: true)
        type("ZhongGuo")
        deleteWord()
        XCTAssertEqual(controller.pinyinBuffer, "Zhong")
    }

    func testTheChordLeavesTheTextBeforeTheLetters() {
        makeController(before: "\u{6211}", chinese: true)
        type("ni")
        deleteWord()
        XCTAssertEqual(document.text, "\u{6211}")
        XCTAssertEqual(controller.pinyinBuffer, "")
    }

    func testWithNoLettersTheChordDeletesAChineseWord() {
        makeController(before: "\u{6211}\u{4EEC}\u{53BB}\u{516C}\u{56ED}\u{3002}", chinese: true)
        deleteWord()
        XCTAssertEqual(document.text, "\u{6211}\u{4EEC}\u{53BB}")
    }

    func testTheLettersOfTheLastCharacter() {
        let engine = PinyinEngine(dictionaryText: testDictionary)
        XCTAssertEqual(engine.lettersOfLastCharacter(in: "nihao"), 3)
        XCTAssertEqual(engine.lettersOfLastCharacter(in: "zhongguo"), 3)
        XCTAssertEqual(engine.lettersOfLastCharacter(in: "xian"), 4)
        XCTAssertEqual(engine.lettersOfLastCharacter(in: "xi'an"), 3)
        XCTAssertEqual(engine.lettersOfLastCharacter(in: "xi'"), 3)
        XCTAssertEqual(engine.lettersOfLastCharacter(in: "nihaozh"), 2)
        XCTAssertEqual(engine.lettersOfLastCharacter(in: "nhao"), 3)
        XCTAssertEqual(engine.lettersOfLastCharacter(in: "q"), 1)
        XCTAssertEqual(engine.lettersOfLastCharacter(in: "'"), 1)
    }
}

/// The chord on the keys: which finger comes down first, what the shift state does, and how a
/// held backspace repeats.
@MainActor
final class WordDeleteTouchTests: XCTestCase {
    private var keyboardView: KeyboardView!
    private var recorder: RecordingKeyboardDelegate!

    /// The keyboard width of the folded phone and of the open phone in portrait, in points.
    private static let compactWidth: CGFloat = 466
    private static let wideWidth: CGFloat = 669

    private func makeKeyboard(width: CGFloat = compactWidth) {
        let height = KeyboardView.preferredHeight(
            forWidth: width, compactHeight: false, device: .phone, landscape: false)
        keyboardView = KeyboardView(frame: CGRect(x: 0, y: 0, width: width, height: height))
        keyboardView.setNeedsLayout()
        keyboardView.layoutIfNeeded()
        recorder = RecordingKeyboardDelegate()
        keyboardView.delegate = recorder
    }

    /// The middles of the keys of a kind on screen, from left to right.
    private func places(of kind: KeyKind) -> [CGPoint] {
        keyboardView.subviews.compactMap { $0 as? KeyView }
            .filter { !$0.isHidden && $0.key.kind == kind }
            .map { CGPoint(x: $0.hitFrame.midX, y: $0.hitFrame.midY) }
            .sorted { $0.x < $1.x }
    }

    private func press(_ point: CGPoint) -> FakeTouch {
        let touch = FakeTouch(at: point)
        keyboardView.touchesBegan([touch], with: nil)
        return touch
    }

    private func lift(_ touch: FakeTouch) {
        keyboardView.touchesEnded([touch], with: nil)
    }

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    func testShiftThenTheBackspaceDeletesAWordAndLeavesShiftOff() throws {
        makeKeyboard()
        let shift = try XCTUnwrap(places(of: .shift).first)
        let backspace = try XCTUnwrap(places(of: .backspace).first)
        let shiftTouch = press(shift)
        let backspaceTouch = press(backspace)
        XCTAssertEqual(recorder.deletes, ["word"])
        XCTAssertEqual(keyboardView.shiftState, .off)
        lift(backspaceTouch)
        lift(shiftTouch)
        XCTAssertEqual(keyboardView.shiftState, .off)
        // The next tap on shift turns shift on, and does not lock it.
        lift(press(shift))
        XCTAssertEqual(keyboardView.shiftState, .on)
    }

    func testTheChordKeepsCapsLock() throws {
        makeKeyboard()
        let shift = try XCTUnwrap(places(of: .shift).first)
        let backspace = try XCTUnwrap(places(of: .backspace).first)
        lift(press(shift))
        lift(press(shift))
        XCTAssertEqual(keyboardView.shiftState, .locked)
        let shiftTouch = press(shift)
        lift(press(backspace))
        lift(shiftTouch)
        XCTAssertEqual(recorder.deletes, ["word"])
        XCTAssertEqual(keyboardView.shiftState, .locked)
    }

    func testTheBackspaceThenShiftDeletesAWordToo() throws {
        makeKeyboard()
        let shift = try XCTUnwrap(places(of: .shift).first)
        let backspace = try XCTUnwrap(places(of: .backspace).first)
        let backspaceTouch = press(backspace)
        let shiftTouch = press(shift)
        XCTAssertEqual(recorder.deletes, ["character", "word"])
        XCTAssertEqual(keyboardView.shiftState, .off)
        lift(shiftTouch)
        lift(backspaceTouch)
        XCTAssertEqual(keyboardView.shiftState, .off)
    }

    func testTheBackspaceShowsAFilledIconWhileAFingerRestsOnShift() throws {
        makeKeyboard()
        let shift = try XCTUnwrap(places(of: .shift).first)
        let backspaceKey = try XCTUnwrap(keyboardView.subviews.compactMap { $0 as? KeyView }
            .first { !$0.isHidden && $0.key.kind == .backspace })
        XCTAssertEqual(backspaceKey.shownSymbolName, "delete.left")
        let shiftTouch = press(shift)
        XCTAssertEqual(backspaceKey.shownSymbolName, "delete.left.fill")
        lift(shiftTouch)
        // The tap turned shift on, so the backspace still deletes a word.
        XCTAssertEqual(keyboardView.shiftState, .on)
        XCTAssertEqual(backspaceKey.shownSymbolName, "delete.left.fill")
        keyboardView.setAutomaticShift(false)
        XCTAssertEqual(keyboardView.shiftState, .off)
        XCTAssertEqual(backspaceKey.shownSymbolName, "delete.left")
        // Automatic shift leaves the plain icon.
        keyboardView.setAutomaticShift(true)
        XCTAssertEqual(keyboardView.shiftState, .on)
        XCTAssertEqual(backspaceKey.shownSymbolName, "delete.left")
    }

    func testShiftTurnedOnByATapMakesTheBackspaceDeleteAWord() throws {
        makeKeyboard()
        let shift = try XCTUnwrap(places(of: .shift).first)
        let backspace = try XCTUnwrap(places(of: .backspace).first)
        lift(press(shift))
        XCTAssertEqual(keyboardView.shiftState, .on)
        lift(press(backspace))
        // The word delete uses up the shift, so the next press deletes a character.
        XCTAssertEqual(keyboardView.shiftState, .off)
        lift(press(backspace))
        XCTAssertEqual(recorder.deletes, ["word", "character"])
    }

    func testAutomaticShiftAndCapsLockLeaveTheBackspaceDeletingACharacter() throws {
        makeKeyboard()
        let shift = try XCTUnwrap(places(of: .shift).first)
        let backspace = try XCTUnwrap(places(of: .backspace).first)
        keyboardView.setAutomaticShift(true)
        lift(press(backspace))
        lift(press(shift))
        lift(press(shift))
        XCTAssertEqual(keyboardView.shiftState, .locked)
        let backspaceKey = try XCTUnwrap(keyboardView.subviews.compactMap { $0 as? KeyView }
            .first { !$0.isHidden && $0.key.kind == .backspace })
        XCTAssertEqual(backspaceKey.shownSymbolName, "delete.left")
        lift(press(backspace))
        XCTAssertEqual(recorder.deletes, ["character", "character"])
        XCTAssertEqual(keyboardView.shiftState, .locked)
    }

    func testTheBackspaceAloneStillDeletesACharacter() throws {
        makeKeyboard()
        let backspace = try XCTUnwrap(places(of: .backspace).first)
        lift(press(backspace))
        XCTAssertEqual(recorder.deletes, ["character"])
    }

    func testTheRightShiftOfTheOpenPhoneMakesTheChordToo() throws {
        makeKeyboard(width: Self.wideWidth)
        let shifts = places(of: .shift)
        XCTAssertEqual(shifts.count, 2)
        let backspace = try XCTUnwrap(places(of: .backspace).first)
        for shift in shifts {
            let shiftTouch = press(shift)
            lift(press(backspace))
            lift(shiftTouch)
        }
        XCTAssertEqual(recorder.deletes, ["word", "word"])
        XCTAssertEqual(keyboardView.shiftState, .off)
    }

    func testAHeldChordRepeatsByWordsAndGoesBackToCharactersWithoutShift() throws {
        makeKeyboard()
        let shift = try XCTUnwrap(places(of: .shift).first)
        let backspace = try XCTUnwrap(places(of: .backspace).first)
        let shiftTouch = press(shift)
        let backspaceTouch = press(backspace)
        // The repeat starts after 0.45 seconds and deletes a word every 0.25 seconds.
        wait(1.0)
        let words = recorder.deletes.filter { $0 == "word" }.count
        XCTAssertGreaterThanOrEqual(words, 2)
        XCTAssertEqual(recorder.deletes.filter { $0 == "character" }.count, 0)
        lift(shiftTouch)
        wait(0.8)
        lift(backspaceTouch)
        XCTAssertEqual(recorder.deletes.filter { $0 == "word" }.count, words)
        XCTAssertGreaterThan(recorder.deletes.filter { $0 == "character" }.count, 0)
        XCTAssertEqual(keyboardView.shiftState, .off)
    }
}
