// Runs PinyinEngine.lettersOfLastCharacter on the shipped dictionary and on the test dictionary,
// and prints each case with the letters that stay. Built and run by check_letters.sh in WSL.
import Foundation

/// Stands in for Shared/ChineseLanguageModel.swift, which needs the llama.cpp model code. Only
/// PinyinEngine's model readings use these two numbers, and this check calls none of them.
enum ChineseLanguageModel {
    static let readingCount = 8
    static let readingsPerEnd = 4
}

let root = CommandLine.arguments[1]
// A Windows checkout can hold the file with CRLF line ends; the app bundles it with LF.
let shipped = try String(contentsOfFile: root + "/Shared/pinyin-dictionary.txt", encoding: .utf8)
    .replacingOccurrences(of: "\r\n", with: "\n")
let test = [
    "wo\t\u{6211}\t1000", "ni\t\u{4F60}\t900", "hao\t\u{597D}\t800", "ni hao\t\u{4F60}\u{597D}\t700",
    "zhong guo\t\u{4E2D}\u{56FD}\t600", "zhong\t\u{4E2D}\t500", "guo\t\u{56FD}\t400", "xian\t\u{5148}\t300",
    "men\t\u{4EEC}\t250", "xi\t\u{897F}\t200", "an\t\u{5B89}\t100", "n\t\u{55EF}\t10", "ni\t\u{5C3C}\t5",
].joined(separator: "\n")

var failures = 0
func check(_ engine: PinyinEngine, _ name: String, _ cases: [(String, String)]) {
    for (letters, expected) in cases {
        let count = engine.lettersOfLastCharacter(in: letters)
        let kept = String(letters.dropLast(count))
        let ok = kept == expected
        if !ok { failures += 1 }
        print("\(ok ? "PASS" : "FAIL") \(name) \(letters.debugDescription) -> \(kept.debugDescription) (expected \(expected.debugDescription))")
    }
}

// The cases of Tests/WordDeleteTests.swift on the test dictionary.
check(PinyinEngine(dictionaryText: test), "test", [
    ("nihao", "ni"), ("zhongguo", "zhong"), ("xian", ""), ("xi'an", "xi"), ("xi'", ""),
    ("nihaozh", "nihao"), ("nhao", "n"), ("q", ""), ("'", ""), ("ZhongGuo", "Zhong"), ("ni", ""),
])
// Cases on the shipped dictionary, where every syllable exists.
check(PinyinEngine(dictionaryText: shipped), "shipped", [
    ("nihao", "ni"), ("zhongguo", "zhong"), ("woaini", "woai"), ("xian", ""), ("xi'an", "xi"),
    ("nihaom", "nihao"), ("nihaozh", "nihao"), ("zhon", ""), ("nh", "n"), ("nhao", "n"),
    ("shanghai", "shang"), ("fangan", "fang"), ("lvxing", "lv"), ("python", "pyt"), ("chuang", ""),
    ("zhuangzhuang", "zhuang"), ("women'", "wo"), ("wo'men", "wo"), ("a", ""), ("ninhao", "nin"),
])
print(failures == 0 ? "all passed" : "\(failures) failed")
exit(failures == 0 ? 0 : 1)
