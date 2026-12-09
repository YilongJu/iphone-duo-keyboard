import Foundation

/// Reads the identifier of the text field from a text document proxy.
///
/// UIKit declares `UITextDocumentProxy.documentIdentifier` as a `UUID`, but the proxy returns nil
/// while the app resets its document: Chrome on iOS 27.3 does this. Swift's bridge stops the
/// keyboard on that nil (`UUID._unconditionallyBridgeFromObjectiveC`), which crashed the keyboard
/// again and again. A call through Objective-C gives the nil safely, and a field without an
/// identifier gets `none`.
enum DocumentIdentifier {
    /// The identifier that stands for a field that gave none. The keyboard reads a change of the
    /// identifier as a change of the field, so text and history of the field before do not carry over.
    static let none = UUID(uuid: (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))

    static func read(from proxy: NSObjectProtocol) -> UUID {
        let selector = NSSelectorFromString("documentIdentifier")
        guard proxy.responds(to: selector),
              let identifier = proxy.perform(selector)?.takeUnretainedValue() as? NSUUID
        else { return none }
        return identifier as UUID
    }
}
