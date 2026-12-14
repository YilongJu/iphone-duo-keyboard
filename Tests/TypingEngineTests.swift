import XCTest

@testable import DuoKeyboard

/// Tests of the C typing engine through its Swift wrappers, on the lexicon files that ship.
@MainActor
final class TypingEngineTests: XCTestCase {
    private static let english = EnglishTypingEngine(lexicon: TypingLexicon(resource: "lexicon-english", fullCheck: false))
    private static let pinyin = PinyinTypingEngine(lexicon: TypingLexicon(resource: "lexicon-pinyin", fullCheck: false))

    /// The app opens its lexicon files without the full check. This test runs the full check on
    /// the same files, which proves that the engine cannot read outside them. A file that does
    /// not pass stops the test process.
    func testTheBundledLexiconsPassTheFullCheck() {
        _ = TypingLexicon(resource: "lexicon-english", fullCheck: true)
        _ = TypingLexicon(resource: "lexicon-pinyin", fullCheck: true)
    }

    func testEnglishReadsAKnownWordAsTyped() {
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "the"), "the")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "good morning"), "good morning")
    }

    func testEnglishRepairsLetterSlips() {
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "teh"), "the")
        XCTAssertEqual(Self.english.reading(previousWord: "will", typed: "recieve"), "receive")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "hello wrold"), "hello world")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "dont"), "don't")
    }

    func testEnglishRepairsSlipsAroundTheSpaceBar() {
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "thequick"), "the quick")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "th e"), "the")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "tob e"), "to be")
        XCTAssertEqual(Self.english.reading(previousWord: "the", typed: "qu ick"), "quick")
    }

    func testEnglishKeepsTextItCannotRead() {
        // A capital, two digits in one word and a double space are outside the engine's input.
        XCTAssertNil(Self.english.reading(previousWord: "", typed: "Teh"))
        XCTAssertNil(Self.english.reading(previousWord: "", typed: "teh22"))
        XCTAssertNil(Self.english.reading(previousWord: "", typed: "th  e"))
        XCTAssertNil(Self.english.reading(previousWord: "", typed: ""))
    }

    // MARK: Predicted words

    func testPredictedWordsStartWithTheTypedLettersAndAreLongerThanThem() {
        let words = Self.english.predictedWords(previousWord: "", typed: "to", limit: 20)
        XCTAssertEqual(words.count, 20)
        XCTAssertTrue(words.allSatisfy { $0.hasPrefix("to") && $0.count > 2 }, "\(words)")
        XCTAssertEqual(Set(words).count, words.count, "\(words)")
        XCTAssertTrue(words.contains("today"), "\(words)")
        XCTAssertTrue(words.contains("tomorrow"), "\(words)")
        XCTAssertEqual(Self.english.predictedWords(previousWord: "", typed: "to", limit: 3), Array(words.prefix(3)))
    }

    func testPredictedWordsFollowTheWordBeforeThem() {
        // The word pairs of the lexicon put "you" first after "thank".
        XCTAssertEqual(Self.english.predictedWords(previousWord: "thank", typed: "y", limit: 5).first, "you")
        let alone = Self.english.predictedWords(previousWord: "", typed: "to", limit: 20)
        let afterYou = Self.english.predictedWords(previousWord: "you", typed: "to", limit: 20)
        let placeAlone = alone.firstIndex(of: "tomorrow") ?? alone.count
        let placeAfterYou = afterYou.firstIndex(of: "tomorrow") ?? afterYou.count
        XCTAssertLessThan(placeAfterYou, placeAlone, "\(afterYou) and \(alone)")
        // A word before that the lexicon does not hold changes nothing.
        XCTAssertEqual(Self.english.predictedWords(previousWord: "qqqq", typed: "to", limit: 20), alone)
    }

    func testPredictedWordsReadAnApostrophe() {
        XCTAssertEqual(Self.english.predictedWords(previousWord: "", typed: "don'", limit: 5), ["don't"])
        XCTAssertTrue(Self.english.predictedWords(previousWord: "i", typed: "don", limit: 5).contains("don't"))
    }

    func testTextOutsideTheInputOfThePredictedWordsGivesNoWords() {
        // A capital, a digit, a space, more letters than the engine reads, and letters that no
        // word starts with.
        for typed in ["To", "t0", "to be", String(repeating: "a", count: 33), "zzzq"] {
            XCTAssertEqual(Self.english.predictedWords(previousWord: "", typed: typed, limit: 5), [], typed)
        }
        XCTAssertEqual(Self.english.predictedWords(previousWord: "", typed: "to", limit: 0), [])
    }

    func testPredictedWordsHoldTheWordsOfTheSupplement() {
        let lexicon = TypingLexicon(resource: "lexicon-english", fullCheck: false)
        let withArea = EnglishTypingEngine(
            lexicon: lexicon, supplement: TypingLexicon(resource: "supplement-ai-software", fullCheck: false))
        let words = withArea.predictedWords(previousWord: "use", typed: "py", limit: 20)
        XCTAssertTrue(words.contains("pytorch"), "\(words)")
        XCTAssertTrue(words.contains("python"), "\(words)")
        // A word that both files hold appears once.
        XCTAssertEqual(Set(words).count, words.count, "\(words)")
        // Without the supplement the lexicon gives its own words only.
        let own = Self.english.predictedWords(previousWord: "use", typed: "py", limit: 20)
        XCTAssertFalse(own.contains("pytorch"), "\(own)")
        XCTAssertTrue(own.contains("python"), "\(own)")
        // The supplement comes off again.
        withArea.setSupplement(nil)
        XCTAssertEqual(withArea.predictedWords(previousWord: "use", typed: "py", limit: 20), own)
    }

    func testEnglishRepairsASymbolOrDigitKeyInPlaceOfTheFirstLetter() {
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "[lease"), "please")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "0lease"), "please")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "-lease"), "please")
        XCTAssertEqual(Self.english.reading(previousWord: "i", typed: ";ike"), "like")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: ",ore"), "more")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "2hat"), "what")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "hello [lease"), "hello please")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "tell ;ike"), "tell like")
    }

    func testEnglishRepairsADigitOrABracketInsideAWord() {
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "wh3n"), "when")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "y0u"), "you")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "sho2"), "show")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "hel["), "help")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "peo[le"), "people")
    }

    func testEnglishKeepsASymbolOrDigitTypedOnPurpose() {
        for typed in ["[note", "[art", "[it", ".net", ".com", ",and", ",but", "-ish", "2nd", "3rd", "7am", "4am", "5pm", "mp3", "h2o"] {
            XCTAssertEqual(Self.english.reading(previousWord: "", typed: typed), typed)
        }
        // A word after an opening bracket is still repaired, and the bracket stays.
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "[teh"), "[the")
    }

    func testEnglishNeverDropsATypedSymbol() {
        // "[please" without the bracket is "please", and the engine does not read it that way.
        for typed in ["[please", "p[lease", "pp[lease", "a[pple", "app[le", "0open", "to0o"] {
            XCTAssertEqual(Self.english.reading(previousWord: "", typed: typed), typed)
        }
        // The same letters with the symbol key in place of one of them are repaired.
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "a[ple"), "apple")
        XCTAssertEqual(Self.english.reading(previousWord: "", typed: "ap[le"), "apple")
    }

    func testEnglishRefusesTextWithOtherSymbols() {
        // More than one symbol key in a word, fewer than two letters beside a symbol key, a
        // punctuation key after the first place, and a key that is not beside a letter. A
        // semicolon between two letters is no such key: the engine reads it (SemicolonSlipTests).
        for typed in ["a1b2", "[[teh", "[a", "4k", "a,b", "teh;", "te-h", "te#h", "teh [a"] {
            XCTAssertNil(Self.english.reading(previousWord: "", typed: typed), typed)
        }
    }

    func testPinyinReadsASentence() {
        let readings = Self.pinyin.candidates(for: "jintiantianqizenmeyang", limit: 10)
        XCTAssertEqual(readings.first?.text, "\u{4ECA}\u{5929}\u{5929}\u{6C14}\u{600E}\u{4E48}\u{6837}")
        XCTAssertEqual(readings.first?.consumedLetters, 22)
    }

    func testPinyinRepairsSlipsInALongSentence() {
        // "zenmyang" misses a letter, "shoujj" holds a wrong letter, and "nihsi" holds two swapped letters.
        XCTAssertEqual(
            Self.pinyin.candidates(for: "jintiantianqizenmyang", limit: 1).first?.text,
            "\u{4ECA}\u{5929}\u{5929}\u{6C14}\u{600E}\u{4E48}\u{6837}")
        XCTAssertEqual(
            Self.pinyin.candidates(for: "woxiangmaiyigexindeshoujj", limit: 1).first?.text,
            "\u{6211}\u{60F3}\u{4E70}\u{4E00}\u{4E2A}\u{65B0}\u{7684}\u{624B}\u{673A}")
        XCTAssertEqual(Self.pinyin.candidates(for: "nihsi", limit: 1).first?.text, "\u{4F60}\u{662F}")
    }

    func testPinyinWordsThatMatchTheLettersComeBeforeRepairedWords() {
        let readings = Self.pinyin.candidates(for: "nihao", limit: 6)
        XCTAssertEqual(readings.first?.text, "\u{4F60}\u{597D}")
        XCTAssertEqual(readings.first?.consumedLetters, 5)
        // The words for "ni" follow the words for "nihao". A word for other letters, such as
        // "bihao", does not stand between them.
        XCTAssertTrue(readings.dropFirst(2).allSatisfy { $0.consumedLetters == 2 }, "\(readings)")
        XCTAssertTrue(readings.contains { $0.text == "\u{4F60}" })
    }

    func testTheReadingsSayWhetherEveryTypedWordIsKnown() throws {
        // "thst" is not a word of the lexicon, and the engine reads it as "that".
        let slip = try XCTUnwrap(Self.english.readings(previousWord: "", typed: "thst", limit: 8))
        XCTAssertEqual(slip.first { $0.chosen }?.text, "that")
        XCTAssertTrue(slip.allSatisfy { !$0.typedWordsKnown })
        let twoWords = try XCTUnwrap(Self.english.readings(previousWord: "", typed: "thst is", limit: 8))
        XCTAssertTrue(twoWords.allSatisfy { !$0.typedWordsKnown })
        let known = try XCTUnwrap(Self.english.readings(previousWord: "", typed: "that is", limit: 8))
        XCTAssertTrue(known.allSatisfy { $0.typedWordsKnown })
    }

    func testPinyinReadsNamesAndTermsOfTheLastYears() {
        // Words that the lexicon got from the Wanxiang lists (docs/pinyin-modern-words.md).
        let terms = [
            ("xianyanbao", "\u{663E}\u{773C}\u{5305}"), ("songchigan", "\u{677E}\u{5F1B}\u{611F}"),
            ("heishenhua", "\u{9ED1}\u{795E}\u{8BDD}"), ("dongyuhui", "\u{8463}\u{5B87}\u{8F89}"),
            ("jushenzhineng", "\u{5177}\u{8EAB}\u{667A}\u{80FD}"),
        ]
        for (letters, word) in terms {
            let first = Self.pinyin.candidates(for: letters, limit: 1).first
            XCTAssertEqual(first?.text, word, letters)
            XCTAssertEqual(first?.consumedLetters, letters.count, letters)
        }
        // A vogue word that the model held at its floor comes before a rare word with its sound.
        XCTAssertEqual(Self.pinyin.candidates(for: "tangping", limit: 1).first?.text, "\u{8EBA}\u{5E73}")
        // A phrase that the model builds from its own words keeps the first place.
        XCTAssertEqual(Self.pinyin.candidates(for: "huobishi", limit: 1).first?.text, "\u{8D27}\u{5E01}\u{662F}")
    }

    func testPinyinOffersTheNamesOfPerformers() {
        // Names from Wikidata's performers and athletes (scripts/pinyin-dictionary/wikidata-people.tsv).
        XCTAssertEqual(Self.pinyin.candidates(for: "yaoxiaotang", limit: 1).first?.text, "\u{59DA}\u{6653}\u{68E0}")
        // A name that sounds like a word of the model follows that word.
        let readings = Self.pinyin.candidates(for: "gaorui", limit: 4)
        XCTAssertTrue(readings.contains { $0.text == "\u{9AD8}\u{777F}" && $0.consumedLetters == 6 }, "\(readings)")
    }

    func testFirstLettersOfferANameOfTheLastYears() {
        XCTAssertEqual(bundledEngine().candidates(for: "tlp").first?.word, "\u{7279}\u{6717}\u{666E}")
    }

    func testPinyinKeepsTextItCannotRead() {
        XCTAssertTrue(Self.pinyin.candidates(for: "ni'hao", limit: 5).isEmpty)
        XCTAssertTrue(Self.pinyin.candidates(for: "", limit: 5).isEmpty)
        XCTAssertTrue(Self.pinyin.candidates(for: "nihao", limit: 0).isEmpty)
    }

    // MARK: The candidate list of the keyboard

    private func bundledEngine() -> PinyinEngine {
        let url = Bundle(for: PinyinEngine.self).url(forResource: "pinyin-dictionary", withExtension: "txt")!
        let engine = PinyinEngine(dictionaryText: try! String(contentsOf: url, encoding: .utf8))
        engine.decoder = Self.pinyin
        return engine
    }

    func testALongSentenceWithASlipAtItsEndIsRepaired() {
        let first = bundledEngine().candidates(for: "woxiangmaiyigexindeshoujj").first
        XCTAssertEqual(first?.word, "\u{6211}\u{60F3}\u{4E70}\u{4E00}\u{4E2A}\u{65B0}\u{7684}\u{624B}\u{673A}")
        XCTAssertEqual(first?.consumedLetters, 25)
    }

    func testFirstLettersOfTheNextWordStayInTheBuffer() {
        let engine = bundledEngine()
        // "tq" are the first letters of the next word. No syllable starts with "tq".
        XCTAssertEqual(engine.candidates(for: "jintiantq").first, PinyinCandidate(word: "\u{4ECA}\u{5929}", consumedLetters: 7, spelling: "jintian"))
    }

    func testTheStartOfOneMoreSyllableOffersTheWordsThatCompleteTheLetters() {
        let engine = bundledEngine()
        // The words for "ming tian" and "ming ti", with the more frequent word first.
        let candidates = engine.candidates(for: "mingt")
        XCTAssertEqual(Array(candidates.prefix(2)), [
            PinyinCandidate(word: "\u{660E}\u{5929}", consumedLetters: 5, spelling: "mingt"),
            PinyinCandidate(word: "\u{547D}\u{9898}", consumedLetters: 5, spelling: "mingt"),
        ])
        // The reading that leaves "t" in the buffer stays in the list.
        XCTAssertTrue(candidates.contains { $0.word == "\u{660E}" && $0.consumedLetters == 4 }, "\(candidates)")
        // "h" is the start of "hao", so the word for "ni hao" leads.
        XCTAssertEqual(engine.candidates(for: "nih").first, PinyinCandidate(word: "\u{4F60}\u{597D}", consumedLetters: 3, spelling: "nih"))
    }

    func testAPickOfACompletedWordComesFirstTheNextTime() {
        let engine = bundledEngine()
        let picked = engine.candidates(for: "mingt").first { $0.word == "\u{547D}\u{9898}" }!
        engine.learn(spelling: picked.spelling, word: picked.word)
        XCTAssertEqual(engine.candidates(for: "mingt").first?.word, "\u{547D}\u{9898}")
    }

    func testASentenceMayEndWithAWordThatCompletesTheLetters() {
        let candidates = bundledEngine().candidates(for: "wojintianqumingt")
        // The sentence follows the first candidate, or the first two when "t" reads as a slip.
        XCTAssertTrue(
            candidates.prefix(3).contains { $0.word.hasSuffix("\u{660E}\u{5929}") && $0.consumedLetters == 16 },
            "\(candidates.prefix(5))")
    }

    func testLettersAtTheEndThatChangeTheTextAreReadAsASlip() {
        let engine = bundledEngine()
        let wrongKey = engine.candidates(for: "nihap")
        XCTAssertEqual(wrongKey.first?.word, "\u{4F60}\u{597D}")
        XCTAssertEqual(wrongKey.first?.consumedLetters, 5)
        // The reading of the whole syllables alone comes second, and it leaves "p" in the buffer.
        XCTAssertEqual(wrongKey.dropFirst().first?.consumedLetters, 4)
        let missingLetter = engine.candidates(for: "shouj").first
        XCTAssertEqual(missingLetter?.word, "\u{624B}\u{673A}")
        XCTAssertEqual(missingLetter?.consumedLetters, 5)
    }

    func testFirstLettersStillOfferTheirWords() {
        let engine = bundledEngine()
        XCTAssertEqual(engine.candidates(for: "nh").first?.word, "\u{4F60}\u{597D}")
        XCTAssertEqual(engine.candidates(for: "zg").first?.word, "\u{8FD9}\u{4E2A}")
    }

    func testAnApostropheStillForcesASyllableBreak() {
        let first = bundledEngine().candidates(for: "xi'an").first
        XCTAssertEqual(first?.word, "\u{897F}\u{5B89}")
        XCTAssertEqual(first?.consumedLetters, 5)
    }

    func testAPickForLettersWithAnApostropheComesFirstTheNextTime() {
        let engine = bundledEngine()
        let picked = engine.candidates(for: "xi'an").first { $0.word == "\u{897F}\u{5CB8}" }!
        engine.learn(spelling: picked.spelling, word: picked.word)
        XCTAssertEqual(engine.candidates(for: "xi'an").first?.word, "\u{897F}\u{5CB8}")
    }

    func testAPickIsRememberedUnderTheTypedLetters() {
        let engine = bundledEngine()
        engine.learn(spelling: "ni hao", word: "\u{62DF}\u{597D}")
        XCTAssertEqual(engine.learnedWords["nihao"], ["\u{62DF}\u{597D}"])
        XCTAssertEqual(engine.candidates(for: "nihao").first?.word, "\u{62DF}\u{597D}")
    }
}

/// Tests of the personal table of the C typing engine (docs/personal-word-counts-design.md,
/// section "C engine interface"). scripts/personal-words/engine/check_personal.c checks the same
/// behavior in C. Each test makes its own engines, because a personal table changes an engine.
@MainActor
final class PersonalTableTests: XCTestCase {
    private static let pinyinLexicon = TypingLexicon(resource: "lexicon-pinyin", fullCheck: false)
    private static let englishLexicon = TypingLexicon(resource: "lexicon-english", fullCheck: false)

    // The Chinese words of the tests, named by their Pinyin.
    private let wo = "\u{6211}"
    private let shi = "\u{662F}"
    private let xue = "\u{5B66}"
    private let xuesheng = "\u{5B66}\u{751F}"
    private let li = "\u{79BB}"
    private let sheng = "\u{751F}"
    // The other word of "sheng" ("province"), which leads without a word before.
    private let shengProvince = "\u{7701}"

    private func pinyin() -> PinyinTypingEngine { PinyinTypingEngine(lexicon: Self.pinyinLexicon) }
    private func english() -> EnglishTypingEngine { EnglishTypingEngine(lexicon: Self.englishLexicon) }

    func testWordNumbersAndTheirLogProbabilities() {
        let engine = pinyin()
        let nihao = engine.wordNumber(spelling: "nihao", text: "\u{4F60}\u{597D}")
        XCTAssertNotNil(nihao)
        XCTAssertNotNil(engine.wordLogProbability(nihao!))
        XCTAssertNil(engine.wordNumber(spelling: "nihao", text: "\u{518D}\u{89C1}"))
        XCTAssertNil(engine.wordLogProbability(typingEngineNoWord))
        // The single-word candidate of an exact spelling has the word's own log probability.
        let word = engine.candidates(for: "nihao", limit: 10).dropFirst().first { $0.consumedLetters == 5 }!
        XCTAssertEqual(engine.wordLogProbability(engine.wordNumber(spelling: "nihao", text: word.text)!), word.score)

        let englishEngine = english()
        let the = englishEngine.wordNumber(word: "the", text: "the")
        XCTAssertNotNil(the)
        XCTAssertEqual(englishEngine.wordNumber(word: "the", text: nil), the)
        XCTAssertNil(englishEngine.wordNumber(word: "qqqqz", text: nil))
    }

    func testSegmentSplitsCommittedPinyinIntoLexiconWords() {
        let engine = pinyin()
        let words = engine.segment(letters: "woshixuesheng", text: wo + shi + xuesheng)
        XCTAssertEqual(words?.map(\.end), [2, 5, 13])
        XCTAssertEqual(words?.map(\.number), [
            engine.wordNumber(spelling: "wo", text: wo)!,
            engine.wordNumber(spelling: "shi", text: shi)!,
            engine.wordNumber(spelling: "xuesheng", text: xuesheng)!,
        ])
        XCTAssertNil(engine.segment(letters: "nihao", text: "\u{518D}\u{89C1}"))
    }

    func testTheReadingsAfterAWordStartAfterThatWord() {
        let engine = pinyin()
        let after = engine.wordNumber(spelling: "xue", text: xue)!
        XCTAssertEqual(engine.candidates(for: "sheng", limit: 1).first?.text, shengProvince)
        XCTAssertEqual(engine.candidates(for: "sheng", after: after, limit: 1).first?.text, sheng)
        let readings = engine.readings(for: "sheng", after: after, count: 8, readingsPerEnd: 4)
        XCTAssertEqual(readings.first?.text, sheng)
        XCTAssertEqual(readings.first?.score, engine.candidates(for: "sheng", after: after, limit: 1).first?.score)
        // No word before gives the readings without a word before.
        let plain = engine.candidates(for: "woshixuesheng", limit: 5)
        let noWord = engine.candidates(for: "woshixuesheng", after: typingEngineNoWord, limit: 5)
        XCTAssertEqual(plain.map(\.text), noWord.map(\.text))
        XCTAssertEqual(plain.map(\.score), noWord.map(\.score))
    }

    func testAnAdditiveValueLiftsALowerWordToTheFirstReading() {
        let engine = pinyin()
        let before = engine.candidates(for: "shi", limit: 10)
        let target = before[5]
        let gap = before[0].score - target.score
        let number = engine.wordNumber(spelling: "shi", text: target.text)!
        engine.setPersonalTable(PersonalTable(words: [number: gap + 1], pairs: [:], mode: .additive, predictionWeight: 1))
        let first = engine.readings(for: "shi", count: 8, readingsPerEnd: 4).first
        XCTAssertEqual(first?.text, target.text)
        XCTAssertEqual(first?.personal ?? 0, gap + 1, accuracy: 1e-4)
        XCTAssertEqual(engine.candidates(for: "shi", limit: 1).first?.text, target.text)
        engine.setPersonalTable(nil)
        XCTAssertEqual(engine.candidates(for: "shi", limit: 10).map(\.text), before.map(\.text))
        XCTAssertEqual(engine.candidates(for: "shi", limit: 1).first?.personal, 0)
    }

    func testAPairValueActsOnlyAfterItsPreviousWord() {
        let engine = pinyin()
        let after = engine.wordNumber(spelling: "xue", text: xue)!
        let other = engine.wordNumber(spelling: "dian", text: "\u{7535}")!
        let word = engine.wordNumber(spelling: "li", text: li)!
        let alone = engine.candidates(for: "li", limit: 1).first!.text
        let afterOther = engine.candidates(for: "li", after: other, limit: 1).first!.text
        engine.setPersonalTable(PersonalTable(
            words: [word: 0], pairs: [PersonalTable.Pair(previous: after, word: word): 8], mode: .additive,
            predictionWeight: 1))
        XCTAssertEqual(engine.candidates(for: "li", after: after, limit: 1).first?.text, li)
        XCTAssertEqual(engine.candidates(for: "li", after: after, limit: 1).first?.personal, 8)
        XCTAssertEqual(engine.candidates(for: "li", limit: 1).first?.text, alone)
        XCTAssertEqual(engine.candidates(for: "li", after: other, limit: 1).first?.text, afterOther)
    }

    func testThePersonalPartAddsTheValuesAlongTheReading() {
        let engine = pinyin()
        let first = engine.wordNumber(spelling: "wo", text: wo)!
        let second = engine.wordNumber(spelling: "shi", text: shi)!
        engine.setPersonalTable(PersonalTable(
            words: [first: 1.25, second: 0.5], pairs: [PersonalTable.Pair(previous: first, word: second): 2],
            mode: .additive, predictionWeight: 1))
        let reading = engine.readings(for: "woshi", count: 8, readingsPerEnd: 4).first
        XCTAssertEqual(reading?.text, wo + shi)
        XCTAssertEqual(reading?.personal, 3.75)
    }

    func testTheInterpolateModeRaisesAWordToThePersonsProbability() {
        let engine = pinyin()
        let before = engine.candidates(for: "shi", limit: 12)
        let target = before[10]
        let number = engine.wordNumber(spelling: "shi", text: target.text)!
        engine.setPersonalTable(PersonalTable(
            words: [number: log(0.5)], pairs: [:], mode: .interpolate(lambda: 0.5, beta: 0), predictionWeight: 1))
        XCTAssertEqual(engine.candidates(for: "shi", limit: 1).first?.text, target.text)
        // A personal probability below the lexicon's never lowers the word.
        engine.setPersonalTable(PersonalTable(
            words: [number: -40], pairs: [:], mode: .interpolate(lambda: 0.5, beta: 0), predictionWeight: 1))
        XCTAssertEqual(engine.candidates(for: "shi", limit: 12).map(\.score), before.map(\.score))
    }

    func testAnEnglishValueChangesTheCorrectionAndProtectsATypedWord() {
        let engine = english()
        XCTAssertEqual(engine.reading(previousWord: "", typed: "hwo"), "who")
        XCTAssertEqual(engine.reading(previousWord: "", typed: "ane"), "and")
        let how = engine.wordNumber(word: "how", text: "how")!
        let ane = engine.wordNumber(word: "ane", text: "ane")!
        engine.setPersonalTable(PersonalTable(words: [how: 1, ane: 3], pairs: [:], mode: .additive, predictionWeight: 1))
        XCTAssertEqual(engine.reading(previousWord: "", typed: "hwo"), "how")
        XCTAssertEqual(engine.readings(previousWord: "", typed: "hwo", limit: 8)?.first { $0.chosen }?.personal, 1)
        XCTAssertEqual(engine.reading(previousWord: "", typed: "ane"), "ane")
        XCTAssertEqual(engine.readings(previousWord: "", typed: "ane", limit: 8)?.first { $0.asTyped }?.personal, 3)
    }

    func testThePredictedWordsFollowThePersonalTable() {
        let engine = english()
        let before = engine.predictedWords(previousWord: "", typed: "to", limit: 20)
        XCTAssertNotEqual(before.first, "tomorrow")
        let tomorrow = engine.wordNumber(word: "tomorrow", text: "tomorrow")!
        engine.setPersonalTable(PersonalTable(words: [tomorrow: 5], pairs: [:], mode: .additive, predictionWeight: 1))
        XCTAssertEqual(engine.predictedWords(previousWord: "", typed: "to", limit: 20).first, "tomorrow")
        engine.setPersonalTable(PersonalTable(words: [tomorrow: 5], pairs: [:], mode: .additive, predictionWeight: 0))
        XCTAssertEqual(engine.predictedWords(previousWord: "", typed: "to", limit: 20), before)
    }

    /// The text, the letters, the exact bits of the score and the personal part of each reading.
    private func fingerprint(_ readings: [PinyinReading]) -> [String] {
        readings.map { "\($0.text) \($0.consumedLetters) \($0.score.bitPattern) \($0.personal.bitPattern)" }
    }

    func testAnEmptyOrAbsentTableLeavesEveryResultUnchanged() {
        let plainPinyin = pinyin()
        let after = plainPinyin.wordNumber(spelling: "xue", text: xue)!
        let letters = ["shi", "woshixuesheng", "nihaoma", "zhongguorenminjiefangjun", "dianhus", "xainzai", "sheng"]
        let modes: [PersonalTable.Mode] = [.additive, .interpolate(lambda: 0.3, beta: 0.5)]
        for mode in modes {
            let withEmpty = pinyin()
            withEmpty.setPersonalTable(PersonalTable(words: [:], pairs: [:], mode: mode, predictionWeight: 1))
            let thenNone = pinyin()
            thenNone.setPersonalTable(PersonalTable(words: [:], pairs: [:], mode: mode, predictionWeight: 1))
            thenNone.setPersonalTable(nil)
            for engine in [withEmpty, thenNone] {
                for typed in letters {
                    for previous in [typingEngineNoWord, after] {
                        XCTAssertEqual(fingerprint(engine.candidates(for: typed, after: previous, limit: 20)),
                                       fingerprint(plainPinyin.candidates(for: typed, after: previous, limit: 20)),
                                       "\(mode) candidates of \(typed)")
                        XCTAssertEqual(
                            fingerprint(engine.readings(for: typed, after: previous, count: 8, readingsPerEnd: 4)),
                            fingerprint(plainPinyin.readings(for: typed, after: previous, count: 8, readingsPerEnd: 4)),
                            "\(mode) readings of \(typed)")
                    }
                }
            }
        }

        let plainEnglish = english()
        let typedSpans = ["teh", "hwo", "ane", "thequick", "hellom", "don;t", "of teh"]
        for mode in modes {
            let withEmpty = english()
            withEmpty.setPersonalTable(PersonalTable(words: [:], pairs: [:], mode: mode, predictionWeight: 1))
            for typed in typedSpans {
                XCTAssertEqual(withEmpty.reading(previousWord: "", typed: typed),
                               plainEnglish.reading(previousWord: "", typed: typed), "\(mode) reading of \(typed)")
                // EnglishReading compares the scores exactly.
                XCTAssertEqual(withEmpty.readings(previousWord: "the", typed: typed, limit: 8),
                               plainEnglish.readings(previousWord: "the", typed: typed, limit: 8), "\(mode) readings of \(typed)")
            }
            XCTAssertEqual(withEmpty.predictedWords(previousWord: "thank", typed: "y", limit: 20),
                           plainEnglish.predictedWords(previousWord: "thank", typed: "y", limit: 20))
        }
    }

    func testSettingTheSupplementTakesThePersonalTableOff() {
        let supplement = TypingLexicon(resource: "supplement-ai-software", fullCheck: false)
        let plain = EnglishTypingEngine(lexicon: Self.englishLexicon, supplement: supplement)
        let engine = EnglishTypingEngine(lexicon: Self.englishLexicon, supplement: supplement)
        let how = engine.wordNumber(word: "how", text: "how")!
        let table = PersonalTable(words: [how: 1], pairs: [:], mode: .additive, predictionWeight: 1)

        engine.setPersonalTable(table)
        XCTAssertTrue(engine.personalTable === table)
        XCTAssertEqual(engine.reading(previousWord: "", typed: "hwo"), "how")
        // The same supplement again still takes the table off.
        engine.setSupplement(supplement)
        XCTAssertNil(engine.personalTable)
        XCTAssertEqual(engine.reading(previousWord: "", typed: "hwo"), "who")
        XCTAssertEqual(engine.readings(previousWord: "", typed: "hwo", limit: 8),
                       plain.readings(previousWord: "", typed: "hwo", limit: 8))

        engine.setPersonalTable(table)
        engine.setSupplement(nil)
        XCTAssertNil(engine.personalTable)
        let noSupplement = english()
        XCTAssertEqual(engine.readings(previousWord: "", typed: "hwo", limit: 8),
                       noSupplement.readings(previousWord: "", typed: "hwo", limit: 8))

        // The caller sets the table again after the change, with numbers for the new supplement.
        engine.setPersonalTable(table)
        XCTAssertEqual(engine.reading(previousWord: "", typed: "hwo"), "how")
    }
}
