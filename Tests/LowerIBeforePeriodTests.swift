import XCTest

@testable import DuoKeyboard

/// A typed lone "i" stays in lower case before a period (`KeyboardTextLogic.keepingLowerIBeforePeriod`),
/// so "i.e." and a list item "i." can be typed. Before a space or another mark it still becomes "I".
@MainActor
final class LowerIBeforePeriodTests: XCTestCase {
    private var keyboardView: KeyboardView!
    private var document: FakeDocument!
    private var controller: KeyboardTextController!

    private func makeController() {
        keyboardView = KeyboardView()
        document = FakeDocument(before: "", after: "")
        controller = KeyboardTextController(
            keyboardView: keyboardView, document: document, spellChecker: FakeSpellChecker(),
            pinyinEngine: { PinyinEngine(dictionaryText: testDictionary) })
    }

    private func type(_ text: String) {
        for character in text {
            controller.keyboardView(keyboardView, insert: String(character))
        }
    }

    func testIeKeepsItsLowerCaseI() {
        makeController()
        type("use i.e. this ")
        XCTAssertEqual(document.text, "use i.e. this ")
        makeController()
        type("i.e. this ")
        XCTAssertEqual(document.text, "i.e. this ")
    }

    func testAListItemIStaysInLowerCase() {
        makeController()
        type("item i. first ")
        XCTAssertEqual(document.text, "item i. first ")
    }

    func testIBeforeASpaceOrAnotherMarkStillGetsItsCapital() {
        makeController()
        type("i think so ")
        XCTAssertEqual(document.text, "I think so ")
        makeController()
        type("and i, too ")
        XCTAssertEqual(document.text, "and I, too ")
        makeController()
        type("can i? ")
        XCTAssertEqual(document.text, "can I? ")
    }

    func testATypedCapitalIStays() {
        makeController()
        type("and I. ")
        XCTAssertEqual(document.text, "and I. ")
    }

    func testTheRuleReadsTheLastWordOnly() {
        XCTAssertEqual(KeyboardTextLogic.keepingLowerIBeforePeriod("and I", typedWord: "i", terminator: "."), "and i")
        XCTAssertEqual(KeyboardTextLogic.keepingLowerIBeforePeriod("I", typedWord: "i", terminator: "."), "i")
        XCTAssertEqual(KeyboardTextLogic.keepingLowerIBeforePeriod("and I", typedWord: "i", terminator: ","), "and I")
        XCTAssertEqual(KeyboardTextLogic.keepingLowerIBeforePeriod("and I", typedWord: "I", terminator: "."), "and I")
        XCTAssertEqual(KeyboardTextLogic.keepingLowerIBeforePeriod("I am", typedWord: "i", terminator: "."), "I am")
    }
}
