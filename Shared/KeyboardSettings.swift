import Foundation

/// The settings that the person changes in the app and the keyboard reads. They live in the
/// settings store of the app group, which the app and the keyboard extension share.
enum KeyboardSettings {
    /// The app group of the app and the keyboard extension.
    static let appGroup = "group.com.yilongju.duokeyboard"

    /// The store of the app group, or nil when this process has no access to the group.
    static let store = UserDefaults(suiteName: appGroup)

    static let backspaceTakesBackCorrectionKey = "backspaceTakesBackCorrection"

    /// True when one backspace right after an autocorrection brings back the typed word. The
    /// setting is on until the person turns it off. With it off, that backspace is a plain
    /// delete, and the Backward key takes a correction back. A process without access to the
    /// app group reads the setting as on.
    static var backspaceTakesBackCorrection: Bool {
        get { store?.object(forKey: backspaceTakesBackCorrectionKey) as? Bool ?? true }
        set { store?.set(newValue, forKey: backspaceTakesBackCorrectionKey) }
    }

    static let autoLanguageKey = "autoLanguage"

    /// True while the keyboard chooses English or Chinese for each sentence from the letters
    /// typed (`AutoLanguageDetector`). The setting is off until the person turns it on.
    static var autoLanguageIsOn: Bool {
        get { store?.bool(forKey: autoLanguageKey) ?? false }
        set { store?.set(newValue, forKey: autoLanguageKey) }
    }

    /// True in the store after the person turned the work area "AI and software" off.
    static let workAreaOffKey = "workAreaOff"

    /// True while the keyboard reads the words of the work area "AI and software". The area is
    /// on until the person turns it off. The keyboard reads the switch each time it appears
    /// (`SpellChecking.readSettings`).
    static var workAreaIsOn: Bool {
        get { !(store?.bool(forKey: workAreaOffKey) ?? false) }
        set { store?.set(!newValue, forKey: workAreaOffKey) }
    }
}
