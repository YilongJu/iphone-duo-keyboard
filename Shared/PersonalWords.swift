import Foundation

// The personal store of docs/personal-word-counts-design.md, section "Personal store": decayed
// counts of the words and word pairs that the person commits, and the personal value of each.
// scripts/personal-words/store/store.py is a Python copy with the same math for the benchmark.
// Tests/personal-words-vectors.tsv holds the numbers of store.py, and
// Tests/PersonalWordsTests.swift checks this file against them.

/// The settings of the personal store. Every default value is a placeholder: the benchmark in
/// scripts/personal-words sets the real values.
struct PersonalWordsSettings: Equatable {
    /// How a decayed count becomes a personal value.
    enum Mode: String, Equatable {
        /// `gamma * ln(1 + d / (mu * P_bg(w)))`, added to the log probability of the word.
        case mdi
        /// `gamma * ln(1 + d / kappa)`, added to the log probability of the word.
        case count
        /// The person's log probability: `ln(d / D)` for a word, `ln(dp / d_previous)` for a pair.
        case interpolate
    }

    var mode: Mode = .mdi            // placeholder
    var gamma: Double = 1            // placeholder
    var mu: Double = 100             // placeholder
    var kappa: Double = 1            // placeholder
    var gammaPair: Double = 1        // placeholder
    var kappaPair: Double = 1        // placeholder
    /// Used by the engine in mode interpolate. The store keeps the value for the engine.
    var lambda: Double = 0.1         // placeholder
    /// Used by the engine in mode interpolate. The store keeps the value for the engine.
    var beta: Double = 0.5           // placeholder
    /// Counted words after which a use loses half its weight. 0 means no decay.
    var halfLife: Double = 2000      // placeholder
    /// An entry has no value while its use count is below this number.
    var minUses: Int = 2             // placeholder
    /// The largest personal value.
    var cap: Double = 5              // placeholder
    /// Word entries kept. The store keeps twice as many pair entries.
    var capacity: Int = 20000        // placeholder
    var pickIncrement: Double = 1    // placeholder
    var defaultIncrement: Double = 0.5   // placeholder
    var typedIncrement: Double = 1   // placeholder
    var correctedIncrement: Double = 0.5 // placeholder

    /// Stops the program on a setting that the math cannot use.
    func validate() {
        precondition(gamma.isFinite && gamma >= 0, "gamma must be finite and at least 0")
        precondition(mu.isFinite && mu > 0, "mu must be finite and above 0")
        precondition(kappa.isFinite && kappa > 0, "kappa must be finite and above 0")
        precondition(gammaPair.isFinite && gammaPair >= 0, "gammaPair must be finite and at least 0")
        precondition(kappaPair.isFinite && kappaPair > 0, "kappaPair must be finite and above 0")
        precondition(lambda >= 0 && lambda <= 1, "lambda must be from 0 to 1")
        precondition(beta >= 0 && beta <= 1, "beta must be from 0 to 1")
        precondition(halfLife.isFinite && halfLife >= 0, "halfLife must be finite and at least 0")
        precondition(minUses >= 0, "minUses must be at least 0")
        precondition(!cap.isNaN, "cap must be a number")
        precondition(capacity >= 1, "capacity must be at least 1")
        for (name, increment) in [("pickIncrement", pickIncrement), ("defaultIncrement", defaultIncrement),
                                  ("typedIncrement", typedIncrement), ("correctedIncrement", correctedIncrement)] {
            precondition(increment.isFinite && increment > 0, "\(name) must be finite and above 0")
        }
    }
}

/// The key of a word entry. Chinese words go by the letters of the spelling and the text, as
/// ("nihao", "你好"). English words go by the lower-case text.
struct PersonalWordKey: Hashable, CustomStringConvertible {
    enum Language: String, CaseIterable {
        case chinese = "zh"
        case english = "en"

        var index: Int { self == .chinese ? 0 : 1 }
    }

    /// Separates the fields of a serialized word key.
    static let fieldSeparator: Character = "\u{1F}"
    /// Separates the two word keys of a serialized pair key.
    static let pairSeparator: Character = "\u{1E}"

    let language: Language
    /// The letters of the spelling for a Chinese word, empty for an English word.
    let letters: String
    let text: String

    private init(language: Language, letters: String, text: String) {
        for field in [letters, text] {
            precondition(!field.contains(Self.fieldSeparator) && !field.contains(Self.pairSeparator),
                         "a personal word key cannot hold the characters U+001E or U+001F")
        }
        precondition(!text.isEmpty, "a personal word key needs a text")
        precondition(language == .english || !letters.isEmpty, "a Chinese personal word key needs letters")
        self.language = language
        self.letters = letters
        self.text = text
    }

    static func chinese(letters: String, text: String) -> PersonalWordKey {
        PersonalWordKey(language: .chinese, letters: letters, text: text)
    }

    static func english(_ text: String) -> PersonalWordKey {
        PersonalWordKey(language: .english, letters: "", text: text.lowercased())
    }

    /// The form in the file and the order of ties: "zh", letters and text, or "en" and text,
    /// joined by U+001F.
    var serialized: String {
        switch language {
        case .chinese: return "zh\u{1F}\(letters)\u{1F}\(text)"
        case .english: return "en\u{1F}\(text)"
        }
    }

    /// Nil for a text that `serialized` cannot give.
    init?(serialized: String) {
        let fields = serialized.split(separator: Self.fieldSeparator, omittingEmptySubsequences: false).map(String.init)
        if fields.count == 3, fields[0] == "zh", !fields[1].isEmpty, !fields[2].isEmpty,
           !fields[1].contains(Self.pairSeparator), !fields[2].contains(Self.pairSeparator) {
            self.init(language: .chinese, letters: fields[1], text: fields[2])
        } else if fields.count == 2, fields[0] == "en", !fields[1].isEmpty,
                  !fields[1].contains(Self.pairSeparator), fields[1].lowercased() == fields[1] {
            self.init(language: .english, letters: "", text: fields[1])
        } else {
            return nil
        }
    }

    var description: String {
        language == .chinese ? "zh:\(letters):\(text)" : "en:\(text)"
    }

    static func serializedPair(_ previous: PersonalWordKey, _ word: PersonalWordKey) -> String {
        "\(previous.serialized)\u{1E}\(word.serialized)"
    }
}

enum PersonalWordsError: Error, CustomStringConvertible, Equatable {
    case brokenFile(path: String, reason: String)

    var description: String {
        switch self {
        case let .brokenFile(path, reason): return "The personal store file \(path) is broken: \(reason)"
        }
    }
}

/// The personal store: one entry per word and one per word pair, each with a decayed count `d`,
/// the tick `t` of its last update and its use count `n`.
final class PersonalWords {
    /// A commit whose count has not reached the store yet.
    struct PendingCommit: Equatable {
        let words: [PersonalWordKey]
        let previous: PersonalWordKey?
        let increment: Double
    }

    struct EntryState: Equatable {
        /// The count decayed to the current tick.
        let decayedCount: Double
        let uses: Int
    }

    static let fileVersion = 1

    let settings: PersonalWordsSettings
    /// The file that `save()` writes. Nil for a store that lives only in memory.
    let fileURL: URL?
    /// Rises by 1 for each counted word.
    private(set) var tick = 0
    private(set) var pending: PendingCommit?

    private var words = Table()
    private var pairs = Table()
    /// Per language (`Language.index`): the total decayed count of the word entries.
    private var masses = [Mass(), Mass()]
    private var nextStamp: UInt64 = 0

    /// An empty store that lives only in memory.
    init(settings: PersonalWordsSettings) {
        settings.validate()
        self.settings = settings
        self.fileURL = nil
    }

    /// The store in `fileURL`. A missing file gives an empty store. A file that cannot be read
    /// or that breaks a rule of the format throws `PersonalWordsError.brokenFile`.
    init(settings: PersonalWordsSettings, fileURL: URL) throws {
        settings.validate()
        self.settings = settings
        self.fileURL = fileURL
        guard FileManager.default.fileExists(atPath: fileURL.path) else { return }
        try load(from: fileURL)
    }

    // MARK: Counting

    /// Records a commit as pending. `words` are the lexicon words of the commit in order;
    /// `previous` is the word before the first of them, or nil at a start. Settle or cancel the
    /// pending commit first.
    func commit(_ words: [PersonalWordKey], previous: PersonalWordKey?, increment: Double) {
        precondition(pending == nil, "settle or cancel the pending commit before the next commit")
        precondition(!words.isEmpty, "a commit needs at least one word")
        precondition(increment.isFinite && increment > 0, "an increment must be finite and above 0")
        pending = PendingCommit(words: words, previous: previous, increment: increment)
    }

    /// Drops the pending commit and returns it. Nil when no commit is pending.
    @discardableResult
    func cancel() -> PendingCommit? {
        defer { pending = nil }
        return pending
    }

    /// A take-back of an English correction: drops the pending correction and records the typed
    /// word as a pending commit with `pickIncrement`.
    func takeBack(typed: PersonalWordKey, previous: PersonalWordKey?) {
        cancel()
        commit([typed], previous: previous, increment: settings.pickIncrement)
    }

    /// Moves the pending commit into the counts. Each word records its entry and its pair with
    /// the word before, then the store drops entries above the capacity, then the tick rises.
    func settle() {
        guard let commit = pending else { return }
        pending = nil
        let halfLife = settings.halfLife
        var previous = commit.previous
        for word in commit.words {
            let key = word.serialized
            let language = word.language.index
            if words.entries[key] == nil { masses[language].entries += 1 }
            nextStamp += 1
            words.record(key, increment: commit.increment, tick: tick, stamp: nextStamp, halfLife: halfLife)
            masses[language].value = Self.decay(masses[language].value, from: masses[language].tick, to: tick,
                                                halfLife: halfLife) + commit.increment
            masses[language].tick = tick
            if let previous {
                nextStamp += 1
                pairs.record(PersonalWordKey.serializedPair(previous, word), increment: commit.increment, tick: tick,
                             stamp: nextStamp, halfLife: halfLife)
            }
            dropEntriesAboveCapacity()
            tick += 1
            previous = word
        }
    }

    private func dropEntriesAboveCapacity() {
        let halfLife = settings.halfLife
        while words.entries.count > settings.capacity {
            let (key, decayedCount) = words.removeLowest(now: tick, halfLife: halfLife)
            let language = key.hasPrefix("zh\u{1F}") ? 0 : 1
            masses[language].value = Self.decay(masses[language].value, from: masses[language].tick, to: tick,
                                                halfLife: halfLife) - decayedCount
            masses[language].tick = tick
            masses[language].entries -= 1
            if masses[language].entries == 0 { masses[language].value = 0 }
        }
        while pairs.entries.count > 2 * settings.capacity {
            _ = pairs.removeLowest(now: tick, halfLife: halfLife)
        }
    }

    // MARK: Values

    /// The personal value of a word, or nil when the word has no entry or fewer than `minUses`
    /// uses. `backgroundLogProbability` gives the background log probability of the word
    /// (`duo_word_log_probability`); the store calls it only in mode mdi.
    func wordValue(_ key: PersonalWordKey, backgroundLogProbability: () -> Double) -> Double? {
        wordValue(serialized: key.serialized, backgroundLogProbability: backgroundLogProbability)
    }

    /// `wordValue` by the serialized key, for a walk over all entries (`serializedWordKeys`).
    func wordValue(serialized key: String, backgroundLogProbability: () -> Double) -> Double? {
        guard let entry = words.entries[key], entry.uses >= settings.minUses else { return nil }
        let count = Self.decay(entry.count, from: entry.tick, to: tick, halfLife: settings.halfLife)
        let value: Double
        switch settings.mode {
        case .mdi:
            let logProbability = backgroundLogProbability()
            precondition(logProbability.isFinite, "the background log probability of \(key.debugDescription) is not finite")
            value = settings.gamma * Self.softplus(log(count) - log(settings.mu) - logProbability)
        case .count:
            value = settings.gamma * log1p(count / settings.kappa)
        case .interpolate:
            value = min(0, log(count / mass(key.hasPrefix("zh\u{1F}") ? .chinese : .english)))
        }
        return min(value, settings.cap)
    }

    /// The personal value of a word pair, or nil when the pair has no entry or fewer than
    /// `minUses` uses. In mode interpolate also nil when the previous word has no entry.
    func pairValue(previous: PersonalWordKey, word: PersonalWordKey) -> Double? {
        pairValue(serializedPrevious: previous.serialized, serializedWord: word.serialized)
    }

    /// `pairValue` by the serialized keys of the two words, for a walk over all entries
    /// (`serializedPairKeys`).
    func pairValue(serializedPrevious previous: String, serializedWord word: String) -> Double? {
        guard let entry = pairs.entries["\(previous)\u{1E}\(word)"],
              entry.uses >= settings.minUses else { return nil }
        let count = Self.decay(entry.count, from: entry.tick, to: tick, halfLife: settings.halfLife)
        let value: Double
        switch settings.mode {
        case .mdi, .count:
            value = settings.gammaPair * log1p(count / settings.kappaPair)
        case .interpolate:
            guard let previousEntry = words.entries[previous] else { return nil }
            let previousCount = Self.decay(previousEntry.count, from: previousEntry.tick, to: tick,
                                           halfLife: settings.halfLife)
            value = min(0, log(count / previousCount))
        }
        return min(value, settings.cap)
    }

    func wordEntry(_ key: PersonalWordKey) -> EntryState? {
        words.entries[key.serialized].map { state($0) }
    }

    func pairEntry(previous: PersonalWordKey, word: PersonalWordKey) -> EntryState? {
        pairs.entries[PersonalWordKey.serializedPair(previous, word)].map { state($0) }
    }

    /// The total decayed count of the word entries of one language, at the current tick.
    func mass(_ language: PersonalWordKey.Language) -> Double {
        let mass = masses[language.index]
        return Self.decay(mass.value, from: mass.tick, to: tick, halfLife: settings.halfLife)
    }

    var wordEntryCount: Int { words.entries.count }
    var pairEntryCount: Int { pairs.entries.count }

    /// The serialized word keys in no order: faster than `wordKeys`, which sorts and parses them.
    var serializedWordKeys: [String] { Array(words.entries.keys) }

    /// The serialized pair keys in no order: the serialized keys of both words, joined by U+001E.
    var serializedPairKeys: [String] { Array(pairs.entries.keys) }

    /// The word keys, in the order of their serialized form.
    var wordKeys: [PersonalWordKey] {
        words.entries.keys.sorted(by: Self.precedes).map { PersonalWordKey(serialized: $0)! }
    }

    /// The pair keys as (previous, word), in the order of their serialized form.
    var pairKeys: [(previous: PersonalWordKey, word: PersonalWordKey)] {
        pairs.entries.keys.sorted(by: Self.precedes).map { Self.parsePair($0)! }
    }

    private func state(_ entry: Entry) -> EntryState {
        EntryState(decayedCount: Self.decay(entry.count, from: entry.tick, to: tick, halfLife: settings.halfLife),
                   uses: entry.uses)
    }

    // MARK: Math

    /// `d * 2^(-(now - t) / halfLife)`, and `d` itself for halfLife 0.
    static func decay(_ count: Double, from entryTick: Int, to now: Int, halfLife: Double) -> Double {
        halfLife == 0 ? count : count * pow(2.0, -Double(now - entryTick) / halfLife)
    }

    /// `ln(1 + e^x)` without overflow.
    static func softplus(_ x: Double) -> Double {
        x > 0 ? x + log1p(exp(-x)) : log1p(exp(x))
    }

    /// The order of entries for dropping. The decayed counts of all entries fall at one rate, so
    /// `log2(d) + t / halfLife` orders them by decayed count at every tick. Ties go to the older
    /// update, then to the serialized key in byte order.
    fileprivate static func score(_ count: Double, tick: Int, halfLife: Double) -> Double {
        halfLife == 0 ? log2(count) : log2(count) + Double(tick) / halfLife
    }

    /// Byte order of UTF-8, which is the order of Unicode scalar values, as in Python.
    fileprivate static func precedes(_ a: String, _ b: String) -> Bool {
        a.utf8.lexicographicallyPrecedes(b.utf8)
    }

    private static func parsePair(_ serialized: String) -> (previous: PersonalWordKey, word: PersonalWordKey)? {
        let parts = serialized.split(separator: PersonalWordKey.pairSeparator, omittingEmptySubsequences: false)
        guard parts.count == 2, let previous = PersonalWordKey(serialized: String(parts[0])),
              let word = PersonalWordKey(serialized: String(parts[1])) else { return nil }
        return (previous, word)
    }

    // MARK: File

    private struct FileContents: Codable {
        var version: Int
        var tick: Int
        /// Per language in the order of `Language.index`.
        var massValues: [Double]
        var massTicks: [Int]
        var wordKeys: [String]
        var wordCounts: [Double]
        var wordTicks: [Int]
        var wordUses: [Int]
        var pairKeys: [String]
        var pairCounts: [Double]
        var pairTicks: [Int]
        var pairUses: [Int]
    }

    /// Writes the settled counts to `fileURL` in one atomic write. A pending commit is not saved.
    func save() throws {
        try preparedSave()()
    }

    /// The write of `save` for another thread: the returned closure holds a copy of the settled
    /// counts, sorts them, encodes them and writes the file. The store can go on counting while
    /// the closure runs. Run the writes of one store in order, as on one serial queue.
    func preparedSave() -> () throws -> Void {
        guard let fileURL else { preconditionFailure("this personal store has no file") }
        let tick = self.tick
        let massValues = masses.map(\.value)
        let massTicks = masses.map(\.tick)
        let wordEntries = words.entries
        let pairEntries = pairs.entries
        return {
            let wordKeys = wordEntries.keys.sorted(by: Self.precedes)
            let pairKeys = pairEntries.keys.sorted(by: Self.precedes)
            let contents = FileContents(
                version: Self.fileVersion, tick: tick, massValues: massValues, massTicks: massTicks,
                wordKeys: wordKeys, wordCounts: wordKeys.map { wordEntries[$0]!.count },
                wordTicks: wordKeys.map { wordEntries[$0]!.tick }, wordUses: wordKeys.map { wordEntries[$0]!.uses },
                pairKeys: pairKeys, pairCounts: pairKeys.map { pairEntries[$0]!.count },
                pairTicks: pairKeys.map { pairEntries[$0]!.tick }, pairUses: pairKeys.map { pairEntries[$0]!.uses })
            let encoder = PropertyListEncoder()
            encoder.outputFormat = .binary
            try encoder.encode(contents).write(to: fileURL, options: .atomic)
        }
    }

    private func load(from url: URL) throws {
        func broken(_ reason: String) -> PersonalWordsError { .brokenFile(path: url.path, reason: reason) }
        let contents: FileContents
        do {
            contents = try PropertyListDecoder().decode(FileContents.self, from: Data(contentsOf: url))
        } catch {
            throw broken("\(error)")
        }
        guard contents.version == Self.fileVersion else {
            throw broken("version \(contents.version), and this keyboard reads version \(Self.fileVersion)")
        }
        guard contents.tick >= 0 else { throw broken("negative tick \(contents.tick)") }
        guard contents.massValues.count == 2, contents.massTicks.count == 2 else {
            throw broken("\(contents.massValues.count) mass values and \(contents.massTicks.count) mass ticks, not 2")
        }
        for (value, massTick) in zip(contents.massValues, contents.massTicks) {
            guard value.isFinite, value >= 0, massTick >= 0, massTick <= contents.tick else {
                throw broken("mass \(value) at tick \(massTick)")
            }
        }
        tick = contents.tick
        for index in 0..<2 { masses[index] = Mass(value: contents.massValues[index], tick: contents.massTicks[index]) }

        func fill(_ table: inout Table, kind: String, keys: [String], counts: [Double], ticks: [Int], uses: [Int],
                  check: (String) -> Bool) throws {
            guard counts.count == keys.count, ticks.count == keys.count, uses.count == keys.count else {
                throw broken("the \(kind) arrays have different lengths")
            }
            for index in keys.indices {
                let key = keys[index]
                guard check(key) else { throw broken("bad \(kind) key \(key.debugDescription)") }
                guard table.entries[key] == nil else { throw broken("\(kind) key \(key.debugDescription) twice") }
                guard counts[index].isFinite, counts[index] > 0 else {
                    throw broken("\(kind) \(key.debugDescription) has count \(counts[index])")
                }
                guard ticks[index] >= 0, ticks[index] <= contents.tick else {
                    throw broken("\(kind) \(key.debugDescription) has tick \(ticks[index])")
                }
                guard uses[index] >= 1 else { throw broken("\(kind) \(key.debugDescription) has \(uses[index]) uses") }
                nextStamp += 1
                table.insert(key, count: counts[index], tick: ticks[index], uses: uses[index], stamp: nextStamp,
                             halfLife: settings.halfLife)
            }
        }
        try fill(&words, kind: "word", keys: contents.wordKeys, counts: contents.wordCounts, ticks: contents.wordTicks,
                 uses: contents.wordUses) { PersonalWordKey(serialized: $0) != nil }
        try fill(&pairs, kind: "pair", keys: contents.pairKeys, counts: contents.pairCounts, ticks: contents.pairTicks,
                 uses: contents.pairUses) { Self.parsePair($0) != nil }
        for key in words.entries.keys { masses[key.hasPrefix("zh\u{1F}") ? 0 : 1].entries += 1 }
        for index in 0..<2 where masses[index].entries == 0 && masses[index].value != 0 {
            throw broken("mass \(masses[index].value) for a language with no word entries")
        }
        // The settings can hold a smaller capacity than the store that wrote the file.
        dropEntriesAboveCapacity()
    }
}

private struct Mass {
    var value: Double = 0
    var tick: Int = 0
    var entries: Int = 0
}

private struct Entry {
    var count: Double
    var tick: Int
    var uses: Int
    /// Matches the heap item of the last update; older heap items of the key are stale.
    var stamp: UInt64
}

private struct HeapItem {
    let score: Double
    let tick: Int
    let key: String
    let stamp: UInt64

    func precedes(_ other: HeapItem) -> Bool {
        if score != other.score { return score < other.score }
        if tick != other.tick { return tick < other.tick }
        return PersonalWords.precedes(key, other.key)
    }
}

/// The entries of one kind and a min-heap of their drop order. An update pushes a new heap item
/// and leaves the old one stale, so a drop skips stale items.
private struct Table {
    var entries: [String: Entry] = [:]
    private var heap: [HeapItem] = []

    mutating func record(_ key: String, increment: Double, tick: Int, stamp: UInt64, halfLife: Double) {
        if let old = entries[key] {
            insert(key, count: PersonalWords.decay(old.count, from: old.tick, to: tick, halfLife: halfLife) + increment,
                   tick: tick, uses: old.uses + 1, stamp: stamp, halfLife: halfLife)
        } else {
            insert(key, count: increment, tick: tick, uses: 1, stamp: stamp, halfLife: halfLife)
        }
    }

    mutating func insert(_ key: String, count: Double, tick: Int, uses: Int, stamp: UInt64, halfLife: Double) {
        entries[key] = Entry(count: count, tick: tick, uses: uses, stamp: stamp)
        push(HeapItem(score: PersonalWords.score(count, tick: tick, halfLife: halfLife), tick: tick, key: key, stamp: stamp))
        if heap.count > 2 * entries.count + 64 {
            heap = entries.map { key, entry in
                HeapItem(score: PersonalWords.score(entry.count, tick: entry.tick, halfLife: halfLife), tick: entry.tick,
                         key: key, stamp: entry.stamp)
            }
            for index in stride(from: heap.count / 2 - 1, through: 0, by: -1) { siftDown(index) }
        }
    }

    /// Removes the entry with the lowest decayed count and returns its key and decayed count.
    mutating func removeLowest(now: Int, halfLife: Double) -> (String, Double) {
        while true {
            precondition(!heap.isEmpty, "the drop order of the personal store lost an entry")
            let item = heap[0]
            heap[0] = heap[heap.count - 1]
            heap.removeLast()
            if !heap.isEmpty { siftDown(0) }
            if let entry = entries[item.key], entry.stamp == item.stamp {
                entries[item.key] = nil
                return (item.key, PersonalWords.decay(entry.count, from: entry.tick, to: now, halfLife: halfLife))
            }
        }
    }

    private mutating func push(_ item: HeapItem) {
        heap.append(item)
        var child = heap.count - 1
        while child > 0 {
            let parent = (child - 1) / 2
            guard heap[child].precedes(heap[parent]) else { break }
            heap.swapAt(child, parent)
            child = parent
        }
    }

    private mutating func siftDown(_ start: Int) {
        var parent = start
        while true {
            let left = 2 * parent + 1
            let right = left + 1
            var smallest = parent
            if left < heap.count, heap[left].precedes(heap[smallest]) { smallest = left }
            if right < heap.count, heap[right].precedes(heap[smallest]) { smallest = right }
            if smallest == parent { return }
            heap.swapAt(parent, smallest)
            parent = smallest
        }
    }
}
