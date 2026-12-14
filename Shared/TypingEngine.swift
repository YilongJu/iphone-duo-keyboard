import Foundation

/// A lexicon file of the C typing engine (Engine/duo_engine.c), mapped into memory.
///
/// The file stays on disk and iOS reads its pages when the engine touches them, so a large
/// lexicon does not count against the keyboard's memory limit the way loaded data does.
final class TypingLexicon {
    /// The mapped file. The C lexicon points into these bytes, so the object keeps them alive.
    private let file: NSData
    fileprivate var lexicon = duo_lexicon()
    /// The name of the file in the bundle. Two lexicons of one name in one process hold the same
    /// file, so they give the same word numbers.
    let resource: String

    /// Maps `<resource>.bin` from the bundle. The keyboard cannot type without its lexicon, so
    /// a missing or invalid file stops the process.
    ///
    /// `fullCheck` reads the whole file once and proves that the engine cannot read outside it.
    /// The unit tests run the full check on the files that ship. The app opens the same files
    /// without it, because the full check costs time at every keyboard launch.
    init(resource: String, fullCheck: Bool) {
        self.resource = resource
        guard let url = Bundle(for: TypingLexicon.self).url(forResource: resource, withExtension: "bin") else {
            fatalError("\(resource).bin is missing from the bundle")
        }
        do {
            file = try NSData(contentsOf: url, options: .alwaysMapped)
        } catch {
            fatalError("\(resource).bin is unreadable: \(error)")
        }
        let opened = fullCheck
            ? duo_lexicon_open(&lexicon, file.bytes, file.length)
            : duo_lexicon_open_checked_before(&lexicon, file.bytes, file.length)
        guard opened == 1 else {
            fatalError("\(resource).bin is not a valid lexicon file")
        }
    }

    fileprivate static func text(of result: inout duo_result) -> String {
        withUnsafePointer(to: &result.text) { pointer in
            pointer.withMemoryRebound(to: CChar.self, capacity: Int(DUO_TEXT_SIZE)) { String(cString: $0) }
        }
    }
}

/// The personal table of the C typing engine (`duo_personal` in Engine/duo_engine.h): the word
/// numbers and word pairs of one person, each with a personal value, and how the engine uses the
/// values (docs/personal-word-counts-design.md, section "C engine interface").
///
/// The object owns the arrays at fixed places in memory, because the engine reads them in place
/// for as long as an engine holds the table. An engine keeps the table alive while it uses it.
final class PersonalTable {
    /// How the engine turns a personal value into a word's log probability lp.
    enum Mode: Equatable {
        /// lp + word value + pair value (when the pair is listed). Mode 1 of the engine.
        case additive
        /// max(lp, log((1 - lambda) e^lp + lambda P)), with P = (1 - beta) e^(word value) +
        /// beta e^(pair value). The values are the person's log probabilities. Mode 2.
        case interpolate(lambda: Float, beta: Float)
    }

    /// A word pair: the word number before, and the word number after it.
    struct Pair: Hashable {
        let previous: UInt32
        let word: UInt32
    }

    let mode: Mode
    /// The share of the personal value in the order of the predicted words
    /// (`personal_prediction_weight`).
    let predictionWeight: Float
    let wordCount: Int
    let pairCount: Int

    private let words: UnsafeMutablePointer<UInt32>
    private let wordValues: UnsafeMutablePointer<Float>
    private let pairs: UnsafeMutablePointer<UInt64>
    private let pairValues: UnsafeMutablePointer<Float>
    fileprivate let table: UnsafeMutablePointer<duo_personal>

    /// `words` maps a word number (`wordNumber` of an engine) to its value, and `pairs` maps a pair
    /// to its value. The word of every pair must also be a key of `words`: with value 0 in the
    /// additive mode when it has no value of its own, and -infinity in the interpolate mode.
    init(words wordValuesByNumber: [UInt32: Float], pairs pairValuesByPair: [Pair: Float], mode: Mode,
         predictionWeight: Float) {
        for pair in pairValuesByPair.keys {
            precondition(wordValuesByNumber[pair.word] != nil, "the word \(pair.word) of a pair has no entry of its own")
        }
        self.mode = mode
        self.predictionWeight = predictionWeight
        let sortedWords = wordValuesByNumber.keys.sorted()
        let sortedPairs = pairValuesByPair.keys.sorted { ($0.previous, $0.word) < ($1.previous, $1.word) }
        wordCount = sortedWords.count
        pairCount = sortedPairs.count
        // Room for one entry at least, so the pointers are never empty allocations.
        words = .allocate(capacity: max(wordCount, 1))
        wordValues = .allocate(capacity: max(wordCount, 1))
        pairs = .allocate(capacity: max(pairCount, 1))
        pairValues = .allocate(capacity: max(pairCount, 1))
        for (index, number) in sortedWords.enumerated() {
            words[index] = number
            wordValues[index] = wordValuesByNumber[number]!
        }
        for (index, pair) in sortedPairs.enumerated() {
            pairs[index] = UInt64(pair.previous) << 32 | UInt64(pair.word)
            pairValues[index] = pairValuesByPair[pair]!
        }
        table = .allocate(capacity: 1)
        table.initialize(to: duo_personal(
            words: words, word_values: wordValues, word_count: UInt32(wordCount),
            pairs: pairs, pair_values: pairValues, pair_count: UInt32(pairCount)))
    }

    deinit {
        table.deinitialize(count: 1)
        table.deallocate()
        words.deallocate()
        wordValues.deallocate()
        pairs.deallocate()
        pairValues.deallocate()
    }

    /// Sets the table and its settings in the engine's parameters. A table that breaks a rule of
    /// `duo_personal_check` (numbers that do not fit the lexicon, a value that is NaN, infinite or
    /// on the wrong side of 0 for the mode, a lambda or beta outside 0 to 1, a negative or
    /// infinite prediction weight) is a fault of the caller, so it stops the process.
    fileprivate func apply(to params: inout duo_params, lexicon: UnsafePointer<duo_lexicon>) {
        params.personal = UnsafePointer(table)
        params.personal_prediction_weight = predictionWeight
        switch mode {
        case .additive:
            params.personal_mode = 1
        case let .interpolate(lambda, beta):
            params.personal_mode = 2
            params.personal_lambda = lambda
            params.personal_beta = beta
        }
        // The value rules depend on the mode, so the check runs on the finished settings.
        precondition(duo_personal_check(lexicon, &params) == 1, "the personal table breaks a rule of duo_personal_check")
    }
}

/// The word number that stands for no word: the start of the text for the readings after a word.
let typingEngineNoWord = UInt32(DUO_NO_WORD)

/// A word table of the C typing engine (`duo_word_table`), mapped into memory. For each word of
/// the English lexicon and of the work area's supplement, and for each form of the word, the
/// table holds the first token that the language model reads for the form, and the word share.
/// The engine orders the predicted words by the model's numbers with it
/// (`duo_predict_english_with_model`). scripts/typing-engine/build_word_table.py writes the file.
final class WordTable {
    /// The mapped file. The C table points into these bytes, so the object keeps them alive.
    private let file: NSData
    fileprivate var table = duo_word_table()

    /// Maps `<resource>.bin` from the bundle. The file ships inside the app, so a missing or
    /// invalid file is a fault of the build and stops the process.
    init(resource: String) {
        guard let url = Bundle(for: WordTable.self).url(forResource: resource, withExtension: "bin") else {
            fatalError("\(resource).bin is missing from the bundle")
        }
        do {
            file = try NSData(contentsOf: url, options: .alwaysMapped)
        } catch {
            fatalError("\(resource).bin is unreadable: \(error)")
        }
        guard duo_word_table_open(&table, file.bytes, file.length) == 1 else {
            fatalError("\(resource).bin is not a valid word table")
        }
    }

    /// Count of tokens of the vocabulary that the table belongs to.
    var vocabulary: Int { Int(table.vocabulary) }
}

/// English autocorrection through the C typing engine.
final class EnglishTypingEngine {
    /// The mapped lexicon file. The engine's tables point into its bytes.
    private let lexicon: TypingLexicon
    /// The word table for the model's order of the predicted words, or nil for an engine that
    /// orders them by its own statistics only.
    private let wordTable: WordTable?
    /// The engine's own copy of the lexicon's tables, with the supplement laid over them. Two
    /// engines can share one lexicon file and differ in their supplement.
    private var tables: duo_lexicon
    /// The supplement that is laid over the lexicon now, or nil.
    private(set) var supplement: TypingLexicon?
    /// The supplement's tables at a fixed place in memory, because the C engine keeps a pointer
    /// to them for as long as the supplement is on.
    private let supplementTables = UnsafeMutablePointer<duo_lexicon>.allocate(capacity: 1)
    private var params = duo_english_params()

    /// `supplement` is a small lexicon of words that the main lexicon lacks or holds at too low
    /// a frequency, as the words of a work area (`duo_lexicon_set_supplement`).
    init(lexicon: TypingLexicon, supplement: TypingLexicon? = nil, wordTable: WordTable? = nil) {
        self.lexicon = lexicon
        self.wordTable = wordTable
        tables = lexicon.lexicon
        supplementTables.initialize(to: duo_lexicon())
        setSupplement(supplement)
    }

    deinit {
        supplementTables.deinitialize(count: 1)
        supplementTables.deallocate()
    }

    /// Lays a supplement over the lexicon, or takes the supplement off with nil. A file that
    /// the engine refuses as a supplement is a fault of the build, so it stops the process.
    ///
    /// Contract with the personal table: every call, also with the same supplement or with nil,
    /// takes the personal table off (`personalTable` becomes nil, and the results are those
    /// without a table). A word that only the supplement holds has its place in the supplement
    /// in its word number (`DUO_SUPPLEMENT_BIT`), so a table built for one supplement names the
    /// wrong words, or numbers past the end, under another. The caller builds the table again
    /// with `wordNumber` after the supplement changes, and sets it with `setPersonalTable`.
    func setSupplement(_ supplement: TypingLexicon?) {
        self.supplement = supplement
        setPersonalTable(nil)
        guard let supplement else {
            duo_lexicon_set_supplement(&tables, nil)
            return
        }
        supplementTables.pointee = supplement.lexicon
        guard duo_lexicon_set_supplement(&tables, supplementTables) == 1 else {
            fatalError("the supplement is not a valid supplement of the English lexicon")
        }
    }

    /// The personal table that the engine uses now, or nil.
    private(set) var personalTable: PersonalTable?

    /// The files that give the word numbers: the lexicon and the supplement that is laid over it
    /// now. Two engines with the same value give the same word numbers.
    var numbering: String {
        "\(lexicon.resource)+\(supplement?.resource ?? "")"
    }

    /// Uses a personal table for the readings and the predicted words, or none with nil. Its
    /// numbers come from `wordNumber` with the supplement that is laid over the lexicon now, and
    /// `setSupplement` takes the table off again.
    func setPersonalTable(_ table: PersonalTable?) {
        personalTable = table
        guard let table else {
            params.personal = nil
            return
        }
        table.apply(to: &params, lexicon: &tables)
    }

    /// The word number of an English word (`duo_word_number`): `word` in lower case, and `text`
    /// as the lexicon holds it, or nil for the first word of the spelling, which is the word that
    /// the engine reads as the word before typed text. A word that only the supplement holds has
    /// `DUO_SUPPLEMENT_BIT` set. Nil when neither file holds the word.
    func wordNumber(word: String, text: String?) -> UInt32? {
        var number: UInt32 = 0
        let found: Int32
        if let text {
            found = duo_word_number(&tables, word, text, &number)
        } else {
            found = duo_word_number(&tables, word, nil, &number)
        }
        return found == 1 ? number : nil
    }

    /// The own log probability of a word number in its file, or nil for a number that names no word.
    func wordLogProbability(_ number: UInt32) -> Float? {
        let value = duo_word_log_probability(&tables, number)
        return value.isNaN ? nil : value
    }

    /// Reads typed text and returns the text the person most likely meant. The result equals
    /// `typed` when the engine reads the text as typed. The engine reads the text as text that
    /// the person ends with a space, so the result can end in a comma that takes the place of the
    /// last typed letter, as "hello," for "hellom".
    ///
    /// `typed` holds one or two words in lower case: letters, apostrophes and single spaces.
    /// A word of two or more letters may also hold one symbol or digit key that sits beside a
    /// letter key, which the engine reads as a slip for that letter or as typed on purpose.
    /// `previousWord` is the word before the typed text, in lower case, or an empty string.
    /// Text with any other character is outside the engine's input, and the result is nil.
    func reading(previousWord: String, typed: String) -> String? {
        var result = duo_result()
        guard duo_correct_english(&tables, &params, previousWord, typed, &result) == 1 else { return nil }
        return TypingLexicon.text(of: &result)
    }

    /// The readings of typed text that the person ends with a space: `readings` with
    /// `endsWithSpace` true.
    func readings(previousWord: String, typed: String, limit: Int) -> [EnglishReading]? {
        readings(previousWord: previousWord, typed: typed, limit: limit, endsWithSpace: true)
    }

    /// The readings of typed text that the engine's search keeps, best score first, up to
    /// `limit`: the text as typed, and the best reading for each last word. Exactly one reading
    /// is the text as typed, and exactly one is the reading that `reading` returns for the same
    /// text before a space. The input rules are those of `reading`, and the result is nil for
    /// text outside them.
    ///
    /// `endsWithSpace` says that the person typed a space after the text. Only then does the
    /// engine also read the last typed letter as a slip for the comma key beside it, as "hello,"
    /// for "hellom" (`last_letter_as_comma`). A person who ends the text with a mark or a line
    /// break did not mean a comma right before it.
    func readings(previousWord: String, typed: String, limit: Int, endsWithSpace: Bool) -> [EnglishReading]? {
        precondition(limit >= 2, "the list holds the text as typed and the engine's choice")
        var buffer = [duo_reading](repeating: duo_reading(), count: limit)
        var callParams = params
        callParams.last_letter_as_comma = endsWithSpace ? 1 : 0
        let count = buffer.withUnsafeMutableBufferPointer { pointer in
            duo_english_readings(&tables, &callParams, previousWord, typed, pointer.baseAddress, Int32(limit))
        }
        guard count > 0 else { return nil }
        let wordsKnown = duo_english_words_known(&tables, &callParams, typed) == 1
        let readings = (0..<Int(count)).map { index in
            EnglishReading(
                text: withUnsafePointer(to: &buffer[index].text) { pointer in
                    pointer.withMemoryRebound(to: CChar.self, capacity: Int(DUO_TEXT_SIZE)) { String(cString: $0) }
                },
                score: Double(buffer[index].score), slipCost: Double(buffer[index].slip_cost),
                asTyped: buffer[index].as_typed == 1, chosen: buffer[index].chosen == 1,
                typedWordsKnown: wordsKnown, personal: Double(buffer[index].personal))
        }
        // Engine/duo_engine.h promises both marks. A list without them is a fault of the engine.
        precondition(readings.filter { $0.chosen }.count == 1, "readings of \(typed) need one chosen reading")
        precondition(readings.filter { $0.asTyped }.count == 1, "readings of \(typed) need the text as typed")
        return readings
    }

    /// The words of the lexicon and its supplement that start with the letters `typed` and are
    /// longer than them, most probable first after the word `previousWord`, up to `limit` words
    /// (`duo_predict_english`). The prediction strip shows these words.
    ///
    /// `typed` holds lower-case letters and apostrophes, and `previousWord` is the word before
    /// them in lower case, or an empty string. Other typed text, and more letters than the
    /// engine reads, give no words.
    func predictedWords(previousWord: String, typed: String, limit: Int) -> [String] {
        guard limit > 0 else { return [] }
        var buffer = [duo_predicted_word](repeating: duo_predicted_word(), count: limit)
        let count = buffer.withUnsafeMutableBufferPointer { pointer in
            duo_predict_english(&tables, &params, previousWord, typed, pointer.baseAddress, Int32(limit))
        }
        return (0..<Int(count)).map { index in
            withUnsafePointer(to: &buffer[index].text) { pointer in
                pointer.withMemoryRebound(to: CChar.self, capacity: Int(DUO_PREDICTED_WORD_SIZE)) { String(cString: $0) }
            }
        }
    }

    /// One predicted word in the order of the language model: the word as the lexicon holds it,
    /// and the form with the highest value for the model, one of `DUO_FORM_LOWER`,
    /// `DUO_FORM_CAPITAL` and `DUO_FORM_PREFERRED`.
    struct ModelWord: Equatable {
        let word: String
        let form: Int32
    }

    /// The predicted words in the order of the language model (`duo_predict_english_with_model`),
    /// highest value first, up to `limit` words. `next` holds the model's log probability of
    /// every token right after the text before the word. `engineWeight` is the share of the
    /// engine's own value in the order, from 0 to 1. With `capitalOnly`, only a form that starts
    /// with a capital counts.
    ///
    /// The result is nil for an engine without a word table, and for numbers of another
    /// vocabulary than the table's. Typed text outside the engine's input gives no words.
    func predictedWords(
        previousWord: String, typed: String, next: [Float], engineWeight: Float, capitalOnly: Bool, limit: Int
    ) -> [ModelWord]? {
        guard let wordTable, limit > 0, next.count == wordTable.vocabulary else { return nil }
        var buffer = [duo_predicted_word](repeating: duo_predicted_word(), count: limit)
        let count = next.withUnsafeBufferPointer { numbers in
            buffer.withUnsafeMutableBufferPointer { pointer in
                duo_predict_english_with_model(
                    &tables, &params, &wordTable.table, numbers.baseAddress, Int32(next.count), engineWeight,
                    previousWord, typed, capitalOnly ? 1 : 0, pointer.baseAddress, Int32(limit))
            }
        }
        return (0..<Int(count)).map { index in
            let text = withUnsafePointer(to: &buffer[index].text) { pointer in
                pointer.withMemoryRebound(to: CChar.self, capacity: Int(DUO_PREDICTED_WORD_SIZE)) { String(cString: $0) }
            }
            return ModelWord(word: text, form: buffer[index].form)
        }
    }

    /// The first token of a form of a word in the word table, or nil when the engine has no
    /// table, does not hold the word, or the word has no such form. The unit tests build the
    /// numbers of a model with it.
    func firstToken(ofWord word: String, form: Int32) -> Int? {
        guard let wordTable else { return nil }
        let token = duo_word_table_token(&tables, &wordTable.table, word, form)
        return token >= 0 ? Int(token) : nil
    }

    /// True when the word table was built for the words of this lexicon and of the supplement
    /// that is laid over it now: the table's hash of all word texts equals theirs. The unit
    /// tests check the files that ship. The engine itself compares only the counts of words.
    var wordTableBelongsToTheLexicon: Bool {
        guard let wordTable else { return false }
        return duo_word_table_hash(&tables) == wordTable.table.words_hash
    }

    /// Count of tokens of the vocabulary of the word table, or nil without a table.
    var wordTableVocabulary: Int? { wordTable?.vocabulary }
}

/// One reading of typed Pinyin letters by the C typing engine.
struct PinyinReading {
    let text: String
    /// Count of typed letters the reading stands for, from the first letter on.
    let consumedLetters: Int
    /// Natural logarithm of the reading's likelihood, less the cost of the slips it assumes.
    let score: Float
    /// The personal part of the score: the sum of the changes that the personal table made to the
    /// log probabilities of the reading's words. 0 without a personal table, and for a reading
    /// that does not come from the engine.
    var personal: Float = 0
}

/// One lexicon word of committed Pinyin (`duo_pinyin_segment`).
struct PinyinSegmentWord: Equatable {
    /// The word number in the lexicon.
    let number: UInt32
    /// The end of the word's spelling in the letters, as a count of letters from the start.
    let end: Int
}

/// Pinyin conversion through the C typing engine.
final class PinyinTypingEngine {
    private let lexicon: TypingLexicon
    private var params = duo_pinyin_params()
    /// The personal table that the engine uses now, or nil.
    private(set) var personalTable: PersonalTable?

    init(lexicon: TypingLexicon) {
        self.lexicon = lexicon
    }

    /// The file that gives the word numbers. Two engines with the same value give the same word numbers.
    var numbering: String { lexicon.resource }

    /// Uses a personal table for the readings and the candidates, or none with nil.
    func setPersonalTable(_ table: PersonalTable?) {
        personalTable = table
        guard let table else {
            params.personal = nil
            return
        }
        table.apply(to: &params, lexicon: &lexicon.lexicon)
    }

    /// The word number of a lexicon word (`duo_word_number`): `spelling` holds the Pinyin letters
    /// of the whole word, as "nihao", and `text` its Chinese text. Nil when the lexicon has no
    /// such word.
    func wordNumber(spelling: String, text: String) -> UInt32? {
        var number: UInt32 = 0
        return duo_word_number(&lexicon.lexicon, spelling, text, &number) == 1 ? number : nil
    }

    /// The own log probability of a word number, or nil for a number that names no word.
    func wordLogProbability(_ number: UInt32) -> Float? {
        let value = duo_word_log_probability(&lexicon.lexicon, number)
        return value.isNaN ? nil : value
    }

    /// The lexicon words of committed Pinyin (`duo_pinyin_segment`): the words whose spellings
    /// are exactly `letters` and whose texts are exactly `text`, of all such covers the one with
    /// the highest sum of the words' own log probabilities. Nil when no cover exists.
    func segment(letters: String, text: String) -> [PinyinSegmentWord]? {
        let capacity = max(letters.utf8.count, 1)
        var numbers = [UInt32](repeating: 0, count: capacity)
        var ends = [Int32](repeating: 0, count: capacity)
        // Each word covers one letter at least, so the cover fits.
        let count = duo_pinyin_segment(&lexicon.lexicon, letters, text, &numbers, &ends, Int32(capacity))
        precondition(count >= 0, "a cover of \(letters) holds more words than letters")
        guard count > 0 else { return nil }
        return (0..<Int(count)).map { PinyinSegmentWord(number: numbers[$0], end: Int(ends[$0])) }
    }

    private static func readings(of results: inout [duo_result], count: Int32) -> [PinyinReading] {
        (0..<Int(count)).map { index in
            PinyinReading(
                text: TypingLexicon.text(of: &results[index]),
                consumedLetters: Int(results[index].consumed), score: results[index].score,
                personal: results[index].personal)
        }
    }

    /// Reads typed Pinyin letters and returns candidates. The first candidate reads all the
    /// letters as one sentence, slips included. The candidates after it are words for the first
    /// letters only, longest first. The list is empty for text that is not all letters a to z.
    func candidates(for letters: String, limit: Int) -> [PinyinReading] {
        candidates(for: letters, after: typingEngineNoWord, limit: limit)
    }

    /// `candidates(for:limit:)` after the lexicon word `previous` (`duo_convert_pinyin_after`):
    /// the search starts after that word in place of the sentence start. `typingEngineNoWord`
    /// gives `candidates(for:limit:)`. The list is also empty for a number that names no word.
    func candidates(for letters: String, after previous: UInt32, limit: Int) -> [PinyinReading] {
        guard limit > 0 else { return [] }
        var results = [duo_result](repeating: duo_result(), count: limit)
        let count = results.withUnsafeMutableBufferPointer { buffer in
            duo_convert_pinyin_after(&lexicon.lexicon, &params, previous, letters, buffer.baseAddress, Int32(limit))
        }
        return Self.readings(of: &results, count: count)
    }

    /// Up to `count` different readings of all the letters, best score first, for the Chinese
    /// language model (`duo_pinyin_readings` with `readingsPerEnd` readings per end state). The
    /// first reading has the text and score of the first candidate of `candidates(for:limit:)`.
    /// The list is empty when no reading covers all the letters.
    func readings(for letters: String, count: Int, readingsPerEnd: Int) -> [PinyinReading] {
        readings(for: letters, after: typingEngineNoWord, count: count, readingsPerEnd: readingsPerEnd)
    }

    /// `readings(for:count:readingsPerEnd:)` after the lexicon word `previous`
    /// (`duo_pinyin_readings_after`). The first reading has the text and score of the first
    /// candidate of `candidates(for:after:limit:)`.
    func readings(for letters: String, after previous: UInt32, count: Int, readingsPerEnd: Int) -> [PinyinReading] {
        guard count > 0 else { return [] }
        var results = [duo_result](repeating: duo_result(), count: count)
        let found = results.withUnsafeMutableBufferPointer { buffer in
            duo_pinyin_readings_after(
                &lexicon.lexicon, &params, previous, letters, buffer.baseAddress, Int32(count), Int32(readingsPerEnd))
        }
        return Self.readings(of: &results, count: found)
    }
}
