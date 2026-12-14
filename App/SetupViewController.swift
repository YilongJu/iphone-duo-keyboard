import UIKit

/// The host app's main screen. The screen has three parts: setup steps, the typing settings with
/// the page of kept words, and a field that always shows this app's keyboard.
final class SetupViewController: UIViewController, UITextViewDelegate {
    private let scrollView = UIScrollView()
    private let stack = UIStackView()
    private let previewField = UITextView()
    private let previewKeyboard = KeyboardView()
    private let previewContainer = UIInputView(frame: .zero, inputViewStyle: .keyboard)
    private lazy var previewDocument = TextViewDocument(textView: previewField)
    /// The preview keyboard re-ranks its English corrections with the same model as the
    /// keyboard extension. The model loads when the preview keyboard appears in English.
    private let languageModel = KeyboardLanguageModel.bundled(device: DUO_LM_DEVICE_GPU, cacheCheckTolerance: nil)
    private lazy var reranker = EnglishReranker(scorer: languageModel, rule: KeyboardLanguageModel.rule)
    /// The preview keyboard picks its first Pinyin candidate with the keyboard's Chinese model. The
    /// model loads when the preview keyboard appears in Chinese.
    private let chineseModel = ChineseLanguageModel.bundled(device: DUO_LM_DEVICE_GPU)
    private lazy var textController = KeyboardTextController(
        keyboardView: previewKeyboard, document: previewDocument,
        spellChecker: EngineSpellChecker.bundled(reranker: reranker, predictor: languageModel, sharesKeptWords: true),
        pinyinEngine: { PinyinEngine.bundled() })
    private var didAutoFocus = false

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemGroupedBackground

        scrollView.translatesAutoresizingMaskIntoConstraints = false
        scrollView.keyboardDismissMode = .interactive
        view.addSubview(scrollView)
        stack.axis = .vertical
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        scrollView.addSubview(stack)
        NSLayoutConstraint.activate([
            scrollView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            scrollView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            scrollView.topAnchor.constraint(equalTo: view.topAnchor),
            scrollView.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor),
            stack.leadingAnchor.constraint(equalTo: scrollView.frameLayoutGuide.leadingAnchor, constant: 20),
            stack.trailingAnchor.constraint(equalTo: scrollView.frameLayoutGuide.trailingAnchor, constant: -20),
            stack.topAnchor.constraint(equalTo: scrollView.contentLayoutGuide.topAnchor, constant: 16),
            stack.bottomAnchor.constraint(equalTo: scrollView.contentLayoutGuide.bottomAnchor, constant: -16),
        ])

        stack.addArrangedSubview(makeLabel("Duo Keyboard", style: .largeTitle, bold: true))
        stack.addArrangedSubview(makeLabel(
            "1. Open Settings, then General, then Keyboard, then Keyboards.\n"
                + "2. Tap Add New Keyboard and choose Duo Keyboard.\n"
                + "3. In any app, hold the globe key and choose Duo Keyboard.",
            style: .body))

        var settingsConfiguration = UIButton.Configuration.filled()
        settingsConfiguration.title = "Open Settings"
        let settingsButton = UIButton(configuration: settingsConfiguration, primaryAction: UIAction { _ in
            guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
            UIApplication.shared.open(url)
        })
        stack.addArrangedSubview(settingsButton)

        // The page "What's new" shows docs/changelog.md, which ships in the app.
        var changelogConfiguration = UIButton.Configuration.bordered()
        changelogConfiguration.title = "What's new"
        stack.addArrangedSubview(UIButton(configuration: changelogConfiguration, primaryAction: UIAction { [weak self] _ in
            self?.present(UINavigationController(rootViewController: ChangelogViewController()), animated: true)
        }))

        stack.addArrangedSubview(makeLabel("Typing", style: .headline))
        stack.addArrangedSubview(makeSetting(
            title: "Backspace takes back a correction",
            note: "On: one backspace right after an autocorrection brings back what you typed. "
                + "Off: that backspace deletes one character. The Backward key takes a correction back either way.",
            identifier: "backspaceTakesBackCorrection", isOn: KeyboardSettings.backspaceTakesBackCorrection
        ) { KeyboardSettings.backspaceTakesBackCorrection = $0 })
        stack.addArrangedSubview(makeSetting(
            title: "AI and software words",
            note: "On: the keyboard knows words such as PyTorch, GPU and LLM, writes them in their usual "
                + "capitals, and leaves them as typed. The keyboard reads the switch each time it appears.",
            identifier: "workAreaIsOn", isOn: KeyboardSettings.workAreaIsOn
        ) { KeyboardSettings.workAreaIsOn = $0 })
        stack.addArrangedSubview(makeSetting(
            title: "Auto language",
            note: "On: each sentence starts in the language you typed last, and Pinyin letters switch "
                + "the keyboard to Chinese at the first space. Tap the language key to switch one sentence "
                + "by hand. Hold it to keep the language until you hold it again.",
            identifier: "autoLanguageIsOn", isOn: KeyboardSettings.autoLanguageIsOn
        ) { KeyboardSettings.autoLanguageIsOn = $0 })
        // The page of the words that the keyboard keeps as typed.
        var keptConfiguration = UIButton.Configuration.bordered()
        keptConfiguration.title = "Kept words"
        let keptButton = UIButton(configuration: keptConfiguration, primaryAction: UIAction { [weak self] _ in
            guard let self else { return }
            guard let store = KeyboardSettings.store else {
                preconditionFailure("the app has no access to the app group \(KeyboardSettings.appGroup)")
            }
            self.present(
                UINavigationController(rootViewController: KeptWordsViewController(list: KeptWords(store: store))),
                animated: true)
        })
        keptButton.accessibilityIdentifier = "keptWordsButton"
        stack.addArrangedSubview(keptButton)

        stack.addArrangedSubview(makeLabel("Try Duo Keyboard", style: .headline))
        configure(previewField, identifier: "previewField")
        stack.addArrangedSubview(previewField)

        textController.proofreader = SystemModelProofreader()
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
        textController.onDismiss = { [weak self] in
            self?.previewField.resignFirstResponder()
        }
        previewField.delegate = self
        previewKeyboard.showsGlobe = false
        // The launch argument "-layer symbols" or "-layer more" opens that layer for a screenshot.
        switch UserDefaults.standard.string(forKey: "layer") {
        case "symbols": previewKeyboard.show(layer: .symbols)
        case "more": previewKeyboard.show(layer: .more)
        default: break
        }
        // The launch argument "-returnKeyType search" or "-returnKeyType send" gives the field that
        // return key type, for a screenshot of the blue return key.
        switch UserDefaults.standard.string(forKey: "returnKeyType") {
        case nil: break
        case "search": previewField.returnKeyType = .search
        case "send": previewField.returnKeyType = .send
        case let other?: fatalError("Unknown launch argument -returnKeyType \(other)")
        }
        previewKeyboard.returnKeyType = previewField.returnKeyType
        previewContainer.allowsSelfSizing = false
        previewContainer.addSubview(previewKeyboard)
        // The keys fill the space that iOS gives the input view, above its safe area. iOS can
        // give the input view less height than its frame asks for, and a keyboard of a fixed
        // height then runs off the bottom of the screen.
        previewKeyboard.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            previewKeyboard.leadingAnchor.constraint(equalTo: previewContainer.leadingAnchor),
            previewKeyboard.trailingAnchor.constraint(equalTo: previewContainer.trailingAnchor),
            previewKeyboard.topAnchor.constraint(equalTo: previewContainer.topAnchor),
            previewKeyboard.bottomAnchor.constraint(equalTo: previewContainer.safeAreaLayoutGuide.bottomAnchor),
        ])
        previewField.inputView = previewContainer
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        updatePreviewKeyboardSize()
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        // The launch argument lets an automated run capture the keyboard in a screenshot.
        if !didAutoFocus, ProcessInfo.processInfo.arguments.contains("-focusPreviewField") {
            didAutoFocus = true
            previewField.becomeFirstResponder()
            // The launch argument "-previewText good" types a word first, so a screenshot shows its emoji.
            if let text = UserDefaults.standard.string(forKey: "previewText") {
                previewField.insertText(text)
            }
            textController.documentDidChange()
        }
    }

    /// A switch of a setting in `KeyboardSettings`, with a line under it that says what it does.
    private func makeSetting(
        title: String, note: String, identifier: String, isOn: Bool, onChange: @escaping (Bool) -> Void
    ) -> UIView {
        let label = makeLabel(title, style: .body)
        let toggle = UISwitch()
        toggle.isOn = isOn
        toggle.accessibilityIdentifier = identifier
        toggle.addAction(UIAction { action in
            guard let toggle = action.sender as? UISwitch else { return }
            onChange(toggle.isOn)
        }, for: .valueChanged)
        let row = UIStackView(arrangedSubviews: [label, toggle])
        row.alignment = .center
        row.spacing = 12
        let noteLabel = makeLabel(note, style: .footnote)
        noteLabel.textColor = .secondaryLabel
        let group = UIStackView(arrangedSubviews: [row, noteLabel])
        group.axis = .vertical
        group.spacing = 4
        return group
    }

    private func makeLabel(_ text: String, style: UIFont.TextStyle, bold: Bool = false) -> UILabel {
        let label = UILabel()
        label.text = text
        label.numberOfLines = 0
        let base = UIFont.preferredFont(forTextStyle: style)
        label.font = bold ? .systemFont(ofSize: base.pointSize, weight: .bold) : base
        return label
    }

    private func configure(_ field: UITextView, identifier: String) {
        field.font = .preferredFont(forTextStyle: .body)
        field.isScrollEnabled = false
        field.layer.cornerRadius = 10
        field.backgroundColor = .secondarySystemGroupedBackground
        field.textContainerInset = UIEdgeInsets(top: 12, left: 8, bottom: 12, right: 8)
        field.accessibilityIdentifier = identifier
        field.heightAnchor.constraint(greaterThanOrEqualToConstant: 72).isActive = true
    }

    private func updatePreviewKeyboardSize() {
        let width = view.bounds.width
        guard width > 0 else { return }
        let height = KeyboardView.preferredHeight(
            forWidth: width, compactHeight: traitCollection.verticalSizeClass == .compact)
            + view.safeAreaInsets.bottom
        let size = CGSize(width: width, height: height)
        guard previewContainer.frame.size != size else { return }
        previewContainer.frame = CGRect(origin: .zero, size: size)
        if previewField.isFirstResponder {
            previewField.reloadInputViews()
        }
    }

    override func didReceiveMemoryWarning() {
        super.didReceiveMemoryWarning()
        languageModel.unload(reason: "memory warning")
        chineseModel.unload(reason: "memory warning")
    }

    // MARK: UITextViewDelegate

    func textViewDidChangeSelection(_ textView: UITextView) {
        textController.documentDidChange()
    }

    func textViewDidBeginEditing(_ textView: UITextView) {
        // The preview keyboard appears with its field.
        if textView === previewField {
            textController.keyboardWillAppear()
        }
    }
}

/// Lets the shared typing rules edit the host app's test field.
@MainActor
final class TextViewDocument: KeyboardDocument {
    private let textView: UITextView

    init(textView: UITextView) {
        self.textView = textView
    }

    var textBeforeCursor: String {
        guard let selection = textView.selectedTextRange,
            let range = textView.textRange(from: textView.beginningOfDocument, to: selection.start)
        else { return "" }
        return textView.text(in: range) ?? ""
    }

    var textAfterCursor: String {
        guard let selection = textView.selectedTextRange,
            let range = textView.textRange(from: selection.end, to: textView.endOfDocument)
        else { return "" }
        return textView.text(in: range) ?? ""
    }

    var selectedText: String? {
        guard let selection = textView.selectedTextRange, !selection.isEmpty else { return nil }
        return textView.text(in: selection)
    }

    var autocapitalizationType: UITextAutocapitalizationType { textView.autocapitalizationType }

    var canUseClipboard: Bool { true }

    let documentIdentifier = UUID()

    var allowsAutocorrection: Bool { true }

    /// The preview keyboard has no personal learner, and the test field holds no secret.
    var allowsLearning: Bool { true }

    func insertText(_ text: String) {
        textView.insertText(text)
    }

    func deleteBackward() {
        textView.deleteBackward()
    }

    func moveCursor(byUTF16Offset offset: Int) {
        guard let selection = textView.selectedTextRange else { return }
        let origin = offset < 0 ? selection.start : selection.end
        // A move past either end of the text stops at that end.
        let target = textView.position(from: origin, offset: offset)
            ?? (offset < 0 ? textView.beginningOfDocument : textView.endOfDocument)
        textView.selectedTextRange = textView.textRange(from: target, to: target)
    }

    func setMarkedText(_ text: String) {
        textView.setMarkedText(text, selectedRange: NSRange(location: text.utf16.count, length: 0))
    }

    func unmarkText() {
        textView.unmarkText()
    }
}
