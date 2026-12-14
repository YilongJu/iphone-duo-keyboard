import Foundation

/// The rule that picks the first Pinyin candidate with the Chinese language model.
///
/// The typing engine gives up to 8 readings of all the typed letters (`duo_pinyin_readings` with
/// 8 readings and 4 per end state), best engine score first. The model gives the natural log of
/// the probability of each reading right after the text before the letters. The combined score of
/// reading i is c_i = e_i + weight * l_i, with e_i the engine score and l_i the model's number.
/// The reading with the highest combined score leads when its score beats c_0 by more than
/// `margin`. Otherwise the engine's first reading leads. Of two equal scores the earlier reading
/// wins, as numpy's argmax in scripts/zh-lm/bench/evaluate.py.
///
/// The benchmark tuned the weight and the margin on the development cases
/// (docs/zh-lm-benchmark.md, option B): weight 0.5 and margin 0.
///
/// With the personal word counts the combined score is c_i = e_i + weight * l_i +
/// personalWeight * p_i, where p_i is the personal part of reading i (docs/personal-word-counts-design.md,
/// "Ranking outside the engine"). e_i already holds p_i once.
struct ChineseRerankRule: Equatable {
    let weight: Double
    let margin: Double
    /// `PersonalLearningSettings.chinese.personalWeight` in the keyboard.
    var personalWeight: Double = 0

    /// The setting of build/zh-lm/bench/results/wenzhong2-gpt2-110m-ft.json.
    static let bundled = ChineseRerankRule(weight: 0.5, margin: 0)

    /// The index of the reading that leads. Both arrays hold one number per reading, in the
    /// engine's order, and must have the same count, 1 or more. `personalParts` holds the personal
    /// part of each reading, or is nil for readings without a personal table.
    func choose(engineScores: [Double], logProbabilities: [Double], personalParts: [Double]? = nil) -> Int {
        precondition(!engineScores.isEmpty && engineScores.count == logProbabilities.count,
                     "\(engineScores.count) engine scores and \(logProbabilities.count) model numbers")
        precondition(personalParts == nil || personalParts!.count == engineScores.count,
                     "one personal part per reading")
        var combined = zip(engineScores, logProbabilities).map { $0 + weight * $1 }
        if let personalParts, personalWeight != 0 {
            combined = zip(combined, personalParts).map { $0 + personalWeight * $1 }
        }
        var best = 0
        for index in combined.indices where combined[index] > combined[best] { best = index }
        return combined[best] > combined[0] + margin ? best : 0
    }
}

/// The rule of the Chinese predictions of the strip, design C of
/// docs/zh-prediction-benchmark-results.md: the characters with the highest probability right
/// after the text before the cursor. A character counts when the vocabulary of the model holds it
/// and `Shared/pinyin-dictionary.txt` lists it as a word. Of two equal numbers the lower id comes
/// first, as in scripts/zh-lm/predict/zh_predict_cli.c.
enum ChinesePredictionRule {
    /// The characters the strip gets. The benchmark measured the first 3 to 7, the count that
    /// the strip shows on the closed and the opened phone. The strip scrolls to the others.
    static let count = 10

    /// The ids of the vocabulary that the strip may offer: each a Chinese character that the
    /// dictionary lists as a word of its own. `dictionaryText` holds the lines of
    /// `pinyin-dictionary.txt`, "syllables<TAB>word<TAB>frequency".
    static func predictableIDs(tokenizer: ChineseTokenizer, dictionaryText: String) -> [Int32] {
        var characters: Set<String> = []
        for line in dictionaryText.split(separator: "\n") {
            let fields = line.split(separator: "\t")
            guard fields.count == 3 else { fatalError("Bad dictionary line: \(line)") }
            let word = fields[1]
            if word.unicodeScalars.count == 1, let scalar = word.unicodeScalars.first, (0x4E00...0x9FFF).contains(scalar.value) {
                characters.insert(String(word))
            }
        }
        return tokenizer.entries.indices.filter { characters.contains(tokenizer.entries[$0]) }.map { Int32($0) }
    }

    /// The `count` predictable ids with the highest numbers, best first.
    static func best(of numbers: [Float], predictable: [Int32], count: Int = ChinesePredictionRule.count) -> [Int32] {
        var kept: [(number: Float, id: Int32)] = []
        kept.reserveCapacity(count + 1)
        for id in predictable {
            let number = numbers[Int(id)]
            if kept.count == count, let last = kept.last, !(number > last.number) { continue }
            let place = kept.firstIndex { number > $0.number } ?? kept.count
            kept.insert((number, id), at: place)
            if kept.count > count { kept.removeLast() }
        }
        return kept.map { $0.id }
    }
}

/// The Chinese language model as the text controller sees it.
@MainActor
protocol ChineseReranking: AnyObject {
    /// Starts a load on a thread of its own, unless the model is loaded or loading.
    func loadInBackground()
    /// Frees the model without a notice on the space bar, because the person switched to English.
    func unloadForOtherLanguage()
    /// Asks for the reading that leads among `readings`, with `context` the text before the
    /// letters. `completion` runs on the main thread with the index of the leading reading, or
    /// with nil when the model is not ready, refused the request or failed. A later request takes
    /// the place of a request that the model has not started yet, and the completion of that
    /// earlier request never runs.
    func rerank(context: String, readings: [PinyinReading], completion: @escaping @MainActor @Sendable (Int?) -> Void)
    /// Asks for the predictions of the strip after `context` (`ChinesePredictionRule`).
    /// `completion` runs on the main thread with the characters, best first, or with nil when the
    /// model is not ready or failed. A later request takes the place of a request that the model
    /// has not started yet, and the completion of that earlier request never runs.
    func predictions(after context: String, completion: @escaping @MainActor @Sendable ([String]?) -> Void)
}

/// The counts and times of the Chinese model's requests, for the language model test.
struct ChineseRerankStatistics {
    static let recentLimit = 2000
    private(set) var readCount = 0
    private(set) var changedCount = 0
    private(set) var refusedCount = 0
    private(set) var failedCount = 0
    private(set) var recentMilliseconds: [Double] = []
    private(set) var lastProblem: String?
    /// The requests for predictions, and the time of each.
    private(set) var predictionCount = 0
    private(set) var recentPredictionMilliseconds: [Double] = []

    mutating func recordPrediction(milliseconds: Double) {
        predictionCount += 1
        recentPredictionMilliseconds.append(milliseconds)
        if recentPredictionMilliseconds.count > Self.recentLimit { recentPredictionMilliseconds.removeFirst() }
    }

    mutating func recordRead(milliseconds: Double, changed: Bool) {
        readCount += 1
        if changed { changedCount += 1 }
        recentMilliseconds.append(milliseconds)
        if recentMilliseconds.count > Self.recentLimit { recentMilliseconds.removeFirst() }
    }

    mutating func recordRefused(_ reason: String) {
        refusedCount += 1
        lastProblem = "refused: \(reason)"
    }

    mutating func recordFailed(_ reason: String) {
        failedCount += 1
        lastProblem = "model error: \(reason)"
    }

    /// The time at `fraction` (0.5 for the median) of the kept times, or nil before any read.
    func percentileMilliseconds(_ fraction: Double) -> Double? {
        Self.percentile(recentMilliseconds, fraction)
    }

    func predictionPercentileMilliseconds(_ fraction: Double) -> Double? {
        Self.percentile(recentPredictionMilliseconds, fraction)
    }

    private static func percentile(_ values: [Double], _ fraction: Double) -> Double? {
        guard !values.isEmpty else { return nil }
        let sorted = values.sorted()
        return sorted[min(sorted.count - 1, Int(fraction * Double(sorted.count)))]
    }
}

/// The request that the worker reads next. `wanted` is shared between threads under the lock.
private final class ChineseRerankRequest: @unchecked Sendable {
    let lock = NSLock()
    var wanted: (context: [Int32], candidates: [[Int32]], scorer: LanguageModelScorer, engineScores: [Double],
                 personalParts: [Double], completion: @MainActor @Sendable (Int?) -> Void)?
}

/// The request for predictions that the worker reads next. `wanted` is shared under the lock.
private final class ChinesePredictionRequest: @unchecked Sendable {
    let lock = NSLock()
    var wanted: (context: [Int32], scorer: LanguageModelScorer, predictable: [Int32], entries: [String],
                 completion: @MainActor @Sendable ([String]?) -> Void)?
}

/// What a load hands to the main thread.
private struct ChineseLoadOutcome: Sendable {
    let scorer: LanguageModelScorer?
    let tokenizer: ChineseTokenizer?
    let predictable: [Int32]
    let error: String?
    let measurement: LanguageModelLoadMeasurement
}

/// The Chinese language model: the fine-tune of Wenzhong2.0-GPT2-110M in the bundle
/// (docs/zh-lm-benchmark.md, option B). It picks the first Pinyin candidate by
/// `ChineseRerankRule`.
///
/// The keyboard loads it when it appears in Chinese and when the person switches to Chinese, and
/// frees the English model then. A switch to English frees this model and loads the English one,
/// so only one model is in memory at a time. A memory warning frees both.
///
/// The model reads token ids: `ChineseTokenizer` cuts the text, and the scorer reads the ids
/// with `duo_lm_scorer_score_ids`. Every window starts with the id 511, the character "。", as in
/// the benchmark. The cache keeps the last window (DUO_LM_REUSE_PREFIX, one slot). While the
/// person types the letters of one phrase the text before them stays the same, so each request
/// reads only the candidates.
@MainActor
final class ChineseLanguageModel: ChineseReranking {
    nonisolated static let modelResource = "wenzhong2-gpt2-110m-ft.Q4_K_M"
    nonisolated static let startToken: Int32 = 511
    /// The readings of `duo_pinyin_readings` that the model reads, as in the benchmark.
    nonisolated static let readingCount = 8
    nonisolated static let readingsPerEnd = 4
    nonisolated static let threads = KeyboardLanguageModel.threads
    nonisolated static let reuse = duo_lm_reuse(mode: DUO_LM_REUSE_PREFIX, slots: 1)

    let rule: ChineseRerankRule
    let modelPath: String?
    let device: duo_lm_device
    /// Builds the tokenizer on the load thread. The bundle's vocabulary by default.
    private let makeTokenizer: @Sendable () -> ChineseTokenizer

    private(set) var state: KeyboardLanguageModel.State = .notLoaded
    private var scorer: LanguageModelScorer?
    private var tokenizer: ChineseTokenizer?
    private var predictable: [Int32] = []
    private let worker = LanguageModelWorker()
    private let request = ChineseRerankRequest()
    private let predictionRequest = ChinesePredictionRequest()
    private var generation = 0
    private(set) var lastLoad: LanguageModelLoadMeasurement?
    private(set) var statistics = ChineseRerankStatistics()
    /// Receives each change of the model on the main thread.
    var onEvent: (LanguageModelEvent) -> Void = { _ in }

    init(modelPath: String?, device: duo_lm_device, rule: ChineseRerankRule = .bundled,
         makeTokenizer: @escaping @Sendable () -> ChineseTokenizer = { ChineseTokenizer.bundled() }) {
        self.modelPath = modelPath
        self.device = device
        self.rule = rule
        self.makeTokenizer = makeTokenizer
    }

    deinit {
        worker.stop()
    }

    /// The model file of the bundle. scripts/ci/fetch_language_model.sh downloads it before the build.
    static func bundled(device: duo_lm_device, rule: ChineseRerankRule = .bundled) -> ChineseLanguageModel {
        ChineseLanguageModel(
            modelPath: Bundle(for: ChineseLanguageModel.self).path(forResource: modelResource, ofType: "gguf"),
            device: device, rule: rule)
    }

    private nonisolated static func open(
        path: String?, device: duo_lm_device, makeTokenizer: @Sendable () -> ChineseTokenizer
    ) -> ChineseLoadOutcome {
        let before = ProcessMemory.now()
        let started = ProcessInfo.processInfo.systemUptime
        func failure(_ reason: String) -> ChineseLoadOutcome {
            ChineseLoadOutcome(
                scorer: nil, tokenizer: nil, predictable: [], error: reason,
                measurement: LanguageModelLoadMeasurement(milliseconds: 0, before: before, after: ProcessMemory.now()))
        }
        guard let path else { return failure("\(modelResource).gguf is missing from the bundle") }
        let tokenizer = makeTokenizer()
        do {
            let scorer = try LanguageModelScorer(
                idsModelPath: path, threads: threads, reuse: reuse, device: device, startToken: startToken)
            // Every id of the tokenizer must be an id of the model.
            let vocabulary = Int(scorer.info.vocabulary)
            guard tokenizer.vocabularySize <= vocabulary else {
                return failure("the vocabulary file has \(tokenizer.vocabularySize) lines, the model \(vocabulary) tokens")
            }
            let predictable = ChinesePredictionRule.predictableIDs(
                tokenizer: tokenizer, dictionaryText: PinyinEngine.bundledDictionaryText())
            let milliseconds = (ProcessInfo.processInfo.systemUptime - started) * 1000
            return ChineseLoadOutcome(
                scorer: scorer, tokenizer: tokenizer, predictable: predictable, error: nil,
                measurement: LanguageModelLoadMeasurement(milliseconds: milliseconds, before: before, after: ProcessMemory.now()))
        } catch let error as LanguageModelError {
            return failure(error.reason)
        } catch {
            return failure("\(error)")
        }
    }

    func loadInBackground() {
        switch state {
        case .loading, .ready: return
        case .notLoaded, .loadFailed, .freed: break
        }
        generation += 1
        let loadGeneration = generation
        state = .loading
        let path = modelPath
        let device = device
        let makeTokenizer = makeTokenizer
        // llama.cpp needs a stack of 2 MB at the load, as in KeyboardLanguageModel.
        let thread = Thread { @Sendable in
            let outcome = ChineseLanguageModel.open(path: path, device: device, makeTokenizer: makeTokenizer)
            Task { @MainActor in self.finishLoad(outcome, generation: loadGeneration) }
        }
        thread.stackSize = 2 << 20
        thread.qualityOfService = .userInitiated
        thread.start()
    }

    /// Loads the model on the calling thread, for the tests. Throws the reason when the model
    /// does not load.
    func loadNow() throws {
        precondition(state != .loading, "a load is running on its own thread")
        if state == .ready { return }
        generation += 1
        state = .loading
        let outcome = Self.open(path: modelPath, device: device, makeTokenizer: makeTokenizer)
        finishLoad(outcome, generation: generation)
        if let error = outcome.error { throw LanguageModelError(reason: error) }
    }

    private func finishLoad(_ outcome: ChineseLoadOutcome, generation loadGeneration: Int) {
        // A switch of language or a memory warning freed the model while it loaded.
        guard loadGeneration == generation, state == .loading else { return }
        if let scorer = outcome.scorer, let tokenizer = outcome.tokenizer {
            self.scorer = scorer
            self.tokenizer = tokenizer
            predictable = outcome.predictable
            lastLoad = outcome.measurement
            state = .ready
            onEvent(.ready)
        } else {
            let reason = outcome.error ?? "the scorer gave no reason"
            state = .loadFailed(reason)
            onEvent(.loadFailed(reason))
        }
    }

    /// Frees the model. The call returns after the worker thread let go of it. With `announced`
    /// the space bar names the reason.
    func unload(reason: String, announced: Bool = true) {
        switch state {
        case .ready, .loading:
            generation += 1
            scorer = nil
            let request = request
            let predictionRequest = predictionRequest
            worker.sync {
                request.lock.lock()
                request.wanted = nil
                request.lock.unlock()
                predictionRequest.lock.lock()
                predictionRequest.wanted = nil
                predictionRequest.lock.unlock()
            }
            state = .freed(reason)
            if announced { onEvent(.freed(reason)) }
        case .notLoaded, .loadFailed, .freed:
            return
        }
    }

    func unloadForOtherLanguage() {
        unload(reason: "the keyboard types English", announced: false)
    }

    func rerank(context: String, readings: [PinyinReading], completion: @escaping @MainActor @Sendable (Int?) -> Void) {
        guard let scorer, let tokenizer, !readings.isEmpty else {
            completion(nil)
            return
        }
        // The window keeps the last DUO_LM_MAX_CONTEXT_TOKENS ids, so the ids before them change nothing.
        let contextIDs = Array(tokenizer.ids(of: context).suffix(Int(DUO_LM_MAX_CONTEXT_TOKENS)))
        let candidateIDs = readings.map { tokenizer.ids(of: $0.text) }
        let engineScores = readings.map { Double($0.score) }
        let personalParts = readings.map { Double($0.personal) }
        let request = request
        request.lock.lock()
        request.wanted = (contextIDs, candidateIDs, scorer, engineScores, personalParts, completion)
        request.lock.unlock()
        let rule = rule
        worker.async {
            request.lock.lock()
            let wanted = request.wanted
            request.wanted = nil
            request.lock.unlock()
            guard let wanted else { return }
            let started = ProcessInfo.processInfo.systemUptime
            let result = wanted.scorer.scores(contextIDs: wanted.context, candidateIDs: wanted.candidates)
            let milliseconds = (ProcessInfo.processInfo.systemUptime - started) * 1000
            Task { @MainActor in
                switch result {
                case .scores(let scores):
                    let choice = rule.choose(
                        engineScores: wanted.engineScores, logProbabilities: scores.map { $0.logProbability },
                        personalParts: wanted.personalParts)
                    self.statistics.recordRead(milliseconds: milliseconds, changed: choice != 0)
                    wanted.completion(choice)
                case .refused(let reason):
                    self.statistics.recordRefused(reason)
                    wanted.completion(nil)
                case .failed(let reason), .notReady(let reason):
                    self.statistics.recordFailed(reason)
                    self.onEvent(.modelError(reason))
                    wanted.completion(nil)
                }
            }
        }
    }

    func predictions(after context: String, completion: @escaping @MainActor @Sendable ([String]?) -> Void) {
        guard let scorer, let tokenizer else {
            completion(nil)
            return
        }
        let contextIDs = Array(tokenizer.ids(of: context).suffix(Int(DUO_LM_MAX_CONTEXT_TOKENS)))
        let request = predictionRequest
        request.lock.lock()
        request.wanted = (contextIDs, scorer, predictable, tokenizer.entries, completion)
        request.lock.unlock()
        worker.async {
            request.lock.lock()
            let wanted = request.wanted
            request.wanted = nil
            request.lock.unlock()
            guard let wanted else { return }
            let started = ProcessInfo.processInfo.systemUptime
            let result = wanted.scorer.nextTokens(afterIDs: wanted.context)
            let characters = (try? result.get()).map { numbers in
                ChinesePredictionRule.best(of: numbers, predictable: wanted.predictable).map { wanted.entries[Int($0)] }
            }
            let milliseconds = (ProcessInfo.processInfo.systemUptime - started) * 1000
            Task { @MainActor in
                switch result {
                case .success:
                    self.statistics.recordPrediction(milliseconds: milliseconds)
                    wanted.completion(characters)
                case .failure(let error):
                    self.statistics.recordFailed(error.reason)
                    self.onEvent(.modelError(error.reason))
                    wanted.completion(nil)
                }
            }
        }
    }

    /// The counts of the C scorer, while the model is loaded.
    var scorerInfo: duo_lm_scorer_info? {
        guard let scorer else { return nil }
        return worker.sync { scorer.info }
    }

    /// Result lines for the language model test (`duo:lm`), in its format: a name in a column 12
    /// wide, then the facts.
    func reportLines() -> [String] {
        func format(_ value: Double?) -> String { value.map { String(format: "%.1f ms", $0) } ?? "none" }
        let stateText: String
        switch state {
        case .notLoaded: stateText = "not loaded"
        case .loading: stateText = "loading"
        case .ready: stateText = String(format: "loaded in %.0f ms", lastLoad?.milliseconds ?? 0)
        case .loadFailed(let reason): stateText = "load failed: \(reason)"
        case .freed(let reason):
            // The keyboard frees the model at each switch to English, where the test runs, so
            // the line keeps the time of the last load.
            stateText = "freed: \(reason)"
                + (lastLoad.map { String(format: ", the last load took %.0f ms", $0.milliseconds) } ?? ", never loaded")
        }
        let deviceText = device == DUO_LM_DEVICE_GPU ? "GPU (Metal)" : "processor"
        var lines = ["chinese     \(Self.modelResource), \(deviceText), \(Self.threads) threads, \(stateText)"]
        if let load = lastLoad, let before = load.before, let after = load.after {
            lines.append(String(
                format: "chinese     footprint %.1f MB before the load, %.1f MB after it", before.footprintMB, after.footprintMB))
        }
        lines.append(
            "chinese     \(statistics.readCount) requests read by the model, time of each: median "
                + "\(format(statistics.percentileMilliseconds(0.5))), 95th percentile "
                + "\(format(statistics.percentileMilliseconds(0.95))); the model changed the first candidate "
                + "\(statistics.changedCount) times, \(statistics.refusedCount) requests were outside its limits, "
                + "\(statistics.failedCount) gave a model error")
        lines.append(
            "chinese     \(statistics.predictionCount) predictions for the strip, time of each: median "
                + "\(format(statistics.predictionPercentileMilliseconds(0.5))), 95th percentile "
                + "\(format(statistics.predictionPercentileMilliseconds(0.95)))")
        if let problem = statistics.lastProblem { lines.append("chinese     last problem: \(problem)") }
        return lines
    }
}
