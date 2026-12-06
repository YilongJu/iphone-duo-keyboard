import Foundation

/// The words that the keyboard keeps as typed. A word joins the list at the second take-back of
/// its correction, and the person can add, change and delete words in the app. The keyboard
/// reads the store at each call, so a change in the app reaches a keyboard that already runs.
///
/// The keyboard and the app share the list through the settings store of the app group
/// (`KeyboardSettings.store`). iOS lets a keyboard write to that store only with Full Access, so
/// without Full Access the keyboard keeps its list in its own store, which the app cannot read.
struct KeptWords {
    static let wordsKey = "englishKeptWords"
    /// The words whose correction the person took back once. A second take-back keeps them.
    static let takenBackOnceKey = "englishTakenBackOnce"

    let store: UserDefaults

    /// The kept words, in lower case and in alphabetical order.
    var words: [String] { (store.stringArray(forKey: Self.wordsKey) ?? []).sorted() }

    /// The words taken back once, in lower case and in alphabetical order.
    var takenBackOnce: [String] { (store.stringArray(forKey: Self.takenBackOnceKey) ?? []).sorted() }

    func contains(_ word: String) -> Bool {
        (store.stringArray(forKey: Self.wordsKey) ?? []).contains(word.lowercased())
    }

    /// Counts one take-back of a correction of `word`. The second take-back keeps the word. A
    /// word with a capital after its first letter, as "pyTorch", is kept at the first take-back,
    /// because a person types such a capital on purpose.
    func learn(_ word: String) {
        let lower = word.lowercased()
        guard !contains(lower) else { return }
        var once = Set(store.stringArray(forKey: Self.takenBackOnceKey) ?? [])
        if once.remove(lower) != nil || Self.hasInnerCapital(word) {
            write(Set(words).union([lower]))
        } else {
            once.insert(lower)
        }
        store.set(once.sorted(), forKey: Self.takenBackOnceKey)
    }

    /// True for a word with a capital letter after its first character, as "pyTorch" or "GPU".
    static func hasInnerCapital(_ word: String) -> Bool {
        word.dropFirst().contains { $0.isUppercase }
    }

    /// The form of a word that the person typed into the list: no spaces around it, in lower
    /// case. Nil for an empty text or a text with a space or a line break inside, because the
    /// keyboard keeps single words.
    static func word(from text: String) -> String? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !trimmed.isEmpty, !trimmed.contains(where: { $0.isWhitespace }) else { return nil }
        return trimmed
    }

    /// Keeps `word`, which `word(from:)` gave.
    func add(_ word: String) {
        precondition(Self.word(from: word) == word, "\"\(word)\" is not a word of the list")
        write(Set(words).union([word]))
        dropTakenBackOnce(word)
    }

    /// Takes `word` off the list, so the keyboard corrects it again.
    func remove(_ word: String) {
        write(Set(words).subtracting([word]))
    }

    /// Puts `new`, which `word(from:)` gave, in the place of `old`.
    func replace(_ old: String, with new: String) {
        precondition(Self.word(from: new) == new, "\"\(new)\" is not a word of the list")
        write(Set(words).subtracting([old]).union([new]))
        dropTakenBackOnce(new)
    }

    /// Takes `word` off the list of words taken back once.
    func removeTakenBackOnce(_ word: String) {
        dropTakenBackOnce(word)
    }

    /// Empties both lists. Returns the count of kept words that were on the list.
    @discardableResult
    func removeAll() -> Int {
        let count = words.count
        store.removeObject(forKey: Self.wordsKey)
        store.removeObject(forKey: Self.takenBackOnceKey)
        return count
    }

    /// Moves the lists of `other`, the store of an earlier build or of a keyboard without Full
    /// Access, into this store, and empties them in `other`.
    func moveLists(from other: UserDefaults) {
        guard other !== store else { return }
        let kept = other.stringArray(forKey: Self.wordsKey) ?? []
        let once = other.stringArray(forKey: Self.takenBackOnceKey) ?? []
        guard !kept.isEmpty || !once.isEmpty else { return }
        write(Set(words).union(kept))
        let keptNow = Set(words)
        let onceNow = Set(takenBackOnce).union(once).subtracting(keptNow)
        store.set(onceNow.sorted(), forKey: Self.takenBackOnceKey)
        other.removeObject(forKey: Self.wordsKey)
        other.removeObject(forKey: Self.takenBackOnceKey)
    }

    private func write(_ words: Set<String>) {
        if words.isEmpty {
            store.removeObject(forKey: Self.wordsKey)
        } else {
            store.set(words.sorted(), forKey: Self.wordsKey)
        }
    }

    private func dropTakenBackOnce(_ word: String) {
        var once = Set(store.stringArray(forKey: Self.takenBackOnceKey) ?? [])
        guard once.remove(word) != nil else { return }
        store.set(once.sorted(), forKey: Self.takenBackOnceKey)
    }
}
