// Runs the Swift wrapper of the personal table (Shared/TypingEngine.swift) against the C engine in
// WSL, with the same steps as PersonalTableTests in Tests/TypingEngineTests.swift. XCTest of the
// app runs on CI only, so this checks that the wrapper compiles and gives the same answers.
import Foundation

var failures = 0
func expect(_ passed: Bool, _ name: String, _ detail: @autoclosure () -> String = "") {
    print("\(passed ? "PASS" : "FAIL")  \(name)\(passed ? "" : ": \(detail())")")
    if !passed { failures += 1 }
}

let pinyinLexicon = TypingLexicon(resource: "lexicon-pinyin", fullCheck: false)
let englishLexicon = TypingLexicon(resource: "lexicon-english", fullCheck: false)
let wo = "\u{6211}", shi = "\u{662F}", xue = "\u{5B66}", xuesheng = "\u{5B66}\u{751F}"
let li = "\u{79BB}", sheng = "\u{751F}", shengProvince = "\u{7701}"

do {
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let nihao = engine.wordNumber(spelling: "nihao", text: "\u{4F60}\u{597D}")
    expect(nihao != nil && engine.wordLogProbability(nihao!) != nil, "Pinyin word number")
    expect(engine.wordNumber(spelling: "nihao", text: "\u{518D}\u{89C1}") == nil, "wrong text gives no number")
    expect(engine.wordLogProbability(typingEngineNoWord) == nil, "no word has no log probability")
    let word = engine.candidates(for: "nihao", limit: 10).dropFirst().first { $0.consumedLetters == 5 }!
    expect(engine.wordLogProbability(engine.wordNumber(spelling: "nihao", text: word.text)!) == word.score,
           "candidate score is the own log probability")

    let english = EnglishTypingEngine(lexicon: englishLexicon)
    let the = english.wordNumber(word: "the", text: "the")
    expect(the != nil && english.wordNumber(word: "the", text: nil) == the, "English word number")
    expect(english.wordNumber(word: "qqqqz", text: nil) == nil, "unknown English word")
}

do {
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let words = engine.segment(letters: "woshixuesheng", text: wo + shi + xuesheng)
    expect(words?.map(\.end) == [2, 5, 13], "segment ends", "\(String(describing: words))")
    expect(words?.map(\.number) == [engine.wordNumber(spelling: "wo", text: wo)!,
                                    engine.wordNumber(spelling: "shi", text: shi)!,
                                    engine.wordNumber(spelling: "xuesheng", text: xuesheng)!], "segment numbers")
    expect(engine.segment(letters: "nihao", text: "\u{518D}\u{89C1}") == nil, "segment mismatch")
}

do {
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let after = engine.wordNumber(spelling: "xue", text: xue)!
    expect(engine.candidates(for: "sheng", limit: 1).first?.text == shengProvince, "sheng alone")
    expect(engine.candidates(for: "sheng", after: after, limit: 1).first?.text == sheng, "sheng after xue")
    let readings = engine.readings(for: "sheng", after: after, count: 8, readingsPerEnd: 4)
    expect(readings.first?.text == sheng && readings.first?.score == engine.candidates(for: "sheng", after: after, limit: 1).first?.score,
           "readings after agree")
    let plain = engine.candidates(for: "woshixuesheng", limit: 5)
    let noWord = engine.candidates(for: "woshixuesheng", after: typingEngineNoWord, limit: 5)
    expect(plain.map(\.text) == noWord.map(\.text) && plain.map(\.score) == noWord.map(\.score), "no word before")
}

do {
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let before = engine.candidates(for: "shi", limit: 10)
    let target = before[5]
    let gap = before[0].score - target.score
    let number = engine.wordNumber(spelling: "shi", text: target.text)!
    engine.setPersonalTable(PersonalTable(words: [number: gap + 1], pairs: [:], mode: .additive, predictionWeight: 1))
    let first = engine.readings(for: "shi", count: 8, readingsPerEnd: 4).first
    expect(first?.text == target.text && abs((first?.personal ?? 0) - (gap + 1)) < 1e-4, "additive value lifts a word",
           "\(String(describing: first))")
    engine.setPersonalTable(nil)
    expect(engine.candidates(for: "shi", limit: 10).map(\.text) == before.map(\.text), "table off restores the order")
}

do {
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let after = engine.wordNumber(spelling: "xue", text: xue)!
    let other = engine.wordNumber(spelling: "dian", text: "\u{7535}")!
    let word = engine.wordNumber(spelling: "li", text: li)!
    let alone = engine.candidates(for: "li", limit: 1).first!.text
    let afterOther = engine.candidates(for: "li", after: other, limit: 1).first!.text
    engine.setPersonalTable(PersonalTable(words: [word: 0], pairs: [PersonalTable.Pair(previous: after, word: word): 8],
                                          mode: .additive, predictionWeight: 1))
    let raised = engine.candidates(for: "li", after: after, limit: 1).first
    expect(raised?.text == li && raised?.personal == 8, "pair after its previous word", "\(String(describing: raised))")
    expect(engine.candidates(for: "li", limit: 1).first?.text == alone
           && engine.candidates(for: "li", after: other, limit: 1).first?.text == afterOther, "pair nowhere else")
}

do {
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let first = engine.wordNumber(spelling: "wo", text: wo)!
    let second = engine.wordNumber(spelling: "shi", text: shi)!
    engine.setPersonalTable(PersonalTable(words: [first: 1.25, second: 0.5],
                                          pairs: [PersonalTable.Pair(previous: first, word: second): 2],
                                          mode: .additive, predictionWeight: 1))
    let reading = engine.readings(for: "woshi", count: 8, readingsPerEnd: 4).first
    expect(reading?.text == wo + shi && reading?.personal == 3.75, "personal part", "\(String(describing: reading))")
}

do {
    let engine = PinyinTypingEngine(lexicon: pinyinLexicon)
    let before = engine.candidates(for: "shi", limit: 12)
    let target = before[10]
    let number = engine.wordNumber(spelling: "shi", text: target.text)!
    engine.setPersonalTable(PersonalTable(words: [number: log(0.5)], pairs: [:], mode: .interpolate(lambda: 0.5, beta: 0),
                                          predictionWeight: 1))
    expect(engine.candidates(for: "shi", limit: 1).first?.text == target.text, "interpolate lifts a word")
    engine.setPersonalTable(PersonalTable(words: [number: -40], pairs: [:], mode: .interpolate(lambda: 0.5, beta: 0),
                                          predictionWeight: 1))
    expect(engine.candidates(for: "shi", limit: 12).map(\.score) == before.map(\.score), "interpolate never lowers")
}

do {
    let engine = EnglishTypingEngine(lexicon: englishLexicon)
    expect(engine.reading(previousWord: "", typed: "hwo") == "who", "hwo without table")
    expect(engine.reading(previousWord: "", typed: "ane") == "and", "ane without table")
    let how = engine.wordNumber(word: "how", text: "how")!
    let ane = engine.wordNumber(word: "ane", text: "ane")!
    engine.setPersonalTable(PersonalTable(words: [how: 1, ane: 3], pairs: [:], mode: .additive, predictionWeight: 1))
    expect(engine.reading(previousWord: "", typed: "hwo") == "how", "hwo with table")
    expect(engine.readings(previousWord: "", typed: "hwo", limit: 8)?.first { $0.chosen }?.personal == 1, "chosen personal")
    expect(engine.reading(previousWord: "", typed: "ane") == "ane", "ane protected")
    expect(engine.readings(previousWord: "", typed: "ane", limit: 8)?.first { $0.asTyped }?.personal == 3, "typed personal")
}

do {
    let engine = EnglishTypingEngine(lexicon: englishLexicon)
    let before = engine.predictedWords(previousWord: "", typed: "to", limit: 20)
    let tomorrow = engine.wordNumber(word: "tomorrow", text: "tomorrow")!
    engine.setPersonalTable(PersonalTable(words: [tomorrow: 5], pairs: [:], mode: .additive, predictionWeight: 1))
    expect(before.first != "tomorrow" && engine.predictedWords(previousWord: "", typed: "to", limit: 20).first == "tomorrow",
           "prediction follows the table")
    engine.setPersonalTable(PersonalTable(words: [tomorrow: 5], pairs: [:], mode: .additive, predictionWeight: 0))
    expect(engine.predictedWords(previousWord: "", typed: "to", limit: 20) == before, "prediction weight 0")
}

// testAnEmptyOrAbsentTableLeavesEveryResultUnchanged
func fingerprint(_ readings: [PinyinReading]) -> [String] {
    readings.map { "\($0.text) \($0.consumedLetters) \($0.score.bitPattern) \($0.personal.bitPattern)" }
}

do {
    let plainPinyin = PinyinTypingEngine(lexicon: pinyinLexicon)
    let after = plainPinyin.wordNumber(spelling: "xue", text: xue)!
    let letters = ["shi", "woshixuesheng", "nihaoma", "zhongguorenminjiefangjun", "dianhus", "xainzai", "sheng"]
    let modes: [PersonalTable.Mode] = [.additive, .interpolate(lambda: 0.3, beta: 0.5)]
    var same = true
    var compared = 0
    for mode in modes {
        let withEmpty = PinyinTypingEngine(lexicon: pinyinLexicon)
        withEmpty.setPersonalTable(PersonalTable(words: [:], pairs: [:], mode: mode, predictionWeight: 1))
        let thenNone = PinyinTypingEngine(lexicon: pinyinLexicon)
        thenNone.setPersonalTable(PersonalTable(words: [:], pairs: [:], mode: mode, predictionWeight: 1))
        thenNone.setPersonalTable(nil)
        for engine in [withEmpty, thenNone] {
            for typed in letters {
                for previous in [typingEngineNoWord, after] {
                    same = same && fingerprint(engine.candidates(for: typed, after: previous, limit: 20))
                        == fingerprint(plainPinyin.candidates(for: typed, after: previous, limit: 20))
                    same = same && fingerprint(engine.readings(for: typed, after: previous, count: 8, readingsPerEnd: 4))
                        == fingerprint(plainPinyin.readings(for: typed, after: previous, count: 8, readingsPerEnd: 4))
                    compared += 2
                }
            }
        }
    }
    let plainEnglish = EnglishTypingEngine(lexicon: englishLexicon)
    for mode in modes {
        let withEmpty = EnglishTypingEngine(lexicon: englishLexicon)
        withEmpty.setPersonalTable(PersonalTable(words: [:], pairs: [:], mode: mode, predictionWeight: 1))
        for typed in ["teh", "hwo", "ane", "thequick", "hellom", "don;t", "of teh"] {
            same = same && withEmpty.reading(previousWord: "", typed: typed) == plainEnglish.reading(previousWord: "", typed: typed)
            same = same && withEmpty.readings(previousWord: "the", typed: typed, limit: 8)
                == plainEnglish.readings(previousWord: "the", typed: typed, limit: 8)
            compared += 2
        }
        same = same && withEmpty.predictedWords(previousWord: "thank", typed: "y", limit: 20)
            == plainEnglish.predictedWords(previousWord: "thank", typed: "y", limit: 20)
        compared += 1
    }
    expect(same, "empty or absent table leaves every result unchanged (\(compared) comparisons)")
}

// testSettingTheSupplementTakesThePersonalTableOff
do {
    let supplement = TypingLexicon(resource: "supplement-ai-software", fullCheck: false)
    let plain = EnglishTypingEngine(lexicon: englishLexicon, supplement: supplement)
    let engine = EnglishTypingEngine(lexicon: englishLexicon, supplement: supplement)
    let how = engine.wordNumber(word: "how", text: "how")!
    let table = PersonalTable(words: [how: 1], pairs: [:], mode: .additive, predictionWeight: 1)
    engine.setPersonalTable(table)
    expect(engine.personalTable === table && engine.reading(previousWord: "", typed: "hwo") == "how",
           "table on with a supplement")
    engine.setSupplement(supplement)
    expect(engine.personalTable == nil && engine.reading(previousWord: "", typed: "hwo") == "who"
           && engine.readings(previousWord: "", typed: "hwo", limit: 8) == plain.readings(previousWord: "", typed: "hwo", limit: 8),
           "the same supplement again takes the table off")
    engine.setPersonalTable(table)
    engine.setSupplement(nil)
    let noSupplement = EnglishTypingEngine(lexicon: englishLexicon)
    expect(engine.personalTable == nil
           && engine.readings(previousWord: "", typed: "hwo", limit: 8) == noSupplement.readings(previousWord: "", typed: "hwo", limit: 8),
           "no supplement takes the table off")
    engine.setPersonalTable(table)
    expect(engine.reading(previousWord: "", typed: "hwo") == "how", "the caller sets the table again")
}

print("\(failures) failed")
exit(Int32(failures))
