import Foundation

/// Cuts text into the token ids of the Chinese language model, Wenzhong2.0-GPT2-110M.
///
/// The model reads one id per character of its BERT vocabulary, `wenzhong2-vocab.txt`: the id of
/// an entry is its line number, counted from 0. The cut is the cut of the benchmark, the adapter
/// "bert-chars" of scripts/zh-lm/bench/bench_common.py:
/// - The text goes one Unicode code point at a time. A character of two code points, such as a
///   letter with a combining mark, gives two ids.
/// - A code point that Python's `str.isspace()` counts as white space gives no id.
/// - A code point that is a line of the vocabulary gives the id of that line. Any other code point
///   gives the id of "[UNK]", 100. The vocabulary has no capital Latin letters, so a capital
///   letter gives "[UNK]" too, as in the benchmark.
struct ChineseTokenizer {
    /// The code points of Python 3.11's `str.isspace()`. The benchmark ran on Python, and Swift's
    /// own list of white space leaves out U+001C to U+001F, so the list is written out here.
    static let whiteSpace: Set<UInt32> = [
        0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x1C, 0x1D, 0x1E, 0x1F, 0x20, 0x85, 0xA0, 0x1680,
        0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200A,
        0x2028, 0x2029, 0x202F, 0x205F, 0x3000,
    ]

    /// The id of each vocabulary line that is one code point.
    private let idOfScalar: [UInt32: Int32]
    let unknown: Int32
    /// The text of each line of the vocabulary, at the place of its id.
    let entries: [String]
    /// The count of lines of the vocabulary, which is the vocabulary of the model.
    let vocabularySize: Int

    /// Reads vocabulary text with one entry per line. A vocabulary without "[UNK]" stops the
    /// process, because every character outside the vocabulary needs that id.
    init(vocabularyText: String) {
        var ids: [UInt32: Int32] = [:]
        var unknown: Int32?
        let lines = vocabularyText.split(separator: "\n", omittingEmptySubsequences: false)
        for (index, line) in lines.enumerated() {
            if line == "[UNK]" { unknown = Int32(index) }
            let scalars = line.unicodeScalars
            // A later line with the same text takes the place of an earlier one, as in the
            // dictionary of the benchmark. The vocabulary of the bundle has no such line.
            if scalars.count == 1, let scalar = scalars.first { ids[scalar.value] = Int32(index) }
        }
        guard let unknown else { fatalError("The vocabulary of the Chinese model has no [UNK] line") }
        self.idOfScalar = ids
        self.unknown = unknown
        self.entries = lines.map(String.init)
        self.vocabularySize = lines.count
    }

    /// The vocabulary of the bundle. The keyboard cannot score Chinese without it, so a missing
    /// file stops the process.
    static func bundled() -> ChineseTokenizer {
        guard let url = Bundle(for: ChineseLanguageModel.self).url(forResource: "wenzhong2-vocab", withExtension: "txt")
        else {
            fatalError("wenzhong2-vocab.txt is missing from the bundle")
        }
        do {
            return ChineseTokenizer(vocabularyText: try String(contentsOf: url, encoding: .utf8))
        } catch {
            fatalError("wenzhong2-vocab.txt is unreadable: \(error)")
        }
    }

    /// The ids of `text`, one per code point that is not white space.
    func ids(of text: String) -> [Int32] {
        var result: [Int32] = []
        result.reserveCapacity(text.unicodeScalars.count)
        for scalar in text.unicodeScalars where !Self.whiteSpace.contains(scalar.value) {
            result.append(idOfScalar[scalar.value] ?? unknown)
        }
        return result
    }
}
