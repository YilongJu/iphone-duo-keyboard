import XCTest

@testable import DuoKeyboard

/// The expected values of Tests/chinese-model-fixture.json, which
/// scripts/zh-lm/keyboard/make_test_fixture.py takes from the benchmark of docs/zh-lm-benchmark.md.
private struct ChineseModelFixture: Decodable {
    struct Text: Decodable {
        let text: String
        let ids: [Int32]
    }

    struct RuleCase: Decodable {
        let engine: [Double]
        let lm: [Double]
        let choice: Int
    }

    struct Request: Decodable {
        let id: String
        let context_text: String
        let candidate_texts: [String]
        let context: [Int32]
        let candidates: [[Int32]]
        let engine: [Double]
        let lm: [Double]
        let choice: Int
    }

    let start_token: Int32
    let w: Double
    let m: Double
    let decision_gap: Double
    let tokenizer: [Text]
    let rule: [RuleCase]
    let scorer: [Request]

    static func load() throws -> ChineseModelFixture {
        let url = try XCTUnwrap(
            Bundle(for: ChineseLanguageModelTests.self).url(forResource: "chinese-model-fixture", withExtension: "json"),
            "chinese-model-fixture.json is missing from the test bundle")
        return try JSONDecoder().decode(ChineseModelFixture.self, from: Data(contentsOf: url))
    }
}

/// The tokenizer and the rule of the Chinese model give the values of the benchmark.
@MainActor
final class ChineseLanguageModelTests: XCTestCase {
    func testTheTokenizerCutsTextAsTheBenchmark() throws {
        let fixture = try ChineseModelFixture.load()
        let tokenizer = ChineseTokenizer.bundled()
        XCTAssertEqual(tokenizer.vocabularySize, 21133)
        XCTAssertEqual(tokenizer.unknown, 100)
        XCTAssertGreaterThan(fixture.tokenizer.count, 50)
        for text in fixture.tokenizer {
            XCTAssertEqual(tokenizer.ids(of: text.text), text.ids, "the ids of \(text.text.debugDescription)")
        }
    }

    func testTheBundledRuleIsTheSettingOfTheBenchmark() throws {
        let fixture = try ChineseModelFixture.load()
        XCTAssertEqual(ChineseRerankRule.bundled, ChineseRerankRule(weight: fixture.w, margin: fixture.m))
        XCTAssertEqual(ChineseLanguageModel.startToken, fixture.start_token)
    }

    func testTheRulePicksTheReadingOfTheBenchmark() throws {
        let fixture = try ChineseModelFixture.load()
        XCTAssertEqual(fixture.rule.count, 300)
        XCTAssertTrue(fixture.rule.contains { $0.choice != 0 })
        for (index, item) in fixture.rule.enumerated() {
            XCTAssertEqual(
                ChineseRerankRule.bundled.choose(engineScores: item.engine, logProbabilities: item.lm), item.choice,
                "rule case \(index)")
        }
    }

    func testTheFirstReadingStaysOnATieAndBelowTheMargin() {
        let rule = ChineseRerankRule(weight: 0.5, margin: 0)
        // c = [-1, -1]: a tie keeps the engine's first reading.
        XCTAssertEqual(rule.choose(engineScores: [0, -1], logProbabilities: [-2, 0]), 0)
        // c = [-1, -0.5, -0.5]: of two equal best readings the earlier one leads.
        XCTAssertEqual(rule.choose(engineScores: [0, -0.5, -0.5], logProbabilities: [-2, 0, 0]), 1)
        // A lead of 0.5 needs a margin below 0.5.
        let strict = ChineseRerankRule(weight: 0.5, margin: 0.5)
        XCTAssertEqual(strict.choose(engineScores: [0, -0.5], logProbabilities: [-2, 0]), 0)
        XCTAssertEqual(strict.choose(engineScores: [0, -0.4], logProbabilities: [-2, 0]), 1)
    }

    func testTheEngineGivesEightReadingsOfAllTheLetters() {
        let engine = PinyinTypingEngine(lexicon: TypingLexicon(resource: "lexicon-pinyin", fullCheck: false))
        let readings = engine.readings(for: "shi", count: 8, readingsPerEnd: 4)
        XCTAssertEqual(readings.count, 8)
        XCTAssertTrue(readings.allSatisfy { $0.consumedLetters == 3 })
        XCTAssertEqual(Set(readings.map { $0.text }).count, 8)
        // The first reading is the first candidate of the engine.
        let first = engine.candidates(for: "shi", limit: 1).first
        XCTAssertEqual(readings.first?.text, first?.text)
        XCTAssertEqual(readings.first?.score, first?.score)
        XCTAssertEqual(readings.map { $0.score }, readings.map { $0.score }.sorted(by: >))
    }
}

/// The bundled Chinese model in the simulator, on the processor. A model that does not load
/// fails every test here.
@MainActor
final class ChineseLanguageModelScorerTests: XCTestCase {
    /// The widest difference allowed from the numbers of zh_score on Linux. The simulator runs
    /// other processor code for the products of llama.cpp, which moves the sums: the widest
    /// difference on the simulator was 0.133. With the weight 0.5, a difference of 0.2 moves two
    /// combined scores by 0.2 against each other at most, and the fixture's requests have a
    /// decision gap of more than 0.5, so this difference cannot change a choice.
    private static let tolerance = 0.2
    private static var loaded: ChineseLanguageModel?

    private func model() throws -> ChineseLanguageModel {
        if let loaded = Self.loaded { return loaded }
        let model = ChineseLanguageModel.bundled(device: DUO_LM_DEVICE_CPU)
        do {
            try model.loadNow()
        } catch let error as LanguageModelError {
            XCTFail("the bundled Chinese model did not load: \(error.reason)")
            throw error
        }
        Self.loaded = model
        return model
    }

    func testTheBundledModelLoads() throws {
        let model = try model()
        XCTAssertEqual(model.state, .ready)
        let info = try XCTUnwrap(model.scorerInfo)
        XCTAssertEqual(info.start_token, 511)
        XCTAssertGreaterThanOrEqual(Int(info.vocabulary), 21133)
    }

    func testTheModelGivesTheNumbersOfTheBenchmark() throws {
        let fixture = try ChineseModelFixture.load()
        XCTAssertGreaterThan(fixture.decision_gap, 2 * ChineseRerankRule.bundled.weight * Self.tolerance)
        let path = try XCTUnwrap(
            Bundle(for: ChineseLanguageModel.self).path(forResource: ChineseLanguageModel.modelResource, ofType: "gguf"))
        let scorer = try LanguageModelScorer(
            idsModelPath: path, threads: ChineseLanguageModel.threads, reuse: ChineseLanguageModel.reuse,
            device: DUO_LM_DEVICE_CPU, startToken: fixture.start_token)
        var widest = 0.0
        for request in fixture.scorer {
            guard case .scores(let scores) = scorer.scores(contextIDs: request.context, candidateIDs: request.candidates)
            else { return XCTFail("the model did not score \(request.id)") }
            XCTAssertEqual(scores.count, request.lm.count)
            for (mine, theirs) in zip(scores, request.lm) {
                widest = max(widest, abs(mine.logProbability - theirs))
                XCTAssertEqual(mine.logProbability, theirs, accuracy: Self.tolerance, request.id)
                XCTAssertEqual(mine.spaceAfter, 0)
            }
            let choice = ChineseRerankRule.bundled.choose(
                engineScores: request.engine, logProbabilities: scores.map { $0.logProbability })
            XCTAssertEqual(choice, request.choice, request.id)
        }
        print("ChineseLanguageModelScorerTests: widest difference from zh_score \(widest)")
    }

    func testTheModelReadsTheTextOfARequest() async throws {
        let fixture = try ChineseModelFixture.load()
        let model = try model()
        for request in fixture.scorer.prefix(10) {
            let readings = zip(request.candidate_texts, request.engine).map {
                PinyinReading(text: $0, consumedLetters: 1, score: Float($1))
            }
            let choice = await withCheckedContinuation { (continuation: CheckedContinuation<Int?, Never>) in
                model.rerank(context: request.context_text, readings: readings) { continuation.resume(returning: $0) }
            }
            XCTAssertEqual(choice, request.choice, request.id)
        }
        XCTAssertEqual(model.statistics.failedCount, 0)
    }

    func testAScorerOfIdsRefusesText() throws {
        let path = try XCTUnwrap(
            Bundle(for: ChineseLanguageModel.self).path(forResource: ChineseLanguageModel.modelResource, ofType: "gguf"))
        let scorer = try LanguageModelScorer(
            idsModelPath: path, threads: 1, reuse: ChineseLanguageModel.reuse, device: DUO_LM_DEVICE_CPU,
            startToken: ChineseLanguageModel.startToken)
        guard case .failed(let reason) = scorer.scores(context: "你好", candidates: ["世界"]) else {
            return XCTFail("a scorer of ids scored text")
        }
        XCTAssertTrue(reason.contains("token ids only"), reason)
        // An id outside the vocabulary fails the request.
        guard case .failed = scorer.scores(contextIDs: [], candidateIDs: [[999_999]]) else {
            return XCTFail("the scorer took an id outside the vocabulary")
        }
    }
}

/// A Chinese model that answers each request with `answer`, or keeps the completion for later.
@MainActor
final class FakeChineseReranker: ChineseReranking {
    private(set) var loads = 0
    private(set) var unloads = 0
    private(set) var requests: [(context: String, readings: [PinyinReading])] = []
    /// The index of the reading that leads, or nil.
    var answer: ([PinyinReading]) -> Int? = { _ in nil }
    /// With true, the completions wait in `waiting` until the test runs them.
    var holdsCompletions = false
    private(set) var waiting: [() -> Void] = []

    func loadInBackground() { loads += 1 }
    func unloadForOtherLanguage() { unloads += 1 }

    func rerank(context: String, readings: [PinyinReading], completion: @escaping @MainActor @Sendable (Int?) -> Void) {
        requests.append((context, readings))
        let choice = answer(readings)
        if holdsCompletions {
            waiting.append { completion(choice) }
        } else {
            completion(choice)
        }
    }

    func runWaiting() {
        let jobs = waiting
        waiting = []
        jobs.forEach { $0() }
    }
}

/// The text controller asks the Chinese model for the first Pinyin candidate and loads one model
/// at a time.
@MainActor
final class ChineseRerankingControllerTests: XCTestCase {
    private var keyboardView: KeyboardView!
    private var document: FakeDocument!
    private var controller: KeyboardTextController!
    private var reranker: FakeChineseReranker!
    private var loader: FakeLoader!

    /// The dictionary text of the bundle, read once.
    private static let dictionaryText: String = {
        let url = Bundle(for: PinyinEngine.self).url(forResource: "pinyin-dictionary", withExtension: "txt")!
        return try! String(contentsOf: url, encoding: .utf8)
    }()

    /// The dictionary and the typing engine of the bundle, without the learned words of the
    /// phone's settings store.
    private func engine() -> PinyinEngine {
        let engine = PinyinEngine(dictionaryText: Self.dictionaryText)
        engine.decoder = PinyinTypingEngine(lexicon: TypingLexicon(resource: "lexicon-pinyin", fullCheck: false))
        return engine
    }

    private func makeController(before: String = "") {
        keyboardView = KeyboardView()
        document = FakeDocument(before: before, after: "")
        controller = KeyboardTextController(
            keyboardView: keyboardView, document: document, spellChecker: FakeSpellChecker(),
            pinyinEngine: { [unowned self] in self.engine() })
        reranker = FakeChineseReranker()
        loader = FakeLoader()
        controller.chineseReranker = reranker
        controller.languageModelLoader = loader
        controller.keyboardView(keyboardView, edit: .toggleLanguage)
    }

    private func type(_ text: String) {
        for character in text {
            controller.keyboardView(keyboardView, insert: String(character))
        }
    }

    func testASwitchLoadsTheModelOfTheLanguageAndFreesTheOther() {
        makeController()
        XCTAssertEqual(reranker.loads, 1)
        XCTAssertEqual(loader.unloads, 1)
        XCTAssertEqual(loader.loads, 0)
        controller.keyboardView(keyboardView, edit: .toggleLanguage)
        XCTAssertEqual(reranker.unloads, 1)
        XCTAssertEqual(loader.loads, 1)
        controller.keyboardWillAppear()
        XCTAssertEqual(loader.loads, 2)
        XCTAssertEqual(reranker.loads, 1)
    }

    func testTheModelsReadingLeadsAndTheEnginesReadingComesNext() {
        let readings = engine().readingsForTheModel(of: "shi")
        XCTAssertEqual(readings.count, 8)
        makeController(before: "\u{4ECA}\u{5929}")
        reranker.answer = { _ in 3 }
        type("shi")
        let request = reranker.requests.last
        XCTAssertEqual(request?.context, "\u{4ECA}\u{5929}")
        XCTAssertEqual(request?.readings.map { $0.text }, readings.map { $0.text })
        type(" ")
        XCTAssertEqual(document.text, "\u{4ECA}\u{5929}" + readings[3].text)
    }

    func testTheEnginesOrderStaysWhenTheModelKeepsTheFirstReading() {
        let readings = engine().readingsForTheModel(of: "shi")
        makeController()
        reranker.answer = { _ in 0 }
        type("shi ")
        XCTAssertEqual(document.text, readings[0].text)
    }

    func testALateAnswerForOtherLettersChangesNothing() {
        let readings = engine().readingsForTheModel(of: "shi")
        makeController()
        reranker.holdsCompletions = true
        reranker.answer = { $0.count > 3 ? 3 : nil }
        type("shi")
        // "s", "sh" and "shi" each sent a request, and every answer waits.
        XCTAssertEqual(reranker.requests.last?.readings.first?.consumedLetters, 3)
        XCTAssertEqual(reranker.waiting.count, reranker.requests.count)
        // The answers come after the person typed one more letter.
        type("j")
        reranker.runWaiting()
        controller.keyboardViewDeleteBackward(keyboardView)
        // The letters are "shi" again, and the earlier answer did not count for them.
        reranker.holdsCompletions = false
        reranker.answer = { _ in 0 }
        type(" ")
        XCTAssertEqual(document.text, readings[0].text)
    }

    func testTheModelReadsTheTextBeforeTheMarkedLetters() {
        makeController(before: "\u{6211}")
        type("ni")
        XCTAssertEqual(document.markedText, "ni")
        XCTAssertEqual(reranker.requests.last?.context, "\u{6211}")
    }
}
