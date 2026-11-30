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

    struct Next: Decodable {
        let context: String
        let ids: [Int32]
        /// The 10 ids with the highest log probability, best first, as [id, log probability].
        let top: [[Double]]
        let design_c: [String]
    }

    let next: [Next]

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

    func testThePredictionRuleKeepsTheBestPredictableIds() {
        let numbers: [Float] = [-1, -0.5, -2, -0.5, -3, -0.1]
        // Id 1 and id 5 are not predictable. Ids 0 and 3 tie with id 3 ahead by its number.
        XCTAssertEqual(ChinesePredictionRule.best(of: numbers, predictable: [0, 2, 3, 4], count: 3), [3, 0, 2])
        // Of two equal numbers the lower id comes first.
        XCTAssertEqual(ChinesePredictionRule.best(of: [-1, -1, -1], predictable: [0, 1, 2], count: 2), [0, 1])
        XCTAssertEqual(ChinesePredictionRule.best(of: numbers, predictable: [4], count: 3), [4])
    }

    func testThePredictableIdsAreTheCharactersOfTheDictionary() {
        let tokenizer = ChineseTokenizer(vocabularyText: ["[PAD]", "[UNK]", "\u{4F60}", "\u{597D}", "a", "\u{3002}", "\u{6211}"].joined(separator: "\n"))
        let dictionary = ["ni\t\u{4F60}\t900", "ni hao\t\u{4F60}\u{597D}\t700", "wo\t\u{6211}\t1000", "a\ta\t5"].joined(separator: "\n")
        // "\u{597D}" is a word only inside a longer word, "a" is no Chinese character, and "\u{3002}" is no word.
        XCTAssertEqual(ChinesePredictionRule.predictableIDs(tokenizer: tokenizer, dictionaryText: dictionary), [2, 6])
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

    func testTheNextCharacterNumbersAreTheNumbersOfTheBenchmark() throws {
        let fixture = try ChineseModelFixture.load()
        let path = try XCTUnwrap(
            Bundle(for: ChineseLanguageModel.self).path(forResource: ChineseLanguageModel.modelResource, ofType: "gguf"))
        let scorer = try LanguageModelScorer(
            idsModelPath: path, threads: ChineseLanguageModel.threads, reuse: ChineseLanguageModel.reuse,
            device: DUO_LM_DEVICE_CPU, startToken: fixture.start_token)
        XCTAssertEqual(fixture.next.count, 12)
        for item in fixture.next {
            let numbers = try scorer.nextTokens(afterIDs: item.ids).get()
            for pair in item.top {
                XCTAssertEqual(Double(numbers[Int(pair[0])]), pair[1], accuracy: Self.tolerance, item.context)
            }
            // Two of the benchmark's ids that differ by more than twice the tolerance keep their order.
            for first in item.top.indices {
                for second in item.top.indices where item.top[first][1] - item.top[second][1] > 2 * Self.tolerance {
                    XCTAssertGreaterThan(numbers[Int(item.top[first][0])], numbers[Int(item.top[second][0])], item.context)
                }
            }
        }
    }

    func testTheModelPredictsTheCharactersOfTheBenchmark() async throws {
        let fixture = try ChineseModelFixture.load()
        let model = try model()
        for item in fixture.next {
            let characters = await withCheckedContinuation { (continuation: CheckedContinuation<[String]?, Never>) in
                model.predictions(after: item.context) { continuation.resume(returning: $0) }
            }
            let shown = try XCTUnwrap(characters, item.context)
            XCTAssertEqual(shown.count, ChinesePredictionRule.count)
            // The first characters agree where the benchmark's first two numbers are far apart.
            if item.top[0][1] - item.top[1][1] > 2 * Self.tolerance {
                XCTAssertEqual(shown.first, item.design_c.first, item.context)
            }
            // Most of the benchmark's 7 characters are among the 10 of the keyboard.
            XCTAssertGreaterThanOrEqual(Set(shown).intersection(item.design_c).count, 6, item.context)
        }
        XCTAssertEqual(model.statistics.predictionCount, fixture.next.count)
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

    /// The characters that `predictions(after:)` answers, and the contexts it was asked for.
    var predicted: [String]? = ["\u{7684}", "\u{4E86}"]
    private(set) var predictionContexts: [String] = []
    private(set) var waitingPredictions: [() -> Void] = []

    func predictions(after context: String, completion: @escaping @MainActor @Sendable ([String]?) -> Void) {
        predictionContexts.append(context)
        let answer = predicted
        if holdsCompletions {
            waitingPredictions.append { completion(answer) }
        } else {
            completion(answer)
        }
    }

    /// Runs the completion of the oldest request for predictions that waits.
    func runFirstWaitingPrediction() {
        waitingPredictions.removeFirst()()
    }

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

    /// A controller in Chinese mode. `configure` sets up the fake model before the switch to Chinese.
    private func makeController(before: String = "", configure: (FakeChineseReranker) -> Void = { _ in }) {
        keyboardView = KeyboardView()
        document = FakeDocument(before: before, after: "")
        controller = KeyboardTextController(
            keyboardView: keyboardView, document: document, spellChecker: FakeSpellChecker(),
            pinyinEngine: { [unowned self] in self.engine() })
        reranker = FakeChineseReranker()
        configure(reranker)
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

    func testTheLettersDuolmAndReturnRunTheLanguageModelTestInChinese() async {
        makeController(before: "")
        let measurer = FakeLanguageModelMeasurer()
        controller.languageModelMeasurer = measurer
        type("duolm")
        XCTAssertEqual(measurer.runs, 0)
        controller.keyboardViewReturn(keyboardView)
        XCTAssertEqual(measurer.runs, 1)
        await controller.languageModelTask?.value
        XCTAssertEqual(document.text, "duolm\nmodel       fake\ndone        every step ran")
        XCTAssertEqual(document.markedText, "")
    }

    func testOtherLettersAndReturnTypeTheLettersInChinese() {
        for letters in ["duol", "duolmx", "nihao"] {
            makeController(before: "")
            let measurer = FakeLanguageModelMeasurer()
            controller.languageModelMeasurer = measurer
            type(letters)
            controller.keyboardViewReturn(keyboardView)
            XCTAssertEqual(measurer.runs, 0, letters)
            XCTAssertEqual(document.text, letters)
        }
        // Without a measurer the trigger letters are plain letters.
        makeController(before: "")
        type("duolm")
        controller.keyboardViewReturn(keyboardView)
        XCTAssertEqual(document.text, "duolm")
    }

    func testTheRowShowsTheModelsCharactersAndATapTypesOne() {
        makeController(before: "\u{6211}") { $0.predicted = ["\u{4EEC}", "\u{7684}", "\u{662F}"] }
        // The switch to Chinese shows the predictions after the text before the cursor, in the
        // candidate row. The prediction strip stays empty in Chinese mode.
        XCTAssertEqual(reranker.predictionContexts, ["\u{6211}"])
        XCTAssertEqual(keyboardView.candidateWords, ["\u{4EEC}", "\u{7684}", "\u{662F}"])
        XCTAssertEqual(keyboardView.predictedWords, [])
        reranker.predicted = ["\u{5728}"]
        controller.keyboardView(keyboardView, didSelectCandidateAt: 1)
        XCTAssertEqual(document.text, "\u{6211}\u{7684}")
        // The row shows the predictions after the new text.
        XCTAssertEqual(reranker.predictionContexts.last, "\u{6211}\u{7684}")
        XCTAssertEqual(keyboardView.candidateWords, ["\u{5728}"])
    }

    func testTheSpaceBarTypesASpaceWhileTheRowShowsPredictions() {
        makeController(before: "\u{6211}") { $0.predicted = ["\u{4EEC}", "\u{7684}"] }
        XCTAssertEqual(keyboardView.candidateWords, ["\u{4EEC}", "\u{7684}"])
        // Only a tap types a prediction.
        type(" ")
        XCTAssertEqual(document.text, "\u{6211} ")
    }

    func testTheSpaceBarTypesASpaceWithoutAPrediction() {
        makeController(before: "\u{6211}") { $0.predicted = nil }
        XCTAssertEqual(keyboardView.candidateWords, [])
        type(" ")
        XCTAssertEqual(document.text, "\u{6211} ")
    }

    func testTheRowShowsTheCandidatesWhileLettersWait() {
        makeController(before: "\u{6211}")
        XCTAssertEqual(keyboardView.candidateWords, ["\u{7684}", "\u{4E86}"])
        type("ni")
        let candidates = engine().candidates(for: "ni")
        XCTAssertEqual(keyboardView.candidateWords.first, candidates.first?.word)
        XCTAssertFalse(keyboardView.candidateWords.contains("\u{4E86}"))
        // The space bar types the first candidate, as before.
        type(" ")
        XCTAssertEqual(document.text, "\u{6211}" + (candidates.first?.word ?? ""))
    }

    func testALateAnswerForOtherTextShowsNothing() {
        makeController(before: "\u{6211}") { $0.holdsCompletions = true }
        XCTAssertEqual(reranker.waitingPredictions.count, 1)
        XCTAssertEqual(keyboardView.candidateWords, [])
        // The text changed before the answer for the text "\u{6211}" came.
        type("ni ")
        XCTAssertEqual(reranker.predictionContexts.count, 2)
        reranker.runFirstWaitingPrediction()
        XCTAssertEqual(keyboardView.candidateWords, [])
        // A space types a space, because the row shows no prediction for this text.
        let text = document.text
        type(" ")
        XCTAssertEqual(document.text, text + " ")
    }

    func testTheRowAsksAgainAfterAnAnswerWithoutCharacters() {
        // The model was not ready at the first showing of the row.
        makeController(before: "\u{6211}") { $0.predicted = nil }
        XCTAssertEqual(keyboardView.candidateWords, [])
        // Each showing of the row asks again while the model gives no answer.
        let asked = reranker.predictionContexts.count
        XCTAssertGreaterThanOrEqual(asked, 1)
        reranker.predicted = ["\u{4EEC}"]
        controller.showChineseModel(.ready)
        XCTAssertEqual(reranker.predictionContexts.count, asked + 1)
        XCTAssertEqual(reranker.predictionContexts.last, "\u{6211}")
        XCTAssertEqual(keyboardView.candidateWords, ["\u{4EEC}"])
    }

    func testTheModelReadsTheTextBeforeTheMarkedLetters() {
        makeController(before: "\u{6211}")
        type("ni")
        XCTAssertEqual(document.markedText, "ni")
        XCTAssertEqual(reranker.requests.last?.context, "\u{6211}")
    }
}
