import Foundation

/// The settings that the person changes in the app and the keyboard reads. They live in the
/// settings store of the app group, which the app and the keyboard extension share.
enum KeyboardSettings {
    /// The store of the app group, or nil when this process has no access to the group.
    static let store = UserDefaults(suiteName: ModelSpeedCatalog.appGroup)

    static let backspaceTakesBackCorrectionKey = "backspaceTakesBackCorrection"

    /// True when one backspace right after an autocorrection brings back the typed word. The
    /// setting is on until the person turns it off. With it off, that backspace is a plain
    /// delete, and the Backward key takes a correction back. A process without access to the
    /// app group reads the setting as on.
    static var backspaceTakesBackCorrection: Bool {
        get { store?.object(forKey: backspaceTakesBackCorrectionKey) as? Bool ?? true }
        set { store?.set(newValue, forKey: backspaceTakesBackCorrectionKey) }
    }
}
