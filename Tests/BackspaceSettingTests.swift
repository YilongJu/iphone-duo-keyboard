import XCTest

@testable import DuoKeyboard

/// The setting "Backspace takes back a correction" (`KeyboardSettings`), and the backspace after
/// a tap on a predicted word.
@MainActor
final class BackspaceSettingTests: XCTestCase {
    private var keyboardView: KeyboardView!
    private var document: FakeDocument!
    private var controller: KeyboardTextController!

    private func makeController(takesBack: Bool) {
        keyboardView = KeyboardView()
        document = FakeDocument(before: "", after: "")
        controller = KeyboardTextController(
            keyboardView: keyboardView, document: document, spellChecker: FakeSpellChecker(),
            pinyinEngine: { PinyinEngine(dictionaryText: testDictionary) })
        controller.backspaceTakesBackCorrection = { takesBack }
    }

    private func type(_ text: String) {
        for character in text {
            controller.keyboardView(keyboardView, insert: String(character))
        }
    }

    func testWithTheSettingOnABackspaceBringsTheTypedWordBack() {
        makeController(takesBack: true)
        type("teh ")
        XCTAssertEqual(document.text, "the ")
        controller.keyboardViewDeleteBackward(keyboardView)
        XCTAssertEqual(document.text, "teh")
    }

    func testWithTheSettingOffABackspaceIsAPlainDelete() {
        makeController(takesBack: false)
        type("teh ")
        XCTAssertEqual(document.text, "the ")
        controller.keyboardViewDeleteBackward(keyboardView)
        XCTAssertEqual(document.text, "the")
        // The Backward key still takes the correction back.
        makeController(takesBack: false)
        type("teh ")
        controller.keyboardView(keyboardView, edit: .undo)
        XCTAssertEqual(document.text, "teh ")
    }

    func testTheTakeBackComesBackWithTheNextCorrectionAfterATap() {
        makeController(takesBack: true)
        type("hel")
        controller.keyboardView(keyboardView, didSelectPredictedWord: "hello")
        XCTAssertEqual(document.text, "hello ")
        // Right after the tap the backspace is a plain delete.
        controller.keyboardViewDeleteBackward(keyboardView)
        XCTAssertEqual(document.text, "hello")
        // After the next correction one backspace brings the typed word back again.
        type(" teh ")
        XCTAssertEqual(document.text, "hello the ")
        controller.keyboardViewDeleteBackward(keyboardView)
        XCTAssertEqual(document.text, "hello teh")
    }

    func testTheSettingIsOnUntilThePersonTurnsItOff() throws {
        let store = try XCTUnwrap(KeyboardSettings.store)
        let saved = store.object(forKey: KeyboardSettings.backspaceTakesBackCorrectionKey)
        defer { store.set(saved, forKey: KeyboardSettings.backspaceTakesBackCorrectionKey) }
        store.removeObject(forKey: KeyboardSettings.backspaceTakesBackCorrectionKey)
        XCTAssertTrue(KeyboardSettings.backspaceTakesBackCorrection)
        KeyboardSettings.backspaceTakesBackCorrection = false
        XCTAssertFalse(KeyboardSettings.backspaceTakesBackCorrection)
    }
}
