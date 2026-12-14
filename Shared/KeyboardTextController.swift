import UIKit

/// The text field that the keyboard types into. The keyboard extension wraps the system's
/// `UITextDocumentProxy`, and the host app's test field wraps a `UITextView`.
@MainActor
protocol KeyboardDocument: AnyObject {
    var textBeforeCursor: String { get }
    var textAfterCursor: String { get }
    /// The text the user selected in the app, or nil when the cursor is a plain insertion point.
    var selectedText: String? { get }
    var autocapitalizationType: UITextAutocapitalizationType { get }
    /// False in the keyboard extension while the user has Full Access turned off.
    var canUseClipboard: Bool { get }
    /// Identifies the text field. The value changes when the user moves to another field.
    var documentIdentifier: UUID { get }
    /// False for a field that asks for no autocorrection, such as a web address field.
    var allowsAutocorrection: Bool { get }
    /// False for a field whose words the personal word counts must not keep: a field for a
    /// password, a user name or a code, also while it shows its text. The controller also learns
    /// nothing in a field without autocorrection.
    var allowsLearning: Bool { get }
    /// Puts text at the cursor. Marked text that the field holds is replaced by it.
    func insertText(_ text: String)
    func deleteBackward()
    /// Moves the cursor. The offset counts UTF-16 units.
    func moveCursor(byUTF16Offset offset: Int)
    /// Shows `text` at the cursor as marked text: text that the keyboard still composes, which
    /// the field draws underlined. Marked text that the field holds already is replaced, and an
    /// empty text takes it out. The cursor stays right after the marked text.
    func setMarkedText(_ text: String)
    /// Ends the composition. The marked text stays in the field as plain text.
    func unmarkText()
}

/// Finds the text a person most likely meant for the text they typed.
@MainActor
protocol SpellChecking: AnyObject {
    /// Returns the text the person most likely meant. The result equals `typed` when the checker
    /// reads the text as typed, and it is nil when the checker cannot read the text at all.
    /// `typed` holds one word, or two words with one space between them, in lower case.
    /// A word may hold one symbol or digit key, as `KeyboardTextLogic.correctableWord` allows.
    /// `previousWord` is the lower-case word before `typed`, or an empty string. `textBefore` is
    /// the field's text right before the typed text, as the field holds it. The language model
    /// reads it as the context of the readings.
    func reading(previousWord: String, typed: String, textBefore: String) -> String?
    /// `reading` for typed text that the person ends with a space (`endsWithSpace` true) or with
    /// a mark or a line break (false). Only before a space may the reading put a comma in place of
    /// the last typed letter, as "hello," for "hellom".
    func reading(previousWord: String, typed: String, textBefore: String, endsWithSpace: Bool) -> String?
    /// Starts the work of `reading` for the same text ahead of time, while the person still types
    /// it, so a `reading` right after it is faster. The result of `reading` stays the same.
    func readAhead(previousWord: String, typed: String, textBefore: String)
    /// The predicted words of the prediction strip: the words that start with the letters
    /// `typed` and are longer than them, most probable first, up to `limit` words. `typed` holds
    /// lower-case letters and apostrophes, and `previousWord` is the lower-case word before
    /// them, or an empty string. Without a typed letter, the result holds the most probable
    /// words after `previousWord`.
    func predictedWords(previousWord: String, typed: String, limit: Int) -> [String]
    /// The predicted words in the order of the language model, each in the form that the strip
    /// shows, or nil when the checker has no numbers of the model for this text. The keyboard
    /// then shows the words of `predictedWords`.
    ///
    /// `typed` holds the typed letters with their capitals, and `textBefore` the field's text
    /// before them. `automaticFirst` says that the keyboard types the first letter of the word
    /// as a capital by itself. When the checker asks the model for the numbers of this text, it
    /// calls `whenReady` on the main thread once they are there, and the keyboard asks again.
    func modelPredictedWords(
        typed: String, previousWord: String, textBefore: String, automaticFirst: Bool, limit: Int,
        whenReady: @escaping @MainActor @Sendable () -> Void
    ) -> [String]?
    /// Counts one take-back of a correction of this word. From the second take-back on, the
    /// keyboard keeps the word as typed and never changes it again.
    func learn(_ word: String)
    /// True for a word the person brought back after a correction.
    func keeps(_ word: String) -> Bool
    /// The words the person brought back after a correction, in alphabetical order.
    var keptWords: [String] { get }
    /// The preferred capitals of the work area that is on, or nil without one.
    var preferredCapitals: PreferredCapitals? { get }
    /// Reads the settings that the person changes in the app, such as the switch of the work
    /// area. The keyboard calls it each time it appears.
    func readSettings()
}

extension SpellChecking {
    /// A checker that never puts a mark in place of a typed letter reads both kinds of text alike.
    func reading(previousWord: String, typed: String, textBefore: String, endsWithSpace: Bool) -> String? {
        reading(previousWord: previousWord, typed: typed, textBefore: textBefore)
    }
    func readAhead(previousWord: String, typed: String, textBefore: String) {}
    /// A checker without a lexicon predicts no words.
    func predictedWords(previousWord: String, typed: String, limit: Int) -> [String] { [] }
    /// A checker without a language model has no order of the model.
    func modelPredictedWords(
        typed: String, previousWord: String, textBefore: String, automaticFirst: Bool, limit: Int,
        whenReady: @escaping @MainActor @Sendable () -> Void
    ) -> [String]? { nil }
    var preferredCapitals: PreferredCapitals? { nil }
    /// A checker without settings has nothing to read.
    func readSettings() {}
    /// A checker that keeps no list has no kept words to name.
    var keptWords: [String] { [] }
}

/// A work area: the words of one field of work that the keyboard reads beside its lexicon, with
/// their preferred capitals. scripts/domain-pack/build_pack.py builds both files from public text
/// of the field, and docs/domain-pack-design.md describes them.
struct WorkArea {
    /// The name on the space bar when the person turns the area on or off.
    let title: String
    /// The words of the area as a supplement of the English lexicon (`duo_lexicon_set_supplement`).
    let supplement: TypingLexicon
    let capitals: PreferredCapitals

    /// The area "AI and software" of the app bundle.
    static func aiAndSoftware() -> WorkArea {
        WorkArea(
            title: "AI and software",
            supplement: TypingLexicon(resource: "supplement-ai-software", fullCheck: false),
            capitals: PreferredCapitals.bundled(resource: "supplement-ai-software"))
    }
}

/// English correction from the typing engine in Engine/duo_engine.c. The engine reads a
/// wrong neighbor key, also when that key is a symbol or a digit, a missing, extra or doubled
/// letter, swapped letters, and slips around the space bar, and it weighs each reading by how
/// common its words are. A language model then re-ranks the engine's best readings with the
/// text before them.
@MainActor
final class EngineSpellChecker: SpellChecking {
    /// 1 after build 80 emptied the kept words of the earlier builds, which kept a word at its
    /// first take-back. The keyboard empties that list once.
    private static let keptWordsResetKey = "englishKeptWordsReset"
    private let engine: EnglishTypingEngine
    /// The work area of this checker, or nil. The engine reads its words while the area is on.
    private let workArea: WorkArea?
    private(set) var workAreaIsOn: Bool
    /// Re-ranks the engine's readings. Without it the engine's own choice stays.
    let reranker: EnglishReranker?
    /// Words the person brought back after a correction, kept across keyboard launches.
    let keptWordList: KeptWords
    /// The store of the checker's own marks, such as the reset of the kept words of build 80. A
    /// test passes a store of its own, so the words it brings back do not reach the keyboard or
    /// another test.
    private let store: UserDefaults
    /// The store of the settings that the app changes, such as the switch of the work area
    /// (`KeyboardSettings.workAreaOffKey`).
    private let settingsStore: UserDefaults

    /// How the checker orders and writes the predicted words with the numbers of the model. The
    /// values are the choice of the benchmark (docs/prediction-strip-benchmark-results.md).
    struct PredictionSettings: Equatable {
        /// The share of the engine's own value in the order, from 0 to 1. With 0 the model orders
        /// the words alone (`duo_predict_english_with_model`).
        var engineWeight: Float = 0.3
        /// True writes each word in the form with the highest value for the model, as "Python"
        /// after "I use". False writes the form that the typed capitals ask for, as the engine's
        /// order does.
        var modelPicksTheForm = false
    }

    var predictionSettings = PredictionSettings()
    /// Gives the model's numbers for the predicted words. Without it the engine orders them.
    private let predictor: NextTokenScoring?
    /// The model's numbers for one text before a predicted word, with the text as the model
    /// read it. The strip predicts for one text at a time, so the checker keeps one answer.
    private var nextTokens: (context: String, numbers: [Float])?
    /// The text of the last request for numbers, so one text is asked once.
    private var requestedContext: String?

    /// With a work area, the checker lays the area's supplement over the engine's lexicon, unless
    /// the settings say that the person turned the area off. The checker then owns the engine's
    /// supplement, so another checker must not share that engine.
    ///
    /// `keptWordStore` holds the kept words, and `store` without it. When the two stores differ,
    /// the kept words of `store` move into `keptWordStore` (`KeptWords.moveLists`).
    /// `settingsStore` holds the settings of the app, and `store` without it.
    init(
        engine: EnglishTypingEngine, reranker: EnglishReranker?, store: UserDefaults, workArea: WorkArea? = nil,
        predictor: NextTokenScoring? = nil, keptWordStore: UserDefaults? = nil, settingsStore: UserDefaults? = nil
    ) {
        self.engine = engine
        self.predictor = predictor
        self.reranker = reranker
        self.store = store
        let settings = settingsStore ?? store
        self.settingsStore = settings
        self.workArea = workArea
        // A phone on which nobody has brought a word back yet does not have the stored list.
        if store.integer(forKey: Self.keptWordsResetKey) < 1 {
            store.removeObject(forKey: KeptWords.wordsKey)
            store.set(1, forKey: Self.keptWordsResetKey)
        }
        let kept = KeptWords(store: keptWordStore ?? store)
        kept.moveLists(from: store)
        keptWordList = kept
        // A store without the value gives false, so the area is on until the person turns it off.
        let areaOn = workArea != nil && !settings.bool(forKey: KeyboardSettings.workAreaOffKey)
        workAreaIsOn = areaOn
        if let workArea {
            engine.setSupplement(areaOn ? workArea.supplement : nil)
        }
    }

    /// The word table of the bundle: the words of the English lexicon and of the work area "AI and
    /// software", for the vocabulary of the bundled SmolLM2-135M model.
    static let wordTableResource = "word-table-smollm2"

    /// The engine with the English lexicon and the work area "AI and software" of the app bundle.
    /// `predictor` is the language model that orders the predicted words, or nil.
    ///
    /// The settings of the app come from the store of the app group (`KeyboardSettings`). With
    /// `sharesKeptWords` the kept words live in that store too, where the app lists them. A
    /// keyboard without Full Access cannot write to that store, so it passes false and keeps its
    /// words in its own store.
    static func bundled(
        reranker: EnglishReranker?, predictor: NextTokenScoring? = nil, sharesKeptWords: Bool
    ) -> EngineSpellChecker {
        guard let shared = KeyboardSettings.store else {
            preconditionFailure("this process has no access to the app group \(KeyboardSettings.appGroup)")
        }
        return EngineSpellChecker(
            engine: EnglishTypingEngine(
                lexicon: TypingLexicon(resource: "lexicon-english", fullCheck: false),
                wordTable: WordTable(resource: wordTableResource)),
            reranker: reranker, store: .standard, workArea: .aiAndSoftware(), predictor: predictor,
            keptWordStore: sharesKeptWords ? shared : nil, settingsStore: shared)
    }

    var preferredCapitals: PreferredCapitals? {
        workAreaIsOn ? workArea?.capitals : nil
    }

    func readSettings() {
        guard let workArea else { return }
        let on = !settingsStore.bool(forKey: KeyboardSettings.workAreaOffKey)
        guard on != workAreaIsOn else { return }
        workAreaIsOn = on
        engine.setSupplement(on ? workArea.supplement : nil)
        // The supplement took the personal table off and changed the numbers of its words.
        personalLearner?.englishWordNumbersChanged()
    }

    /// The personal word counts whose English table the engine uses. The learner keeps the table
    /// of the engine up to date, also after a change of the work area.
    private(set) weak var personalLearner: PersonalLearner?

    /// Lets `learner` set the personal table of this checker's engine.
    func attach(_ learner: PersonalLearner) {
        personalLearner = learner
        learner.attachEnglish(engine)
    }

    func reading(previousWord: String, typed: String, textBefore: String) -> String? {
        reading(previousWord: previousWord, typed: typed, textBefore: textBefore, endsWithSpace: true)
    }

    func reading(previousWord: String, typed: String, textBefore: String, endsWithSpace: Bool) -> String? {
        guard let engineReadings = engine.readings(
            previousWord: previousWord, typed: typed, limit: EnglishReranker.readingCount, endsWithSpace: endsWithSpace)
        else { return nil }
        let readings = WordsKeptAsTyped.keeping(engineReadings, typed: typed)
        guard let reranker else {
            // EnglishTypingEngine.readings holds exactly one chosen reading.
            return readings.first { $0.chosen }!.text
        }
        // The model may not change a typed word that is new in the work area.
        let candidates = preferredCapitals?.keepingNewWords(readings, typed: typed) ?? readings
        return reranker.choose(readings: candidates, textBefore: textBefore, typed: typed)
    }

    func readAhead(previousWord: String, typed: String, textBefore: String) {
        guard let reranker,
            let engineReadings = engine.readings(previousWord: previousWord, typed: typed, limit: EnglishReranker.readingCount)
        else { return }
        let readings = WordsKeptAsTyped.keeping(engineReadings, typed: typed)
        let candidates = preferredCapitals?.keepingNewWords(readings, typed: typed) ?? readings
        reranker.readAhead(readings: candidates, textBefore: textBefore, typed: typed)
    }

    func predictedWords(previousWord: String, typed: String, limit: Int) -> [String] {
        engine.predictedWords(previousWord: previousWord, typed: typed, limit: limit)
    }

    func modelPredictedWords(
        typed: String, previousWord: String, textBefore: String, automaticFirst: Bool, limit: Int,
        whenReady: @escaping @MainActor @Sendable () -> Void
    ) -> [String]? {
        // The model reads a word after a text and one space, as the word table holds the forms.
        // The first word of a field has no text before it, and the engine orders its words.
        guard let predictor, textBefore.hasSuffix(" "), !textBefore.dropLast().hasSuffix(" ") else { return nil }
        let context = LanguageModelPrompt.makeStock(textBefore: textBefore, readings: []).context
        guard !context.isEmpty else { return nil }
        guard let known = nextTokens, known.context == context else {
            if requestedContext != context {
                requestedContext = context
                predictor.nextTokens(after: context) { [weak self] numbers in
                    // A later text took the place of this one, or the model gave no numbers.
                    guard let self, let numbers, self.requestedContext == context else { return }
                    self.nextTokens = (context, numbers)
                    whenReady()
                }
            }
            return nil
        }
        let letters = typed.filter { $0.isLetter }
        guard let words = engine.predictedWords(
            previousWord: previousWord, typed: typed.lowercased(), next: known.numbers,
            engineWeight: predictionSettings.engineWeight, capitalOnly: typed.first?.isUppercase == true, limit: limit)
        else { return nil }
        let allCapitals = letters.count >= 2 && letters.allSatisfy { $0.isUppercase }
        var shown: [String] = []
        for entry in words {
            let text: String
            if allCapitals {
                text = entry.word.uppercased()
            } else if predictionSettings.modelPicksTheForm {
                text = self.text(of: entry)
            } else {
                let cased = KeyboardTextLogic.predictedWord(entry.word, typed: typed)
                text = preferredCapitals?.form(of: cased, typed: typed, automaticFirst: automaticFirst) ?? cased
            }
            if !shown.contains(text) { shown.append(text) }
        }
        return shown
    }

    /// A word in the form that the model's order picked for it (`DUO_FORM_*`).
    private func text(of entry: EnglishTypingEngine.ModelWord) -> String {
        let lower = LanguageModelPrompt.withAutomaticCapitals(entry.word, opensField: false)
        switch entry.form {
        case DUO_FORM_CAPITAL:
            return lower.prefix(1).uppercased() + lower.dropFirst()
        case DUO_FORM_PREFERRED:
            // Only a word of the work area has this form, and the area's table names it.
            guard let preferred = preferredCapitals?.preferredForm(of: entry.word) else {
                preconditionFailure("\(entry.word) has no preferred form in the work area")
            }
            return preferred
        default:
            return lower
        }
    }

    func learn(_ word: String) {
        keptWordList.learn(word)
    }

    func keeps(_ word: String) -> Bool {
        keptWordList.contains(word)
    }

    var keptWords: [String] { keptWordList.words }
}

/// Turns the keys' actions into edits of the document. The keyboard extension and the host app's
/// test field share this class, so both type by the same rules.
///
/// Select all works inside the keyboard only. iOS does not let a keyboard set a selection in the
/// app, so the select-all key stores the text around the cursor as "all text". The next cut, copy,
/// delete or typed character then acts on that text. The app itself does not draw a highlight.
@MainActor
final class KeyboardTextController: NSObject, KeyboardViewDelegate {
    private let keyboardView: KeyboardView
    private let document: KeyboardDocument
    private let spellChecker: SpellChecking

    /// The last autocorrection. One backspace right after it brings the typed text back, and
    /// counts a take-back of the correction (`SpellChecking.learn`). A tap on a predicted word or
    /// an emoji is the person's own choice, so a backspace after it is a plain delete, and the
    /// Backward key takes the tap back.
    private struct Correction {
        let original: String
        let corrected: String
        let terminator: String
    }

    private var lastCorrection: Correction?

    /// The word typed right before the current one, when one space followed it. `typed` holds
    /// the keys the person pressed and `shown` the text the field holds after any correction.
    /// The typing engine reads the two last words together, which lets it repair a slip around
    /// the space bar, such as "th e" for "the".
    private struct RecentWord {
        let typed: String
        let shown: String
        /// The end of the text before the cursor right after the word and its space. The next
        /// word is read together with this word only when the person typed it right here.
        let context: String
        /// True when the keyboard read the last typed letter of this word as a comma, as
        /// "hello," for "hellom". The next word is then read together with it only to find a
        /// slip of the space, as "letm e" for "let me".
        var readsComma = false
    }

    /// Count of characters that `RecentWord.context` holds.
    private static let recentContextLength = 48

    private var recentWord: RecentWord? {
        // Every step that forgets the word before a space also forgets the word before a semicolon.
        didSet { if recentWord == nil { wordBeforeSemicolon = nil } }
    }

    /// The word that a semicolon key ended, when the key came right after the word, as "didn" in
    /// "didn;". `typed` holds the keys the person pressed, `shown` the text the field holds after
    /// any correction, as "did", and `context` the end of the text right after the semicolon.
    /// Letters that follow at once make one word with a semicolon in it, as "did;t". The typing
    /// engine then reads the keys "didn;t", where the semicolon can be a slip for the apostrophe.
    private var wordBeforeSemicolon: RecentWord?

    /// The last space removal: a mark took the place of the one space between a word and the
    /// mark. The key right after it can restore the space, and one delete right after it brings
    /// the space back.
    private struct SpaceRemoval {
        /// The mark as the field holds it.
        let mark: String
        let form: KeyboardTextLogic.SpaceRemovalForm
        /// The end of the text before the cursor right after the removal. The removal counts
        /// only while the field still holds this text right before the cursor.
        let context: String

        /// The text that the removal typed in place of the space.
        var typed: String { form == .markThenSpace ? mark + " " : mark }
    }

    private var lastSpaceRemoval: SpaceRemoval?

    /// The end of the text before the cursor right after delete brought a space back. A mark
    /// typed next at this place keeps the space.
    private var keptSpaceContext: String?

    /// The owner hides the keyboard here.
    var onDismiss: @MainActor () -> Void = {}

    private static let languageKey = "typesChinese"
    private var remembersLanguage = false

    /// Opens the keyboard in the language it typed last, and stores each later switch. iOS
    /// starts the keyboard anew each time it appears, so without this call the keyboard would
    /// open in English every time.
    func rememberLanguage() {
        remembersLanguage = true
        // A phone that never switched the language does not have the stored value, and the
        // keyboard then opens in English.
        guard UserDefaults.standard.bool(forKey: Self.languageKey), !chineseMode else { return }
        chineseMode = true
        keyboardView.chineseActive = true
        refreshCaption()
    }

    /// Reads each finished sentence, and the sentence that the person is still writing when they
    /// pause, and proposes a fix. Without a proofreader the keyboard does not propose anything.
    var proofreader: SentenceProofreading?

    /// A fix that the proofreader proposed for the sentence right before the cursor. The
    /// candidate row shows the fix, and a tap on it replaces the sentence.
    struct ProofreadSuggestion: Equatable {
        let original: String
        let corrected: String
    }

    private(set) var proofreadSuggestion: ProofreadSuggestion?
    /// The text at the left end of the candidate row while the row shows the proofreader's fix.
    private var proofreadCaption = ""
    /// The request that is running now. The tests wait for it.
    private(set) var proofreadTask: Task<Void, Never>?
    /// The sentence of the latest request, so one sentence is read once.
    private var proofreadSentence: String?
    /// The reasons for a missing answer that the space bar has shown already.
    private var shownProofreadNotes: Set<String> = []
    /// Seconds without a key press before the keyboard reads the sentence that the person is
    /// still writing. A sentence that ends in a mark is read at once.
    var proofreadPauseSeconds: Double = 1.0
    /// The wait for a pause in the typing. Each key press starts it again. The tests wait for it.
    private(set) var pauseTask: Task<Void, Never>?

    /// The text that starts the language model test when a space follows it.
    static let languageModelTrigger = "duo:lm"
    /// The Pinyin letters that start the language model test in Chinese mode, with the return
    /// key. Chinese mode types a full-width colon, so "duo:lm" cannot be typed there. The return
    /// key types the letters as plain text, and nobody needs "duolm" as plain text.
    static let chineseLanguageModelTrigger = "duolm"

    /// Runs the language model test. Without a measurer the trigger text is typed as any
    /// other text, and the test does not load a model.
    var languageModelMeasurer: LanguageModelMeasuring?
    /// The run of the test that is under way now. The tests wait for it.
    private(set) var languageModelTask: Task<Void, Never>?

    /// Loads the language model of the English corrections. The controller asks for a load
    /// when the keyboard appears in English and when the person switches to English, so
    /// Chinese typing never loads the model.
    var languageModelLoader: LanguageModelLoading?

    /// Reads the setting "Backspace takes back a correction" (`KeyboardSettings`) at each
    /// backspace, so a change in the app counts at once. A test sets its own value.
    var backspaceTakesBackCorrection: () -> Bool = { KeyboardSettings.backspaceTakesBackCorrection }

    /// The Chinese language model, which picks the first Pinyin candidate. The controller asks
    /// for a load when the keyboard appears in Chinese and when the person switches to Chinese,
    /// and frees the English model then. A switch to English frees the Chinese model.
    var chineseReranker: ChineseReranking?

    /// The reading that the Chinese model chose for `letters` after `context`, against the
    /// engine's first reading `engineFirst`. The candidates show it first while the letters and
    /// the text before them stay the same.
    private var modelLead: (letters: String, context: String, engineFirst: String, text: String)?
    /// The letters and the text before them of the last request to the Chinese model, so the
    /// same request goes out once.
    private var lastModelRequest: (letters: String, context: String)?
    /// The Chinese model's predictions for the candidate row, and the text before the cursor they are for.
    private var chinesePrediction: (context: String, characters: [String])?
    /// The text of the last request for predictions, so the same request goes out once.
    private var lastPredictionRequest: String?

    /// A short text that stays on the space bar while the keyboard types English, such as the
    /// words that the language model did not load. A notice and select all still come first.
    private var englishCaption: String?

    private var previousInsertWasSpace = false
    private var lastSpaceTime: TimeInterval = 0
    private var notice: String?

    /// The document's text at the moment the user pressed select all.
    private struct AllText: Equatable {
        let before: String
        let after: String
        var text: String { before + after }
    }

    private var allText: AllText?

    /// A replacement of all text that waits for the document to confirm a cursor move.
    private struct PendingReplacement {
        let snapshot: AllText
        /// Text that goes in as it is after the delete, such as pasted text.
        var rawInsert: String?
        /// Typed characters that wait for the delete. They then take the normal typing path, so
        /// a Pinyin letter reaches the Pinyin buffer and an English word gets autocorrection.
        var typed: [String]
        let documentIdentifier: UUID
        var attempts = 0
    }

    private var pending: PendingReplacement?

    /// True while the keyboard types Simplified Chinese through Pinyin.
    private(set) var chineseMode = false

    // MARK: Auto language

    /// Reads the setting "Auto language" (`KeyboardSettings.autoLanguageIsOn`) at each
    /// sentence start. A test passes its own value.
    var autoLanguageIsOn: () -> Bool = { KeyboardSettings.autoLanguageIsOn }
    /// The detector of the auto language mode. The controller loads the bundled one the first
    /// time the setting is on. A test passes its own.
    var autoLanguageDetector: AutoLanguageDetector?
    /// Where the auto language mode stands in the sentence that the person types now.
    private(set) var autoLanguageSentence = AutoLanguageSentence.idle
    /// Inside a sentence that the keyboard types in Chinese, the letters typed since the Pinyin
    /// buffer was last empty, in lower case. The keyboard reads them as one word, which may be an
    /// English word, as "python" in "我用python写". Nil while no such word is open.
    private var autoLanguageWord: String?
    /// True while the first candidate is the typed letters as an English word, because
    /// `AutoLanguageDetector.wordIsEnglish` read the open word as English.
    private var englishWordLeads = false
    /// True after a long press on the language key: the keyboard keeps its language and stops
    /// choosing one, until the next long press. The keyboard stores it, so a new start keeps it.
    private(set) var autoLanguageLocked = UserDefaults.standard.bool(forKey: KeyboardTextController.autoLanguageLockedKey)
    private static let autoLanguageLockedKey = "autoLanguageLocked"
    /// The Pinyin letters typed so far that are not Chinese text yet. The field shows them as
    /// marked text, so the person sees what the keys typed. A picked candidate takes the place
    /// of the letters it covers, and the return key leaves the letters as plain text.
    private(set) var pinyinBuffer = "" {
        didSet {
            keyboardView.pinyinLettersWait = !pinyinBuffer.isEmpty
            showPinyinLettersInTheField()
        }
    }
    /// The marked text that the keyboard last put into the field: the Pinyin letters, or an
    /// empty string while the field holds no marked text of the keyboard.
    private var markedPinyin = ""
    /// True once the field's text before the cursor ended with `markedPinyin`. From then on, a
    /// field whose text no longer ends with the letters was changed by the person or the app.
    /// A field that never reports its marked text gives no such sign, and the letters stay.
    private var fieldShowedMarkedPinyin = false
    private var pinyinCandidates: [PinyinCandidate] = []
    /// The candidates picked since the buffer was last empty.
    private var sessionPicks: [PinyinCandidate] = []
    /// True after an opening quotation mark, so the next one closes. The quote keys show the
    /// quote they type next, so the keyboard view follows both values.
    private var doubleQuoteIsOpen = false {
        didSet { keyboardView.chineseDoubleQuoteIsOpen = doubleQuoteIsOpen }
    }
    private var singleQuoteIsOpen = false {
        didSet { keyboardView.chineseSingleQuoteIsOpen = singleQuoteIsOpen }
    }
    private let makePinyinEngine: @MainActor () -> PinyinEngine
    /// The dictionary loads on the first switch to Chinese, so English typing does not pay for the load.
    private lazy var pinyinEngine: PinyinEngine = loadPinyinEngine()
    private var pinyinEngineLoaded = false

    /// The personal word counts, which learn the words that the person commits in Chinese and
    /// English (docs/personal-word-counts-design.md). Nil learns nothing, as in the unit tests and
    /// the app's preview keyboard. The owner sets it before the first key press.
    var personalLearner: PersonalLearner? {
        didSet { precondition(!pinyinEngineLoaded, "set the personal learner before the Pinyin engine loads") }
    }
    /// The first candidate that the row showed for all the letters of the unit of picks that runs
    /// now. The store compares it with the committed text to find the fixed words.
    private var sessionFirstCandidate: String?
    /// The text field of the last Chinese unit. A unit in another field has no word before it.
    private var learnedDocument: UUID?
    /// The picks of the last finished Chinese unit, its first candidate, and the
    /// `PersonalLanguageLearner.pendingVersion` of its waiting unit (nil when it taught nothing).
    /// A take-back of its last pick lets the picks before it run again.
    private var lastFinishedUnit: (picks: [PinyinCandidate], first: String?, version: Int?)?

    /// True when the picks of `finished` can run again without a count twice: the unit taught
    /// nothing, or its unit still waits, so the take-back cancels it.
    private func finishedUnitStillWaits(_ finished: (picks: [PinyinCandidate], first: String?, version: Int?)) -> Bool {
        guard let version = finished.version else { return true }
        guard let chinese = personalLearner?.chinese else { return false }
        return chinese.pending != nil && chinese.pendingVersion == version
    }

    private func loadPinyinEngine() -> PinyinEngine {
        let engine = makePinyinEngine()
        pinyinEngineLoaded = true
        if let personalLearner {
            engine.usesLearnedWords = personalLearner.settings.keepsOldPinyinMemory
            if let decoder = engine.decoder { personalLearner.attachChinese(decoder) }
        }
        return engine
    }

    /// The learner of the Chinese words in this field, or nil: a field without autocorrection, and
    /// a field for a password, a user name or a code (`KeyboardDocument.allowsLearning`), teach
    /// nothing.
    private var chineseLearner: PersonalLearner? {
        guard let personalLearner, personalLearner.chinese != nil, fieldTeaches else { return nil }
        return personalLearner
    }

    /// The learner of the English words in this field, or nil.
    private var englishLearner: PersonalLearner? {
        guard let personalLearner, personalLearner.english != nil, fieldTeaches else { return nil }
        return personalLearner
    }

    private var fieldTeaches: Bool { document.allowsAutocorrection && document.allowsLearning }

    /// The candidates picked since the buffer was last empty, as (spelling, text).
    private var sessionPickTexts: [(spelling: String, word: String)] {
        sessionPicks.map { ($0.spelling, $0.word) }
    }

    /// Ends the unit of picks: the store learns the picked candidates, when there are any
    /// (`PersonalLearner.learnChineseUnit`). Call it before `sessionPicks` empties.
    private func finishChineseUnit() {
        defer { sessionFirstCandidate = nil }
        guard !sessionPicks.isEmpty else { return }
        lastFinishedUnit = (sessionPicks, sessionFirstCandidate, nil)
        guard let personalLearner, personalLearner.chinese != nil else { return }
        guard let learner = chineseLearner, let first = sessionFirstCandidate else {
            personalLearner.breakChineseChain()
            return
        }
        if learnedDocument != document.documentIdentifier {
            learner.breakChineseChain()
            learnedDocument = document.documentIdentifier
        }
        learner.learnChineseUnit(picks: sessionPickTexts, first: first)
        if let chinese = learner.chinese, chinese.pending != nil {
            lastFinishedUnit = (sessionPicks, first, chinese.pendingVersion)
        }
    }

    /// Text that the store does not learn came between two Chinese units, as an English word, plain
    /// letters or an emoji, so the next unit has no word before it.
    private func breakChineseChain() {
        personalLearner?.breakChineseChain()
    }

    /// Lets the Pinyin engine read after the word before the letters, when the settings ask for it
    /// (`PersonalLearningSettings.readsAfterPreviousWord`).
    private func updateWordBeforePinyin() {
        guard let personalLearner, personalLearner.chinese != nil else { return }
        pinyinEngine.wordBefore = personalLearner.chineseWordBefore(picks: sessionPickTexts)
    }

    /// The keys that end a sentence. They clear the word before the next Chinese unit, as in the
    /// benchmark (`SENTENCE_END` of scripts/personal-words/bench_zh/common.py).
    private static let sentenceEndKeys: Set<String> = [
        ".", "!", "?", "\n", KeyboardTextLogic.lineSeparator, "\u{3002}", "\u{FF01}", "\u{FF1F}", "\u{2026}",
    ]

    /// The emoji that the candidate row offers for a word.
    private let emojiSuggestions: EmojiSuggestions

    /// One entry of the candidate row.
    private enum RowItem: Equatable {
        /// The proofreader's fix of the sentence before the cursor.
        case proofread
        /// The Pinyin candidate at this index of `pinyinCandidates`.
        case pinyin(Int)
        /// An emoji of the English word before the cursor, or of the first Pinyin candidate.
        case emoji(String)
        /// A prediction of the Chinese model while no Pinyin letters wait (`chinesePredictions`).
        case prediction(String)
    }

    /// The entries of the candidate row, from left to right. A tap on the row gives an index here.
    private var rowItems: [RowItem] = []
    /// The text at the left end and the words of the row as the keyboard view shows them, or
    /// nil before the first change of the row.
    private var shownRow: (composition: String?, words: [String])?

    init(
        keyboardView: KeyboardView, document: KeyboardDocument, spellChecker: SpellChecking,
        pinyinEngine: @escaping @MainActor () -> PinyinEngine,
        emojiSuggestions: EmojiSuggestions = .bundled
    ) {
        self.keyboardView = keyboardView
        let metered = MeteredDocument(base: document)
        self.document = metered
        self.spellChecker = spellChecker
        self.makePinyinEngine = pinyinEngine
        self.emojiSuggestions = emojiSuggestions
        super.init()
        metered.onChange = { [weak self] characters in
            self?.countTyping(characters)
        }
        metered.beforeEdit = { [weak self] edit in
            self?.noteEdit(edit)
        }
        keyboardView.delegate = self
        // A tap on the typed Pinyin letters types them as plain letters.
        keyboardView.onSelectComposition = { [weak self] in
            guard let self else { return }
            self.beginTypingAction(typing: true)
            self.commitPinyinLetters()
            self.endTypingAction()
        }
    }

    // MARK: Edit history

    /// The steps that the Backward key takes back and that the Redo key makes again.
    ///
    /// iOS gives a keyboard no call for the undo of the app, so the keyboard keeps the steps of
    /// its own edits (`EditHistory`). One action of the person is one step: a key press, a tap
    /// on a word or on a candidate, a paste. The typed characters of one word join into one
    /// step, and so do the deletes of the delete key in a row.
    ///
    /// The keyboard edits only at the cursor. So the history holds only while the cursor stays
    /// where the last step left it. A move of the cursor and a change of the text by the app or
    /// by the person's touch empty the history.
    private(set) var history = EditHistory() {
        didSet {
            keyboardView.canUndo = history.canUndo
            keyboardView.showsRedo = history.canRedo
            if !history.canRedo, !stepsTakenBack.isEmpty { stepsTakenBack = [:] }
        }
    }

    /// What the Backward key changed beside the field, by the count of the Redo key's steps right
    /// after the take-back: the waiting units of the personal word counts and the Chinese picks of
    /// the unit that runs, as they stood before the take-back. The Redo key of that step brings
    /// them back.
    private struct StateBeforeTakeBack {
        let learning: PersonalLearner.WaitingState?
        let sessionPicks: [PinyinCandidate]
        let sessionFirstCandidate: String?
    }

    private var stepsTakenBack: [Int: StateBeforeTakeBack] = [:]

    /// The edits of the action of the person that runs now.
    private struct OpenStep {
        /// The text before the cursor at the start of the action, without the marked Pinyin
        /// letters, less the characters that the action took out of it.
        var kept: String
        /// The text that the person selected in the app. The first edit of the action takes it out.
        var selection: String?
        let hadSelection: Bool
        var removed = ""
        var added = ""
        /// The Pinyin letters and the state of the quote keys at the start of the action.
        var letters: String
        var quotes: EditStep.Quotes
        /// True when the action took out text that the keyboard could not read. The Backward
        /// key cannot bring such text back, so the history ends there.
        var lost = false
        /// The text that the key of the action types by itself, before any change that the
        /// keyboard makes on its own, such as a correction. `typedCount` counts the keys.
        var typed: String?
        var typedCount = 0
        var isDelete = false
        /// True when the action put new text in the place of all the text of select all.
        var replacesAll = false
        /// True when the auto language mode moved the typed English letters into the Pinyin
        /// buffer during the action. The key and the move are then one step, so the Backward key
        /// brings back the letters without the key's text.
        var movedLettersIntoPinyin = false
        /// The words as the person typed them, when the action corrected them.
        var keeps: [String] = []
    }

    private var openStep: OpenStep?
    /// The count of the actions that run now, one inside the other.
    private var openHistoryActions = 0
    /// True while the Backward key or the Redo key edits the document. Such edits are no new step.
    private var appliesHistory = false

    /// The place of the cursor right after the newest change of the history: the end of the text
    /// before the cursor, and the text field.
    private struct HistoryPlace {
        let context: String
        let document: UUID
    }

    private var historyPlace: HistoryPlace?
    /// The most characters that `HistoryPlace.context` holds.
    private static let historyContextLength = 48

    private var quoteState: EditStep.Quotes {
        EditStep.Quotes(doubleIsOpen: doubleQuoteIsOpen, singleIsOpen: singleQuoteIsOpen)
    }

    /// The text before the cursor without the Pinyin letters that the field shows as marked text.
    private func committedTextBeforeCursor() -> String {
        let before = document.textBeforeCursor
        guard !markedPinyin.isEmpty, before.hasSuffix(markedPinyin) else { return before }
        return String(before.dropLast(markedPinyin.count))
    }

    /// Starts the step of an action of the person.
    private func beginHistoryAction() {
        openHistoryActions += 1
        guard openHistoryActions == 1 else { return }
        forgetStaleHistory()
        let selection = document.selectedText
        openStep = OpenStep(
            kept: committedTextBeforeCursor(), selection: selection, hadSelection: selection != nil,
            letters: pinyinBuffer, quotes: quoteState)
    }

    /// Ends the step of an action of the person, and puts the step into the history.
    private func endHistoryAction() {
        openHistoryActions -= 1
        guard openHistoryActions == 0 else { return }
        // A unit that the action committed waits now: its place in the field lets a later delete
        // or take-back of its text cancel it.
        defer { personalLearner?.locateWaitingUnit(textBeforeCursor: committedTextBeforeCursor()) }
        guard let open = openStep else { return }
        openStep = nil
        record(open)
    }

    /// True while a delete into the text of the waiting unit of the personal word counts cancels
    /// the unit: the delete key's plain delete and the Backward key's delete. A correction or a
    /// space removal takes text out and puts it back, and cancels nothing.
    private var deletesCancelWaitingUnit = false

    /// Runs `body` with `deletesCancelWaitingUnit` true.
    private func withDeletesCancellingWaitingUnit(_ body: () -> Void) {
        let before = deletesCancelWaitingUnit
        deletesCancelWaitingUnit = true
        body()
        deletesCancelWaitingUnit = before
    }

    /// Follows one edit for the place of the waiting unit of the personal word counts
    /// (`PersonalLearner.charactersAfterWaitingUnit`).
    private func noteEditForLearner(_ edit: DocumentEdit) {
        guard let personalLearner else { return }
        guard document.selectedText == nil else {
            // The edit takes out the selection, whose place the keyboard does not know.
            personalLearner.loseWaitingUnitPlace(cancels: false)
            return
        }
        switch edit {
        case .insert(let text):
            personalLearner.noteInserted(text.count)
        case .deleteBackward:
            personalLearner.noteDeleted(cancels: deletesCancelWaitingUnit)
        case .moveCursor, .unmark:
            personalLearner.loseWaitingUnitPlace(cancels: false)
        }
    }

    /// Follows one edit of the document, right before the edit happens.
    private func noteEdit(_ edit: DocumentEdit) {
        noteEditForLearner(edit)
        guard !appliesHistory else { return }
        guard var open = openStep else {
            // An edit outside an action of the person: a line of a test's report, the letters
            // that the keyboard commits when it leaves, a move of the cursor. The steps before
            // it no longer end at the cursor.
            clearHistory()
            return
        }
        switch edit {
        case .insert(let text):
            if let selection = open.selection {
                open.removed = selection + open.removed
                open.selection = nil
            }
            open.added += text
        case .deleteBackward:
            if let selection = open.selection {
                // A delete takes the selected text out as a whole.
                open.removed = selection + open.removed
                open.selection = nil
            } else if !open.added.isEmpty {
                open.added.removeLast()
            } else if let last = open.kept.popLast() {
                open.removed = String(last) + open.removed
            } else {
                open.lost = true
            }
        case .moveCursor(let offset):
            // The steps so far end at the cursor's old place, so the history starts again at
            // the new place. A delete after the move, as of the forward delete key, is the first
            // step there, and it takes out the text that the cursor passed.
            clearHistory()
            let before: String? = open.lost || open.selection != nil ? nil : open.kept + open.added
            open = OpenStep(
                kept: before.flatMap { Self.text($0, after: document.textAfterCursor, movedBy: offset) } ?? "",
                selection: nil, hadSelection: open.hadSelection, letters: pinyinBuffer, quotes: quoteState)
        case .unmark:
            // The marked letters stay in the field as plain text that no step put there.
            open.lost = true
        }
        openStep = open
    }

    /// The text before the cursor after a move of the cursor by `offset` UTF-16 units, or nil
    /// when the texts `before` and `after` of the old place do not show the passed characters.
    private static func text(_ before: String, after: String, movedBy offset: Int) -> String? {
        var left = abs(offset)
        var passed = 0
        for character in offset > 0 ? Array(after) : Array(before.reversed()) {
            guard left > 0 else { break }
            left -= String(character).utf16.count
            passed += 1
        }
        guard left == 0 else { return nil }
        return offset > 0 ? before + after.prefix(passed) : String(before.dropLast(passed))
    }

    /// Notes the text that the key of the open action types by itself.
    private func noteTyped(_ text: String) {
        openStep?.typed = text
        openStep?.typedCount += 1
    }

    /// Puts the edits of a finished action into the history.
    ///
    /// A key that types its character is a typing step. When the keyboard also changed the text
    /// by itself, as a correction or a space removal does, the change is a step of its own after
    /// the typing step. The Backward key then takes only the change back, and the field holds
    /// the text as the keys typed it.
    private func record(_ open: OpenStep) {
        guard !open.lost else {
            clearHistory()
            return
        }
        let quotes = quoteState
        var whole = EditStep(
            removed: open.removed, added: open.added, lettersBefore: open.letters, lettersAfter: pinyinBuffer,
            quotesBefore: open.quotes, quotesAfter: quotes
        ).trimmed()
        guard !whole.isEmpty else { return }
        // The field shows the text that the action put in, or the end of it when the app hands
        // out only a part of its text. Any other text means that the field did not take the
        // edits as the keyboard made them.
        let before = committedTextBeforeCursor()
        guard open.added.isEmpty || before.hasSuffix(open.added) || open.added.hasSuffix(before) else {
            clearHistory()
            return
        }
        if open.isDelete {
            whole.run = .deleting
            history.record(whole)
        } else if let typed = open.typed, open.typedCount == 1, !open.replacesAll, !open.hadSelection,
                  !open.movedLettersIntoPinyin {
            if open.letters.isEmpty, pinyinBuffer.isEmpty {
                history.record(EditStep(
                    removed: "", added: typed, quotesBefore: open.quotes, quotesAfter: quotes,
                    run: EditStep.typing(typed)))
                let change = EditStep(
                    removed: open.removed + typed, added: open.added, quotesBefore: quotes, quotesAfter: quotes,
                    keeps: open.keeps
                ).trimmed()
                if !change.isEmpty { history.record(change) }
            } else {
                // A Pinyin letter changes only the letters that wait. A key that picks a
                // candidate, as the space bar does, is a step of its own.
                if open.removed.isEmpty, open.added.isEmpty { whole.run = EditStep.typing(typed) }
                history.record(whole)
            }
        } else {
            history.record(whole)
        }
        markHistoryPlace()
    }

    /// Stores the place of the cursor as the place where the history holds.
    private func markHistoryPlace() {
        historyPlace = HistoryPlace(
            context: String(committedTextBeforeCursor().suffix(Self.historyContextLength)),
            document: document.documentIdentifier)
    }

    /// True while the cursor sits where the newest change of the history left it, in the same
    /// text field. A context shorter than its limit is all the text before the cursor, so the
    /// field must then hold exactly that text there.
    private func historyHoldsHere() -> Bool {
        guard let place = historyPlace, place.document == document.documentIdentifier else { return false }
        let before = committedTextBeforeCursor()
        return before.hasSuffix(place.context)
            && (place.context.count == Self.historyContextLength || before.count == place.context.count)
    }

    /// Empties the history when the cursor moved or the text changed since its newest change.
    private func forgetStaleHistory() {
        if !history.isEmpty, !historyHoldsHere() { clearHistory() }
    }

    private func clearHistory() {
        if !history.isEmpty { history.clear() }
        historyPlace = nil
        // The cursor moved, or the text changed in a way the keyboard cannot follow.
        personalLearner?.loseWaitingUnitPlace(cancels: false)
    }

    /// Takes the newest step of the history back (`back` true), or makes the step again that the
    /// Backward key took back last. The keyboard edits the field only when the text before the
    /// cursor ends with the text that the step takes out.
    private func stepThroughHistory(back: Bool) {
        // The edits of this action are no new step.
        openStep = nil
        guard document.selectedText == nil else {
            // A delete would take the selected text out in place of the text of the step.
            showNotice("Clear the selection first")
            return
        }
        forgetStaleHistory()
        guard let step = back ? history.undoSteps.last : history.redoSteps.last else {
            showNotice(back ? "Nothing to undo" : "Nothing to redo")
            return
        }
        let takenOut = back ? step.added : step.removed
        let putIn = back ? step.removed : step.added
        let lettersNow = back ? step.lettersAfter : step.lettersBefore
        let lettersThen = back ? step.lettersBefore : step.lettersAfter
        guard pinyinBuffer == lettersNow, committedTextBeforeCursor().hasSuffix(takenOut) else {
            clearHistory()
            showNotice(back ? "Nothing to undo" : "Nothing to redo")
            return
        }
        // The counts and the picks before the step changes them, for the Redo key of this step.
        let stateBefore = StateBeforeTakeBack(
            learning: personalLearner?.waitingState, sessionPicks: sessionPicks, sessionFirstCandidate: sessionFirstCandidate)
        let redoState = back ? nil : stepsTakenBack[history.redoSteps.count]
        appliesHistory = true
        setAllText(nil)
        updateSessionPicks(back: back, takenOut: takenOut, putIn: putIn, lettersNow: lettersNow, lettersThen: lettersThen)
        if back, !step.keeps.isEmpty {
            // A take-back of a correction counts the typed words as the person's pick, when the
            // correction's unit still waits.
            personalLearner?.takeBackEnglish(typed: step.keeps, removing: takenOut.count)
        }
        if !takenOut.isEmpty || !putIn.isEmpty {
            // The marked letters stand after the text of the step, so they leave the field first.
            if !markedPinyin.isEmpty {
                markedPinyin = ""
                document.setMarkedText("")
            }
            // Text that leaves the field leaves the typing speed, as with a delete. Text that
            // comes back was not typed now, so it does not count. A take-back of a commit takes
            // the text of the waiting unit out, which cancels the unit's counts.
            if back, step.keeps.isEmpty {
                withDeletesCancellingWaitingUnit { deleteBackward(count: takenOut.count) }
            } else {
                deleteBackward(count: takenOut.count)
            }
            if !putIn.isEmpty {
                withoutTypingCount { document.insertText(putIn) }
            }
        }
        let quotes = back ? step.quotesBefore : step.quotesAfter
        doubleQuoteIsOpen = quotes.doubleIsOpen
        singleQuoteIsOpen = quotes.singleIsOpen
        // Letters that wait for a candidate need Chinese mode, the mode that typed them.
        if !lettersThen.isEmpty, !chineseMode { setChineseMode(true) }
        pinyinBuffer = lettersThen
        refreshCandidates()
        appliesHistory = false
        if back {
            history.stepBack()
            stepsTakenBack[history.redoSteps.count] = stateBefore
            // The person took a correction back, so the keyboard keeps the words as typed, as
            // after a delete right after a correction.
            for word in step.keeps { spellChecker.learn(word) }
            if !step.keeps.isEmpty {
                broughtBack = Set(step.keeps.map { $0.lowercased() })
                showNotice(takeBackNotice(step.keeps))
            }
        } else {
            history.stepForward()
            // The step comes back with the counts and the picks that it had.
            if let redoState {
                if let learning = redoState.learning { personalLearner?.restore(learning) }
                sessionPicks = redoState.sessionPicks
                sessionFirstCandidate = redoState.sessionFirstCandidate
            }
        }
        markHistoryPlace()
    }

    /// The Chinese picks of the unit that runs after a step of the Backward key (`back`) or of the
    /// Redo key. A step that changes only the letters keeps the picks. A take-back of the last
    /// pick, with letters left, takes that pick out, and when the pick ended the unit, the picks
    /// before it run again. Any other step ends the unit without a count. The Redo key brings
    /// back the picks of its step afterwards (`stepsTakenBack`).
    private func updateSessionPicks(back: Bool, takenOut: String, putIn: String, lettersNow: String, lettersThen: String) {
        if takenOut.isEmpty, putIn.isEmpty { return }
        if back, putIn.isEmpty, !lettersThen.isEmpty {
            if let last = sessionPicks.last, last.word == takenOut {
                sessionPicks.removeLast()
                if sessionPicks.isEmpty { sessionFirstCandidate = nil }
                return
            }
            if lettersNow.isEmpty, sessionPicks.isEmpty, let finished = lastFinishedUnit,
               let last = finished.picks.last, last.word == takenOut, finishedUnitStillWaits(finished) {
                sessionPicks = Array(finished.picks.dropLast())
                sessionFirstCandidate = sessionPicks.isEmpty ? nil : finished.first
                lastFinishedUnit = nil
                return
            }
        }
        sessionPicks = []
        sessionFirstCandidate = nil
    }

    private func setChineseMode(_ on: Bool) {
        chineseMode = on
        keyboardView.chineseActive = on
        refreshCaption()
        if remembersLanguage {
            UserDefaults.standard.set(on, forKey: Self.languageKey)
        }
        loadTheModelOfTheLanguage()
        // The strip shows the predictions of the new language.
        showRow()
    }

    /// Loads the model of the language that the keyboard types, after it frees the model of the
    /// other language. Both models together could pass the memory limit of the keyboard.
    private func loadTheModelOfTheLanguage() {
        if chineseMode {
            languageModelLoader?.unloadForOtherLanguage()
            chineseReranker?.loadInBackground()
        } else {
            chineseReranker?.unloadForOtherLanguage()
            languageModelLoader?.loadInBackground()
        }
    }

    // MARK: Typing speed

    /// The typing speed of the last seconds, which the top row shows (`TypingSpeedView`).
    private(set) var typingSpeed = TypingSpeedMeter()
    /// The clock of the typing speed, in seconds. A test passes a clock of its own.
    var typingClock: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }
    /// False while text that the person did not type goes into the document: pasted text, and
    /// the lines of a test's report. The typing speed does not count such text.
    private var countsTyping = true
    /// The count of the person's actions that run now. An action is a key press or a tap on a
    /// word, and its edits of the document count as one change of the text.
    private var openTypingActions = 0
    /// The characters that the open action put into the document, less those it took out.
    private var actionCharacters = 0
    /// True when the open action is typing: it changed the document, or it is a key of the text.
    private var actionIsTyping = false

    /// Starts an action of the person. `typing` is true for a key or a tap that writes text,
    /// also when its letters wait outside the document, as Pinyin letters do.
    private func beginTypingAction(typing: Bool) {
        beginHistoryAction()
        openTypingActions += 1
        if typing { actionIsTyping = true }
    }

    /// Ends an action of the person, and counts the change of the text that the action made.
    private func endTypingAction() {
        openTypingActions -= 1
        if openTypingActions == 0 { countTypingAction() }
        endHistoryAction()
    }

    /// Counts characters that went into the document, or out of it for a negative count. An
    /// edit outside an action of the person is a change of its own.
    private func countTyping(_ characters: Int) {
        guard countsTyping else { return }
        actionCharacters += characters
        actionIsTyping = true
        if openTypingActions == 0 { countTypingAction() }
    }

    private func countTypingAction() {
        guard actionIsTyping else { return }
        typingSpeed.record(characters: actionCharacters, at: typingClock())
        actionCharacters = 0
        actionIsTyping = false
        keyboardView.showTypingSpeed(typingSpeed.wordsPerMinute)
    }

    /// Runs edits of the document that are not typing.
    private func withoutTypingCount(_ body: () -> Void) {
        let counted = countsTyping
        countsTyping = false
        body()
        countsTyping = counted
    }

    /// Puts the Pinyin letters into the field as marked text, in place of the marked text that
    /// the field holds for the keyboard.
    private func showPinyinLettersInTheField() {
        guard pinyinBuffer != markedPinyin else { return }
        // The state changes first: a field can report its change before the call returns.
        markedPinyin = pinyinBuffer
        fieldShowedMarkedPinyin = false
        document.setMarkedText(pinyinBuffer)
    }

    /// Puts text into the field in the place of the marked Pinyin letters.
    private func insertInPlaceOfMarkedPinyin(_ text: String) {
        markedPinyin = ""
        document.insertText(text)
    }

    /// Forgets the Pinyin letters after the person or the app moved the cursor or changed the
    /// text. The field keeps what it holds, and the keyboard edits nothing.
    private func abandonPinyinLetters() {
        markedPinyin = ""
        document.unmarkText()
        finishChineseUnit()
        breakChineseChain()
        sessionPicks = []
        pinyinBuffer = ""
        refreshCandidates()
    }

    /// The owner calls this when the app's text or cursor changed.
    func documentDidChange() {
        if !markedPinyin.isEmpty {
            if document.textBeforeCursor.hasSuffix(markedPinyin) {
                fieldShowedMarkedPinyin = true
            } else if fieldShowedMarkedPinyin {
                abandonPinyinLetters()
            }
        }
        if let allText, allText != currentText() {
            setAllText(nil)
        }
        // A cursor move, a selection or a text change of the app ends the state of the last
        // space removal.
        if let removal = lastSpaceRemoval, !cursorSitsRightAfter(removal.context) {
            lastSpaceRemoval = nil
        }
        if let context = keptSpaceContext, !cursorSitsRightAfter(context) {
            keptSpaceContext = nil
        }
        // A field can report its change in the middle of an action of the keyboard. The history
        // is checked only between two actions.
        if openHistoryActions == 0, !appliesHistory { forgetStaleHistory() }
        updateAutoShift()
    }

    // MARK: State shown on the keyboard

    private func updateAutoShift() {
        // Pinyin letters are lower case, so Chinese typing does not use automatic capitals.
        let capitalize = !chineseMode && KeyboardTextLogic.shouldAutoCapitalize(
            before: document.textBeforeCursor, type: document.autocapitalizationType)
        keyboardView.setAutomaticShift(capitalize)
        // Each change of the text ends here, so the emoji of the word before the cursor follow the text.
        showRow()
    }

    private func refreshCaption() {
        keyboardView.selectAllActive = allText != nil
        keyboardView.spaceCaption = notice
            ?? (allText != nil ? "All text selected" : languageCaption())
    }

    /// The caption of the language on the space bar. With the auto language mode on, it also says
    /// whether the keyboard chooses the language ("auto") or keeps it ("locked").
    private func languageCaption() -> String? {
        guard autoLanguageIsOn() else { return chineseMode ? "\u{62FC}\u{97F3}" : englishCaption }
        let language = chineseMode ? "\u{62FC}\u{97F3}" : (englishCaption ?? "English")
        return language + (autoLanguageLocked ? " \u{00B7} locked" : " \u{00B7} auto")
    }

    /// The owner calls this when the keyboard appears.
    func keyboardWillAppear() {
        spellChecker.readSettings()
        loadTheModelOfTheLanguage()
        // A new field or a new start opens no sentence, and the setting may have changed.
        autoLanguageSentence = .idle
        refreshCaption()
    }

    /// Names a change of the language model on the space bar. A model that did not load also
    /// leaves a caption that stays until a later load works.
    func show(_ event: LanguageModelEvent) {
        switch event {
        case .ready:
            englishCaption = nil
            refreshCaption()
        case .loadFailed(let reason):
            englishCaption = "No language model"
            showNotice("Language model did not load: \(reason)")
        case .freed(let reason):
            showNotice("Language model freed: \(reason)")
        case .modelError(let reason):
            // The error comes in the middle of a correction, which shows its own notice right
            // after. The error's notice waits for that one, so the correction does not hide it.
            Task { @MainActor [weak self] in
                self?.showNotice("Language model error: \(reason)")
            }
        }
    }

    /// Names a change of the Chinese model on the space bar. Pinyin typing works without the
    /// model, with the engine's order of the candidates.
    func showChineseModel(_ event: LanguageModelEvent) {
        switch event {
        case .ready:
            // The strip can show the model's predictions now.
            showRow()
        case .loadFailed(let reason):
            showNotice("Chinese model did not load: \(reason)")
        case .freed(let reason):
            showNotice("Chinese model freed: \(reason)")
        case .modelError(let reason):
            showNotice("Chinese model error: \(reason)")
        }
    }

    /// Shows a short message on the space bar for 2.5 seconds.
    private func showNotice(_ text: String) {
        notice = text
        refreshCaption()
        NSObject.cancelPreviousPerformRequests(withTarget: self, selector: #selector(clearNotice), object: nil)
        perform(#selector(clearNotice), with: nil, afterDelay: 2.5)
    }

    @objc private func clearNotice() {
        notice = nil
        refreshCaption()
    }

    // MARK: All text

    private func currentText() -> AllText {
        AllText(before: document.textBeforeCursor, after: document.textAfterCursor)
    }

    private func setAllText(_ value: AllText?) {
        allText = value
        refreshCaption()
    }

    /// Returns the stored text only when the document still holds exactly that text around the
    /// cursor. A document that changed since then clears the stored text.
    private func confirmedAllText() -> AllText? {
        guard let allText else { return nil }
        if allText == currentText(), document.selectedText == nil {
            return allText
        }
        setAllText(nil)
        return nil
    }

    /// Deletes the stored text. After the delete, `rawInsert` goes in as it is, and `typed`
    /// goes through the normal typing path.
    /// The caller passes a snapshot that `confirmedAllText()` just returned.
    private func replaceAllText(_ snapshot: AllText, typed: String? = nil, rawInsert: String? = nil) {
        openStep?.replacesAll = true
        // All the text goes, also the text of the waiting unit of the personal word counts.
        personalLearner?.loseWaitingUnitPlace(cancels: true)
        setAllText(nil)
        previousInsertWasSpace = false
        recentWord = nil
        clearSpaceRemoval()
        let typedCharacters = typed.map { [$0] } ?? []
        guard !snapshot.after.isEmpty else {
            // The cursor is at the end of the text, so the delete needs no cursor move.
            deleteBackward(count: snapshot.before.count)
            finishReplacement(typed: typedCharacters, rawInsert: rawInsert)
            return
        }
        // A keyboard can delete backward only. The cursor moves to the end of the text first.
        // The delete waits for the document to confirm the cursor's new place, so a move that
        // did not happen as expected does not delete any text.
        document.moveCursor(byUTF16Offset: snapshot.after.utf16.count)
        pending = PendingReplacement(
            snapshot: snapshot, rawInsert: rawInsert, typed: typedCharacters,
            documentIdentifier: document.documentIdentifier)
        scheduleReplacementCheck()
    }

    private func scheduleReplacementCheck() {
        perform(#selector(finishPendingReplacement), with: nil, afterDelay: 0.08, inModes: [.common])
    }

    @objc private func finishPendingReplacement() {
        guard var replacement = pending else { return }
        let after = replacement.snapshot.after
        let sameDocument = document.documentIdentifier == replacement.documentIdentifier
        if sameDocument, document.selectedText == nil, document.textBeforeCursor.hasSuffix(after) {
            pending = nil
            // The delete and the new text are one step of the edit history.
            beginHistoryAction()
            openStep?.replacesAll = true
            deleteBackward(count: after.count + replacement.snapshot.before.count)
            finishReplacement(typed: replacement.typed, rawInsert: replacement.rawInsert)
            endHistoryAction()
        } else if sameDocument, replacement.attempts < 5 {
            // The document reports a cursor move with a delay, so the check runs again.
            replacement.attempts += 1
            pending = replacement
            scheduleReplacementCheck()
        } else {
            // The cursor's place stayed unconfirmed. The text stays as it is, and the typed
            // text that waited for the replacement is dropped.
            pending = nil
            showNotice("Select all did not finish")
            updateAutoShift()
        }
    }

    /// Stops a replacement that still waits for its cursor move. The owner calls this when the
    /// keyboard leaves the screen.
    func cancelPendingEdits() {
        NSObject.cancelPreviousPerformRequests(
            withTarget: self, selector: #selector(finishPendingReplacement), object: nil)
        pending = nil
        setAllText(nil)
        clearSpaceRemoval()
        commitPinyinLetters()
        clearHistory()
        // The keyboard goes away, so no take-back can follow: the waiting counts settle, and the
        // stores go to their files.
        personalLearner?.settleAndSave()
    }

    // MARK: Proofreading of a sentence

    /// Starts a request when a sentence has just ended right before the cursor.
    private func proofreadFinishedSentence() {
        proofread(KeyboardTextLogic.finishedSentence(before: document.textBeforeCursor))
    }

    /// Waits for a pause in the typing, then reads the sentence that the person is still
    /// writing. Each key press calls this, so the wait starts again with every key.
    private func proofreadAfterAPause() {
        pauseTask?.cancel()
        guard proofreader != nil else { return }
        let seconds = proofreadPauseSeconds
        pauseTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
            guard let self, !Task.isCancelled else { return }
            self.proofread(KeyboardTextLogic.unfinishedSentence(before: self.document.textBeforeCursor))
        }
    }

    private func proofread(_ found: String?) {
        guard let proofreader, pinyinBuffer.isEmpty, pending == nil,
            let sentence = found, sentence != proofreadSentence
        else { return }
        proofreadSentence = sentence
        proofreadTask?.cancel()
        proofreadTask = Task { [weak self] in
            let result = await proofreader.proofread(sentence)
            guard let self, !Task.isCancelled else { return }
            self.showProofreading(result, of: sentence)
        }
    }

    private func showProofreading(_ result: ProofreadResult, of sentence: String) {
        // The space bar names each remark once, so a device without a model stays quiet.
        if let note = result.note, shownProofreadNotes.insert(note).inserted {
            showNotice("Proofreader: \(note)")
        }
        guard let answer = result.text else { return }
        // The person may have typed on while the model read the sentence. The fix is shown only
        // while the same sentence still ends right before the cursor.
        guard pinyinBuffer.isEmpty,
            KeyboardTextLogic.sentenceToProofread(before: document.textBeforeCursor) == sentence,
            let corrected = KeyboardTextLogic.acceptedProofreading(of: sentence, answer: answer)
        else { return }
        // In Chinese text a typing slip gives a character with the same sound, so a fix may
        // only put a character with the same sound in its place.
        let holdsChinese = sentence.unicodeScalars.contains { $0.value >= 0x4E00 && $0.value <= 0x9FFF }
        if holdsChinese, !pinyinEngine.keepsTheSounds(from: sentence, to: corrected) { return }
        proofreadSuggestion = ProofreadSuggestion(original: sentence, corrected: corrected)
        // A cloud marks the model on Apple's servers and a star the model on the device. The
        // number is the time the model took.
        let mark = result.source == "cloud" ? "\u{2601}\u{FE0E}" : "\u{2726}"
        proofreadCaption = String(format: "%@ %.1f s", mark, result.seconds)
        showRow()
    }

    /// Replaces the sentence right before the cursor with the proposed fix.
    private func applyProofreadSuggestion() {
        guard let suggestion = proofreadSuggestion else { return }
        clearProofreadSuggestion()
        let before = document.textBeforeCursor
        let spaces = before.reversed().prefix(while: { $0 == " " }).count
        guard before.dropLast(spaces).hasSuffix(suggestion.original) else { return }
        deleteBackward(count: suggestion.original.count + spaces)
        document.insertText(suggestion.corrected + String(repeating: " ", count: spaces))
        lastCorrection = nil
        recentWord = nil
        clearSpaceRemoval()
        // The fixed sentence is not read again.
        proofreadSentence = suggestion.corrected
        updateAutoShift()
    }

    /// Takes the proposed fix off the candidate row. Every key press except a space calls this first.
    private func clearProofreadSuggestion() {
        guard proofreadSuggestion != nil else { return }
        proofreadSuggestion = nil
        showRow()
    }

    // MARK: Language model test

    /// Starts the language model test when the trigger text stands right before the cursor
    /// as a word of its own. The keyboard then types the space and each result line on a
    /// line of its own. The test only measures, and the trigger is the only way to start it.
    /// A capital first letter also counts, because the keyboard capitalizes the start of a
    /// sentence. Returns false when the space should be typed by the normal rules.
    private func startLanguageModelTest() -> Bool {
        guard let languageModelMeasurer else { return false }
        return startTest(
            trigger: Self.languageModelTrigger, measurer: languageModelMeasurer, notice: "Language model test is running")
    }

    /// Starts `measurer` when `trigger` stands right before the cursor as a word of its own.
    private func startTest(trigger: String, measurer languageModelMeasurer: LanguageModelMeasuring, notice: String)
        -> Bool
    {
        guard languageModelTask == nil else { return false }
        let before = document.textBeforeCursor
        guard before.lowercased().hasSuffix(trigger) else { return false }
        // A letter or another sign right before the trigger makes it part of a longer text.
        if let preceding = before.dropLast(trigger.count).last, !preceding.isWhitespace {
            return false
        }
        document.insertText(" ")
        runTest(measurer: languageModelMeasurer, notice: notice)
        return true
    }

    /// The line of the language model test (`duo:lm`) that names the kept words.
    func keptWordsLine() -> String {
        let words = spellChecker.keptWords
        return "kept        \(words.count) words stay as typed after a correction was taken back"
            + (words.isEmpty ? "" : ": " + words.joined(separator: ", "))
            + "; the app's page Kept words changes them"
    }

    /// Starts the language model test in Chinese mode when the Pinyin letters are
    /// `chineseLanguageModelTrigger` and the person pressed the return key. The letters go into
    /// the field as plain text, as the return key types them, and the result lines follow.
    private func startChineseLanguageModelTest() -> Bool {
        guard let languageModelMeasurer, languageModelTask == nil,
            pinyinBuffer.lowercased() == Self.chineseLanguageModelTrigger
        else { return false }
        commitPinyinLetters()
        runTest(measurer: languageModelMeasurer, notice: "Language model test is running")
        return true
    }

    /// Runs `measurer` and types each result line on a line of its own.
    private func runTest(measurer languageModelMeasurer: LanguageModelMeasuring, notice: String) {
        // The trigger is a command and not a word of prose, so the key after it does not
        // start a correction, and a backspace does not bring an earlier correction back.
        lastCorrection = nil
        recentWord = nil
        previousInsertWasSpace = false
        showNotice(notice)
        // The run starts here, before the task below gets its turn on the main thread.
        let lines = languageModelMeasurer.resultLines()
        languageModelTask = Task { [weak self] in
            for await line in lines {
                self?.insertResultLine(line)
            }
            self?.languageModelTask = nil
            self?.updateAutoShift()
        }
    }

    /// Types a result line on a line of its own.
    private func insertResultLine(_ line: String) {
        withoutTypingCount { document.insertText("\n" + line) }
    }

    // MARK: Chinese

    private func refreshCandidates() {
        showCandidates()
        askTheChineseModel()
    }

    /// Shows the candidates of the letters, with the Chinese model's reading first when the model
    /// chose one for the same letters and the same text before them.
    private func showCandidates() {
        let letters = pinyinBuffer.lowercased()
        var lead: (engineFirst: String, text: String)?
        if let modelLead, modelLead.letters == letters, modelLead.context == textBeforePinyinLetters {
            lead = (modelLead.engineFirst, modelLead.text)
        }
        if !letters.isEmpty { updateWordBeforePinyin() }
        pinyinCandidates = letters.isEmpty ? [] : pinyinEngine.candidates(for: letters, modelLead: lead)
        englishWordLeads = !letters.isEmpty && openWordIsEnglish()
        if englishWordLeads {
            // The typed letters lead, as typed, and the Chinese candidates follow them.
            pinyinCandidates.removeAll { $0.word == pinyinBuffer }
            pinyinCandidates.insert(
                PinyinCandidate(word: pinyinBuffer, consumedLetters: pinyinBuffer.count, spelling: letters), at: 0)
        }
        showRow()
    }

    /// The text before the marked Pinyin letters, which the Chinese model reads before a reading.
    private var textBeforePinyinLetters: String {
        let before = document.textBeforeCursor
        return !markedPinyin.isEmpty && before.hasSuffix(markedPinyin) ? String(before.dropLast(markedPinyin.count)) : before
    }

    /// Asks the Chinese model to choose among the readings of all the letters. The candidates
    /// show at once with the engine's order, and they show again when the model chose another
    /// reading, if the letters and the text before them did not change in the meantime.
    private func askTheChineseModel() {
        let letters = pinyinBuffer.lowercased()
        guard chineseMode, let chineseReranker, !letters.isEmpty else { return }
        let context = textBeforePinyinLetters
        if let last = lastModelRequest, last.letters == letters, last.context == context { return }
        updateWordBeforePinyin()
        let readings = pinyinEngine.readingsForTheModel(of: letters)
        guard !readings.isEmpty else { return }
        lastModelRequest = (letters, context)
        chineseReranker.rerank(context: context, readings: readings) { [weak self] choice in
            guard let self, self.pinyinBuffer.lowercased() == letters, self.textBeforePinyinLetters == context else { return }
            guard let choice, choice > 0 else {
                self.modelLead = nil
                return
            }
            self.modelLead = (letters, context, readings[0].text, readings[choice].text)
            self.showCandidates()
        }
    }

    // MARK: The candidate row

    /// Shows the candidate row and the prediction strip of the top row of keys. While Pinyin
    /// letters wait in the buffer, the row holds the candidates, with the emoji of the first
    /// candidate right after it. Otherwise the row shows only while the proofreader has a fix:
    /// the fix, then the emoji of the English word before the cursor, because the row covers
    /// the prediction strip. The prediction strip shows the emoji of the English word before the
    /// cursor, and then the predicted words for the letters the person is typing. A field
    /// without autocorrection gets no emoji and no predicted words.
    private func showRow() {
        var items: [RowItem]
        let composition: String?
        if !pinyinBuffer.isEmpty {
            keyboardView.showPredictionStrip(emoji: [], words: [])
            items = pinyinCandidates.indices.map { RowItem.pinyin($0) }
            if let first = pinyinCandidates.first, document.allowsAutocorrection {
                items.insert(contentsOf: emojiSuggestions.chinese(for: first.word).map { RowItem.emoji($0) }, at: 1)
            }
            // The row does not show the typed letters, so the candidates have its whole width.
            // The return key types the letters as they are.
            composition = ""
        } else if chineseMode {
            // The Chinese predictions show in the candidate row, in the look of the Pinyin
            // candidates. Only a tap types one: the space bar types a space, as in English. The
            // proofreader's fix comes first while it waits.
            keyboardView.showPredictionStrip(emoji: [], words: [])
            if proofreadSuggestion == nil {
                let predictions = predictedWords()
                items = predictions.map { RowItem.prediction($0) }
                composition = predictions.isEmpty ? nil : ""
            } else {
                items = [.proofread]
                composition = proofreadCaption
            }
        } else {
            let emoji = englishEmoji()
            keyboardView.showPredictionStrip(emoji: emoji, words: predictedWords())
            if proofreadSuggestion == nil {
                items = []
                composition = nil
            } else {
                items = [.proofread] + emoji.map { RowItem.emoji($0) }
                composition = proofreadCaption
            }
        }
        rowItems = items
        let words = items.map { item -> String in
            switch item {
            case .proofread: return proofreadSuggestion?.corrected ?? ""
            case .pinyin(let index): return pinyinCandidates[index].word
            case .emoji(let emoji): return emoji
            case .prediction(let characters): return characters
            }
        }
        // Most key presses leave the row as it is, and a new row would scroll back to its start.
        if let shownRow, shownRow.composition == composition, shownRow.words == words { return }
        shownRow = (composition, words)
        keyboardView.showCandidates(composition: composition, words: words)
    }

    /// The emoji of the English word right before the cursor, by the rule of
    /// `KeyboardTextLogic.wordForEmoji(before:)`. Chinese mode, a field without autocorrection,
    /// a selection and select all give none.
    private func englishEmoji() -> [String] {
        guard !chineseMode, document.allowsAutocorrection, document.selectedText == nil, allText == nil,
            pending == nil, let word = KeyboardTextLogic.wordForEmoji(before: document.textBeforeCursor)
        else { return [] }
        return emojiSuggestions.english(for: word)
    }

    /// The most predicted words that the prediction strip holds.
    static let predictedWordCount = 20

    /// The predicted words of the prediction strip, most probable first: the words that start
    /// with the letters the person is typing right before the cursor, or the words after the
    /// word before one space (`KeyboardTextLogic.predictionContext`). Each word has the form that
    /// the typed capitals ask for, and a word of the work area gets its form by the rule of
    /// `PreferredCapitals.form`. Chinese mode, a field without autocorrection, a selection,
    /// select all and a cursor inside a word give none.
    private func predictedWords() -> [String] {
        guard document.allowsAutocorrection, document.selectedText == nil, allText == nil, pending == nil else {
            return []
        }
        if chineseMode { return chinesePredictions() }
        let before = document.textBeforeCursor
        guard let context = KeyboardTextLogic.predictionContext(before: before, after: document.textAfterCursor)
        else { return [] }
        let typed = context.typed
        let textBefore = String(before.dropLast(typed.count))
        let automaticFirst = KeyboardTextLogic.shouldAutoCapitalize(
            before: textBefore, type: document.autocapitalizationType)
        // The model's order, when the checker has the model's numbers for this text. Until the
        // numbers are there, the strip shows the engine's order, and then it shows this one.
        if let words = spellChecker.modelPredictedWords(
            typed: typed, previousWord: context.previousWord, textBefore: textBefore, automaticFirst: automaticFirst,
            limit: Self.predictedWordCount, whenReady: { [weak self] in self?.showRow() }) {
            return words
        }
        let words = spellChecker.predictedWords(
            previousWord: context.previousWord, typed: typed.lowercased(), limit: Self.predictedWordCount)
        var shown: [String] = []
        for word in words {
            let cased = KeyboardTextLogic.predictedWord(word, typed: typed)
            let form = spellChecker.preferredCapitals?.form(of: cased, typed: typed, automaticFirst: automaticFirst)
                ?? cased
            if !shown.contains(form) { shown.append(form) }
        }
        return shown
    }

    /// The Chinese model's predictions for the text before the cursor, while no Pinyin letters
    /// wait (`ChinesePredictionRule`). The candidate row shows them. It stays hidden until the
    /// model answers for this text, and then it shows again. The benchmark of docs/zh-prediction-benchmark-results.md
    /// chose the rule, also for a field without text before the cursor.
    private func chinesePredictions() -> [String] {
        guard pinyinBuffer.isEmpty, let chineseReranker else { return [] }
        let context = document.textBeforeCursor
        if let shown = chinesePrediction, shown.context == context { return shown.characters }
        if lastPredictionRequest != context {
            lastPredictionRequest = context
            chineseReranker.predictions(after: context) { [weak self] characters in
                guard let self else { return }
                // Without an answer the next showing of the row asks again.
                guard let characters else {
                    if self.lastPredictionRequest == context { self.lastPredictionRequest = nil }
                    return
                }
                guard self.document.textBeforeCursor == context else { return }
                self.chinesePrediction = (context, characters)
                self.showRow()
            }
        }
        // An answer that came during the call above is for this text too.
        if let shown = chinesePrediction, shown.context == context { return shown.characters }
        return []
    }

    /// Types a Chinese prediction of the candidate row at the cursor. The row showed it for
    /// the text before the cursor, so other text there means that the text changed under the
    /// finger, and the tap then types nothing. The prediction goes in as a picked candidate does.
    private func insertChinesePrediction(_ characters: String) {
        guard document.selectedText == nil, allText == nil, let shown = chinesePrediction,
            shown.context == document.textBeforeCursor, shown.characters.contains(characters)
        else { return }
        clearProofreadSuggestion()
        clearSpaceRemoval()
        recentWord = nil
        previousInsertWasSpace = false
        lastCorrection = nil
        insertCommittedPinyin(characters)
        // The store learns no prediction, because it has no letters. It stands between two units.
        breakChineseChain()
        updateAutoShift()
    }

    /// Types a predicted word of the prediction strip in place of the letters the person typed
    /// for it, and a space after the word. A word that the strip showed right after a space goes
    /// in as it is. A backspace right after the tap deletes the space, so the person can add to
    /// the word, as an "s". The Backward key takes the tap back. The word is the person's own
    /// choice, so no correction reads it, alone or together with the next word. The space counts
    /// as a typed space, so a second space right after it gives a period.
    private func insertPredictedWord(_ word: String) {
        guard document.selectedText == nil, allText == nil else { return }
        let before = document.textBeforeCursor
        // The strip showed the word for the letters before the cursor. Other letters there mean
        // that the text changed under the finger, and the tap then types nothing. A form of the
        // work area can hold a sign, as "Next.js", so the letters alone are compared.
        guard let typed = KeyboardTextLogic.predictionContext(before: before, after: document.textAfterCursor)?.typed,
            word.lowercased().filter({ $0.isLetter || $0 == "'" }).hasPrefix(typed.lowercased())
        else { return }
        clearProofreadSuggestion()
        clearSpaceRemoval()
        recentWord = nil
        // Typed letters that are the waiting word, as after a delete of the space behind it, count
        // once: the pick takes their place.
        let replacesWaitingWord = !typed.isEmpty && (personalLearner?.waitingEnglishUnitEndsAtTheCursor ?? false)
        deleteBackward(count: typed.count)
        document.insertText(word + " ")
        englishLearner?.learnEnglishPick(
            word, previousWord: KeyboardTextLogic.wordBeforeSpace(at: String(before.dropLast(typed.count))),
            replacesWaitingWord: replacesWaitingWord)
        lastCorrection = nil
        previousInsertWasSpace = true
        lastSpaceTime = ProcessInfo.processInfo.systemUptime
        updateAutoShift()
    }

    /// Types an emoji of the candidate row. In Chinese the emoji takes the place of the first
    /// Pinyin candidate and of the letters that candidate covers. In English the emoji takes the
    /// place of the word before the cursor, as on the iOS keyboard, and the space after the word
    /// stays. A backspace right after it is a plain delete, and the Backward key brings the word
    /// back. An emoji is not a mark, so it takes no space removal.
    private func insertEmoji(_ emoji: String) {
        if !pinyinBuffer.isEmpty {
            guard let first = pinyinCandidates.first else { return }
            insertInPlaceOfMarkedPinyin(emoji)
            // The emoji ends the phrase of the picks before it, so the engine learns no phrase.
            // The store learns the picks before it, and the emoji stands between two units.
            finishChineseUnit()
            breakChineseChain()
            sessionPicks = []
            pinyinBuffer.removeFirst(first.consumedLetters)
            refreshCandidates()
            return
        }
        let before = document.textBeforeCursor
        // The row shows English emoji only for the word of `wordForEmoji`, so a word is there.
        guard let word = KeyboardTextLogic.wordForEmoji(before: before) else { return }
        let terminator = before.hasSuffix(" ") ? " " : ""
        let shown = String(before.dropLast(terminator.count).suffix(word.count))
        clearProofreadSuggestion()
        recentWord = nil
        previousInsertWasSpace = false
        deleteBackward(count: shown.count + terminator.count)
        document.insertText(emoji + terminator)
        lastCorrection = nil
        updateAutoShift()
    }

    /// Types the candidate at `index` and keeps the letters the candidate did not cover.
    private func selectCandidate(at index: Int) {
        guard pinyinCandidates.indices.contains(index) else { return }
        if index == 0, englishWordLeads {
            commitEnglishWordInChineseSentence(spaceBefore: false)
            return
        }
        let candidate = pinyinCandidates[index]
        // The first pick of a unit sees the first candidate of all the letters: the first Chinese
        // candidate, also when the typed letters lead the row as an English word.
        if sessionPicks.isEmpty {
            sessionFirstCandidate = (englishWordLeads ? pinyinCandidates.dropFirst().first : pinyinCandidates.first)?.word
        }
        insertCommittedPinyin(candidate.word)
        pinyinEngine.learn(spelling: candidate.spelling, word: candidate.word)
        sessionPicks.append(candidate)
        pinyinBuffer.removeFirst(candidate.consumedLetters)
        if pinyinBuffer.isEmpty {
            // Several picks in a row made one phrase. The engine learns the phrase as a whole,
            // so the same letters give that phrase as the first candidate next time.
            if sessionPicks.count > 1 {
                pinyinEngine.learn(
                    spelling: sessionPicks.map { $0.spelling }.joined(separator: " "),
                    word: sessionPicks.map { $0.word }.joined())
            }
            finishChineseUnit()
            sessionPicks = []
        }
        refreshCandidates()
    }

    /// Types the buffered letters as plain letters and empties the buffer.
    private func commitPinyinLetters() {
        finishChineseUnit()
        sessionPicks = []
        guard !pinyinBuffer.isEmpty else { return }
        // Plain letters are an English unit for the store: they teach nothing and stand between two units.
        breakChineseChain()
        insertCommittedPinyin(pinyinBuffer)
        pinyinBuffer = ""
        refreshCandidates()
    }

    /// Types committed Pinyin text, a candidate or the typed letters, into the field. Text
    /// after an opening quote and one space takes the place of that space, by the rule of
    /// `KeyboardTextLogic.removesSpaceAfterOpeningQuote(committing:)`. As after a letter in
    /// English mode, a delete right after it is a plain delete.
    private func insertCommittedPinyin(_ text: String) {
        // The field holds the Pinyin letters as marked text, and the rule reads the text before them.
        let before = document.textBeforeCursor
        let beforeLetters = before.hasSuffix(markedPinyin) ? String(before.dropLast(markedPinyin.count)) : before
        if document.selectedText == nil, KeyboardTextLogic.removesSpaceAfterOpeningQuote(
            committing: text, before: beforeLetters, allowsAutocorrection: document.allowsAutocorrection) {
            // The space stands before the marked letters, so the letters leave the field first.
            if !markedPinyin.isEmpty {
                markedPinyin = ""
                document.setMarkedText("")
            }
            document.deleteBackward()
        }
        insertInPlaceOfMarkedPinyin(text)
    }

    /// Handles a typed character while the keyboard types Chinese.
    /// Returns false when the character should go through the normal typing path.
    /// `keepsSpace` is the result of `takeKeptSpace()` for this key.
    private func handleChineseInput(_ text: String, keepsSpace: Bool) -> Bool {
        if text == "'", !pinyinBuffer.isEmpty {
            // An apostrophe between Pinyin letters forces a syllable break, as in "xi'an".
            if !pinyinBuffer.hasSuffix("'") {
                noteTyped(text)
                pinyinBuffer.append("'")
                refreshCandidates()
            }
            return true
        }
        if text.count == 1, let letter = text.first, letter.isASCII, letter.isLetter {
            // The typing engine reads up to 120 letters, and a clause of 20 characters takes
            // about 60, so 80 letters cover a long clause.
            guard pinyinBuffer.count < 80 else { return true }
            // A letter typed with shift or caps lock keeps its capital in the field. The
            // candidates read the letters without their capitals.
            noteTyped(text)
            pinyinBuffer.append(letter)
            refreshCandidates()
            return true
        }
        if !pinyinBuffer.isEmpty {
            if text == " " {
                if englishWordLeads {
                    // The space ends the English word and goes in after it, as in English.
                    commitEnglishWordInChineseSentence(spaceBefore: true)
                    insertWithSpaceRemoval(text, keepsSpace: keepsSpace)
                } else if pinyinCandidates.isEmpty {
                    commitPinyinLetters()
                } else {
                    selectCandidate(at: 0)
                }
                return true
            }
            if text == "\n" || text == KeyboardTextLogic.lineSeparator {
                if text == "\n", startChineseLanguageModelTest() { return true }
                commitPinyinLetters()
                return true
            }
            if let digit = Int(text), (1...9).contains(digit) {
                selectCandidate(at: digit - 1)
                return true
            }
            // Punctuation ends the word: the best candidates go in first, then the punctuation.
            while !pinyinBuffer.isEmpty, !pinyinCandidates.isEmpty {
                selectCandidate(at: 0)
            }
            commitPinyinLetters()
        }
        // The keys show the same marks, by the same rule (`KeyboardView.label(_:)`).
        let mark = KeyboardTextLogic.chineseMark(
            forKey: text, doubleQuoteIsOpen: doubleQuoteIsOpen, singleQuoteIsOpen: singleQuoteIsOpen)
        guard mark != text else { return false }
        insertWithSpaceRemoval(mark, keepsSpace: keepsSpace)
        if text == "\"" { doubleQuoteIsOpen.toggle() }
        if text == "'" { singleQuoteIsOpen.toggle() }
        return true
    }

    private func deleteBackward(count: Int) {
        for _ in 0..<count {
            document.deleteBackward()
        }
    }

    private func finishReplacement(typed: [String], rawInsert: String?) {
        if let rawInsert {
            document.insertText(rawInsert)
        }
        for character in typed {
            typeCharacter(character)
        }
        updateAutoShift()
    }

    /// Types one character from a key: through the Pinyin buffer while the keyboard types
    /// Chinese, and through the English typing rules otherwise.
    private func typeCharacter(_ text: String) {
        autoLanguageBeforeTyping(text)
        defer { autoLanguageAfterTyping(text) }
        // The unit before the mark is learned first, as the mark commits it.
        defer { if Self.sentenceEndKeys.contains(text) { breakChineseChain() } }
        let keepsSpace = takeKeptSpace()
        restoreSpace(beforeTyping: text)
        if chineseMode, handleChineseInput(text, keepsSpace: keepsSpace) {
            updateAutoShift()
            return
        }
        insert(text, keepsSpace: keepsSpace)
    }

    // MARK: Auto language

    /// True while the keyboard chooses the language of each sentence from its letters.
    private var autoLanguageActive: Bool { autoLanguageIsOn() && !autoLanguageLocked }

    /// True once the letters of the open sentence moved to the other language before its first
    /// space. One such move per sentence keeps the keyboard from switching back and forth while
    /// the person types; the first space or mark makes the choice that stays.
    private var autoLanguageSwitchedEarly = false

    /// The marks that end the first word of a sentence and choose its language, as a space does.
    /// The period is not one of them: English puts a period after an abbreviation such as "Dr."
    /// or "Jr.", and those letters often score as Pinyin.
    private static let marksThatChooseTheLanguage: Set<String> = [",", "?", "!", ";", ":"]

    private func loadedAutoLanguageDetector() -> AutoLanguageDetector {
        if let autoLanguageDetector { return autoLanguageDetector }
        let detector = AutoLanguageDetector.bundled()
        autoLanguageDetector = detector
        return detector
    }

    /// Runs before a typed character takes its path. A letter at a sentence start opens the
    /// sentence. The first space decides the language, so the space then takes the path of
    /// that language: Chinese commits a candidate, and English ends the word.
    private func autoLanguageBeforeTyping(_ text: String) {
        guard autoLanguageActive else { return }
        let isLetter = text.count == 1 && text.first!.isASCII && text.first!.isLetter
        if case .idle = autoLanguageSentence, isLetter {
            // The marked Pinyin letters are not text of the field yet.
            let before = document.textBeforeCursor
            let field = before.hasSuffix(markedPinyin) ? String(before.dropLast(markedPinyin.count)) : before
            autoLanguageSentence = pinyinBuffer.isEmpty && AutoLanguageDetector.startsSentence(after: field)
                ? .open(stream: "", previousWasChinese: chineseMode) : .decided
            autoLanguageSwitchedEarly = false
        }
        followWordInChineseSentence(text, isLetter: isLetter)
        guard case .open(let stream, let previousWasChinese) = autoLanguageSentence else { return }
        if isLetter || text == "'" {
            let longer = stream + text.lowercased()
            autoLanguageSentence = longer.count < AutoLanguageDetector.streamLimit
                ? .open(stream: longer, previousWasChinese: previousWasChinese) : .decided
            return
        }
        // A mark such as a comma ends the first word as a space does. The model reads the word
        // with a space after it, the form of the end of a word that it learned.
        guard text == " " || Self.marksThatChooseTheLanguage.contains(text), !stream.isEmpty else {
            // A digit, another symbol or a line break: the language stays as it is.
            autoLanguageSentence = .decided
            return
        }
        autoLanguageSentence = .decided
        let chinese = loadedAutoLanguageDetector().commitsChinese(stream + " ", previousWasChinese: previousWasChinese)
        if chinese, !chineseMode {
            moveFirstSegmentIntoPinyin(stream)
        } else if !chinese, chineseMode, !pinyinBuffer.isEmpty {
            // The letters go into the field as typed, and the space or mark then ends an English
            // word. Letters typed in Chinese mode had no automatic shift, so they get the capitals
            // the field asks for. Letters that moved over from English keep the capitals they had.
            commitPinyinLettersAsEnglish(addsCapitals: previousWasChinese)
        }
    }

    /// Runs after a typed character took its path. Before the first space, English letters that
    /// look like Pinyin move into the Pinyin buffer, so the candidate row shows Chinese, and Pinyin
    /// letters that are clearly English go into the field as typed, in English mode. A sentence
    /// mark or a line break ends the sentence.
    private func autoLanguageAfterTyping(_ text: String) {
        guard autoLanguageActive else { return }
        if [".", "?", "!", "\n", KeyboardTextLogic.lineSeparator].contains(text) {
            autoLanguageSentence = .idle
            return
        }
        guard case .open(let stream, let previousWasChinese) = autoLanguageSentence, !stream.isEmpty,
              text != " ", !autoLanguageSwitchedEarly else { return }
        let detector = loadedAutoLanguageDetector()
        if !chineseMode {
            guard detector.showsChinese(stream, previousWasChinese: previousWasChinese) else { return }
            autoLanguageSwitchedEarly = true
            moveFirstSegmentIntoPinyin(stream)
        } else if pinyinBuffer.lowercased() == stream,
                  detector.showsEnglish(stream, previousWasChinese: previousWasChinese) {
            // The buffer holds exactly the letters of the sentence, so none of them is lost.
            autoLanguageSwitchedEarly = true
            commitPinyinLettersAsEnglish(addsCapitals: true)
        }
    }

    /// Follows the word that the person types inside a sentence of Chinese text. A letter typed
    /// while the Pinyin buffer is empty opens a word. A letter or an apostrophe typed while the
    /// buffer holds exactly the word's letters makes the word longer. Anything else closes it.
    private func followWordInChineseSentence(_ text: String, isLetter: Bool) {
        guard chineseMode, case .decided = autoLanguageSentence, isLetter || text == "'" else {
            if isLetter || text == "'" { autoLanguageWord = nil }
            return
        }
        if isLetter, pinyinBuffer.isEmpty {
            autoLanguageWord = text.lowercased()
        } else if let word = autoLanguageWord, !pinyinBuffer.isEmpty, pinyinBuffer.lowercased() == word {
            autoLanguageWord = word + text.lowercased()
        } else {
            autoLanguageWord = nil
        }
    }

    /// True when the open word inside a Chinese sentence holds all the waiting Pinyin letters
    /// and reads as English.
    private func openWordIsEnglish() -> Bool {
        guard autoLanguageActive, chineseMode, case .decided = autoLanguageSentence,
              let word = autoLanguageWord, pinyinBuffer.lowercased() == word else { return false }
        return loadedAutoLanguageDetector().wordIsEnglish(
            word, isOneSyllable: pinyinEngine.isOneSyllable(word), parsesAsPinyin: pinyinEngine.parsesAsPinyin(word),
            readsAsFirstLetters: pinyinEngine.readsAsFirstLetters(word))
    }

    /// Types the waiting Pinyin letters as an English word and stays in Chinese mode. With
    /// `spaceBefore`, a space goes in front of the word when it follows a Chinese character, as
    /// in "我用 python ". The space key asks for that space, because it also puts a space after
    /// the word. A tap on the candidate, a number key and a mark type the word with no space
    /// before it, as in "我用python".
    ///
    /// The word teaches the personal word counts nothing: neither benchmark measured an English word
    /// inside Chinese text. It stands between two Chinese units, as an English unit does in the
    /// Chinese benchmark, so the next unit has no word before it.
    private func commitEnglishWordInChineseSentence(spaceBefore: Bool) {
        let letters = pinyinBuffer
        let before = textBeforePinyinLetters
        finishChineseUnit()
        breakChineseChain()
        sessionPicks = []
        autoLanguageWord = nil
        insertInPlaceOfMarkedPinyin(spaceBefore && Self.followsChineseCharacter(before) ? " " + letters : letters)
        pinyinBuffer = ""
        refreshCandidates()
    }

    /// True when the text ends with a Chinese character, so a Latin word after it takes a space.
    static func followsChineseCharacter(_ text: String) -> Bool {
        guard let last = text.unicodeScalars.last else { return false }
        return last.properties.isUnifiedIdeograph
    }

    /// Puts the Pinyin letters into the field as typed and switches to English. With
    /// `addsCapitals` the letters get the capitals that English typing would have given them: all
    /// of them in a field of capitals, and the first one where the field asks for a capital, as at
    /// the start of a sentence.
    private func commitPinyinLettersAsEnglish(addsCapitals: Bool) {
        if addsCapitals {
            let before = document.textBeforeCursor
            let field = before.hasSuffix(markedPinyin) ? String(before.dropLast(markedPinyin.count)) : before
            if document.autocapitalizationType == .allCharacters {
                pinyinBuffer = pinyinBuffer.uppercased()
            } else if let first = pinyinBuffer.first,
                      KeyboardTextLogic.shouldAutoCapitalize(before: field, type: document.autocapitalizationType) {
                pinyinBuffer = first.uppercased() + pinyinBuffer.dropFirst()
            }
        }
        commitPinyinLetters()
        setChineseMode(false)
        // The shift key shows the automatic capital of English mode at once.
        updateAutoShift()
    }

    /// Takes the letters of the first segment out of the field and puts them into the Pinyin
    /// buffer, in Chinese mode. The letters keep the capitals the field shows. When the field
    /// does not end with the letters, the keyboard leaves the text and the language as they are.
    private func moveFirstSegmentIntoPinyin(_ stream: String) {
        let typed = String(document.textBeforeCursor.suffix(stream.count))
        guard !chineseMode, pinyinBuffer.isEmpty, document.selectedText == nil,
              typed.lowercased() == stream else {
            autoLanguageSentence = .decided
            return
        }
        openStep?.movedLettersIntoPinyin = true
        withoutTypingCount { deleteBackward(count: stream.count) }
        setChineseMode(true)
        pinyinBuffer = typed
        refreshCandidates()
        updateAutoShift()
    }

    /// A tap on a candidate or a predicted word fixes the language of an open sentence.
    private func decideOpenSentence() {
        if case .open = autoLanguageSentence { autoLanguageSentence = .decided }
    }

    /// A tap on the language key. With the auto language mode on, the tap fixes the language of
    /// the sentence until its end, and letters that wait move with it: English letters of an open
    /// sentence move into the Pinyin buffer.
    private func switchLanguageByHand() {
        if autoLanguageActive, !chineseMode, case .open(let stream, _) = autoLanguageSentence, !stream.isEmpty {
            autoLanguageSentence = .decided
            moveFirstSegmentIntoPinyin(stream)
            if chineseMode { return }
        }
        if autoLanguageActive { autoLanguageSentence = .decided }
        commitPinyinLetters()
        setChineseMode(!chineseMode)
    }

    /// A long press on the language key locks the language, or hands the choice back to the
    /// keyboard. Without the auto language mode the press says where to turn it on.
    private func lockLanguageByHand() {
        guard autoLanguageIsOn() else {
            showNotice("Turn on auto language in the app")
            return
        }
        autoLanguageLocked.toggle()
        UserDefaults.standard.set(autoLanguageLocked, forKey: Self.autoLanguageLockedKey)
        autoLanguageSentence = autoLanguageLocked ? .decided : .idle
        refreshCaption()
    }

    // MARK: Space before a mark

    /// Types `text` into the field. A mark after a word and one space takes the place of that
    /// space (space removal), by the rule of `KeyboardTextLogic.spaceRemoval`. A letter or a
    /// digit after an opening quote and one space also takes the place of that space, by the
    /// rule of `KeyboardTextLogic.removesSpaceAfterOpeningQuote`. With `keepsSpace` the text
    /// goes in as typed, because the person just brought the space back.
    private func insertWithSpaceRemoval(_ text: String, keepsSpace: Bool) {
        noteTyped(text)
        // A typed character replaces a selection of the app, so the delete of the space would
        // delete the selected text.
        guard !keepsSpace, document.selectedText == nil else {
            document.insertText(text)
            return
        }
        // A letter or a digit after an opening quote and one space takes the place of that
        // space. A delete right after it deletes the letter alone, because the person usually
        // fixes a typo there and wants the next letter right after the quote too.
        if KeyboardTextLogic.removesSpaceAfterOpeningQuote(
            typing: text, before: document.textBeforeCursor, allowsAutocorrection: document.allowsAutocorrection) {
            document.deleteBackward()
            document.insertText(text)
            return
        }
        guard let form = KeyboardTextLogic.spaceRemoval(
            typing: text, before: document.textBeforeCursor, after: document.textAfterCursor,
            allowsAutocorrection: document.allowsAutocorrection)
        else {
            document.insertText(text)
            return
        }
        document.deleteBackward()
        document.insertText(form == .markThenSpace ? text + " " : text)
        lastSpaceRemoval = SpaceRemoval(mark: text, form: form, context: recentContext())
    }

    /// The end of the text before the cursor.
    private func recentContext() -> String {
        String(document.textBeforeCursor.suffix(Self.recentContextLength))
    }

    /// True while the field holds `context` right before the cursor, with no selection of the
    /// app. A key or a delete acts on a selection first, so it then leaves the space alone.
    private func cursorSitsRightAfter(_ context: String) -> Bool {
        document.selectedText == nil && document.textBeforeCursor.hasSuffix(context)
    }

    /// The last space removal, when the cursor still sits right after its text.
    /// The call ends the state of that removal, so only the key right after a removal sees it.
    private func takeSpaceRemoval() -> SpaceRemoval? {
        defer { lastSpaceRemoval = nil }
        guard let removal = lastSpaceRemoval, cursorSitsRightAfter(removal.context) else { return nil }
        return removal
    }

    /// True when delete brought a space back right before the cursor and no other key came
    /// since. The call ends that state.
    private func takeKeptSpace() -> Bool {
        defer { keptSpaceContext = nil }
        guard let context = keptSpaceContext else { return false }
        return cursorSitsRightAfter(context)
    }

    private func clearSpaceRemoval() {
        lastSpaceRemoval = nil
        keptSpaceContext = nil
    }

    /// Puts the space back in front of the mark of the last space removal (space restore),
    /// when the typed text `text` shows that the person wanted the space. The field then holds
    /// the text as typed, as "open ." does before the "e" of ".env".
    /// A mark in front of a kept space, as in "hello, world", gets no space restore. Chinese
    /// mode gets none either, because its letters go into the Pinyin buffer.
    private func restoreSpace(beforeTyping text: String) {
        guard let removal = takeSpaceRemoval(), !chineseMode, removal.form == .markOnly,
            KeyboardTextLogic.restoresSpace(beforeMark: removal.mark, typing: text)
        else { return }
        deleteBackward(count: removal.mark.count)
        document.insertText(" " + removal.mark)
    }

    /// Takes the mark of the last space removal out and brings the space back, when the cursor
    /// still sits right after that removal. The next mark typed at this place keeps the space.
    private func undoSpaceRemoval() -> Bool {
        guard let removal = takeSpaceRemoval() else { return false }
        deleteBackward(count: removal.typed.count)
        // The quote key of Chinese mode types the closing quote that this delete took out
        // again, as the straight quote of English mode does.
        if removal.mark == "\u{201D}" { doubleQuoteIsOpen = true }
        if removal.mark == "\u{2019}" { singleQuoteIsOpen = true }
        document.insertText(" ")
        keptSpaceContext = recentContext()
        showNotice("Kept the space")
        return true
    }

    // MARK: Typing

    private func insert(_ text: String, keepsSpace: Bool) {
        if text == " ", startLanguageModelTest() {
            updateAutoShift()
            return
        }
        let now = ProcessInfo.processInfo.systemUptime
        if text == " ", !chineseMode, previousInsertWasSpace, now - lastSpaceTime < 1.5,
            KeyboardTextLogic.shouldReplaceDoubleSpace(before: document.textBeforeCursor) {
            noteTyped(text)
            document.deleteBackward()
            document.insertText(". ")
            previousInsertWasSpace = false
            recentWord = nil
        } else {
            // The correction reads the field before a space removal. A comma, period or
            // semicolon after a space then keeps the word before ready, and a space restore
            // gives back the same text, so the two words are still read together.
            correctLastWord(beforeTyping: text)
            insertWithSpaceRemoval(text, keepsSpace: keepsSpace)
            previousInsertWasSpace = text == " "
            lastSpaceTime = now
        }
        updateAutoShift()
    }

    /// Corrects the text right before the cursor, when `terminator` ends a word.
    /// The correction reads the last word, and the word before it when the person typed that
    /// word right before with one space between the two.
    private func correctLastWord(beforeTyping terminator: String) {
        lastCorrection = nil
        guard KeyboardTextLogic.wordTerminators.contains(terminator) else { return }
        // The word before the cursor is the waiting word read again, as after a delete of the
        // space behind it, so it counts once (`PersonalLearner.learnEnglishWords`).
        let rereads = personalLearner?.waitingEnglishUnitEndsAtTheCursor ?? false
        let earlier = recentWord
        let beforeSemicolon = wordBeforeSemicolon
        recentWord = nil
        guard !chineseMode, document.allowsAutocorrection else { return }
        let before = document.textBeforeCursor
        guard let word = KeyboardTextLogic.correctableWord(before: before) else {
            // A comma, period or semicolon key right after a space can be a slip for the first
            // letter of the next word, as in ";ike" for "like". The word before stays ready, so
            // the two words are still read together.
            if let earlier, terminator.count == 1, let key = terminator.first,
                KeyboardTextLogic.symbolsBesideLetters.contains(key), before.hasSuffix(earlier.context) {
                recentWord = earlier
            } else if let capitals = spellChecker.preferredCapitals,
                let cased = KeyboardTextLogic.wordWithInnerCapital(before: before), !spellChecker.keeps(cased) {
                // A word with a capital after its first letter is not read for slips. A word of
                // the work area still gets the form that its typed capitals are nearest to, as
                // "PyTorch" for "pyTorch".
                let form = capitals.form(
                    of: cased, typed: cased,
                    automaticFirst: KeyboardTextLogic.shouldAutoCapitalize(
                        before: String(before.dropLast(cased.count)), type: document.autocapitalizationType))
                if form != cased {
                    deleteBackward(count: cased.count)
                    document.insertText(form)
                    lastCorrection = Correction(original: cased, corrected: form, terminator: terminator)
                    openStep?.keeps = [cased]
                    showNotice("\(cased) \u{2192} \(form)")
                }
                learnEnglish(typed: [cased], shown: [cased], final: [form], before: String(before.dropLast(cased.count)),
                             rereads: rereads)
            }
            return
        }

        let followedBySpace = terminator == " "
        // A word the person brought back after a correction stays as typed: always once it is
        // kept, and once right after the take-back.
        let justBroughtBack = broughtBack.contains(word.lowercased())
        broughtBack = []
        guard !keepsAsTyped(word), !justBroughtBack else {
            // A word brought back once is not read again together with the next word, so that
            // reading cannot change it either.
            if followedBySpace, !justBroughtBack {
                recentWord = RecentWord(typed: word, shown: word, context: contextAfterSpace())
            }
            // A word brought back right now counts already, as the take-back's pick.
            if !justBroughtBack {
                learnEnglish(typed: [word], shown: [word], final: [word], before: String(before.dropLast(word.count)),
                             rereads: rereads)
            }
            return
        }
        // One letter alone is a word such as "a" or "I", or a label, so the checker reads a
        // single letter only together with the word before it.
        func read(_ span: CorrectionSpan) -> String? {
            span.typed.count >= 2
                ? spellChecker.reading(
                    previousWord: span.previousWord, typed: span.typed.lowercased(), textBefore: span.textBefore,
                    endsWithSpace: followedBySpace) : nil
        }
        let typedWord = typedForm(of: word, before: before, beforeSemicolon: beforeSemicolon)
        var span = correctionSpan(word: word, typedWord: typedWord, before: before, earlier: earlier)
        var reading = read(span)
        // After a comma read from a letter, the reading of the two words together counts only
        // when it moves or takes out a space and keeps every typed letter, as "let me" for
        // "letm e". Such a reading shows that the letter was a slip of the space. Any other
        // reading would take the comma back out, so the comma stays and the word is read alone,
        // as after a typed comma.
        if span.followsComma,
            !(reading.map { KeyboardTextLogic.movesOnlySpaces($0, typed: span.typed.lowercased()) } ?? false) {
            span = correctionSpan(word: word, typedWord: typedWord, before: before, earlier: nil)
            reading = read(span)
        }
        let typedSpan = span.typed
        let shownSpan = span.shown
        let typedWords = typedSpan.split(separator: " ")
        // A reading can put a comma in place of the last typed letter, as "hello," for "hellom",
        // and only before a space. The rules of the capitals below read the words without that
        // comma, and the typed letters without that letter. The comma comes back at the end.
        let comma = reading.map { KeyboardTextLogic.readsLastLetterAsComma($0, typed: typedSpan) } ?? false
        precondition(!comma || followedBySpace, "the checker read a comma in place of the letter before \(terminator)")
        let wordsRead = comma ? reading.map { String($0.dropLast()) } : reading
        let typedLetters = comma ? String(typedSpan.dropLast()) : typedSpan
        // A reading of two words together replaces an earlier reading of the first word alone.
        // Without a reading the shown text stays, and only a lone "i" gets its capital, except
        // before a period, as in "i.e." (`keepingLowerIBeforePeriod`).
        // A lone "j" before a space becomes "I" (`readingLoneJAsI`).
        let restored = KeyboardTextLogic.keepingLowerIBeforePeriod(
            KeyboardTextLogic.readingLoneJAsI(
                wordsRead.map { KeyboardTextLogic.restoringCapitals(in: $0, from: typedLetters) }
                    ?? KeyboardTextLogic.restoringCapitals(in: shownSpan, from: shownSpan),
                typedWord: word, followedBySpace: followedBySpace),
            typedWord: word, terminator: terminator)
        // A word whose first letter was typed as a symbol key gets the capital that the
        // keyboard types by itself at that place, as in "[lease" at the start of a sentence.
        let repaired = KeyboardTextLogic.capitalizingRepairedFirstLetters(
            in: restored, from: typedLetters, textBefore: String(before.dropLast(shownSpan.count)),
            type: document.autocapitalizationType)
        // A word of the work area gets the form that the typed capitals ask for: "Pytorch" and
        // "Pytorhc" become "PyTorch", and "pytorch" stays in lower case.
        let latched = spellChecker.preferredCapitals?.latch(
            repaired, typed: typedLetters, textBefore: String(before.dropLast(shownSpan.count)),
            type: document.autocapitalizationType) ?? repaired
        let final = KeyboardTextLogic.keepingFirstCorrection(latched, typed: typedLetters, shown: shownSpan)
            + (comma ? "," : "")
        let finalWords = final.split(separator: " ")
        if final != shownSpan {
            deleteBackward(count: shownSpan.count)
            document.insertText(final)
            lastCorrection = Correction(original: shownSpan, corrected: final, terminator: terminator)
            openStep?.keeps = shownSpan.split(separator: " ").map(String.init)
            showNotice("\(shownSpan) \u{2192} \(final)")
        }
        learnEnglish(typed: typedWords.map(String.init), shown: shownSpan.split(separator: " ").map(String.init),
                     final: finalWords.map(String.init), before: span.textBefore, rereads: rereads)
        // After a correction that joined or split words, the last shown word counts as typed
        // that way, so the next correction does not take the same keys apart again.
        let sameCount = finalWords.count == typedWords.count
        if followedBySpace, let last = finalWords.last {
            recentWord = RecentWord(
                typed: sameCount ? typedWord : String(last), shown: String(last), context: contextAfterSpace(),
                readsComma: comma)
        }
        if terminator == ";", let last = finalWords.last {
            wordBeforeSemicolon = RecentWord(
                typed: sameCount ? typedWord : String(last), shown: String(last),
                context: String((document.textBeforeCursor + ";").suffix(Self.recentContextLength)))
        }
    }

    /// Teaches the personal word counts a finished English word (`PersonalLearner.learnEnglishWords`).
    /// `before` is the field's text right before the span. A comma that the keyboard read in place
    /// of a letter is no part of a word. `rereads` is true when the span's word is the waiting word.
    private func learnEnglish(typed: [String], shown: [String], final: [String], before: String, rereads: Bool) {
        guard let learner = englishLearner, !final.isEmpty, !shown.isEmpty else { return }
        func withoutComma(_ words: [String]) -> [String] {
            words.map { $0.count > 1 && $0.hasSuffix(",") ? String($0.dropLast()) : $0 }
        }
        learner.learnEnglishWords(typed: withoutComma(typed), shown: withoutComma(shown), final: withoutComma(final),
                                  previousWord: KeyboardTextLogic.wordBeforeSpace(at: before), rereadsWaitingWord: rereads)
    }

    /// The keys the person pressed for `word`, the correctable word right before the cursor.
    /// The two differ for a word with a semicolon between two letters whose first part the
    /// keyboard corrected when the semicolon key ended it: the field holds "did;t" and the
    /// person typed "didn;t". `beforeSemicolon` is the word that the last semicolon key ended.
    private func typedForm(of word: String, before: String, beforeSemicolon: RecentWord?) -> String {
        guard let beforeSemicolon, let semicolon = word.firstIndex(of: ";") else { return word }
        let rest = word[word.index(after: semicolon)...]
        guard word[..<semicolon] == beforeSemicolon.shown, before.hasSuffix(beforeSemicolon.context + rest)
        else { return word }
        return beforeSemicolon.typed + ";" + rest
    }

    /// The text that a correction reads: the last word, and the word before it when the person
    /// typed that word right before with one space between the two.
    private struct CorrectionSpan {
        /// The keys the person pressed, and the text the field holds for them.
        let typed: String
        let shown: String
        /// The lower-case word before the span, or an empty string.
        let previousWord: String
        /// The field's text right before the span.
        let textBefore: String
        /// True when the span holds a word whose last typed letter the keyboard read as a comma.
        let followsComma: Bool
    }

    private func correctionSpan(word: String, typedWord: String, before: String, earlier: RecentWord?) -> CorrectionSpan {
        var typed = typedWord
        var shown = word
        var followsComma = false
        // The context of the earlier word ends with its shown text and a space. A word with a
        // comma is not a correctable word, so only the context marks it.
        if let earlier, !keepsAsTyped(earlier.typed), !keepsAsTyped(earlier.shown),
            before.hasSuffix(earlier.context + word),
            earlier.readsComma
                || KeyboardTextLogic.correctableWord(before: String(before.dropLast(word.count + 1))) == earlier.shown {
            typed = earlier.typed + " " + typedWord
            shown = earlier.shown + " " + word
            followsComma = earlier.readsComma
        }
        let textBefore = String(before.dropLast(shown.count))
        return CorrectionSpan(
            typed: typed, shown: shown, previousWord: KeyboardTextLogic.wordBeforeSpace(at: textBefore),
            textBefore: textBefore, followsComma: followsComma)
    }

    /// Starts the work of the correction that a space right now would make, after a letter key.
    /// It reads the same span as `correctLastWord`, so the space press finds the model's scores
    /// ready.
    private func readAheadOfTheSpace() {
        guard !chineseMode, pending == nil, document.allowsAutocorrection else { return }
        let before = document.textBeforeCursor
        guard let word = KeyboardTextLogic.correctableWord(before: before), !keepsAsTyped(word) else { return }
        let typedWord = typedForm(of: word, before: before, beforeSemicolon: wordBeforeSemicolon)
        let span = correctionSpan(word: word, typedWord: typedWord, before: before, earlier: recentWord)
        guard span.typed.count >= 2 else { return }
        spellChecker.readAhead(previousWord: span.previousWord, typed: span.typed.lowercased(), textBefore: span.textBefore)
    }

    /// The words that the last take-back of a correction brought back. The next correction
    /// leaves them as typed once, also when the checker does not keep them yet.
    private var broughtBack: Set<String> = []

    /// The notice of a take-back: "Kept" when the checker keeps every word now, and otherwise a
    /// note that one more take-back keeps them.
    private func takeBackNotice(_ words: [String]) -> String {
        let text = words.joined(separator: " ")
        return words.allSatisfy { spellChecker.keeps($0) } ? "Kept \(text)" : "\(text) for now, once more keeps it"
    }

    /// True for a word the person brought back after a correction. A kept word also stays as
    /// typed right after a symbol key, as "teh" does in "[teh".
    private func keepsAsTyped(_ word: String) -> Bool {
        if spellChecker.keeps(word) { return true }
        guard let first = word.first, KeyboardTextLogic.symbolsBesideLetters.contains(first) else { return false }
        return spellChecker.keeps(String(word.dropFirst()))
    }

    /// The end of the text before the cursor, with the space that the keyboard types next.
    private func contextAfterSpace() -> String {
        String((document.textBeforeCursor + " ").suffix(Self.recentContextLength))
    }

    /// Brings back the text the field held before the last correction, when the cursor still
    /// sits right after the correction.
    private func undoLastCorrection() -> Bool {
        guard let correction = lastCorrection else { return false }
        lastCorrection = nil
        // With the setting off, the backspace is a plain delete.
        guard backspaceTakesBackCorrection() else { return false }
        recentWord = nil
        let typed = correction.corrected + correction.terminator
        guard document.textBeforeCursor.hasSuffix(typed) else { return false }
        let words = correction.original.split(separator: " ").map(String.init)
        // The typed words count as the person's pick, in place of the correction.
        personalLearner?.takeBackEnglish(typed: words, removing: typed.count)
        deleteBackward(count: typed.count)
        document.insertText(correction.original)
        for word in words { spellChecker.learn(word) }
        broughtBack = Set(words.map { $0.lowercased() })
        showNotice(takeBackNotice(words))
        return true
    }

    /// Converts a count of characters into the UTF-16 offset the document expects.
    /// An emoji is one character and two or more UTF-16 units.
    private func utf16Offset(forCharacters count: Int) -> Int {
        if count >= 0 {
            let passed = document.textAfterCursor.prefix(count)
            return passed.utf16.count + (count - passed.count)
        }
        let passed = document.textBeforeCursor.suffix(-count)
        return -(passed.utf16.count + (-count - passed.count))
    }

    // MARK: KeyboardViewDelegate

    func keyboardView(_ keyboardView: KeyboardView, insert text: String) {
        beginTypingAction(typing: true)
        defer { endTypingAction() }
        // A person types a space after a period out of habit, so a space keeps the fix on the
        // row. The fix then replaces the sentence and keeps the spaces after it.
        if text != " " { clearProofreadSuggestion() }
        defer {
            proofreadFinishedSentence()
            proofreadAfterAPause()
        }
        if var replacement = pending {
            // A replacement is still running. The typed character joins the ones that wait for the delete.
            replacement.typed.append(text)
            pending = replacement
            return
        }
        if let snapshot = confirmedAllText() {
            replaceAllText(snapshot, typed: text)
            return
        }
        typeCharacter(text)
        if !KeyboardTextLogic.wordTerminators.contains(text) { readAheadOfTheSpace() }
    }

    func keyboardView(_ keyboardView: KeyboardView, didSelectPredictedWord word: String) {
        beginTypingAction(typing: true)
        defer { endTypingAction() }
        defer { proofreadAfterAPause() }
        // The strip shows predictions only while no Pinyin letters wait, so letters or a running
        // replacement mean the strip changed under the finger.
        guard pending == nil, pinyinBuffer.isEmpty else { return }
        decideOpenSentence()
        if chineseMode {
            insertChinesePrediction(word)
        } else {
            insertPredictedWord(word)
        }
    }

    func keyboardView(_ keyboardView: KeyboardView, didSelectTopRowEmoji emoji: String) {
        beginTypingAction(typing: true)
        defer { endTypingAction() }
        defer { proofreadAfterAPause() }
        // The strip shows English emoji only, so Pinyin letters or a running replacement
        // mean the strip changed under the finger.
        guard pending == nil, pinyinBuffer.isEmpty else { return }
        clearSpaceRemoval()
        insertEmoji(emoji)
    }

    func keyboardView(_ keyboardView: KeyboardView, didSelectCandidateAt index: Int) {
        // The proofreader's fix takes a sentence out and puts a sentence in. As one change, the
        // fix counts for the typing speed only with the characters that it adds.
        beginTypingAction(typing: true)
        defer { endTypingAction() }
        defer { proofreadAfterAPause() }
        clearSpaceRemoval()
        guard rowItems.indices.contains(index) else { return }
        decideOpenSentence()
        switch rowItems[index] {
        case .proofread:
            applyProofreadSuggestion()
        case .pinyin(let candidate):
            selectCandidate(at: candidate)
        case .emoji(let emoji):
            insertEmoji(emoji)
        case .prediction(let characters):
            insertChinesePrediction(characters)
        }
    }

    func keyboardViewDeleteBackward(_ keyboardView: KeyboardView) {
        beginTypingAction(typing: true)
        defer { endTypingAction() }
        clearProofreadSuggestion()
        defer { proofreadAfterAPause() }
        guard pending == nil else { return }
        openStep?.isDelete = true
        keptSpaceContext = nil
        if case .open(let stream, let previousWasChinese) = autoLanguageSentence {
            // A delete of the first letter of the sentence closes it, and the next letter opens it again.
            autoLanguageSentence = stream.isEmpty
                ? .idle : .open(stream: String(stream.dropLast()), previousWasChinese: previousWasChinese)
        }
        if !pinyinBuffer.isEmpty {
            if let word = autoLanguageWord, pinyinBuffer.lowercased() == word {
                autoLanguageWord = word.count > 1 ? String(word.dropLast()) : nil
            }
            pinyinBuffer.removeLast()
            if pinyinBuffer.isEmpty {
                // The picks before the deleted letters are the whole unit now, and a delete of
                // their text can still cancel it.
                finishChineseUnit()
                sessionPicks = []
            }
            refreshCandidates()
            return
        }
        if let snapshot = confirmedAllText() {
            replaceAllText(snapshot)
            return
        }
        previousInsertWasSpace = false
        // A mark that ended a word gives a correction and no space removal, so at most one of
        // the two is there to bring back. A plain delete into the text of the waiting unit of
        // the personal word counts cancels its counts.
        if !undoSpaceRemoval(), !undoLastCorrection() {
            withDeletesCancellingWaitingUnit { document.deleteBackward() }
        }
        recentWord = nil
        updateAutoShift()
    }

    /// Shift with the backspace. Pinyin letters that wait lose the letters of their last
    /// character (`PinyinEngine.lettersOfLastCharacter`), or all of them while the first
    /// candidate is the letters as an English word. With no letters waiting, the text before
    /// the cursor loses its last word (`KeyboardTextLogic.wordDeleteLength`), in both languages.
    /// The chord is a plain delete: it takes back no correction and brings back no space.
    func keyboardViewDeleteWordBackward(_ keyboardView: KeyboardView) {
        beginTypingAction(typing: true)
        defer { endTypingAction() }
        clearProofreadSuggestion()
        defer { proofreadAfterAPause() }
        guard pending == nil else { return }
        openStep?.isDelete = true
        keptSpaceContext = nil
        if !pinyinBuffer.isEmpty {
            let count = englishWordLeads ? pinyinBuffer.count : pinyinEngine.lettersOfLastCharacter(in: pinyinBuffer)
            dropFromAutoLanguageSentence(count)
            if let word = autoLanguageWord, pinyinBuffer.lowercased() == word {
                autoLanguageWord = word.count > count ? String(word.dropLast(count)) : nil
            }
            pinyinBuffer.removeLast(count)
            if pinyinBuffer.isEmpty {
                // The picks before the deleted letters are the whole unit now, and a delete of
                // their text can still cancel it.
                finishChineseUnit()
                sessionPicks = []
            }
            refreshCandidates()
            return
        }
        if let snapshot = confirmedAllText() {
            replaceAllText(snapshot)
            return
        }
        previousInsertWasSpace = false
        lastCorrection = nil
        clearSpaceRemoval()
        if let selected = document.selectedText, !selected.isEmpty {
            // The field deletes the selection, as with the backspace alone.
            dropFromAutoLanguageSentence(1)
            withDeletesCancellingWaitingUnit { document.deleteBackward() }
        } else {
            let count = KeyboardTextLogic.wordDeleteLength(before: document.textBeforeCursor)
            dropFromAutoLanguageSentence(count)
            withDeletesCancellingWaitingUnit { deleteBackward(count: count) }
        }
        recentWord = nil
        updateAutoShift()
    }

    /// Follows a delete of `count` characters in the open sentence of the auto language mode, as
    /// that many presses of the backspace would.
    private func dropFromAutoLanguageSentence(_ count: Int) {
        guard case .open(let stream, let previousWasChinese) = autoLanguageSentence, count > 0 else { return }
        // Each press drops one letter of the stream, and a press on an empty stream closes it.
        autoLanguageSentence = count > stream.count
            ? .idle : .open(stream: String(stream.dropLast(count)), previousWasChinese: previousWasChinese)
    }

    func keyboardViewReturn(_ keyboardView: KeyboardView) {
        self.keyboardView(keyboardView, insert: "\n")
    }

    func keyboardView(_ keyboardView: KeyboardView, moveCursorBy offset: Int) {
        clearProofreadSuggestion()
        guard pending == nil else { return }
        setAllText(nil)
        commitPinyinLetters()
        previousInsertWasSpace = false
        lastCorrection = nil
        recentWord = nil
        clearSpaceRemoval()
        // The letters of an open sentence no longer stand before the cursor.
        autoLanguageSentence = .idle
        document.moveCursor(byUTF16Offset: utf16Offset(forCharacters: offset))
        showRow()
    }

    func keyboardView(_ keyboardView: KeyboardView, edit command: EditCommand) {
        beginTypingAction(typing: false)
        defer { endTypingAction() }
        clearProofreadSuggestion()
        guard pending == nil else { return }
        previousInsertWasSpace = false
        lastCorrection = nil
        recentWord = nil
        clearSpaceRemoval()
        if command == .lockLanguage {
            // The Pinyin letters that wait stay, because the language does not change.
            lockLanguageByHand()
            return
        }
        // An edit moves the text, so the letters of an open sentence no longer stand before the
        // cursor. A tap on the language key fixes the language of the sentence instead.
        if command != .toggleLanguage { autoLanguageSentence = .idle }
        if command == .undo || command == .redo {
            // The Pinyin letters that wait are part of a step, so they stay as they are.
            stepThroughHistory(back: command == .undo)
            updateAutoShift()
            return
        }
        commitPinyinLetters()
        switch command {
        case .toggleLanguage:
            setAllText(nil)
            switchLanguageByHand()
        case .undo, .redo, .lockLanguage:
            break
        case .selectAll:
            if allText != nil {
                setAllText(nil)
            } else {
                let current = currentText()
                if document.selectedText != nil {
                    // A selection made in the app already answers cut and copy, and the
                    // keyboard cannot see where that selection sits in the stored text.
                    showNotice("Clear the selection first")
                } else if current.text.isEmpty {
                    showNotice("No text to select")
                } else {
                    setAllText(current)
                }
            }
        case .lineStart, .lineEnd, .lineUp, .lineDown:
            setAllText(nil)
            let offset = KeyboardTextLogic.cursorOffset(
                for: command, before: document.textBeforeCursor, after: document.textAfterCursor)
            if offset != 0 {
                document.moveCursor(byUTF16Offset: offset)
            }
        case .cut, .copy:
            guard document.canUseClipboard else {
                showNotice("Turn on Full Access in Settings")
                return
            }
            if let snapshot = confirmedAllText() {
                UIPasteboard.general.string = snapshot.text
                if command == .cut {
                    replaceAllText(snapshot)
                    showNotice("Cut all text")
                } else {
                    showNotice("Copied all text")
                }
            } else if let selected = document.selectedText, !selected.isEmpty {
                UIPasteboard.general.string = selected
                if command == .cut {
                    document.deleteBackward()
                    showNotice("Cut")
                } else {
                    showNotice("Copied")
                }
            } else {
                showNotice("Select text first")
            }
        case .paste:
            guard document.canUseClipboard else {
                showNotice("Turn on Full Access in Settings")
                return
            }
            guard let text = UIPasteboard.general.string, !text.isEmpty else {
                showNotice("Clipboard is empty")
                return
            }
            countsTyping = false
            defer { countsTyping = true }
            if let snapshot = confirmedAllText() {
                replaceAllText(snapshot, rawInsert: text)
            } else {
                document.insertText(text)
            }
        case .deleteForward:
            if let snapshot = confirmedAllText() {
                replaceAllText(snapshot)
                return
            }
            // Apple's keyboard guide gives this pattern: move one character right, then delete backward.
            guard let next = document.textAfterCursor.first else { return }
            document.moveCursor(byUTF16Offset: String(next).utf16.count)
            document.deleteBackward()
        }
        updateAutoShift()
    }

    func keyboardViewDismiss(_ keyboardView: KeyboardView) {
        cancelPendingEdits()
        onDismiss()
    }

    func keyboardViewDidPressKey(_ keyboardView: KeyboardView) {
        UIDevice.current.playInputClick()
    }
}
