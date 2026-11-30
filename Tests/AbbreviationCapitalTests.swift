import XCTest

@testable import DuoKeyboard

/// The keyboard gives the next word no capital after an abbreviation such as "etc." or "e.g.",
/// and after two or more periods (`KeyboardTextLogic.periodEndsNoSentence`).
final class AbbreviationCapitalTests: XCTestCase {
    private func capital(after text: String) -> Bool {
        KeyboardTextLogic.shouldAutoCapitalize(before: text, type: .sentences)
    }

    func testNoCapitalAfterAnAbbreviation() {
        for text in [
            "apples, pears, etc. ", "for example, e.g. ", "eg. ", "that is, i.e. ", "ie. ", "Smith et al. ",
            "cats vs. ", "cf. ", "approx. ", "fees incl. ", "esp. ", "viz. ", "Etc. ", "E.g. ", "(e.g. ",
            "\u{201C}etc. ",
        ] {
            XCTAssertFalse(capital(after: text), text)
        }
    }

    func testNoCapitalAfterTwoOrMorePeriods() {
        for text in ["Well... ", "wait.. ", "so.... "] {
            XCTAssertFalse(capital(after: text), text)
        }
    }

    func testACapitalAfterTheEndOfASentence() {
        for text in ["Done. ", "Really? ", "Yes! ", "", "Line\n", "a pet. ", "the et. ", "Dr.etc. x. "] {
            XCTAssertTrue(capital(after: text), text)
        }
    }

    func testAnAbbreviationInsideALongerWordStillEndsTheSentence() {
        // "pet." and "tie." end in the letters of an abbreviation, and they end a sentence.
        XCTAssertTrue(capital(after: "my pet. "))
        XCTAssertTrue(capital(after: "a tie. "))
        XCTAssertTrue(capital(after: "petc. "))
    }
}
