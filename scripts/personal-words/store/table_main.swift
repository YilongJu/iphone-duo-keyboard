// Replays Tests/personal-table-vectors.tsv against Shared/PersonalLearning.swift, then runs the unit
// tests of Tests/PersonalLearningTests.swift (all but the one that reads the vectors from the test
// bundle). run_table_check.sh compiles this file with those files.
// Arguments: the repository root, and optionally another vectors file.
import Foundation
import XCTest

let arguments = CommandLine.arguments
guard arguments.count >= 2 else {
    print("usage: check ROOT [VECTORS]")
    exit(2)
}
let vectorsPath = arguments.count >= 3 ? arguments[2] : arguments[1] + "/Tests/personal-table-vectors.tsv"
let text = try String(contentsOfFile: vectorsPath, encoding: .utf8)
let started = Date()
let result = PersonalTableVectorReplay.run(text)
print("vectors \(vectorsPath): \(result.cases) cases, \(result.units) units, \(result.checks) tables, "
      + "\(result.failures.count) failures, \(String(format: "%.1f", Date().timeIntervalSince(started))) s")
for failure in result.failures.prefix(20) { print("  " + failure) }
if !result.failures.isEmpty || result.cases == 0 { exit(1) }

PersonalLearningSettings.keyboard.validate()
print("PersonalLearningSettings.keyboard is valid")

let unitTests: [(String, (PersonalLearningTests) -> () throws -> Void)] = [
    ("testTheKeyboardSettingsAreValid", PersonalLearningTests.testTheKeyboardSettingsAreValid),
    ("testAFixedWordIsAWordWhoseCharactersTheFirstCandidateDidNotShow",
     PersonalLearningTests.testAFixedWordIsAWordWhoseCharactersTheFirstCandidateDidNotShow),
    ("testTheIncrementsOfAUnitFollowCountFirstAndIncrementBy",
     PersonalLearningTests.testTheIncrementsOfAUnitFollowCountFirstAndIncrementBy),
    ("testShortWordsGetTheShortScaleUnlessTheyWereFixed", PersonalLearningTests.testShortWordsGetTheShortScaleUnlessTheyWereFixed),
    ("testAWordHasNoValueBeforeMinFixes", PersonalLearningTests.testAWordHasNoValueBeforeMinFixes),
    ("testUntouchedValuesDecayOnlyAtARebuild", PersonalLearningTests.testUntouchedValuesDecayOnlyAtARebuild),
    ("testAWordOutsideTheLexiconCountsButHasNoTableEntry",
     PersonalLearningTests.testAWordOutsideTheLexiconCountsButHasNoTableEntry),
    ("testThePairWordGetsZeroOrMinusInfinityInTheEngineTable",
     PersonalLearningTests.testThePairWordGetsZeroOrMinusInfinityInTheEngineTable),
    ("testRenumberComputesTheTableWithTheNewNumbers", PersonalLearningTests.testRenumberComputesTheTableWithTheNewNumbers),
    ("testAUnitWaitsForTheNextCommit", PersonalLearningTests.testAUnitWaitsForTheNextCommit),
    ("testAWordReadAgainLeavesTheWaitingUnitAndTheRedoStateComesBack",
     PersonalLearningTests.testAWordReadAgainLeavesTheWaitingUnitAndTheRedoStateComesBack),
    ("testATakeBackOfACorrectionCountsTheTypedWordAsAPick",
     PersonalLearningTests.testATakeBackOfACorrectionCountsTheTypedWordAsAPick),
]
// XCTMain reads its arguments as a test filter, so it gets the program name only.
XCTMain([testCase(unitTests)], arguments: [arguments[0]])
