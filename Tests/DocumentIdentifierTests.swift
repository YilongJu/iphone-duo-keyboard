import XCTest

@testable import DuoKeyboard

/// The identifier of the text field, read so that a proxy without one does not stop the keyboard.
final class DocumentIdentifierTests: XCTestCase {
    /// An object with the proxy's property, which can hold nil as the real proxy does.
    private final class FakeProxy: NSObject {
        @objc var documentIdentifier: NSUUID?
    }

    func testAProxyWithoutAnIdentifierGivesNone() {
        XCTAssertEqual(DocumentIdentifier.read(from: FakeProxy()), DocumentIdentifier.none)
    }

    func testAProxyWithAnIdentifierGivesIt() {
        let proxy = FakeProxy()
        let identifier = UUID()
        proxy.documentIdentifier = identifier as NSUUID
        XCTAssertEqual(DocumentIdentifier.read(from: proxy), identifier)
    }

    func testAnObjectWithoutThePropertyGivesNone() {
        XCTAssertEqual(DocumentIdentifier.read(from: NSObject()), DocumentIdentifier.none)
    }
}
