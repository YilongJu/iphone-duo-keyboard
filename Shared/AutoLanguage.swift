import Foundation

/// A character n-gram model in backoff form, read from a CNG1 file. The benchmark in
/// scripts/auto-language writes the file (`detectors/char_ngram.py`, `serialise`), and
/// scripts/auto-language/export/export_letter_model.py copies the shipped pair into Shared.
///
/// The symbols are a start symbol "^", the letters a to z, the apostrophe and the space. The model
/// gives ln P(symbol | the symbols before it): it takes the longest stored n-gram, and for each
/// shorter context it adds that context's log backoff weight.
struct LetterModel {
    /// The symbols in the order of their ids in the file.
    static let symbols: [Character] = Array("^abcdefghijklmnopqrstuvwxyz' ")
    static let start = 0

    enum ReadError: Error, Equatable {
        case notAModel
        case truncated
        case unknownBits(Int)
        case badChildIndex
        case bytesLeft(Int)
    }

    let order: Int
    /// ln P(last symbol | the symbols before it), by the key of the n-gram (`key(_:)`).
    private let probability: [UInt32: Double]
    /// The ln backoff weight of a context, by the key of the context.
    private let backoff: [UInt32: Double]

    /// The key of an n-gram: each symbol id plus 1 in 5 bits, the first symbol in the lowest bits.
    static func key<S: Sequence>(_ ids: S) -> UInt32 where S.Element == Int {
        var key: UInt32 = 0
        var shift: UInt32 = 0
        for id in ids {
            key |= UInt32(id + 1) << shift
            shift += 5
        }
        return key
    }

    init(data: Data) throws {
        let bytes = [UInt8](data)
        var offset = 0
        func take(_ count: Int) throws -> ArraySlice<UInt8> {
            guard count >= 0, offset + count <= bytes.count else { throw ReadError.truncated }
            defer { offset += count }
            return bytes[offset..<(offset + count)]
        }
        func uint16() throws -> Int {
            let part = try take(2)
            return Int(part[part.startIndex]) | Int(part[part.startIndex + 1]) << 8
        }
        func uint32() throws -> Int {
            let part = try take(4)
            var value = 0
            for (index, byte) in part.enumerated() { value |= Int(byte) << (8 * index) }
            return value
        }
        func float32s(_ count: Int) throws -> [Double] {
            var values: [Double] = []
            values.reserveCapacity(count)
            for _ in 0..<count {
                values.append(Double(Float(bitPattern: UInt32(try uint32()))))
            }
            return values
        }

        guard bytes.count >= 6, Array(bytes[0..<4]) == Array("CNG1".utf8) else { throw ReadError.notAModel }
        offset = 4
        let order = Int(try take(1).first!)
        let bits = Int(try take(1).first!)
        guard bits == 0 || bits == 8 else { throw ReadError.unknownBits(bits) }
        var counts: [Int] = []
        for _ in 0..<order { counts.append(try uint32()) }

        var probability: [UInt32: Double] = [:]
        var backoff: [UInt32: Double] = [:]
        var parentKeys: [UInt32] = []
        var parentFirst: [Int] = []
        for level in 1...order {
            let count = counts[level - 1]
            let symbols = Array(try take(count))
            var probabilities: [Double]
            var backoffs: [Double] = []
            var hasBackoff: [Bool] = []
            if bits == 0 {
                probabilities = try float32s(count)
                if level < order {
                    backoffs = try float32s(count)
                    hasBackoff = Array(repeating: true, count: count)
                }
            } else {
                let book = try float32s(try uint16())
                probabilities = try take(count).map { book[Int($0)] }
                if level < order {
                    let backoffBook = try float32s(try uint16())
                    let codes = Array(try take(count))
                    backoffs = codes.map { backoffBook[Int($0)] }
                    hasBackoff = codes.map { $0 > 0 }
                }
            }
            var keys = [UInt32](repeating: 0, count: count)
            if level == 1 {
                for index in 0..<count { keys[index] = Self.key([Int(symbols[index])]) }
            } else {
                for parent in 0..<parentKeys.count {
                    let first = parentFirst[parent], end = parentFirst[parent + 1]
                    guard first <= end, end <= count else { throw ReadError.badChildIndex }
                    for child in first..<end {
                        keys[child] = parentKeys[parent] | UInt32(Int(symbols[child]) + 1) << UInt32(5 * (level - 1))
                    }
                }
            }
            for index in 0..<count {
                let isStart = level == 1 && Int(symbols[index]) == Self.start
                if !isStart { probability[keys[index]] = probabilities[index] }
                if level < order, hasBackoff[index] { backoff[keys[index]] = backoffs[index] }
            }
            if level < order {
                let width = Int(try take(1).first!)
                guard (2...4).contains(width) else { throw ReadError.badChildIndex }
                var first: [Int] = []
                first.reserveCapacity(count + 1)
                for _ in 0...count {
                    let part = try take(width)
                    var value = 0
                    for (index, byte) in part.enumerated() { value |= Int(byte) << (8 * index) }
                    first.append(value)
                }
                parentKeys = keys
                parentFirst = first
            }
        }
        guard offset == bytes.count else { throw ReadError.bytesLeft(bytes.count - offset) }
        self.order = order
        self.probability = probability
        self.backoff = backoff
    }

    /// ln P(symbol | history), with `history` the symbol ids before it, the start symbol first.
    func logProbability(of symbol: Int, after history: ArraySlice<Int>) -> Double {
        var context = history.suffix(order - 1)
        var total = 0.0
        while true {
            if let value = probability[Self.key(context + [symbol])] { return total + value }
            if let weight = backoff[Self.key(context)] { total += weight }
            // Each of the 28 symbols after the start has a stored unigram, so the loop ends.
            precondition(!context.isEmpty, "the model has no unigram for symbol \(symbol)")
            context = context.dropFirst()
        }
    }
}

/// Decides from the letters typed since the start of a sentence whether they are Pinyin. The
/// method is the letter 4-gram model of the benchmark in scripts/auto-language (char_ngram_n4_aug),
/// with the settings that the benchmark and its context study chose on the dev half.
struct AutoLanguageDetector {
    /// Added to the log-likelihood ratio, then divided by the temperature: p = sigmoid((ratio + prior) / temperature).
    static let prior = 0.07
    static let temperature = 8.0
    /// Platt scaling of logit(p) into calibrated log odds (scripts/auto-language/context).
    static let calibrationSlope = 7.094421971446113
    static let calibrationIntercept = -0.21465101246472207
    /// The lean toward the language of the sentence before: ln 4, an assumed switch rate of 20
    /// percent with a cap of 2 log-odds units.
    static let lean = log(4.0)
    /// At the first space, the letters become Chinese text at these log odds or more. The context
    /// study set the threshold on the dev chains for 1 percent English false switches.
    static let commitThreshold = -0.511827101744493
    /// Before the first space, the candidate row shows Chinese at these log odds or more: the
    /// benchmark's early threshold p >= 0.6491, for 0.5 percent English early switches on dev.
    static let showThreshold = calibrationSlope * log(0.6491197021529092 / (1 - 0.6491197021529092)) + calibrationIntercept
    /// Before the first space of a sentence that started in Chinese, the letters go into the field
    /// as English at these log odds or less, from this many letters on. The threshold lets at most
    /// 0.5 percent of the dev Chinese streams switch early (scripts/auto-language/context/
    /// english_early_threshold.py).
    static let englishShowThreshold = -3.6755005952233084
    static let englishShowMinimumLetters = 2
    /// English abbreviations that stay English at the first space or mark, whatever the model
    /// says. The letter model reads many of them as Pinyin initials, as "btw" for "by the way".
    /// Short letters that are also common Pinyin initials, such as "jr" (就如) or "ty", are not
    /// in the list; no first word of a Pinyin sentence in the benchmark is in it.
    static let englishAbbreviations: Set<String> = [
        "afaik", "asap", "brb", "btw", "dr", "etc", "ftw", "fwiw", "fyi", "gtg", "hmm", "idc", "idk",
        "iirc", "imho", "imo", "irl", "lmao", "lol", "ltd", "mr", "mrs", "ms", "nvm", "omg", "pls",
        "plz", "ppl", "smh", "sr", "tbh", "thx", "tldr", "ttyl", "tyvm", "wtf",
    ]
    /// Inside a sentence that the keyboard types in Chinese, a word becomes English at these log
    /// odds or less, with the lean toward Chinese. A word of one letter or of exactly one Pinyin
    /// syllable stays Chinese, as "she" for 设. A word whose letters split into Pinyin
    /// syllables, the last one possibly unfinished, takes the first threshold. Another word takes
    /// the second, unless its letters are the first letters of a dictionary word, as "nh" for
    /// 你好. The thresholds let at most 0.2 percent of the dev Chinese words without a slip
    /// become English (scripts/auto-language/word-in-chinese).
    static let wordEnglishThresholdParses = -1.4
    static let wordEnglishThresholdOther = -1.35
    static let wordEnglishMinimumLetters = 2
    /// The benchmark scored streams of up to 40 characters.
    static let streamLimit = 40

    let english: LetterModel
    let pinyin: LetterModel

    /// The detector of the app bundle. A missing or broken model file stops the keyboard, so a
    /// broken build cannot ship.
    static func bundled() -> AutoLanguageDetector {
        func model(_ name: String) -> LetterModel {
            guard let url = Bundle(for: KeyboardTextController.self).url(forResource: name, withExtension: "bin") else {
                preconditionFailure("the app bundle has no \(name).bin")
            }
            do {
                return try LetterModel(data: Data(contentsOf: url))
            } catch {
                preconditionFailure("\(name).bin did not load: \(error)")
            }
        }
        return AutoLanguageDetector(english: model("auto-language-english"), pinyin: model("auto-language-pinyin"))
    }

    /// The symbol ids of a typed stream, or nil when it holds a character outside the model's set.
    static func symbolIDs(_ stream: String) -> [Int]? {
        var ids: [Int] = []
        for character in stream.lowercased() {
            guard let id = LetterModel.symbols.firstIndex(of: character), id != LetterModel.start else { return nil }
            ids.append(id)
        }
        return ids
    }

    /// ln P_pinyin(stream) - ln P_english(stream), with the start symbol before the stream.
    func logRatio(_ stream: String) -> Double? {
        guard let ids = Self.symbolIDs(stream) else { return nil }
        let history = [LetterModel.start] + ids
        var ratio = 0.0
        for index in 1..<history.count {
            let before = history[0..<index]
            ratio += pinyin.logProbability(of: history[index], after: before)
                - english.logProbability(of: history[index], after: before)
        }
        return ratio
    }

    /// The calibrated log odds that the stream is Pinyin, leaned toward the language of the
    /// sentence before. Nil when the stream holds a character outside the model's set.
    func logOdds(_ stream: String, previousWasChinese: Bool) -> Double? {
        guard let ratio = logRatio(stream) else { return nil }
        let calibrated = Self.calibrationSlope * (ratio + Self.prior) / Self.temperature + Self.calibrationIntercept
        return calibrated + (previousWasChinese ? Self.lean : -Self.lean)
    }

    /// True when the candidate row should show Chinese for the letters typed so far.
    func showsChinese(_ stream: String, previousWasChinese: Bool) -> Bool {
        guard let odds = logOdds(stream, previousWasChinese: previousWasChinese) else { return false }
        return odds >= Self.showThreshold
    }

    /// True when the Pinyin letters typed so far are clearly English, so they go into the field as
    /// typed and the keyboard switches to English before the first space.
    func showsEnglish(_ stream: String, previousWasChinese: Bool) -> Bool {
        guard stream.count >= Self.englishShowMinimumLetters,
              let odds = logOdds(stream, previousWasChinese: previousWasChinese) else { return false }
        return odds <= Self.englishShowThreshold
    }

    /// True when the letters of the first segment become Chinese text at the first space.
    /// `stream` ends with that space.
    func commitsChinese(_ stream: String, previousWasChinese: Bool) -> Bool {
        if Self.englishAbbreviations.contains(stream.trimmingCharacters(in: .whitespaces).lowercased()) {
            return false
        }
        guard let odds = logOdds(stream, previousWasChinese: previousWasChinese) else { return false }
        return odds >= Self.commitThreshold
    }

    /// True when the letters of one word inside a Chinese sentence are an English word.
    /// `isOneSyllable`, `parsesAsPinyin` and `readsAsFirstLetters` come from `PinyinEngine`.
    func wordIsEnglish(_ word: String, isOneSyllable: Bool, parsesAsPinyin: Bool, readsAsFirstLetters: Bool) -> Bool {
        guard word.count >= Self.wordEnglishMinimumLetters, !isOneSyllable,
              let odds = logOdds(word + " ", previousWasChinese: true) else { return false }
        if parsesAsPinyin { return odds <= Self.wordEnglishThresholdParses }
        return !readsAsFirstLetters && odds <= Self.wordEnglishThresholdOther
    }

    /// True when a sentence starts at the end of `textBefore`: the field is empty, or its text
    /// ends with a sentence mark or a line break, then spaces.
    static func startsSentence(after textBefore: String) -> Bool {
        guard let last = textBefore.last(where: { $0 != " " }) else { return true }
        return last.isNewline || ".?!\u{3002}\u{FF1F}\u{FF01}".contains(last)
    }
}

/// Where the auto language mode stands in the sentence that the person types now.
enum AutoLanguageSentence: Equatable {
    /// No sentence is open. The next letter opens one if it starts a sentence.
    case idle
    /// The letters typed since the start of the sentence, before its first space.
    /// `previousWasChinese` is the language the keyboard typed when the sentence started.
    case open(stream: String, previousWasChinese: Bool)
    /// The language of the sentence is fixed until its end: by the first space, by a manual
    /// switch, or because the sentence did not start at a sentence start.
    case decided
}
