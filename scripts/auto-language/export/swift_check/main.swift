// Checks Shared/AutoLanguage.swift on Linux: the decoder reads the shipped model files, and the
// ratios match the vectors of export_letter_model.py. Run check_swift.sh in WSL.
import Foundation

/// The real class lives in the app. AutoLanguageDetector.bundled() names it to find its bundle.
final class KeyboardTextController {}

let root = CommandLine.arguments[1]
func load(_ name: String) throws -> LetterModel {
    try LetterModel(data: Data(contentsOf: URL(fileURLWithPath: "\(root)/Shared/\(name).bin")))
}
let detector = AutoLanguageDetector(english: try load("auto-language-english"), pinyin: try load("auto-language-pinyin"))
let text = try String(contentsOfFile: "\(root)/Tests/auto-language-vectors.tsv", encoding: .utf8)
var checked = 0
var worst = 0.0
for line in text.split(separator: "\n") where !line.hasPrefix("#") {
    let fields = line.split(separator: "\t", omittingEmptySubsequences: false)
    precondition(fields.count == 2, "bad line \(line)")
    guard let expected = Double(fields[1]), let ratio = detector.logRatio(String(fields[0])) else {
        fatalError("no ratio for \(fields[0])")
    }
    worst = max(worst, abs(ratio - expected))
    checked += 1
}
print("checked \(checked) vectors, largest difference \(worst)")
precondition(checked == 315 && worst < 1e-6, "the Swift model differs from the benchmark")
print("show threshold \(AutoLanguageDetector.showThreshold)")
for (stream, previous) in [("nihao ", false), ("he ", false), ("he ", true), ("you ", true), ("wo ", false)] {
    let odds = detector.logOdds(stream, previousWasChinese: previous)!
    print("\(stream.debugDescription) previous Chinese \(previous): odds \(odds), commits \(detector.commitsChinese(stream, previousWasChinese: previous))")
}
do {
    _ = try LetterModel(data: Data("nope".utf8))
    fatalError("a file that is not a model loaded")
} catch LetterModel.ReadError.notAModel {
    print("a file that is not a model is refused")
}
precondition(!detector.showsEnglish("th", previousWasChinese: true), "th is not clearly English yet")
precondition(detector.showsEnglish("tha", previousWasChinese: true), "tha is clearly English")
precondition(!detector.showsEnglish("t", previousWasChinese: true), "one letter never switches")
precondition(!detector.showsEnglish("nihao", previousWasChinese: true), "nihao stays Pinyin")
print("showsEnglish: th false, tha true, t false, nihao false")
print("startsSentence: \(AutoLanguageDetector.startsSentence(after: "Hi. ")) \(AutoLanguageDetector.startsSentence(after: "hello "))")
