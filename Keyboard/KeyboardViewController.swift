import UIKit

/// The system plays the key click only when the visible input view adopts this protocol.
extension UIInputView: @retroactive UIInputViewAudioFeedback {
    public var enableInputClicksWhenVisible: Bool { true }
}

/// The keyboard extension's entry point. iOS creates one instance when the keyboard appears.
/// The typing rules live in `KeyboardTextController`, which the host app's test field shares.
final class KeyboardViewController: UIInputViewController {
    /// The globe key is always visible. `needsInputModeSwitchKey` returns false on the iPhone Duo
    /// (Apple feedback FB25073949), and the Duo does not draw a globe button of its own.
    private let keyboardView = KeyboardView()
    private lazy var document = ProxyDocument(controller: self)
    /// The one language model of the keyboard's process. iOS makes a new `KeyboardViewController`
    /// each time the keyboard appears and keeps the process, so a model per controller puts a
    /// second model in memory while an earlier controller is still alive. On 2026-11-17 iOS
    /// stopped the keyboard at its memory limit of about 177 MB.
    private static let sharedLanguageModel = KeyboardLanguageModel.bundled(
        device: DUO_LM_DEVICE_GPU, cacheCheckTolerance: nil)
    /// The model that re-ranks the English corrections and orders the predicted words. It loads
    /// when the keyboard appears in English, and a memory warning frees it.
    private let languageModel = KeyboardViewController.sharedLanguageModel
    /// The one Chinese model of the process, for the same reason. It picks the first Pinyin
    /// candidate, loads when the keyboard appears in Chinese, and frees the English model then.
    private static let sharedChineseModel = ChineseLanguageModel.bundled(
        device: DUO_LM_DEVICE_GPU,
        rule: ChineseRerankRule(weight: ChineseRerankRule.bundled.weight, margin: ChineseRerankRule.bundled.margin,
                                personalWeight: PersonalLearningSettings.keyboard.chinese.personalWeight))
    private let chineseModel = KeyboardViewController.sharedChineseModel
    private lazy var reranker = EnglishReranker(
        scorer: languageModel, rule: KeyboardViewController.withPersonalWeight(KeyboardLanguageModel.rule))
    /// The personal word counts of the process (docs/personal-word-counts-design.md). One learner
    /// for all controllers, for the reason of `sharedLanguageModel`: two learners alive at once
    /// would write the same files. Each new controller attaches its own engines.
    private static let sharedPersonalLearner: PersonalLearner = {
        let learner = PersonalLearner(settings: .keyboard, folder: PersonalLearner.keyboardFolder())
        learner.worksInBackground = true
        return learner
    }()
    /// The kept words go to the store of the app group, where the app lists them, when the
    /// person gave the keyboard Full Access. Without it iOS does not let the keyboard write there.
    private lazy var spellChecker = EngineSpellChecker.bundled(
        reranker: reranker, predictor: languageModel, sharesKeptWords: hasFullAccess)
    private lazy var textController = KeyboardTextController(
        keyboardView: keyboardView, document: document, spellChecker: spellChecker,
        pinyinEngine: { PinyinEngine.bundled() })

    /// The English rule with the personal weight of `PersonalLearningSettings.keyboard`.
    private static func withPersonalWeight(_ rule: RerankRule) -> RerankRule {
        var weighted = rule
        weighted.personalWeight = PersonalLearningSettings.keyboard.english.personalWeight
        return weighted
    }
    private var heightConstraint: NSLayoutConstraint?

    override init(nibName nibNameOrNil: String?, bundle nibBundleOrNil: Bundle?) {
        super.init(nibName: nibNameOrNil, bundle: nibBundleOrNil)
        KeyboardLanguageModel.keyboards.change(by: 1)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("KeyboardViewController is built in code only")
    }

    deinit {
        KeyboardLanguageModel.keyboards.change(by: -1)
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        // The keyboard learns the words that the person commits. The counts stay on the phone.
        spellChecker.attach(Self.sharedPersonalLearner)
        textController.personalLearner = Self.sharedPersonalLearner
        textController.proofreader = SystemModelProofreader()
        // The test loads its own model only when the person types "duo:lm" and a space. Its
        // first lines describe the model that re-ranks the corrections.
        let languageModelTest = BundledLanguageModelTest()
        languageModelTest.keyboardLines = { [weak self, languageModel, reranker, chineseModel] in
            languageModel.reportLines(statistics: reranker.statistics) + chineseModel.reportLines()
                + [self?.textController.keptWordsLine()].compactMap { $0 }
        }
        // The test loads its own copy of the model, so the keyboard frees its copy for the run and
        // loads it again after. Two copies at once could pass the memory limit of the keyboard.
        // The Chinese model goes too, so the test's copy is the only model in memory.
        languageModelTest.onRunStart = { [languageModel, chineseModel] in
            languageModel.unload(reason: "the language model test runs")
            chineseModel.unload(reason: "the language model test runs", announced: false)
        }
        languageModelTest.onRunEnd = { [weak self] in
            self?.textController.keyboardWillAppear()
        }
        textController.languageModelMeasurer = languageModelTest
        textController.languageModelLoader = languageModel
        textController.chineseReranker = chineseModel
        chineseModel.onEvent = { [weak self] event in
            self?.textController.showChineseModel(event)
        }
        languageModel.onEvent = { [weak self] event in
            self?.textController.show(event)
        }
        reranker.onModelError = { [weak self] reason in
            self?.textController.show(.modelError(reason))
        }
        textController.rememberLanguage()
        // iPadOS has undo, redo and paste buttons for a keyboard, in a bar above it. This
        // request drops them for a text field's own input view. For a keyboard extension the
        // documentation does not say whether the request counts.
        inputAssistantItem.leadingBarButtonGroups = []
        inputAssistantItem.trailingBarButtonGroups = []
        textController.onDismiss = { [weak self] in
            self?.dismissKeyboard()
        }
        keyboardView.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(keyboardView)
        NSLayoutConstraint.activate([
            keyboardView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            keyboardView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            keyboardView.topAnchor.constraint(equalTo: view.topAnchor),
            keyboardView.bottomAnchor.constraint(equalTo: view.bottomAnchor),
        ])
        keyboardView.globeButton.addTarget(
            self, action: #selector(handleInputModeList(from:with:)), for: .allTouchEvents)
    }

    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        updateHeight()
        refreshFromDocument()
        textController.keyboardWillAppear()
    }

    override func didReceiveMemoryWarning() {
        super.didReceiveMemoryWarning()
        languageModel.unload(reason: "memory warning")
        chineseModel.unload(reason: "memory warning")
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        // The system's edge gestures hold back touches near the screen edges for a moment.
        // Without the delay, the keys at the edges respond as fast as the keys in the middle.
        for recognizer in view.window?.gestureRecognizers ?? [] {
            recognizer.delaysTouchesBegan = false
        }
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        textController.cancelPendingEdits()
    }

    override func viewWillLayoutSubviews() {
        super.viewWillLayoutSubviews()
        updateHeight()
    }

    override func textDidChange(_ textInput: UITextInput?) {
        super.textDidChange(textInput)
        refreshFromDocument()
    }

    override func selectionDidChange(_ textInput: UITextInput?) {
        super.selectionDidChange(textInput)
        textController.documentDidChange()
    }

    private func updateHeight() {
        // Before the first layout pass the view does not have a width, and the compact layout's
        // height stands in for one pass.
        let height = KeyboardView.preferredHeight(
            forWidth: view.bounds.width, compactHeight: traitCollection.verticalSizeClass == .compact)
        if let heightConstraint {
            if heightConstraint.constant != height {
                heightConstraint.constant = height
            }
        } else {
            let constraint = view.heightAnchor.constraint(equalToConstant: height)
            // Priority 999 lets the system's own temporary height constraint win during rotation.
            constraint.priority = UILayoutPriority(999)
            constraint.isActive = true
            heightConstraint = constraint
        }
    }

    private func refreshFromDocument() {
        // `.default` is the value UIKit documents for a text field that does not set a return key type.
        keyboardView.returnKeyType = textDocumentProxy.returnKeyType ?? .default
        textController.documentDidChange()
    }
}

/// Lets the shared typing rules edit the app's text field through the system's document proxy.
@MainActor
final class ProxyDocument: KeyboardDocument {
    private unowned let controller: UIInputViewController

    init(controller: UIInputViewController) {
        self.controller = controller
    }

    private var proxy: UITextDocumentProxy { controller.textDocumentProxy }

    // The proxy returns nil for an empty context, and an empty string means the same here.
    var textBeforeCursor: String { proxy.documentContextBeforeInput ?? "" }
    var textAfterCursor: String { proxy.documentContextAfterInput ?? "" }
    var selectedText: String? {
        // An empty selection and a missing selection both mean a plain insertion point.
        guard let selected = proxy.selectedText, !selected.isEmpty else { return nil }
        return selected
    }

    /// `.sentences` is the value UIKit documents for a text field that does not set the trait.
    var autocapitalizationType: UITextAutocapitalizationType { proxy.autocapitalizationType ?? .sentences }

    /// iOS gives a keyboard the clipboard only when the user turns on Full Access.
    var canUseClipboard: Bool { controller.hasFullAccess }

    /// The proxy can return nil here although UIKit declares a `UUID` (`DocumentIdentifier`).
    var documentIdentifier: UUID { DocumentIdentifier.read(from: proxy) }

    /// A field can turn autocorrection off, and a field for an address or a number does not hold prose.
    var allowsAutocorrection: Bool {
        if proxy.autocorrectionType == .no { return false }
        switch proxy.keyboardType {
        case .URL, .emailAddress, .numberPad, .phonePad, .decimalPad, .asciiCapableNumberPad, .numbersAndPunctuation:
            return false
        default:
            return true
        }
    }

    /// The kinds of field whose text is a secret or a name for a sign-in. iOS gives a secure field
    /// its own keyboard, but not a password field that shows its text, nor a user name field.
    private static let privateContentTypes: Set<UITextContentType> = [
        .password, .newPassword, .username, .oneTimeCode, .creditCardNumber,
    ]

    var allowsLearning: Bool {
        guard allowsAutocorrection, proxy.isSecureTextEntry != true else { return false }
        guard let contentType = proxy.textContentType.flatMap({ $0 }) else { return true }
        return !Self.privateContentTypes.contains(contentType)
    }

    func insertText(_ text: String) {
        proxy.insertText(text)
    }

    func deleteBackward() {
        proxy.deleteBackward()
    }

    func moveCursor(byUTF16Offset offset: Int) {
        proxy.adjustTextPosition(byCharacterOffset: offset)
    }

    func setMarkedText(_ text: String) {
        proxy.setMarkedText(text, selectedRange: NSRange(location: text.utf16.count, length: 0))
    }

    func unmarkText() {
        proxy.unmarkText()
    }
}
