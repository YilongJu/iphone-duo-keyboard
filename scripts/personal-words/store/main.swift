// Replays Tests/personal-words-vectors.tsv against Shared/PersonalWords.swift, then runs the unit
// tests of Tests/PersonalWordsTests.swift (all but the one that reads the vectors from the test
// bundle). run_check.sh compiles this file with those two files.
// Arguments: the repository root, and optionally another vectors file.
import Foundation
import XCTest

let arguments = CommandLine.arguments
guard arguments.count >= 2 else {
    print("usage: check ROOT [VECTORS]")
    exit(2)
}
let vectorsPath = arguments.count >= 3 ? arguments[2] : arguments[1] + "/Tests/personal-words-vectors.tsv"
let text = try String(contentsOfFile: vectorsPath, encoding: .utf8)
let result = PersonalWordsVectorReplay.run(text)
print("vectors \(vectorsPath): \(result.cases) cases, \(result.checks) checks, \(result.failures.count) failures")
for failure in result.failures.prefix(20) { print("  " + failure) }
if !result.failures.isEmpty || result.cases == 0 { exit(1) }

let unitTests: [(String, (PersonalWordsTests) -> () throws -> Void)] = [
    ("testKeysKeepTheLanguageTheLettersAndLowerCaseEnglish", PersonalWordsTests.testKeysKeepTheLanguageTheLettersAndLowerCaseEnglish),
    ("testACountLosesHalfItsWeightAfterHalfLifeTicks", PersonalWordsTests.testACountLosesHalfItsWeightAfterHalfLifeTicks),
    ("testAWordHasNoValueBeforeMinUses", PersonalWordsTests.testAWordHasNoValueBeforeMinUses),
    ("testValuesStopAtTheCap", PersonalWordsTests.testValuesStopAtTheCap),
    ("testTheStoreDropsTheLowestDecayedCountAboveTheCapacity", PersonalWordsTests.testTheStoreDropsTheLowestDecayedCountAboveTheCapacity),
    ("testTheMassIsTheSumOfTheDecayedCounts", PersonalWordsTests.testTheMassIsTheSumOfTheDecayedCounts),
    ("testACountReachesTheStoreOnlyWhenItSettles", PersonalWordsTests.testACountReachesTheStoreOnlyWhenItSettles),
    ("testATakeBackRecordsTheTypedWordInsteadOfTheCorrection", PersonalWordsTests.testATakeBackRecordsTheTypedWordInsteadOfTheCorrection),
    ("testTheStoreComesBackFromItsFileWithTheSameNumbers", PersonalWordsTests.testTheStoreComesBackFromItsFileWithTheSameNumbers),
    ("testABrokenFileStopsTheLoad", PersonalWordsTests.testABrokenFileStopsTheLoad),
]
// XCTMain reads its arguments as a test filter, so it gets the program name only.
XCTMain([testCase(unitTests)], arguments: [arguments[0]])
