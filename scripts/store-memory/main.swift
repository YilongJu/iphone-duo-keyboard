import Foundation
#if canImport(Glibc)
import Glibc
#endif

// Measures the memory of one full personal store (Shared/PersonalWords.swift) and its table
// builder (Shared/PersonalLearning.swift) at several capacities. For each capacity the program
// learns random units from a vocabulary ten times the capacity, so the store reaches its word
// capacity and its pair capacity (twice the word capacity). It prints the growth of the resident
// memory (/proc/self/statm) over the empty process, and the entry counts.
//     ./probe LANGUAGE CAPACITY      LANGUAGE is zh or en

func residentBytes() -> Int {
    let text = try! String(contentsOfFile: "/proc/self/statm", encoding: .utf8)
    let fields = text.split(separator: " ")
    return Int(fields[1])! * Int(sysconf(Int32(_SC_PAGESIZE)))
}

let arguments = CommandLine.arguments
precondition(arguments.count == 3, "usage: probe zh|en CAPACITY")
let chinese = arguments[1] == "zh"
precondition(chinese || arguments[1] == "en", "language must be zh or en")
let capacity = Int(arguments[2])!

// Real-looking keys: Chinese words of 2 characters with 6 to 12 letters, English words of 4 to 12 letters.
let syllables = ["zhong", "guo", "ni", "hao", "wo", "men", "shi", "jie", "xiang", "dian", "nao", "shang", "xue", "sheng", "huo"]
let hanzi = Array("的一是不了人我在有他这中大来上国个到说们为子和你地出道也时年得就那要下以生会自着去之过家学对可她里后小么心多天而能好都然没日于起还发成事只作当想看文无开手十用主行方又如前所本见经头面公同三已老从动两长")
let letters = Array("abcdefghijklmnopqrstuvwxyz")
var generator = SystemRandomNumberGenerator()

func key(_ index: Int) -> PersonalWordKey {
    var seed = UInt64(index) &* 0x9E3779B97F4A7C15
    func next() -> Int { seed = seed &* 6364136223846793005 &+ 1442695040888963407; return Int(seed >> 33) }
    if chinese {
        let spelling = syllables[next() % syllables.count] + syllables[next() % syllables.count]
        let text = String([hanzi[next() % hanzi.count], hanzi[next() % hanzi.count]]) + String(index)
        return .chinese(letters: spelling + String(index), text: text)
    }
    let length = 4 + next() % 9
    return .english(String((0..<length).map { _ in letters[next() % letters.count] }) + String(index))
}

let before = residentBytes()
let settings = PersonalWordsSettings(
    mode: .mdi, gamma: 1, mu: 1000, kappa: 1, gammaPair: 1, kappaPair: 1, lambda: 0.1, beta: 0.5,
    halfLife: 2000, minUses: 1, cap: 2, capacity: capacity, pickIncrement: 1, defaultIncrement: 0.5,
    typedIncrement: 1, correctedIncrement: 0.5)
let store = PersonalWords(settings: settings)
let builder = PersonalTableBuilder(
    store: store, rules: PersonalTableRules(minChars: 1, shortScale: 1, shortFixedFull: false, minFixes: 0, rebuildEvery: 200),
    // Each text ends with its vocabulary index, which is a unique word number.
    numberOf: { UInt32(String($0.text.drop { !$0.isASCII || !$0.isNumber }))! }, backgroundLogProbability: { _ in -10 })
let vocabulary = 10 * capacity
var previous: PersonalWordKey? = nil
for _ in 0..<(8 * capacity) {
    let words = (0..<Int.random(in: 1...3, using: &generator)).map { _ in key(Int.random(in: 0..<vocabulary, using: &generator)) }
    builder.learn(words, previous: previous, increments: words.map { _ in 1 }, fixed: words.map { _ in true })
    previous = words.last
}
let after = residentBytes()
print("\(arguments[1]) capacity \(capacity): words \(store.wordEntryCount), pairs \(store.pairEntryCount), " +
      "table words \(builder.wordValues.count), table pairs \(builder.pairValues.count), " +
      String(format: "memory %.1f MB", Double(after - before) / 1_048_576))
