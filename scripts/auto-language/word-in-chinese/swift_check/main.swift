// Checks the word rule of Shared/AutoLanguage.swift and the Pinyin checks of
// Shared/PinyinEngine.swift on Linux, with the shipped model files and dictionary.
// Run check_swift.sh in WSL.
import Foundation

/// The real classes live in the app. The shared files name them.
final class KeyboardTextController {}
enum ChineseLanguageModel {
    static let readingCount = 8
    static let readingsPerEnd = 2
}
/// The C typing engine does not build here. The check makes the engine without it, so these
/// stand-ins only let PinyinEngine.swift compile, and the check never calls them.
struct PinyinReading {
    let text: String
    let consumedLetters: Int
    let score: Float
}
final class TypingLexicon {
    init(resource: String, fullCheck: Bool) { fatalError("not used by the check") }
}
final class PinyinTypingEngine {
    init(lexicon: TypingLexicon) { fatalError("not used by the check") }
    func candidates(for letters: String, limit: Int) -> [PinyinReading] { fatalError("not used by the check") }
    func readings(for letters: String, count: Int, readingsPerEnd: Int) -> [PinyinReading] { fatalError("not used by the check") }
}

let root = CommandLine.arguments[1]
func load(_ name: String) throws -> LetterModel {
    try LetterModel(data: Data(contentsOf: URL(fileURLWithPath: "\(root)/Shared/\(name).bin")))
}
let detector = AutoLanguageDetector(english: try load("auto-language-english"), pinyin: try load("auto-language-pinyin"))
// The Windows checkout ends its lines with CR LF, and Swift reads CR LF as one character.
let dictionary = try String(contentsOfFile: "\(root)/Shared/pinyin-dictionary.txt", encoding: .utf8)
let engine = PinyinEngine(dictionaryText: dictionary.replacingOccurrences(of: "\r\n", with: "\n"))
func english(_ word: String) -> Bool {
    detector.wordIsEnglish(
        word, isOneSyllable: engine.isOneSyllable(word), parsesAsPinyin: engine.parsesAsPinyin(word),
        readsAsFirstLetters: engine.readsAsFirstLetters(word))
}
var failures = 0
for word in ["python", "iphone", "github", "deadline", "meeting", "email", "app", "bug", "ok", "excel"] where !english(word) {
    print("FAIL: \(word) should be English")
    failures += 1
}
for word in ["she", "can", "you", "men", "de", "nihao", "women", "zhongguo", "xian", "nh", "zg", "shehui", "e", "o"] where english(word) {
    print("FAIL: \(word) should stay Chinese")
    failures += 1
}
precondition(failures == 0, "\(failures) words were judged wrong")
print("word rule: all checks passed")
