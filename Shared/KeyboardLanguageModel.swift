import Foundation
import os

/// The C scorer of LanguageModel/duo_lm_scorer.h with one loaded model.
///
/// One thread at a time uses an object: the thread that loads the model creates it, and the
/// model's worker thread (`LanguageModelWorker`) uses it after that. The object is marked
/// Sendable for that handover.
/// A count that any thread can change and read, such as the loaded models of the process.
final class LiveCount: @unchecked Sendable {
    private let lock = NSLock()
    private var count = 0

    func change(by amount: Int) {
        lock.lock()
        count += amount
        lock.unlock()
    }

    var now: Int {
        lock.lock()
        defer { lock.unlock() }
        return count
    }
}

final class LanguageModelScorer: @unchecked Sendable {
    /// The loaded models in the process now. Each one holds its weights and its cache in memory,
    /// so more than one can pass the memory limit of the keyboard.
    static let live = LiveCount()

    private let handle: OpaquePointer

    /// Loads the model on `device` with the reuse mode `reuse` of the cache. With
    /// `checkTolerance` the scorer also reads every request again from an empty cache and fails a
    /// request whose numbers differ by more (`duo_lm_scorer_set_check`), for the tests. The error
    /// holds the reason when the model does not load.
    init(modelPath: String, threads: Int, reuse: duo_lm_reuse, device: duo_lm_device, checkTolerance: Double?) throws {
        let errorSize = Int(DUO_LM_ERROR_SIZE)
        var error = [CChar](repeating: 0, count: errorSize)
        guard let opened = duo_lm_scorer_open_on(modelPath, Int32(threads), reuse, device, &error, errorSize) else {
            throw LanguageModelError(reason: String(cString: error))
        }
        if let checkTolerance, duo_lm_scorer_set_check(opened, checkTolerance, &error, errorSize) != 1 {
            duo_lm_scorer_close(opened)
            throw LanguageModelError(reason: String(cString: error))
        }
        handle = opened
        Self.live.change(by: 1)
    }

    /// Loads a model whose requests come as token ids (`duo_lm_scorer_open_ids`), such as the
    /// Chinese model. Every window starts with `startToken`. The error holds the reason when the
    /// model does not load.
    init(idsModelPath: String, threads: Int, reuse: duo_lm_reuse, device: duo_lm_device, startToken: Int32) throws {
        let errorSize = Int(DUO_LM_ERROR_SIZE)
        var error = [CChar](repeating: 0, count: errorSize)
        guard let opened = duo_lm_scorer_open_ids(idsModelPath, Int32(threads), reuse, device, startToken, &error, errorSize)
        else {
            throw LanguageModelError(reason: String(cString: error))
        }
        handle = opened
        Self.live.change(by: 1)
    }

    deinit {
        duo_lm_scorer_close(handle)
        Self.live.change(by: -1)
    }

    /// Scores the candidates after the context, all given as token ids, as
    /// `duo_lm_scorer_score_ids` describes. Only a scorer of `init(idsModelPath:...)` takes ids.
    func scores(contextIDs: [Int32], candidateIDs: [[Int32]]) -> CandidateScoringResult {
        let copies = candidateIDs.map { ids -> UnsafeMutablePointer<Int32> in
            let copy = UnsafeMutablePointer<Int32>.allocate(capacity: max(ids.count, 1))
            copy.initialize(from: ids, count: ids.count)
            return copy
        }
        defer { copies.forEach { $0.deallocate() } }
        let pointers: [UnsafePointer<Int32>?] = copies.map { UnsafePointer($0) }
        let counts = candidateIDs.map { Int32($0.count) }
        var scores = [duo_lm_score](repeating: duo_lm_score(), count: candidateIDs.count)
        let errorSize = Int(DUO_LM_ERROR_SIZE)
        var error = [CChar](repeating: 0, count: errorSize)
        let result = contextIDs.withUnsafeBufferPointer { contextBuffer in
            pointers.withUnsafeBufferPointer { pointerBuffer in
                counts.withUnsafeBufferPointer { countBuffer in
                    scores.withUnsafeMutableBufferPointer { scoreBuffer in
                        duo_lm_scorer_score_ids(
                            handle, contextBuffer.baseAddress, Int32(contextIDs.count), pointerBuffer.baseAddress,
                            countBuffer.baseAddress, Int32(candidateIDs.count), scoreBuffer.baseAddress, &error, errorSize)
                    }
                }
            }
        }
        switch result {
        case 1:
            return .scores(scores.map { CandidateScore(logProbability: $0.log_probability, spaceAfter: $0.space_after) })
        case 0:
            return .refused(String(cString: error))
        default:
            return .failed(String(cString: error))
        }
    }

    /// Scores the candidates after the context, as `duo_lm_scorer_score` describes.
    func scores(context: String, candidates: [String]) -> CandidateScoringResult {
        let copies = candidates.map { strdup($0) }
        defer { copies.forEach { free($0) } }
        let pointers = copies.map { UnsafePointer<CChar>($0) }
        var scores = [duo_lm_score](repeating: duo_lm_score(), count: candidates.count)
        let errorSize = Int(DUO_LM_ERROR_SIZE)
        var error = [CChar](repeating: 0, count: errorSize)
        let result = pointers.withUnsafeBufferPointer { pointerBuffer in
            scores.withUnsafeMutableBufferPointer { scoreBuffer in
                duo_lm_scorer_score(
                    handle, context, pointerBuffer.baseAddress, Int32(candidates.count), scoreBuffer.baseAddress,
                    &error, errorSize)
            }
        }
        switch result {
        case 1:
            return .scores(scores.map { CandidateScore(logProbability: $0.log_probability, spaceAfter: $0.space_after) })
        case 0:
            return .refused(String(cString: error))
        default:
            return .failed(String(cString: error))
        }
    }

    /// The natural log of the probability of every token right after the context
    /// (`duo_lm_scorer_next`), one number per token of the vocabulary. The error holds the reason
    /// when the model or the tokenizer did not do its part.
    func nextTokens(after context: String) -> Result<[Float], LanguageModelError> {
        let count = Int(duo_lm_scorer_get_info(handle).vocabulary)
        var numbers = [Float](repeating: 0, count: count)
        let errorSize = Int(DUO_LM_ERROR_SIZE)
        var error = [CChar](repeating: 0, count: errorSize)
        let result = numbers.withUnsafeMutableBufferPointer { buffer in
            duo_lm_scorer_next(handle, context, buffer.baseAddress, Int32(count), &error, errorSize)
        }
        return result == 1 ? .success(numbers) : .failure(LanguageModelError(reason: String(cString: error)))
    }

    /// The natural log of the probability of every token right after the context ids
    /// (`duo_lm_scorer_next_ids`), one number per token of the vocabulary. Only a scorer of
    /// `init(idsModelPath:...)` takes ids.
    func nextTokens(afterIDs contextIDs: [Int32]) -> Result<[Float], LanguageModelError> {
        let count = Int(duo_lm_scorer_get_info(handle).vocabulary)
        var numbers = [Float](repeating: 0, count: count)
        let errorSize = Int(DUO_LM_ERROR_SIZE)
        var error = [CChar](repeating: 0, count: errorSize)
        let result = contextIDs.withUnsafeBufferPointer { contextBuffer in
            numbers.withUnsafeMutableBufferPointer { buffer in
                duo_lm_scorer_next_ids(
                    handle, contextBuffer.baseAddress, Int32(contextIDs.count), buffer.baseAddress, Int32(count), &error,
                    errorSize)
            }
        }
        return result == 1 ? .success(numbers) : .failure(LanguageModelError(reason: String(cString: error)))
    }

    var info: duo_lm_scorer_info { duo_lm_scorer_get_info(handle) }
}

struct LanguageModelError: Error, Equatable {
    let reason: String
}

/// The thread that runs every call of the keyboard's model, one call at a time, in the order of
/// the requests. The main thread hands it work, so a letter key never waits for the model.
/// The thread has a stack of 2 MB, as llama.cpp needs at the load.
final class LanguageModelWorker: @unchecked Sendable {
    private let condition = NSCondition()
    private var jobs: [() -> Void] = []
    private var stopped = false

    init() {
        let thread = Thread { [self] in run() }
        thread.stackSize = 2 << 20
        thread.qualityOfService = .userInitiated
        thread.name = "language model"
        thread.start()
    }

    /// Runs `job` after the jobs before it, and returns at once.
    func async(_ job: @escaping () -> Void) {
        condition.lock()
        precondition(!stopped, "a job came after the worker stopped")
        jobs.append(job)
        condition.signal()
        condition.unlock()
    }

    /// Runs `job` after the jobs before it, and waits for its result. A job that ran before it
    /// has let go of everything it held by then.
    func sync<T>(_ job: @escaping () -> T) -> T {
        let box = SyncResult<T>()
        let done = DispatchSemaphore(value: 0)
        async {
            box.value = job()
            done.signal()
        }
        done.wait()
        guard let value = box.value else { preconditionFailure("the job gave no result") }
        return value
    }

    /// Ends the thread after the jobs it holds.
    func stop() {
        condition.lock()
        stopped = true
        condition.signal()
        condition.unlock()
    }

    private func run() {
        while true {
            condition.lock()
            while jobs.isEmpty && !stopped { condition.wait() }
            if jobs.isEmpty {
                condition.unlock()
                return
            }
            let job = jobs.removeFirst()
            condition.unlock()
            job()
        }
    }
}

/// The result of `LanguageModelWorker.sync`, which the worker thread writes before the caller reads it.
private final class SyncResult<T>: @unchecked Sendable {
    var value: T?
}

/// The scores that the worker read while a word was typed, and the prompt it reads next.
/// `wanted` is shared between threads under the lock. `ready` belongs to the worker thread.
private final class ScoresReadAhead: @unchecked Sendable {
    /// The prompts of the last letters typed, so a space right after a fast letter still finds them.
    static let keptCount = 4
    let lock = NSLock()
    var wanted: (prompt: LanguageModelPrompt, scorer: LanguageModelScorer)?
    var ready: [(prompt: LanguageModelPrompt, scores: CandidateScoringResult)] = []
}

/// Gives the numbers of a language model for the predicted words of the prediction strip.
@MainActor
protocol NextTokenScoring: AnyObject {
    /// Asks for the natural log of the probability of every token right after `context`, one
    /// number per token of the vocabulary. `completion` runs on the main thread with the numbers.
    /// It runs with nil when no model is loaded, and when the model fails. A later request takes
    /// the place of a request that the model has not started yet, and the completion of that
    /// earlier request never runs.
    func nextTokens(after context: String, completion: @escaping @MainActor @Sendable ([Float]?) -> Void)
}

/// The request for next-token numbers that the worker reads next. `wanted` is shared between
/// threads under the lock.
private final class NextTokenRequest: @unchecked Sendable {
    let lock = NSLock()
    var wanted: (context: String, scorer: LanguageModelScorer, completion: @MainActor @Sendable ([Float]?) -> Void)?
}

/// The memory of this process, as iOS counts it against the limit of a keyboard.
struct ProcessMemory: Equatable, Sendable {
    static let bytesPerMB = 1_048_576.0

    /// The footprint: the value iOS holds against the limit.
    let footprintMB: Double
    /// The highest footprint of the process so far.
    let highestMB: Double
    /// The memory iOS still allows the process. The simulator does not set a limit and gives 0.
    let availableMB: Double

    /// The memory now, or nil when iOS refuses to say.
    static func now() -> ProcessMemory? {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
        let result = withUnsafeMutablePointer(to: &info) { pointer in
            pointer.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
            }
        }
        guard result == KERN_SUCCESS else { return nil }
        return ProcessMemory(
            footprintMB: Double(info.phys_footprint) / bytesPerMB,
            highestMB: Double(info.ledger_phys_footprint_peak) / bytesPerMB,
            availableMB: Double(os_proc_available_memory()) / bytesPerMB)
    }

    /// The memory in the words of the language model test's memory lines.
    var description: String {
        String(format: "footprint %.1f MB, highest %.1f MB, still allowed %.1f MB", footprintMB, highestMB, availableMB)
    }
}

/// A change of the language model that the space bar names.
enum LanguageModelEvent: Equatable {
    case ready
    /// The model did not load, for the reason given.
    case loadFailed(String)
    /// The model was freed, for the reason given, such as a memory warning.
    case freed(String)
    /// The model or its tokenizer did not score a correction, for the reason given.
    case modelError(String)
}

/// The time of a load, and the memory right before and right after it.
struct LanguageModelLoadMeasurement: Equatable, Sendable {
    let milliseconds: Double
    let before: ProcessMemory?
    let after: ProcessMemory?
}

/// The result of a load, which the loading thread hands to the main thread.
struct LanguageModelLoadOutcome: Sendable {
    let scorer: LanguageModelScorer?
    let error: String?
    let measurement: LanguageModelLoadMeasurement
}

/// Loads the language model of the English corrections.
@MainActor
protocol LanguageModelLoading: AnyObject {
    /// Starts a load on a thread of its own, unless the model is loaded or loading.
    func loadInBackground()
    /// Frees the model without a notice on the space bar, because the person switched to Chinese.
    func unloadForOtherLanguage()
}

/// The language model of the English corrections: the SmolLM2-135M fine-tune of the bundle,
/// loaded once and kept loaded until a memory warning frees it.
///
/// The keyboard and the app run the model on the GPU through llama.cpp's Metal device. On the
/// iPhone Duo the candidate part takes 18.9 ms in the median there, against 57.9 ms on the
/// processor (docs/model-speed-results.md). The tests run on the processor, because llama.cpp's
/// Metal device does not load the model in the simulator.
///
/// While the person types a word, the keyboard asks the model to read the prompt of the word as
/// typed so far (`readAhead`). The worker thread reads the latest such prompt. When the space
/// press asks for the same prompt, its scores are ready, and the space press does not wait for
/// the model. These scores equal the scores of a read at the space press.
///
/// The keyboard asks for a load when it appears in English and when the person switches to
/// English, so Chinese typing never loads the model. A correction made before the model is
/// ready keeps the engine's choice. A model that does not load is named on the space bar.
@MainActor
final class KeyboardLanguageModel: CandidateScoring, LanguageModelLoading, NextTokenScoring {
    /// Threads of each call of the model, the count measured on the iPhone Duo. On the GPU the
    /// processor runs only the operations that the GPU device refuses.
    nonisolated static let threads = 2

    /// The rule of the bundled model: the setting of scripts/lm-domain/candidate.json, which the
    /// one read of the confirmation set confirmed (docs/lm-domain-results.md). The weight is 1.5.
    /// A move away from the text as typed needs a lead of 1, a move back to it 4, and a move
    /// between two corrections 2. The model reads the typed format of `LanguageModelPrompt.make`.
    /// The apostrophe step has the scope and score of `RerankRule.distilgpt2WithApostrophes`
    /// (docs/apostrophe-words-design.md). It reads the stock prompt, at the lead 0.5 of
    /// candidate.json.
    ///
    /// One margin is not from candidate.json: a move back to typed text with a word that the
    /// lexicon and its supplement do not hold needs a lead of 12. With the lead 4 the model
    /// brought "thst" back in place of "that" (scripts/a-slip-check/README.md).
    nonisolated static let rule = RerankRule(
        weight: 1.5, marginFromTyped: 1, marginToTyped: 4, marginOther: 2, usesSpaceAfter: true,
        apostrophe: RerankRule.ApostropheStep(scope: .firstWordOfSpan, score: .modelLessSlipCost, margin: 0.5, prompt: .stock),
        marginToTypedUnknown: 12)

    /// The reuse of the model's cache between requests, picked by the rule of
    /// docs/kv-reuse-design.md: the anchored window with two slots (docs/kv-reuse-results.md).
    nonisolated static let reuse = duo_lm_reuse(mode: DUO_LM_REUSE_ANCHOR, slots: 2)

    /// The keyboards (`KeyboardViewController`) alive in the process now. iOS makes a new one
    /// each time the keyboard appears, in the same process, and may keep the earlier ones.
    nonisolated static let keyboards = LiveCount()

    /// The name of the reuse mode in the report of the language model test.
    nonisolated static var reuseName: String {
        switch reuse.mode {
        case DUO_LM_REUSE_NONE: return "none"
        case DUO_LM_REUSE_PREFIX: return "prefix"
        case DUO_LM_REUSE_SHIFT: return "shift"
        case DUO_LM_REUSE_ANCHOR: return "anchor"
        default: preconditionFailure("an unknown reuse mode \(reuse.mode.rawValue)")
        }
    }

    enum State: Equatable {
        case notLoaded
        case loading
        case ready
        case loadFailed(String)
        case freed(String)
    }

    private(set) var state: State = .notLoaded
    /// The loaded model. Only the worker thread calls it.
    private var scorer: LanguageModelScorer?
    private let worker = LanguageModelWorker()
    private let readAheadScores = ScoresReadAhead()
    /// Requests that reached the loaded model, and those whose scores were ready from the typing.
    private(set) var requestCount = 0
    private(set) var readyFromTypingCount = 0
    private let nextTokenRequest = NextTokenRequest()
    /// Requests for next-token numbers that reached the loaded model.
    private(set) var nextTokenRequestCount = 0
    /// Counts the loads, so a load that ends after a memory warning freed its model is dropped.
    private var generation = 0
    /// The model file, or nil when the bundle does not hold it.
    let modelPath: String?
    let modelName: String
    /// The device that runs the model: the GPU in the keyboard and the app, the processor in the tests.
    let device: duo_lm_device
    /// The tolerance of the check of the cache, or nil without the check. Only tests set it.
    let cacheCheckTolerance: Double?
    /// Receives each change of the model on the main thread.
    var onEvent: (LanguageModelEvent) -> Void = { _ in }

    /// The last load that worked: its time, and the memory right before and right after it.
    private(set) var lastLoad: LanguageModelLoadMeasurement?
    /// The memory right after the first correction that the model read, when the model's
    /// buffers for scores exist.
    private(set) var afterFirstScore: ProcessMemory?

    init(modelPath: String?, modelName: String, device: duo_lm_device, cacheCheckTolerance: Double?) {
        self.modelPath = modelPath
        self.modelName = modelName
        self.device = device
        self.cacheCheckTolerance = cacheCheckTolerance
    }

    deinit {
        worker.stop()
    }

    /// The model file of the bundle. scripts/ci/fetch_language_model.sh downloads it before the build.
    /// The keyboard passes nil: the check of the cache reads every request twice.
    static func bundled(device: duo_lm_device, cacheCheckTolerance: Double?) -> KeyboardLanguageModel {
        let name = BundledLanguageModelTest.modelResource
        return KeyboardLanguageModel(
            modelPath: Bundle(for: KeyboardLanguageModel.self).path(forResource: name, ofType: "gguf"),
            modelName: name, device: device, cacheCheckTolerance: cacheCheckTolerance)
    }

    private nonisolated static func open(
        path: String?, name: String, device: duo_lm_device, checkTolerance: Double?
    ) -> LanguageModelLoadOutcome {
        let before = ProcessMemory.now()
        let started = ProcessInfo.processInfo.systemUptime
        guard let path else {
            return LanguageModelLoadOutcome(
                scorer: nil, error: "\(name).gguf is missing from the bundle",
                measurement: LanguageModelLoadMeasurement(milliseconds: 0, before: before, after: before))
        }
        do {
            let scorer = try LanguageModelScorer(
                modelPath: path, threads: threads, reuse: reuse, device: device, checkTolerance: checkTolerance)
            let milliseconds = (ProcessInfo.processInfo.systemUptime - started) * 1000
            return LanguageModelLoadOutcome(
                scorer: scorer, error: nil,
                measurement: LanguageModelLoadMeasurement(milliseconds: milliseconds, before: before, after: ProcessMemory.now()))
        } catch let error as LanguageModelError {
            return LanguageModelLoadOutcome(
                scorer: nil, error: error.reason,
                measurement: LanguageModelLoadMeasurement(milliseconds: 0, before: before, after: ProcessMemory.now()))
        } catch {
            return LanguageModelLoadOutcome(
                scorer: nil, error: "\(error)",
                measurement: LanguageModelLoadMeasurement(milliseconds: 0, before: before, after: ProcessMemory.now()))
        }
    }

    /// The reason that holds the model freed, such as a running speed test. While it is set, a
    /// request to load does nothing.
    private(set) var heldReason: String?
    /// Load threads that have not handed their outcome to the main thread yet. A load that a
    /// memory warning or a hold dropped still holds its model until then.
    private(set) var runningLoads = 0
    private var onNoRunningLoad: [@MainActor () -> Void] = []

    /// Frees the model and keeps it freed until `release()`. Calls `ready` on the main thread once
    /// no load thread holds a model any more, so the caller has the memory to itself.
    func hold(reason: String, ready: @escaping @MainActor () -> Void) {
        heldReason = reason
        unload(reason: reason)
        if runningLoads == 0 {
            ready()
        } else {
            onNoRunningLoad.append(ready)
        }
    }

    /// Ends a hold. The model loads again at the next request to load.
    func release() {
        heldReason = nil
    }

    func loadInBackground() {
        if heldReason != nil { return }
        switch state {
        case .loading, .ready: return
        case .notLoaded, .loadFailed, .freed: break
        }
        generation += 1
        let loadGeneration = generation
        state = .loading
        runningLoads += 1
        let path = modelPath
        let name = modelName
        let checkTolerance = cacheCheckTolerance
        let device = device
        // A new thread gets a stack of 512 KB, and llama.cpp gets 2 MB here, as in the test.
        let thread = Thread { @Sendable in
            let outcome = KeyboardLanguageModel.open(path: path, name: name, device: device, checkTolerance: checkTolerance)
            Task { @MainActor in
                self.finishLoad(outcome, generation: loadGeneration)
                self.endRunningLoad()
            }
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
        let outcome = Self.open(path: modelPath, name: modelName, device: device, checkTolerance: cacheCheckTolerance)
        finishLoad(outcome, generation: generation)
        if let error = outcome.error {
            throw LanguageModelError(reason: error)
        }
    }

    private func finishLoad(_ outcome: LanguageModelLoadOutcome, generation loadGeneration: Int) {
        // A memory warning freed the model while it loaded, so the new model goes away at once.
        guard loadGeneration == generation, state == .loading else { return }
        if let scorer = outcome.scorer {
            self.scorer = scorer
            lastLoad = outcome.measurement
            state = .ready
            onEvent(.ready)
        } else {
            let reason = outcome.error ?? "the scorer gave no reason"
            state = .loadFailed(reason)
            onEvent(.loadFailed(reason))
        }
    }

    /// Counts a load thread as done. The callers of `hold` run in a later turn of the main
    /// thread, after the task that ended the load has let go of the outcome and its model.
    private func endRunningLoad() {
        runningLoads -= 1
        guard runningLoads == 0, !onNoRunningLoad.isEmpty else { return }
        let waiting = onNoRunningLoad
        onNoRunningLoad = []
        Task { @MainActor in
            for ready in waiting { ready() }
        }
    }

    func unloadForOtherLanguage() {
        unload(reason: "the keyboard types Chinese", announced: false)
    }

    /// Frees the model, as on a memory warning. The next load starts over. The call returns after
    /// the worker thread let go of the model. With `announced` the space bar names the reason.
    func unload(reason: String, announced: Bool = true) {
        switch state {
        case .ready, .loading:
            generation += 1
            scorer = nil
            let readAhead = readAheadScores
            let nextRequest = nextTokenRequest
            worker.sync {
                readAhead.lock.lock()
                readAhead.wanted = nil
                readAhead.lock.unlock()
                readAhead.ready.removeAll()
                nextRequest.lock.lock()
                nextRequest.wanted = nil
                nextRequest.lock.unlock()
            }
            state = .freed(reason)
            if announced { onEvent(.freed(reason)) }
        case .notLoaded, .loadFailed, .freed:
            return
        }
    }

    /// Asks the worker thread to read `prompt` before the space press asks for it. A later call
    /// takes the place of a prompt that the worker has not started yet.
    func readAhead(_ prompt: LanguageModelPrompt) {
        guard let scorer else { return }
        let readAhead = readAheadScores
        readAhead.lock.lock()
        readAhead.wanted = (prompt, scorer)
        readAhead.lock.unlock()
        worker.async {
            readAhead.lock.lock()
            let wanted = readAhead.wanted
            readAhead.wanted = nil
            readAhead.lock.unlock()
            guard let wanted, !readAhead.ready.contains(where: { $0.prompt == wanted.prompt }) else { return }
            let result = wanted.scorer.scores(context: wanted.prompt.context, candidates: wanted.prompt.candidates)
            // A refused or failed prompt is read again at the space press, which reports it.
            guard case .scores = result else { return }
            readAhead.ready.append((wanted.prompt, result))
            if readAhead.ready.count > ScoresReadAhead.keptCount { readAhead.ready.removeFirst() }
        }
    }

    /// Asks the worker thread for the model's numbers of the predicted words. The worker reads
    /// the latest request only: the strip shows the words of one text at a time.
    func nextTokens(after context: String, completion: @escaping @MainActor @Sendable ([Float]?) -> Void) {
        guard let scorer else {
            completion(nil)
            return
        }
        nextTokenRequestCount += 1
        let request = nextTokenRequest
        request.lock.lock()
        request.wanted = (context, scorer, completion)
        request.lock.unlock()
        worker.async {
            request.lock.lock()
            let wanted = request.wanted
            request.wanted = nil
            request.lock.unlock()
            guard let wanted else { return }
            let result = wanted.scorer.nextTokens(after: wanted.context)
            Task { @MainActor in
                switch result {
                case .success(let numbers):
                    wanted.completion(numbers)
                case .failure(let error):
                    self.onEvent(.modelError(error.reason))
                    wanted.completion(nil)
                }
            }
        }
    }

    func score(_ prompt: LanguageModelPrompt) -> CandidateScoringResult {
        guard let scorer else {
            switch state {
            case .notLoaded: return .notReady("the model is not loaded")
            case .loading: return .notReady("the model is loading")
            case .loadFailed(let reason): return .notReady("the model did not load: \(reason)")
            case .freed(let reason): return .notReady("the model was freed: \(reason)")
            case .ready: preconditionFailure("a ready model has a scorer")
            }
        }
        let readAhead = readAheadScores
        // The worker reads the prompts before this one first, so a read of this prompt that
        // the typing started ends before the lookup.
        let (result, wasReady) = worker.sync { () -> (CandidateScoringResult, Bool) in
            if let found = readAhead.ready.first(where: { $0.prompt == prompt }) { return (found.scores, true) }
            return (scorer.scores(context: prompt.context, candidates: prompt.candidates), false)
        }
        requestCount += 1
        if wasReady { readyFromTypingCount += 1 }
        if case .scores = result, afterFirstScore == nil {
            afterFirstScore = ProcessMemory.now()
        }
        return result
    }

    /// The counts of the C scorer, while a model is loaded.
    var scorerInfo: duo_lm_scorer_info? {
        guard let scorer else { return nil }
        return worker.sync { scorer.info }
    }

    /// Result lines for the language model test (`duo:lm`), in its format: a name in a column
    /// 12 wide, then the facts. LanguageModelTest.swift describes the "reranker" lines.
    func reportLines(statistics: RerankStatistics) -> [String] {
        func format(_ value: Double?) -> String { value.map { String(format: "%.1f ms", $0) } ?? "none" }
        var lines: [String] = []
        let stateText: String
        switch state {
        case .notLoaded: stateText = "not loaded"
        case .loading: stateText = "loading"
        case .ready: stateText = String(format: "loaded in %.0f ms", lastLoad?.milliseconds ?? 0)
        case .loadFailed(let reason): stateText = "load failed: \(reason)"
        case .freed(let reason):
            // The keyboard frees the model at each switch to Chinese, so the line keeps the time
            // of the last load.
            stateText = "freed: \(reason)"
                + (lastLoad.map { String(format: ", the last load took %.0f ms", $0.milliseconds) } ?? ", never loaded")
        }
        let deviceText: String
        switch device {
        case DUO_LM_DEVICE_GPU: deviceText = "GPU (Metal)"
        case DUO_LM_DEVICE_CPU: deviceText = "processor"
        default: preconditionFailure("an unknown device \(device.rawValue)")
        }
        lines.append("reranker    \(modelName), \(deviceText), \(Self.threads) threads, \(stateText)")
        if let load = lastLoad, let before = load.before, let after = load.after {
            var memory = String(
                format: "reranker    footprint %.1f MB before the load, %.1f MB after it", before.footprintMB,
                after.footprintMB)
            if let first = afterFirstScore {
                memory += String(format: ", %.1f MB after the first correction", first.footprintMB)
            }
            lines.append(memory)
        }
        if let memory = ProcessMemory.now() {
            lines.append(
                "reranker    memory now: \(memory.description), \(LanguageModelScorer.live.now) models loaded "
                    + "in the process, \(Self.keyboards.now) keyboards alive")
        }
        lines.append(
            "reranker    \(statistics.readCount) corrections read by the model, time added to each space press: "
                + "mean \(format(statistics.meanMilliseconds)), median \(format(statistics.percentileMilliseconds(0.5))), "
                + "95th percentile \(format(statistics.percentileMilliseconds(0.95))), "
                + "worst \(format(statistics.readCount > 0 ? statistics.worstMilliseconds : nil))")
        lines.append(
            "reranker    the model changed \(statistics.changedCount) of \(statistics.readCount) choices, "
                + "\(statistics.notReadyCount) corrections came while the model was not ready, "
                + "\(statistics.refusedCount) were outside its limits, \(statistics.failedCount) gave a model error")
        lines.append(
            "reranker    \(readyFromTypingCount) of \(requestCount) requests had their scores ready from the typing, "
                + "read while the word was typed")
        if let info = scorerInfo {
            lines.append(
                "reranker    start token \(info.start_token), \(info.requests) requests, \(info.tokens_read) tokens read, "
                    + "\(info.space_repairs) space and \(info.line_break_repairs) line break tokens put in place of -1")
            let share = info.window_tokens > 0
                ? String(format: "%.1f%%", 100 * Double(info.window_tokens_reused) / Double(info.window_tokens)) : "none"
            lines.append(
                "reranker    context tokens reused from the cache: \(info.window_tokens_reused) of \(info.window_tokens) "
                    + "(\(share)), reuse mode \(Self.reuseName), \(Self.reuse.slots) slots")
        }
        if let problem = statistics.lastProblem {
            lines.append("reranker    last problem: \(problem)")
        }
        if let now = ProcessMemory.now() {
            lines.append("memory      before the test, with the keyboard's model: \(now.description)")
        }
        return lines
    }
}
