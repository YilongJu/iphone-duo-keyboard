import Foundation

/// One word or sentence the user can pick for the letters typed so far.
struct PinyinCandidate: Equatable {
    let word: String
    /// Count of typed characters this candidate stands for. The characters after them stay in the buffer.
    let consumedLetters: Int
    /// The candidate's syllables joined with spaces, as in "ni hao". The engine learns picks by spelling.
    let spelling: String
}

/// Turns typed Pinyin letters into Simplified Chinese candidates.
///
/// The words come from `pinyin-dictionary.txt`, the most frequent words of the Pinyin lexicon
/// (scripts/pinyin-dictionary/build_dictionary.py). Each line holds a spelling, a word and the
/// word's frequency, with the most frequent word first.
///
/// The first candidate is a whole sentence: the engine cuts all typed syllables into dictionary
/// words in the most likely way, where the likelihood of a cut is the product of its words'
/// frequencies. The candidates after that are single words for the leading syllables. A pick of
/// a shorter word leaves the other letters in the buffer, and the engine converts those again.
///
/// Four more rules:
/// - Whole syllables with the start of one more syllable after them offer the words that
///   complete them, so "mingt" offers the words for "ming tian" and "ming ti".
/// - The engine remembers each pick, and a remembered word comes first for its spelling.
/// - Letters that do not form syllables count as first letters, so "nh" offers the words whose
///   syllables start with "n" and "h".
/// - An apostrophe in the letters forces a syllable break, so "xi'an" is two syllables.
final class PinyinEngine {
    private struct Entry {
        let word: String
        /// Natural logarithm of the word's share of all word uses in the dictionary.
        let logProbability: Double
    }

    /// Entries by spelling. A spelling joins its syllables with spaces, as in "ni hao".
    private var entries: [String: [Entry]] = [:]
    /// Words of two or more syllables by the first letters of their syllables, as in "nh".
    private var wordsByFirstLetters: [String: [(word: String, spelling: String)]] = [:]
    /// Words of two or more syllables by all their syllables but the last, as in "ming" for
    /// "ming tian". Each list is in file order, with the most frequent word first.
    private var wordsByLeadingSyllables: [String: [(word: String, lastSyllable: String)]] = [:]
    /// Every one-syllable entry in file order, for a syllable the user has typed only in part.
    private var singles: [(syllable: String, word: String)] = []
    private var syllables: Set<String> = []
    private let longestSyllable: Int
    /// The longest word in the dictionary, counted in syllables.
    private var longestWord: Int

    /// The C typing engine. With it, the first candidate reads all the letters as one sentence
    /// with a word-pair language model, and it repairs typing slips. Without it, this class
    /// reads the letters by its own dictionary, which needs correctly typed Pinyin.
    var decoder: PinyinTypingEngine?

    /// Words the user picked, by spelling, with the latest pick first. With the C typing engine
    /// the spelling is the typed letters ("nihao"), and without it the syllables ("ni hao").
    private(set) var learnedWords: [String: [String]]
    private let saveLearnedWords: ([String: [String]]) -> Void

    /// False turns the remembered picks off: `learn` remembers nothing, and the candidates read no
    /// remembered word (`PersonalLearningSettings.keepsOldPinyinMemory`). The stored picks stay.
    var usesLearnedWords = true

    /// The remembered picks that the candidates read: `learnedWords`, or none while
    /// `usesLearnedWords` is false.
    private var memory: [String: [String]] { usesLearnedWords ? learnedWords : [:] }

    /// The lexicon word before the typed letters, for a typing engine that reads after it
    /// (`PersonalLearningSettings.readsAfterPreviousWord`). `typingEngineNoWord`, the default,
    /// reads from the sentence start.
    var wordBefore = typingEngineNoWord

    /// A learned word counts as this likely at least. The value is above the likelihood of any
    /// two dictionary words together, which puts a learned phrase ahead of the same syllables
    /// cut into separate words.
    private static let learnedLogProbability = -1.5
    private static let learnedWordsPerSpelling = 4
    private static let learnedSpellingLimit = 3000
    /// The engine learns a phrase of this many syllables at most, so whole long sentences do not fill the store.
    static let longestLearnedPhrase = 8
    /// Places in the candidate list kept for this class's own dictionary words.
    private static let placesForDictionaryWords = 8
    /// The candidate list holds this many words at most that complete the syllable at the end
    /// of the typed letters, and this many sentences at most that end with such a word.
    private static let placesForCompletedWords = 8
    /// A sentence gets a completed word of this many syllables at most at its end.
    private static let longestCompletedWord = 4
    /// One count of syllables gives this many completed words at most at the end of a sentence.
    private static let completedWordsPerLength = 3

    /// One syllable of the typed letters, with the count of typed characters it covers.
    /// The count includes an apostrophe typed after the syllable.
    private struct Unit {
        let syllable: String
        let characters: Int
    }

    /// Reads dictionary text with one "syllables<TAB>word<TAB>frequency" entry per line.
    /// A line that does not have these three fields stops the process, because a broken
    /// dictionary would give wrong candidates without any sign.
    init(
        dictionaryText: String,
        learnedWords: [String: [String]] = [:],
        saveLearnedWords: @escaping ([String: [String]]) -> Void = { _ in }
    ) {
        self.learnedWords = learnedWords
        self.saveLearnedWords = saveLearnedWords
        var parsed: [(key: String, word: String, frequency: Double)] = []
        var total = 0.0
        for line in dictionaryText.split(separator: "\n") {
            let fields = line.split(separator: "\t")
            guard fields.count == 3, let frequency = Double(fields[2]), frequency > 0 else {
                fatalError("Bad dictionary line: \(line)")
            }
            parsed.append((String(fields[0]), String(fields[1]), frequency))
            total += frequency
        }
        var longestSyllable = 0
        var longestWord = 1
        for item in parsed {
            entries[item.key, default: []].append(
                Entry(word: item.word, logProbability: log(item.frequency / total)))
            if item.key.contains(" ") {
                longestWord = max(longestWord, item.word.count)
                let parts = item.key.split(separator: " ")
                let firstLetters = String(parts.compactMap { $0.first })
                wordsByFirstLetters[firstLetters, default: []].append((item.word, item.key))
                wordsByLeadingSyllables[parts.dropLast().joined(separator: " "), default: []]
                    .append((item.word, String(parts[parts.count - 1])))
            } else {
                singles.append((item.key, item.word))
                syllables.insert(item.key)
                longestSyllable = max(longestSyllable, item.key.count)
            }
        }
        // "n" and "ng" are spellings of a few rare sounds. Inside a longer spelling they would
        // split words in the wrong place, so they count as syllables only when typed alone.
        syllables.remove("n")
        syllables.remove("ng")
        self.longestSyllable = longestSyllable
        self.longestWord = max(longestWord, Self.longestLearnedPhrase)
    }

    private static let learnedWordsKey = "pinyinLearnedWords"

    /// Loads the dictionary from the bundle and the learned words from the keyboard's own
    /// settings store on the phone. The keyboard cannot offer Chinese without the dictionary
    /// file, so a missing file stops the process.
    /// The text of `pinyin-dictionary.txt` in the bundle. The keyboard cannot offer Chinese
    /// without it, so a missing or unreadable file stops the process.
    static func bundledDictionaryText() -> String {
        guard let url = Bundle(for: PinyinEngine.self).url(forResource: "pinyin-dictionary", withExtension: "txt")
        else {
            fatalError("pinyin-dictionary.txt is missing from the bundle")
        }
        do {
            return try String(contentsOf: url, encoding: .utf8)
        } catch {
            fatalError("pinyin-dictionary.txt is unreadable: \(error)")
        }
    }

    static func bundled() -> PinyinEngine {
        guard let url = Bundle(for: PinyinEngine.self).url(forResource: "pinyin-dictionary", withExtension: "txt")
        else {
            fatalError("pinyin-dictionary.txt is missing from the bundle")
        }
        // A phone that has not learned any word yet does not have the stored value.
        let saved = UserDefaults.standard.dictionary(forKey: learnedWordsKey) as? [String: [String]] ?? [:]
        // Builds before the typing engine stored a pick under its syllables only ("ni hao").
        // The typing engine looks a pick up under the typed letters ("nihao"), so every stored
        // pick gets that second key.
        var stored = saved
        for (spelling, words) in saved where spelling.contains(" ") {
            let letters = spelling.replacingOccurrences(of: " ", with: "")
            let known = stored[letters] ?? []
            stored[letters] = known + words.filter { !known.contains($0) }
        }
        do {
            let engine = PinyinEngine(
                dictionaryText: try String(contentsOf: url, encoding: .utf8),
                learnedWords: stored,
                saveLearnedWords: { UserDefaults.standard.set($0, forKey: learnedWordsKey) })
            engine.decoder = PinyinTypingEngine(lexicon: TypingLexicon(resource: "lexicon-pinyin", fullCheck: false))
            return engine
        } catch {
            fatalError("pinyin-dictionary.txt is unreadable: \(error)")
        }
    }

    // MARK: Syllables

    /// Splits the typed characters into whole syllables. An apostrophe forces a break.
    /// `remainder` holds the characters at the end that do not form a whole syllable yet.
    private func split(_ letters: String) -> (units: [Unit], remainder: String) {
        var units: [Unit] = []
        var rest = Substring(letters)
        while !rest.isEmpty {
            let chunkEnd = rest.firstIndex(of: "'") ?? rest.endIndex
            let chunk = Array(rest[..<chunkEnd])
            let hasApostrophe = chunkEnd < rest.endIndex
            // The chunk's longest run of whole syllables, counted from its start.
            let (chunkSyllables, end) = longestWholeSyllables(chunk)
            for (index, syllable) in chunkSyllables.enumerated() {
                let isLast = index == chunkSyllables.count - 1
                let closesChunk = isLast && end == chunk.count && hasApostrophe
                units.append(Unit(syllable: syllable, characters: syllable.count + (closesChunk ? 1 : 0)))
            }
            if end < chunk.count {
                // Letters that are not a whole syllable end the split.
                let consumed = chunkSyllables.reduce(0) { $0 + $1.count }
                return (units, String(rest.dropFirst(consumed)))
            }
            rest = hasApostrophe ? rest[rest.index(after: chunkEnd)...] : rest[chunkEnd...]
        }
        return (units, "")
    }

    /// The longest run of whole syllables from the start of `characters`, and the count of
    /// characters in the run. Where the run can be cut in more than one way, the cut takes the
    /// longest syllable first, as in "xian" and not "xi an".
    ///
    /// The function marks each position once, so its work grows with the count of characters.
    /// A search that tries every cut would take hours for 80 letters such as "anan...anz".
    private func longestWholeSyllables(_ characters: [Character]) -> (syllables: [String], end: Int) {
        func isSyllable(from start: Int, length: Int) -> Bool {
            syllables.contains(String(characters[start..<(start + length)]))
        }
        // reached[i] is true when the first i characters are whole syllables.
        var reached = [Bool](repeating: false, count: characters.count + 1)
        reached[0] = true
        var end = 0
        for position in 0..<characters.count where reached[position] {
            var length = min(longestSyllable, characters.count - position)
            while length > 0 {
                if isSyllable(from: position, length: length) {
                    reached[position + length] = true
                    end = max(end, position + length)
                }
                length -= 1
            }
        }
        // finishes[i] is true when the characters from i to `end` are whole syllables.
        var finishes = [Bool](repeating: false, count: end + 1)
        finishes[end] = true
        var position = end - 1
        while position >= 0 {
            var length = min(longestSyllable, end - position)
            while length > 0, !finishes[position] {
                finishes[position] = finishes[position + length] && isSyllable(from: position, length: length)
                length -= 1
            }
            position -= 1
        }
        var result: [String] = []
        position = 0
        while position < end {
            var length = min(longestSyllable, end - position)
            while length > 0, !(finishes[position + length] && isSyllable(from: position, length: length)) {
                length -= 1
            }
            // `reached` and `finishes` agree that a syllable starts here, so the length is above zero.
            precondition(length > 0, "The syllable marks do not agree at position \(position)")
            result.append(String(characters[position..<(position + length)]))
            position += length
        }
        return (result, end)
    }

    /// The whole syllables of the typed characters, and the characters after them.
    func segment(_ letters: String) -> (syllables: [String], remainder: String) {
        let (units, remainder) = split(letters)
        return (units.map { $0.syllable }, remainder)
    }

    /// The count of characters at the end of the typed letters that type the last Chinese
    /// character. Shift with the backspace deletes them.
    /// - Letters that are whole syllables lose the last syllable, cut as `segment` cuts them:
    ///   "nihao" loses "hao", and "xian" is one syllable.
    /// - Letters after the last whole syllable lose their longest end that is a syllable or the
    ///   start of one: "nihaozh" loses "zh", and "nhao" loses "hao". With no such end, the last
    ///   letter goes.
    /// - An apostrophe goes with the letters after it, and apostrophes at the end go with the
    ///   letters before them: "xi'an" loses "'an", and "xi'" loses all three characters.
    func lettersOfLastCharacter(in letters: String) -> Int {
        let lower = letters.lowercased()
        let trailing = lower.reversed().prefix { $0 == "'" }.count
        let body = String(lower.dropLast(trailing))
        guard !body.isEmpty else { return letters.count }
        let (units, remainder) = split(body)
        var count: Int
        if remainder.isEmpty {
            // A body without a remainder is whole syllables, and it does not end with an apostrophe.
            guard let last = units.last else {
                preconditionFailure("The letters \(body.debugDescription) split into no syllables and no remainder")
            }
            count = last.syllable.count
        } else {
            let tail = Array(remainder)
            count = 1
            for length in stride(from: min(longestSyllable, tail.count), to: 1, by: -1) {
                let end = String(tail.suffix(length))
                if syllables.contains(where: { $0.hasPrefix(end) }) {
                    count = length
                    break
                }
            }
        }
        if body.dropLast(count).hasSuffix("'") { count += 1 }
        return count + trailing
    }

    /// True when the letters are exactly one syllable, as "she".
    func isOneSyllable(_ letters: String) -> Bool {
        syllables.contains(letters)
    }

    /// True when every typed letter splits into syllables, and the letters after the last whole
    /// syllable start one more syllable, as in "mingt".
    func parsesAsPinyin(_ letters: String) -> Bool {
        let (_, remainder) = split(letters)
        if remainder.isEmpty { return !letters.isEmpty }
        return !remainder.contains("'") && syllables.contains { $0.hasPrefix(remainder) }
    }

    /// True when the letters are the first letters of the syllables of a dictionary word of two
    /// or more syllables, as "nh" for 你好.
    func readsAsFirstLetters(_ letters: String) -> Bool {
        wordsByFirstLetters[letters.replacingOccurrences(of: "'", with: "")] != nil
    }

    /// The typed letters with a mark between syllables, as in "ni'hao", for the candidate bar.
    func display(for letters: String) -> String {
        let (units, remainder) = split(letters)
        let rest = remainder.replacingOccurrences(of: "'", with: "")
        return (units.map { $0.syllable } + (rest.isEmpty ? [] : [rest])).joined(separator: "'")
    }

    // MARK: Words

    /// The words for a spelling: the learned words first, then the dictionary's words.
    private func words(for spelling: String) -> [String] {
        let learned = memory[spelling] ?? []
        let known = (entries[spelling] ?? []).map { $0.word }.filter { !learned.contains($0) }
        return learned + known
    }

    /// The most likely word for a spelling and its likelihood, or nil for an unknown spelling.
    private func topWord(for spelling: String) -> Entry? {
        let top = entries[spelling]?.first
        guard let learned = memory[spelling]?.first else { return top }
        return Entry(word: learned, logProbability: max(top?.logProbability ?? Self.learnedLogProbability, Self.learnedLogProbability))
    }

    /// The dictionary's words that start with the syllables `leading` and whose last syllable
    /// starts with `start`, with the most frequent word first. For "ming" and "t" the words
    /// are those of "ming tian", "ming ti" and so on.
    private func wordsCompleting(_ leading: ArraySlice<String>, lastSyllableStart start: String, limit: Int) -> [String] {
        var result: [String] = []
        for match in wordsByLeadingSyllables[leading.joined(separator: " ")] ?? []
        where match.lastSyllable.hasPrefix(start) {
            if result.count >= limit { break }
            result.append(match.word)
        }
        return result
    }

    /// The most likely sentence for the syllables, or nil when some syllable has no word at all.
    /// `best[i]` holds the most likely text for the first `i` syllables.
    func sentence(for syllables: [String]) -> String? {
        guard !syllables.isEmpty else { return nil }
        var best: [(text: String, logProbability: Double)?] = Array(repeating: nil, count: syllables.count + 1)
        best[0] = ("", 0)
        for end in 1...syllables.count {
            let earliestStart = max(0, end - longestWord)
            for start in earliestStart..<end {
                guard let prefix = best[start],
                    let top = topWord(for: syllables[start..<end].joined(separator: " "))
                else { continue }
                let logProbability = prefix.logProbability + top.logProbability
                if let current = best[end], current.logProbability >= logProbability { continue }
                best[end] = (prefix.text + top.word, logProbability)
            }
        }
        return best[syllables.count]?.text
    }

    /// The readings of all the letters that the Chinese language model chooses among
    /// (`ChineseLanguageModel`), or an empty list when the model has nothing to choose: without
    /// the typing engine, for letters with an apostrophe, and for fewer than two readings.
    func readingsForTheModel(of letters: String) -> [PinyinReading] {
        guard let decoder, !letters.contains("'") else { return [] }
        let readings = decoder.readings(
            for: letters, after: wordBefore, count: ChineseLanguageModel.readingCount,
            readingsPerEnd: ChineseLanguageModel.readingsPerEnd)
        return readings.count >= 2 ? readings : []
    }

    /// Candidates for the typed letters.
    ///
    /// `modelLead` is a reading of all the letters that the Chinese language model chose, with
    /// the text of the engine's first reading that it chose against. When the typing engine's
    /// first reading has that text and covers all the letters, the model's reading comes right
    /// before it. The engine's reading stays as the next candidate.
    ///
    /// Without the typing engine the order is: the most likely sentence for all syllables, the
    /// words for all syllables, words for fewer leading syllables down to single characters, and
    /// the words whose syllables start with the typed letters.
    ///
    /// With the typing engine the first candidate depends on the typed letters:
    /// - Letters that do not start with a whole syllable, as in "nh": the words whose syllables
    ///   start with these letters lead, as without the typing engine.
    /// - Letters that are whole syllables: the typing engine's sentence leads.
    /// - Whole syllables with other letters after them, as in "jintiantq" or "shoujj": the
    ///   typing engine reads all the letters, and it reads the whole syllables alone. When both
    ///   readings give the same text, the other letters did not add a character. They may be a
    ///   syllable the person has not finished, or the first letters of the next word, so the
    ///   first candidate leaves them in the buffer. When the texts differ, the reading of all
    ///   the letters leads, as for "shoujj", where the other letters are a slip.
    ///
    /// With and without the typing engine, whole syllables with the start of one more syllable
    /// after them, as in "mingt", get two more kinds of candidates:
    /// - The dictionary's words that complete all the letters, as the words for "ming tian" and
    ///   "ming ti". These words lead the list, after the remembered picks.
    /// - Sentences that end with a word that completes the last syllables, as the sentence for
    ///   "wo" with the word for "ming tian" after it for "womingt". These sentences follow the
    ///   first candidate, or the first two candidates when the other letters read as a slip.
    func candidates(
        for letters: String, limit: Int = 60, modelLead: (engineFirst: String, text: String)? = nil
    ) -> [PinyinCandidate] {
        let (units, remainder) = split(letters)
        var result: [PinyinCandidate] = []
        var seen: Set<String> = []
        func add(_ word: String, consumed: Int, spelling: String) {
            guard result.count < limit, seen.insert(word).inserted else { return }
            result.append(PinyinCandidate(word: word, consumedLetters: consumed, spelling: spelling))
        }
        func addReadings(_ readings: [PinyinReading]) {
            for reading in readings {
                add(reading.text, consumed: reading.consumedLetters, spelling: String(letters.prefix(reading.consumedLetters)))
            }
        }
        func addFirstLetterWords() {
            let firstLetters = letters.replacingOccurrences(of: "'", with: "")
            guard firstLetters.count >= 2 else { return }
            for match in wordsByFirstLetters[firstLetters] ?? [] {
                if result.count >= limit { break }
                add(match.word, consumed: letters.count, spelling: match.spelling)
            }
        }
        /// The words for letters that do not start with a whole syllable, as in "nh" or "zh".
        func addWordsForPartOfASyllable() {
            addFirstLetterWords()
            if remainder == "n" || remainder == "ng" {
                for word in words(for: remainder) { add(word, consumed: remainder.count, spelling: remainder) }
            }
            for single in singles where single.syllable.hasPrefix(remainder) {
                if result.count >= limit { break }
                add(single.word, consumed: remainder.count, spelling: single.syllable)
            }
        }
        /// The readings with the model's reading in front, when the first reading is the one that
        /// the model chose against and covers all the letters.
        func withModelLead(_ readings: [PinyinReading]) -> [PinyinReading] {
            guard let modelLead, let first = readings.first, first.consumedLetters == letters.count,
                first.text == modelLead.engineFirst
            else { return readings }
            return [PinyinReading(text: modelLead.text, consumedLetters: letters.count, score: first.score)] + readings
        }
        let parsed = units.map { $0.syllable }
        let allCharacters = units.reduce(0) { $0 + $1.characters }
        /// The sentence and the words that this class's own dictionary holds for the whole syllables.
        func addDictionaryWords() {
            if let sentence = sentence(for: parsed) {
                add(sentence, consumed: allCharacters, spelling: parsed.joined(separator: " "))
            }
            var count = units.count
            while count > 0 {
                let spelling = parsed[0..<count].joined(separator: " ")
                let consumed = units[0..<count].reduce(0) { $0 + $1.characters }
                for word in words(for: spelling) {
                    add(word, consumed: consumed, spelling: spelling)
                }
                count -= 1
            }
            addFirstLetterWords()
        }
        /// True when the letters after the whole syllables may be the start of one more syllable.
        let endsInsideASyllable = !units.isEmpty && !remainder.isEmpty && !remainder.contains("'")
        /// The words that complete all the letters. A pick is remembered under the typed letters.
        func addWordsThatCompleteAllLetters() {
            guard endsInsideASyllable else { return }
            let words = wordsCompleting(parsed[...], lastSyllableStart: remainder, limit: Self.placesForCompletedWords)
            for word in words {
                add(word, consumed: letters.count, spelling: letters)
            }
        }
        /// The sentences that end with a word that completes the last syllables. The longest
        /// completed words come first.
        func addSentencesThatEndWithACompletedWord() {
            guard endsInsideASyllable else { return }
            var places = Self.placesForCompletedWords
            var wholeSyllables = min(units.count - 1, Self.longestCompletedWord - 1)
            while wholeSyllables > 0, places > 0 {
                let start = units.count - wholeSyllables
                wholeSyllables -= 1
                let words = wordsCompleting(
                    parsed[start...], lastSyllableStart: remainder, limit: min(places, Self.completedWordsPerLength))
                if words.isEmpty { continue }
                let lettersBefore = String(letters.prefix(units[0..<start].reduce(0) { $0 + $1.characters }))
                let textBefore: String?
                if let decoder = self.decoder, !letters.contains("'") {
                    let reading = decoder.candidates(for: lettersBefore, after: wordBefore, limit: 1).first
                    textBefore = reading?.consumedLetters == lettersBefore.count ? reading?.text : nil
                } else {
                    textBefore = sentence(for: Array(parsed[0..<start]))
                }
                guard let textBefore else { continue }
                for word in words {
                    add(textBefore + word, consumed: letters.count, spelling: letters)
                    places -= 1
                }
            }
        }

        // The typing engine does not read the apostrophe that forces a syllable break, so
        // letters with an apostrophe go through this class's own reading only.
        guard let decoder, !letters.contains("'") else {
            if units.isEmpty {
                addWordsForPartOfASyllable()
            } else {
                addWordsThatCompleteAllLetters()
                if let sentence = sentence(for: parsed) {
                    add(sentence, consumed: allCharacters, spelling: parsed.joined(separator: " "))
                }
                addSentencesThatEndWithACompletedWord()
                addDictionaryWords()
            }
            return result
        }

        for word in memory[letters] ?? [] {
            add(word, consumed: letters.count, spelling: letters)
        }
        addWordsThatCompleteAllLetters()
        if units.isEmpty {
            addWordsForPartOfASyllable()
            // Letters that are neither first letters nor part of a syllable hold a slip at
            // their start, and the typing engine reads them.
            addReadings(withModelLead(decoder.candidates(for: letters, after: wordBefore, limit: limit)))
            return result
        }
        let engineLimit = max(limit - Self.placesForDictionaryWords, 1)
        var readings = decoder.candidates(for: letters, after: wordBefore, limit: engineLimit)
        /// Count of readings that stay ahead of the sentences that end with a completed word.
        var leadingReadings = 1
        if !remainder.isEmpty {
            let wholeSyllables = decoder.candidates(
                for: String(letters.prefix(allCharacters)), after: wordBefore, limit: engineLimit)
            if let all = readings.first, let part = wholeSyllables.first {
                if all.text == part.text {
                    readings = wholeSyllables
                } else {
                    // The reading that leaves the other letters in the buffer comes second.
                    readings.insert(part, at: 1)
                    leadingReadings = 2
                }
            }
        }
        let led = withModelLead(readings)
        if led.count > readings.count {
            // The engine's first reading stays ahead of the sentences that end with a completed word.
            readings = led
            leadingReadings += 1
        }
        addReadings(Array(readings.prefix(leadingReadings)))
        addSentencesThatEndWithACompletedWord()
        addReadings(Array(readings.dropFirst(leadingReadings)))
        // The last places go to this class's own dictionary words.
        addDictionaryWords()
        return result
    }

    // MARK: Sounds of characters

    /// The syllables of each character that the dictionary lists alone.
    private lazy var readings: [String: Set<String>] = {
        var result: [String: Set<String>] = [:]
        for single in singles {
            result[single.word, default: []].insert(single.syllable)
        }
        return result
    }()

    /// True when a fix of Chinese text replaces characters only by characters with the same
    /// sound. A slip in Pinyin typing gives a wrong character with the right sound, so a new
    /// character with another sound is the model's own idea, as in "\u{597D}\u{4ECE}" for
    /// "\u{597D}\u{5403}". A fix that changes the count of characters, or a character that the
    /// dictionary does not list, also gives false.
    func keepsTheSounds(from original: String, to fixed: String) -> Bool {
        let before = Array(original)
        let after = Array(fixed)
        guard before.count == after.count else { return false }
        for (old, new) in zip(before, after) where old != new {
            guard let oldReadings = readings[String(old)], let newReadings = readings[String(new)],
                !oldReadings.isDisjoint(with: newReadings)
            else { return false }
        }
        return true
    }

    // MARK: Learning

    /// Remembers that the user picked `word` for `spelling`. The word then comes first for
    /// that spelling, and the sentence search prefers the word.
    func learn(spelling: String, word: String) {
        guard usesLearnedWords else { return }
        var keys: [String] = []
        // The syllables, as in "ni hao": this class's own reading looks the pick up here.
        let syllableCount = spelling.split(separator: " ").count
        if syllableCount >= 1, syllableCount <= Self.longestLearnedPhrase, syllableCount == word.count {
            keys.append(spelling)
        }
        // The letters, as in "nihao": the candidate list with the typing engine looks the pick up here.
        let letters = spelling.replacingOccurrences(of: " ", with: "")
        if decoder != nil, !letters.isEmpty, word.count <= Self.longestLearnedPhrase, !keys.contains(letters) {
            keys.append(letters)
        }
        var changed = false
        for key in keys {
            var words = learnedWords[key] ?? []
            if words.first == word { continue }
            words.removeAll { $0 == word }
            words.insert(word, at: 0)
            if learnedWords[key] == nil, learnedWords.count >= Self.learnedSpellingLimit {
                // The store is full, so one stored spelling makes room. Dictionary order is arbitrary.
                if let dropped = learnedWords.keys.first { learnedWords[dropped] = nil }
            }
            learnedWords[key] = Array(words.prefix(Self.learnedWordsPerSpelling))
            changed = true
        }
        if changed { saveLearnedWords(learnedWords) }
    }
}
