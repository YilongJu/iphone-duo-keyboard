import UIKit

/// Text rules shared by the keyboard extension and the in-app preview.
enum KeyboardTextLogic {
    /// True when the next letter should be upper case, given the text before the cursor.
    static func shouldAutoCapitalize(before: String?, type: UITextAutocapitalizationType) -> Bool {
        switch type {
        case .none:
            return false
        case .allCharacters:
            return true
        case .words:
            guard let last = before?.last else { return true }
            return last.isWhitespace
        case .sentences:
            guard let before, !before.isEmpty else { return true }
            guard let last = before.last else { return true }
            if last.isNewline { return true }
            guard last.isWhitespace else { return false }
            let trimmed = before.reversed().drop(while: { $0 == " " || $0 == "\t" })
            guard let sentenceEnd = trimmed.first else { return true }
            if sentenceEnd == "." {
                return !periodEndsNoSentence(String(trimmed.reversed()))
            }
            return sentenceEnd == "!" || sentenceEnd == "?" || sentenceEnd.isNewline
        @unknown default:
            return false
        }
    }

    /// Abbreviations whose period does not end a sentence, so the next word keeps its small
    /// letter: "e.g. this", "etc. and", "et al. found". A capital in the typed abbreviation does
    /// not matter.
    static let abbreviationsWithoutSentenceEnd: Set<String> = [
        "e.g.", "eg.", "i.e.", "ie.", "etc.", "et al.", "vs.", "cf.", "approx.", "incl.", "esp.", "viz.",
    ]

    /// True when the period at the end of `text` belongs to an abbreviation of
    /// `abbreviationsWithoutSentenceEnd`, or is the last of two or more periods, as in "wait...".
    static func periodEndsNoSentence(_ text: String) -> Bool {
        if text.hasSuffix("..") { return true }
        let lower = text.lowercased()
        return abbreviationsWithoutSentenceEnd.contains { abbreviation in
            guard lower.hasSuffix(abbreviation) else { return false }
            // The abbreviation starts the text, or follows a space or an opening sign.
            guard let preceding = lower.dropLast(abbreviation.count).last else { return true }
            return preceding.isWhitespace || "([{\"'\u{201C}\u{2018}".contains(preceding)
        }
    }

    /// True when a second space should turn the previous space into a period and a space.
    static func shouldReplaceDoubleSpace(before: String?) -> Bool {
        guard let before, before.hasSuffix(" ") else { return false }
        guard let previous = before.dropLast().last else { return false }
        return previous.isLetter || previous.isNumber || ")]\"'".contains(previous)
    }

    /// Cursor movement for the home, end, up and down keys, as an offset from the cursor.
    /// The offset counts UTF-16 units, the unit `adjustTextPosition(byCharacterOffset:)` uses.
    ///
    /// A line here is the text between two line breaks. iOS does not tell a keyboard where a
    /// long paragraph wraps on screen, so up and down move between paragraphs' lines only.
    static func cursorOffset(for command: EditCommand, before: String, after: String) -> Int {
        let lineStart = before.lastIndex(where: { $0.isNewline }).map { before.index(after: $0) } ?? before.startIndex
        let column = before[lineStart...].utf16.count
        let lineEnd = after.firstIndex(where: { $0.isNewline }) ?? after.endIndex
        let rest = after[..<lineEnd].utf16.count
        switch command {
        case .lineStart:
            return -column
        case .lineEnd:
            return rest
        case .lineUp:
            guard lineStart > before.startIndex else { return -column }
            let head = before[..<before.index(before: lineStart)]
            let previousStart = head.lastIndex(where: { $0.isNewline }).map { head.index(after: $0) } ?? head.startIndex
            let previousLength = head[previousStart...].utf16.count
            return -(column + 1 + max(previousLength - column, 0))
        case .lineDown:
            guard lineEnd < after.endIndex else { return rest }
            let tail = after[after.index(after: lineEnd)...]
            let nextEnd = tail.firstIndex(where: { $0.isNewline }) ?? tail.endIndex
            let nextLength = tail[..<nextEnd].utf16.count
            return rest + 1 + min(column, nextLength)
        case .cut, .copy, .paste, .selectAll, .deleteForward, .toggleLanguage, .lockLanguage, .undo, .redo:
            return 0
        }
    }

    // MARK: Word delete

    /// The count of characters that shift with the backspace deletes before the cursor: the
    /// last word, with the spaces and marks after it. "Hello, world! " loses "world! ".
    ///
    /// The system's word boundaries find the word (`NSString` by words), the same boundaries a
    /// text view of iOS uses to move by words. They keep "don't" as one word, and they cut
    /// Chinese text into dictionary words, so "我们去公园。" loses "公园。".
    /// A delete never crosses a line break: a line break before the cursor goes alone, and
    /// text after a line break with no word goes back to the line break.
    static func wordDeleteLength(before text: String) -> Int {
        guard let last = text.last else { return 0 }
        if last.isNewline { return 1 }
        let lineStart = text.lastIndex(where: { $0.isNewline }).map { text.index(after: $0) } ?? text.startIndex
        let line = String(text[lineStart...])
        let ns = line as NSString
        var lastWord: NSRange?
        ns.enumerateSubstrings(
            in: NSRange(location: 0, length: ns.length), options: [.byWords, .reverse, .substringNotRequired]
        ) { _, range, _, stop in
            lastWord = range
            stop.pointee = true
        }
        guard let lastWord else { return line.count }
        guard let word = Range(lastWord, in: line) else {
            preconditionFailure("The word at \(lastWord) does not fall on characters of \(line.debugDescription)")
        }
        return line[word.lowerBound...].count
    }

    // MARK: Space before a mark

    /// The ASCII marks. A mark is a punctuation character that follows a word with no space
    /// between the two. A percent sign is not a mark. A straight quotation mark is not in this
    /// set, because one character opens and closes a quotation. `spaceRemoval` reads it as a
    /// mark only when it closes a quotation.
    static let asciiMarks: Set<Character> = [",", ".", "?", "!", ";", ":", ")", "]", "}"]

    /// The marks that Chinese mode types: the full-width comma, period, question mark,
    /// exclamation mark, semicolon and colon, the list comma, and the closing forms of the
    /// bracket, the title mark and the two quotation marks. The opening forms are not marks.
    static let chineseMarks: Set<Character> = [
        "\u{FF0C}", "\u{3002}", "\u{FF1F}", "\u{FF01}", "\u{FF1B}", "\u{FF1A}", "\u{3001}",
        "\u{FF09}", "\u{300B}", "\u{201D}", "\u{2019}",
    ]

    static let marks: Set<Character> = asciiMarks.union(chineseMarks)

    /// The Chinese marks that the punctuation keys type in Chinese mode, by the ASCII character of
    /// the key. The two quote keys are in `chineseMark(forKey:doubleQuoteIsOpen:singleQuoteIsOpen:)`.
    /// Every other key types its own character in Chinese mode too.
    static let chinesePunctuation: [String: String] = [
        ",": "\u{FF0C}", ".": "\u{3002}", "?": "\u{FF1F}", "!": "\u{FF01}", ":": "\u{FF1A}",
        ";": "\u{FF1B}", "(": "\u{FF08}", ")": "\u{FF09}", "<": "\u{300A}", ">": "\u{300B}", "\\": "\u{3001}",
    ]

    /// The full-width marks of `chinesePunctuation`. A key moves such a mark into its middle
    /// (`KeyView.offsetToCenter`). The curly quotes are not in the set, because they belong high.
    static let fullWidthMarks = Set(chinesePunctuation.values)

    /// The text that the key of `character` types in Chinese mode while no Pinyin letters wait:
    /// the Chinese mark of `chinesePunctuation`, or a curly quote for a straight quote key, or
    /// `character` itself. A quote key types the opening quote, or the closing quote while its
    /// quotation is open.
    static func chineseMark(forKey character: String, doubleQuoteIsOpen: Bool, singleQuoteIsOpen: Bool) -> String {
        if let mark = chinesePunctuation[character] { return mark }
        switch character {
        case "\"": return doubleQuoteIsOpen ? "\u{201D}" : "\u{201C}"
        case "'": return singleQuoteIsOpen ? "\u{2019}" : "\u{2018}"
        default: return character
        }
    }

    /// The closing characters that can stand between a word and the space before a mark.
    static let closingCharacters: Set<Character> = [")", "]", "}", "\"", "'", "\u{201D}", "\u{2019}"]

    /// The characters that make an emoticon right after a colon or a semicolon, as in ":)" and ";-)".
    static let emoticonCharacters: Set<Character> = [")", "(", "-", "'", "/", "\\", "|", "*", "]"]

    /// True for a letter or a digit of any script. An emoji is not one, also when it is built
    /// on a letter or a digit, as the keycap of "1" is.
    static func isLetterOrDigit(_ character: Character) -> Bool {
        guard character.isLetter || character.isNumber else { return false }
        return !character.unicodeScalars.contains { $0 == "\u{FE0F}" || $0 == "\u{20E3}" }
    }

    /// True for an emoji. An emoji is no word and no part of one, so the letters right after it
    /// start a word of their own, as the letters after a space do: the keyboard corrects them
    /// and shows their predicted words and their emoji. A digit, "#" and "*" are emoji only
    /// with a mark after them, as in a keycap.
    static func isEmoji(_ character: Character) -> Bool {
        guard let first = character.unicodeScalars.first, first.properties.isEmoji else { return false }
        return first.properties.isEmojiPresentation || character.unicodeScalars.count > 1
    }

    /// The two forms of space removal. Space removal deletes the one space between a word and
    /// a mark as the mark is typed.
    enum SpaceRemovalForm: Equatable {
        /// The mark takes the place of the space: "word " and a comma give "word,".
        case markOnly
        /// The mark goes in front of the space, because a word follows the cursor: a comma
        /// typed in "hello world" right before "world" gives "hello, world", with the cursor
        /// after the space.
        case markThenSpace
    }

    /// The form of space removal for the typed text `text`, or nil when `text` goes in as typed.
    ///
    /// Space removal needs all of these: `text` is one mark, the field allows autocorrection,
    /// the text before the cursor ends with exactly one space (U+0020), and the character
    /// before that space is a letter, a digit or a closing character. Two spaces, a tab and a
    /// line break before the cursor keep the text as typed. A field without autocorrection
    /// holds text such as code, an address or a number, and it also keeps the text as typed.
    ///
    /// A straight quote `"` or `'` is a mark only when it closes a quotation of the paragraph
    /// before the space, by the rule of `closesQuotation(_:before:)`.
    static func spaceRemoval(
        typing text: String, before: String, after: String, allowsAutocorrection: Bool
    ) -> SpaceRemovalForm? {
        guard allowsAutocorrection, text.count == 1, let mark = text.first else { return nil }
        guard before.last == " ", let previous = before.dropLast().last else { return nil }
        guard isLetterOrDigit(previous) || closingCharacters.contains(previous) else { return nil }
        if straightQuotes.contains(mark) {
            guard closesQuotation(mark, before: before.dropLast()) else { return nil }
        } else {
            guard marks.contains(mark) else { return nil }
        }
        if let next = after.first, isLetterOrDigit(next) { return .markThenSpace }
        return .markOnly
    }

    /// The straight quotes. The same character opens and closes a quotation, so each one is a
    /// mark only when it closes a quotation.
    static let straightQuotes: Set<Character> = ["\"", "'"]

    /// The characters that can stand right before a single quote that opens a quotation.
    static let charactersBeforeAnOpeningSingleQuote: Set<Character> = [" ", "(", "[", "{", "\""]

    /// The paragraph of `text`: the part after the last line break.
    static func paragraph(of text: Substring) -> Substring {
        guard let lastBreak = text.lastIndex(where: { $0.isNewline }) else { return text }
        return text[text.index(after: lastBreak)...]
    }

    /// True when the straight quote `quote`, typed after `text` and one space, closes a
    /// quotation. `text` is the text before that space. Only its paragraph counts.
    ///
    /// A double quote closes a quotation when the paragraph holds an odd count of double quotes.
    ///
    /// A single quote closes a quotation when the paragraph holds an open single quotation. An
    /// opening single quote has the paragraph start, a space, "(", "[", "{" or a double quote
    /// right before it, and a letter, a digit or a space right after it. A closing single quote
    /// has a character other than a space before it, and the end or a character other than a
    /// letter after it. A single quote with a space on each side closes an open quotation, as
    /// a closing quote that kept its space does, and opens one otherwise, as in "' yes". A
    /// single quote between two letters is an apostrophe, as in "don't", and does
    /// not count. A year such as "'90s" looks like an opening quote, and the space restore
    /// after the next digit or letter puts the space back.
    static func closesQuotation(_ quote: Character, before text: Substring) -> Bool {
        let characters = Array(paragraph(of: text))
        switch quote {
        case "\"":
            return characters.filter { $0 == "\"" }.count % 2 == 1
        case "'":
            var isOpen = false
            for index in characters.indices where characters[index] == "'" {
                let previous: Character? = index > 0 ? characters[index - 1] : nil
                let next: Character? = index + 1 < characters.count ? characters[index + 1] : nil
                let opens = (previous.map { charactersBeforeAnOpeningSingleQuote.contains($0) } ?? true)
                    && (next.map { isLetterOrDigit($0) || $0 == " " } ?? false)
                let closes = (previous.map { $0 != " " } ?? false) && !(next?.isLetter ?? false)
                if isOpen, previous == " ", next == " " {
                    // A closing quote that kept its space, as in "'yes ' and".
                    isOpen = false
                } else if opens {
                    isOpen = true
                } else if closes {
                    isOpen = false
                }
            }
            return isOpen
        default:
            preconditionFailure("closesQuotation reads only a straight quote, and got \(quote)")
        }
    }

    /// The characters that can stand right before a double quote that opens a quotation.
    static let charactersBeforeAnOpeningDoubleQuote: Set<Character> = [" ", "(", "[", "{"]

    /// True when the typed text `text` takes the place of the one space after an opening
    /// quote: `say "` with one space and a typed "h" give `say "h`.
    ///
    /// The rule needs all of these: `text` is one letter or digit, the field allows
    /// autocorrection, and the text before the cursor ends with an opening quote and exactly
    /// one space, by the rule of `endsWithAnOpeningQuoteAndOneSpace`.
    static func removesSpaceAfterOpeningQuote(
        typing text: String, before: String, allowsAutocorrection: Bool
    ) -> Bool {
        guard allowsAutocorrection, text.count == 1, let typed = text.first, isLetterOrDigit(typed) else {
            return false
        }
        return endsWithAnOpeningQuoteAndOneSpace(before)
    }

    /// True when the committed Pinyin text `text`, a candidate or the typed letters, takes the
    /// place of the one space after an opening quote: `“` with one space and the candidate
    /// "我" give `“我`.
    ///
    /// The rule needs all of these: `text` starts with a letter or a digit, the field allows
    /// autocorrection, and the text before the cursor ends with an opening quote and exactly
    /// one space, by the rule of `endsWithAnOpeningQuoteAndOneSpace`.
    static func removesSpaceAfterOpeningQuote(
        committing text: String, before: String, allowsAutocorrection: Bool
    ) -> Bool {
        guard allowsAutocorrection, let first = text.first, isLetterOrDigit(first) else { return false }
        return endsWithAnOpeningQuoteAndOneSpace(before)
    }

    /// True when `before` ends with a quote that opens a quotation and exactly one space
    /// (U+0020). Only the paragraph of the quote counts. A double quote opens a
    /// quotation when the paragraph start or one of `charactersBeforeAnOpeningDoubleQuote`
    /// comes right before it, and the paragraph holds an odd count of double quotes, this one
    /// included. A single quote opens a quotation when the paragraph start or one of
    /// `charactersBeforeAnOpeningSingleQuote` comes right before it, and it does not close an
    /// open single quotation by the rule of `closesQuotation`. That rule reads the text before
    /// the quote, without its last space, so a closing quote that kept its space stays closing.
    /// A curly quote of `openingCurlyQuotes` always opens a quotation.
    static func endsWithAnOpeningQuoteAndOneSpace(_ before: String) -> Bool {
        guard before.last == " " else { return false }
        let quoteParagraph = paragraph(of: before.dropLast())
        guard let quote = quoteParagraph.last else { return false }
        let beforeQuote = quoteParagraph.dropLast().last
        switch quote {
        case "\"":
            guard beforeQuote.map({ charactersBeforeAnOpeningDoubleQuote.contains($0) }) ?? true else { return false }
            return quoteParagraph.filter { $0 == "\"" }.count % 2 == 1
        case "'":
            guard beforeQuote.map({ charactersBeforeAnOpeningSingleQuote.contains($0) }) ?? true else { return false }
            // A closing quote that kept its space, as in "'yes '", does not open a quotation.
            let textBeforeQuote = quoteParagraph.dropLast()
            return !closesQuotation("'", before: textBeforeQuote.last == " " ? textBeforeQuote.dropLast() : textBeforeQuote)
        case _ where openingCurlyQuotes.contains(quote):
            return true
        default:
            return false
        }
    }

    /// The curly quotes that open a quotation. A curly quote has a direction, so the rules
    /// read no count of quotes for them.
    static let openingCurlyQuotes: Set<Character> = ["\u{201C}", "\u{2018}"]

    /// True when the typed text `next`, right after a space removal in front of `mark`, shows
    /// that the person wanted the space. The keyboard then puts the space back (space restore).
    ///
    /// A letter or a digit after an ASCII mark restores the space, as in ".env", ".5", ":D" and
    /// "!important". The mark can also be a slip for the first letter of a word, as in ";ike"
    /// for "like", and autocorrection reads such a word only after a space. The right single
    /// quotation mark U+2019 is also an apostrophe, as in "’90s", so a letter or a digit
    /// restores its space too. A straight quote that lost its space can be a quote that opens a
    /// quotation, when the count of quotes before it was wrong, so a letter or a digit restores
    /// its space as well. The other cases are an emoticon after a colon or a semicolon,
    /// an equals sign after "!", ":" or "?", as in "!=", and a slash after a period, as in "./".
    static func restoresSpace(beforeMark mark: String, typing next: String) -> Bool {
        guard mark.count == 1, let mark = mark.first, next.count == 1, let next = next.first else { return false }
        if isLetterOrDigit(next) {
            return asciiMarks.contains(mark) || straightQuotes.contains(mark) || mark == "\u{2019}"
        }
        if mark == ":" || mark == ";", emoticonCharacters.contains(next) { return true }
        if mark == "!" || mark == ":" || mark == "?", next == "=" { return true }
        return mark == "." && next == "/"
    }

    // MARK: Autocorrection

    /// A character that ends a word. Autocorrection looks at the word when one of these arrives.
    /// A correction stays until the person deletes it. A reading of two words that would bring
    /// back the typed letters of a first word that the keyboard corrected keeps that word as the
    /// field shows it, and takes only the second word of the reading: "fro " became "for ", and
    /// "fro yo" read together gives "for yo", not "fro yo". A reading that changes the first word
    /// into another word, as "form teh" into "from the", stays as it is. So does a reading that
    /// joins or splits the words.
    static func keepingFirstCorrection(_ reading: String, typed: String, shown: String) -> String {
        let readWords = reading.split(separator: " ", omittingEmptySubsequences: false)
        let typedWords = typed.split(separator: " ", omittingEmptySubsequences: false)
        let shownWords = shown.split(separator: " ", omittingEmptySubsequences: false)
        guard readWords.count == 2, typedWords.count == 2, shownWords.count == 2,
            shownWords[0].lowercased() != typedWords[0].lowercased(),
            readWords[0].lowercased() == typedWords[0].lowercased()
        else { return reading }
        return shownWords[0] + " " + readWords[1]
    }

    /// True when a reading of the typed span puts a comma in place of the span's last typed
    /// letter, as "hello," for "hellom". The typing engine reads a letter beside the comma key
    /// that way (`letter_for_comma` in Engine/duo_engine.h). A typed span never ends in a comma,
    /// because the comma key ends the word.
    static func readsLastLetterAsComma(_ reading: String, typed: String) -> Bool {
        reading.last == "," && typed.last?.isLetter == true
    }

    /// True when a reading of typed words differs from them only in its spaces, as "let me" for
    /// "letm e" and "asleep" for "asl eep": a space typed one key late, early or in a word.
    static func movesOnlySpaces(_ reading: String, typed: String) -> Bool {
        reading != typed && reading.filter { $0 != " " } == typed.filter { $0 != " " }
    }

    static let wordTerminators: Set<String> = [" ", ".", ",", "!", "?", ";", ":", "\n", "\u{2028}"]

    /// The symbol and digit keys that sit beside a letter key, in the wide layout or the compact
    /// layout of keyboard-layout.json. A finger that aims at the letter can land on one of them,
    /// as in "[lease" for "please" and "2hat" for "what". The script
    /// scripts/typing-evaluation/symbol_keys.py derives both sets from the key positions, and
    /// its check fails when a set here differs.
    static let symbolsBesideLetters: Set<Character> = Set(",-.0123456789;[")
    /// The keys of that set that autocorrection reads as a slip at any place in a word. The
    /// others end a word or join two words, so they count as a slip only in front of a word.
    static let symbolsInsideWords: Set<Character> = Set("0123456789[")

    /// The word right before the cursor, when autocorrection may change that word.
    /// The word may hold one symbol or digit key that sits beside a letter key, because that
    /// key can be a slip for the letter: a digit or "[" at any place, or one of "-", ";", ","
    /// and "." in front of the word. Such a word has two letters or more.
    /// The word starts the text, or a space, a line break, an opening bracket or quote or an
    /// emoji comes right before it.
    /// A semicolon between two letters also belongs to the word, as in "don;t": the semicolon
    /// key sits right beside the apostrophe key, and a finger that aims at the apostrophe can
    /// land on it. The semicolon key ended the word before it, so the keyboard may have corrected
    /// that part already, as "did" for "didn" in "did;t".
    /// The function returns nil for text that is probably not plain prose: a word with a capital
    /// after its first character, a word with any other digit or symbol in it, and a word that
    /// follows a character such as "@", "/" or "." with no space between.
    static func correctableWord(before: String) -> String? {
        var start = before.endIndex
        while start > before.startIndex {
            let previous = before.index(before: start)
            let character = before[previous]
            if character == ";" {
                guard start < before.endIndex, before[start].isASCII, before[start].isLetter,
                    previous > before.startIndex
                else { break }
                let left = before[before.index(before: previous)]
                guard left.isASCII, left.isLetter else { break }
                start = previous
                continue
            }
            guard character.isASCII, character.isLetter || character == "'" || symbolsInsideWords.contains(character)
            else { break }
            start = previous
        }
        if start > before.startIndex, start < before.endIndex {
            let previous = before.index(before: start)
            if symbolsBesideLetters.contains(before[previous]) {
                start = previous
            }
        }
        var word = String(before[start...])
        // A capital right after a symbol key: the key is not read as a slip for the first
        // letter, and the word starts after the key, as "Teh" does in "[Teh". In a field that
        // capitalizes sentences or words, automatic shift turns off at a symbol key, so the
        // person asked for that capital and typed the key on purpose.
        if let symbol = word.first, symbolsBesideLetters.contains(symbol),
            let second = word.dropFirst().first, second.isUppercase {
            start = before.index(after: start)
            word = String(before[start...])
        }
        guard let first = word.first, word.last != "'" else { return nil }
        let symbolCount = word.filter { symbolsBesideLetters.contains($0) }.count
        if symbolCount == 0 {
            guard first.isLetter else { return nil }
        } else {
            let letterCount = word.filter { $0.isLetter }.count
            guard symbolCount == 1, letterCount >= 2, first != "'" else { return nil }
        }
        if start > before.startIndex {
            let preceding = before[before.index(before: start)]
            guard preceding.isWhitespace || "([{\"".contains(preceding) || isEmoji(preceding) else { return nil }
            // A word with a symbol key does not follow another symbol key, as in "[;ike".
            guard symbolCount == 0 || !symbolsBesideLetters.contains(preceding) else { return nil }
        }
        guard word.dropFirst().allSatisfy({ !$0.isUppercase }) else { return nil }
        return word
    }

    /// The word of letters right before the cursor that holds a capital after its first letter
    /// and starts a word of its own, as "pyTorch" and "GPu", or nil. Autocorrection does not read
    /// such a word (`correctableWord`), and the preferred capitals of a work area still give it
    /// one of its forms.
    static func wordWithInnerCapital(before: String) -> String? {
        var start = before.endIndex
        while start > before.startIndex {
            let previous = before.index(before: start)
            guard before[previous].isASCII, before[previous].isLetter else { break }
            start = previous
        }
        let word = before[start...]
        guard word.count >= 2, word.dropFirst().contains(where: { $0.isUppercase }) else { return nil }
        if start > before.startIndex {
            let preceding = before[before.index(before: start)]
            guard preceding.isWhitespace || "([{\"".contains(preceding) || isEmoji(preceding) else { return nil }
        }
        return String(word)
    }

    /// The lower-case word that ends `text`, when one space follows it, or an empty string.
    /// The typing engine reads this word as the context of the text typed after it.
    static func wordBeforeSpace(at text: String) -> String {
        guard text.hasSuffix(" ") else { return "" }
        let head = text.dropLast()
        var start = head.endIndex
        while start > head.startIndex {
            let previous = head.index(before: start)
            let character = head[previous]
            guard character.isASCII, character.isLetter || character == "'" else { break }
            start = previous
        }
        return head[start...].lowercased()
    }

    /// The English word whose emoji the candidate row offers, or nil: the word of ASCII letters
    /// that the person is typing right before the cursor, or the word before one space (U+0020).
    /// The word starts the text, or a space, a line break or an opening bracket or quote comes
    /// right before it, so a word inside a longer text such as "@good" or "don't" gives nil.
    static func wordForEmoji(before text: String) -> String? {
        let body = text.hasSuffix(" ") ? text.dropLast() : Substring(text)
        var start = body.endIndex
        while start > body.startIndex {
            let previous = body.index(before: start)
            guard body[previous].isASCII, body[previous].isLetter else { break }
            start = previous
        }
        guard start < body.endIndex else { return nil }
        if start > body.startIndex {
            let preceding = body[body.index(before: start)]
            guard preceding.isWhitespace || "([{\"\u{201C}\u{2018}".contains(preceding) || isEmoji(preceding)
            else { return nil }
        }
        return body[start...].lowercased()
    }

    // MARK: Predicted words

    /// The letters that the person is typing right before the cursor, for the predicted words of
    /// the prediction strip, or nil. The letters are ASCII letters and apostrophes. They start
    /// the text, or a space, a line break, an opening bracket or quote or an emoji comes right
    /// before them, as before the word of `wordForEmoji(before:)`.
    ///
    /// The result is nil in three cases. No letter is typed. A letter, a digit or an apostrophe
    /// follows the cursor, so the cursor sits inside a word. The letters hold a capital after the
    /// first letter and are not all capitals, as "iPh", so they are probably not plain prose.
    static func typedLetters(before: String, after: String) -> String? {
        if let next = after.first, isLetterOrDigit(next) || next == "'" { return nil }
        var start = before.endIndex
        while start > before.startIndex {
            let previous = before.index(before: start)
            let character = before[previous]
            guard character.isASCII, character.isLetter || character == "'" else { break }
            start = previous
        }
        let letters = before[start...]
        guard let first = letters.first, first.isLetter else { return nil }
        if start > before.startIndex {
            let preceding = before[before.index(before: start)]
            guard preceding.isWhitespace || "([{\"\u{201C}\u{2018}".contains(preceding) || isEmoji(preceding)
            else { return nil }
        }
        let capitals = letters.filter { $0.isUppercase }.count
        let onlyTheFirst = capitals == 0 || (capitals == 1 && first.isUppercase)
        guard onlyTheFirst || capitals == letters.filter({ $0.isLetter }).count else { return nil }
        return String(letters)
    }

    /// The text that the prediction strip predicts a word for, or nil when the strip shows no
    /// predicted words: the lower-case word before the predicted word, or an empty string, and
    /// the letters that the person typed of the predicted word so far.
    ///
    /// 1. With typed letters right before the cursor (`typedLetters`), the strip predicts the
    ///    words that start with them. The word before is the word before one space in front of
    ///    the letters, as the typing engine reads it for a correction.
    /// 2. Right after a word and one space, the strip predicts the next word, and no letter is
    ///    typed. Without a word before that space, as at the start of the text, after a mark and
    ///    after two spaces, the result is nil.
    /// A letter, a digit or an apostrophe right after the cursor gives nil, because the cursor
    /// then sits inside a word.
    static func predictionContext(before: String, after: String) -> (previousWord: String, typed: String)? {
        if let next = after.first, isLetterOrDigit(next) || next == "'" { return nil }
        if let typed = typedLetters(before: before, after: after) {
            return (wordBeforeSpace(at: String(before.dropLast(typed.count))), typed)
        }
        let previous = wordBeforeSpace(at: before)
        return previous.isEmpty ? nil : (previous, "")
    }

    /// A predicted word in the form that the typed letters `typed` ask for. `word` is a word of
    /// the lexicon in lower case. Typed letters that start with a capital give the word its
    /// capital, as "Tomorrow" for "To". Two or more typed letters that are all capitals give the
    /// word in capitals. The word "i" and its contractions always get their capital.
    static func predictedWord(_ word: String, typed: String) -> String {
        let letters = typed.filter { $0.isLetter }
        if letters.count >= 2, letters.allSatisfy({ $0.isUppercase }) { return word.uppercased() }
        if typed.first?.isUppercase == true || word == "i" || word.hasPrefix("i'") {
            return word.prefix(1).uppercased() + word.dropFirst()
        }
        return word
    }

    /// Reads a lone "j" right before a space as "I". The j key sits right below the i key, and
    /// "j" alone is no English word. The last word of `text` becomes "I" when the typed word is
    /// "j" or "J" and a space follows it. A "j" before a mark stays, as the initial in "J. Smith".
    static func readingLoneJAsI(_ text: String, typedWord: String, followedBySpace: Bool) -> String {
        guard followedBySpace, typedWord == "j" || typedWord == "J" else { return text }
        var words = text.split(separator: " ", omittingEmptySubsequences: false).map(String.init)
        guard let last = words.last, last == "j" || last == "J" else { return text }
        words[words.count - 1] = "I"
        return words.joined(separator: " ")
    }

    /// Leaves a typed lone "i" in lower case when a period ends it. The period can be the first
    /// of "i.e.", and a list can number its items "i.", "ii.". The last word of `text` goes back
    /// to "i" when the typed word is "i" and the terminator is a period. A typed "I" stays.
    static func keepingLowerIBeforePeriod(_ text: String, typedWord: String, terminator: String) -> String {
        guard terminator == ".", typedWord == "i" else { return text }
        var words = text.split(separator: " ", omittingEmptySubsequences: false).map(String.init)
        guard words.last == "I" else { return text }
        words[words.count - 1] = "i"
        return words.joined(separator: " ")
    }

    /// Gives corrected lower-case words the capitals of the typed words. A typed word that
    /// starts with a capital gives its capital to the word in the same place, or to the first
    /// word when the correction changed the count of words. The word "i" and its contractions
    /// always get their capital.
    static func restoringCapitals(in corrected: String, from typed: String) -> String {
        let typedWords = typed.split(separator: " ")
        var words = corrected.split(separator: " ").map(String.init)
        func capitalized(_ word: String) -> String {
            word.prefix(1).uppercased() + word.dropFirst()
        }
        func startsWithCapital(_ word: Substring) -> Bool {
            word.first?.isUppercase ?? false
        }
        if words.count == typedWords.count {
            for index in words.indices where startsWithCapital(typedWords[index]) {
                words[index] = capitalized(words[index])
            }
        } else if let first = typedWords.first, startsWithCapital(first), !words.isEmpty {
            words[0] = capitalized(words[0])
        }
        for index in words.indices where words[index] == "i" || words[index].hasPrefix("i'") {
            words[index] = capitalized(words[index])
        }
        return words.joined(separator: " ")
    }

    // MARK: Proofreading of a finished sentence

    /// The marks that end a sentence, in English and in Chinese.
    static let sentenceEnds: Set<Character> = [
        ".", "?", "!", "\u{2026}", "\u{3002}", "\u{FF1F}", "\u{FF01}",
    ]

    /// The marks that end a clause inside a sentence: comma, semicolon and colon in English
    /// and in Chinese, and the Chinese list comma.
    static let clauseEnds: Set<Character> = [
        ",", ";", ":", "\u{FF0C}", "\u{FF1B}", "\u{FF1A}", "\u{3001}",
    ]

    /// The text from the start of the current sentence to the mark right before the cursor, or
    /// nil. The mark is one that ends a sentence or a clause, so a comma also gives a result:
    /// the sentence as far as it is typed. Spaces after the mark do not count. The text needs
    /// two words, or four characters when it holds Chinese text, because a shorter one does not
    /// give a proofreader enough to read.
    static func finishedSentence(before text: String) -> String? {
        var body = Substring(text)
        while body.last == " " { body = body.dropLast() }
        guard let last = body.last, sentenceEnds.contains(last) || clauseEnds.contains(last) else { return nil }
        let inner = body.dropLast()
        var start = inner.endIndex
        while start > inner.startIndex {
            let previous = inner.index(before: start)
            if sentenceEnds.contains(inner[previous]) || inner[previous].isNewline { break }
            start = previous
        }
        var sentence = body[start...]
        while sentence.first == " " { sentence = sentence.dropFirst() }
        guard sentence.count <= 300 else { return nil }
        let holdsChinese = sentence.unicodeScalars.contains { $0.value >= 0x4E00 && $0.value <= 0x9FFF }
        let longEnough = holdsChinese ? sentence.count >= 4 : sentence.split(separator: " ").count >= 2
        return longEnough ? String(sentence) : nil
    }

    /// The sentence that the person is still writing, for a pause in the typing, or nil. It runs
    /// from the last end of a sentence or line break to the cursor. A word that the person is
    /// still typing is not read, so English text must end in a space. Chinese text has no
    /// spaces, so it may end in a Chinese character. A sentence that ends in a mark is left to
    /// `finishedSentence(before:)`.
    static func unfinishedSentence(before text: String) -> String? {
        guard let end = text.last else { return nil }
        let endsInChinese = end.unicodeScalars.contains { $0.value >= 0x4E00 && $0.value <= 0x9FFF }
        guard end == " " || endsInChinese else { return nil }
        var body = Substring(text)
        while body.last == " " { body = body.dropLast() }
        guard let last = body.last, !sentenceEnds.contains(last), !clauseEnds.contains(last), !last.isNewline
        else { return nil }
        var start = body.endIndex
        while start > body.startIndex {
            let previous = body.index(before: start)
            if sentenceEnds.contains(body[previous]) || body[previous].isNewline { break }
            start = previous
        }
        var sentence = body[start...]
        while sentence.first == " " { sentence = sentence.dropFirst() }
        guard sentence.count <= 300 else { return nil }
        let holdsChinese = sentence.unicodeScalars.contains { $0.value >= 0x4E00 && $0.value <= 0x9FFF }
        let longEnough = holdsChinese ? sentence.count >= 4 : sentence.split(separator: " ").count >= 2
        return longEnough ? String(sentence) : nil
    }

    /// The text right before the cursor that a fix may replace: a finished sentence, or the
    /// sentence the person is still writing.
    static func sentenceToProofread(before text: String) -> String? {
        finishedSentence(before: text) ?? unfinishedSentence(before: text)
    }

    /// The proofreader's answer when it is a small fix of the sentence, or nil.
    ///
    /// A language model can rephrase a sentence or answer it in place of fixing it. This check
    /// keeps an answer only when it is the same sentence with a few words or characters
    /// changed: at most two units, or one unit in four for a longer sentence. A unit is a
    /// word, or a character in a sentence without spaces, as in Chinese.
    ///
    /// Each new word must also look like the word it replaces, as "from" looks like "form". A
    /// model that does not know a word can put an unrelated word in its place, as in "from
    /// correction" for "mautocoorection", and this check drops such an answer.
    static func acceptedProofreading(of original: String, answer: String) -> String? {
        var fixed = answer.trimmingCharacters(in: .whitespacesAndNewlines)
        for (open, close) in [("\"", "\""), ("\u{201C}", "\u{201D}")] where fixed.count >= 2
            && fixed.hasPrefix(open) && fixed.hasSuffix(close) && !original.hasPrefix(open) {
            fixed = String(fixed.dropFirst().dropLast())
        }
        guard !fixed.isEmpty, fixed != original, !fixed.contains(where: { $0.isNewline }) else { return nil }
        func units(_ text: String) -> [String] {
            let words = text.split(separator: " ").map(String.init)
            return words.count >= 3 ? words : text.map(String.init)
        }
        let before = units(original)
        let after = units(fixed)
        let allowed = max(2, before.count / 4)
        guard changedUnits(before, after) <= allowed else { return nil }
        return newWordsResembleOldWords(before, after) ? fixed : nil
    }

    /// True when the words that `after` adds look like the words it takes out of `before`.
    /// With the same count on both sides, each new word is compared with the old word at its
    /// place and may differ in two letters, or in a third of its letters. With different counts,
    /// as when one word becomes two, the words of each side are joined and compared the same way.
    static func newWordsResembleOldWords(_ before: [String], _ after: [String]) -> Bool {
        // Both lists run from the first changed word to the last. A loop over the difference
        // itself gives the words taken out from last to first.
        let difference = after.difference(from: before)
        func word(_ change: CollectionDifference<String>.Change) -> String {
            switch change {
            case .remove(_, let word, _), .insert(_, let word, _): return word
            }
        }
        let removed = difference.removals.map(word)
        let added = difference.insertions.map(word)
        func resembles(_ old: String, _ new: String) -> Bool {
            let limit = max(2, max(old.count, new.count) / 3)
            return changedUnits(old.map(String.init), new.map(String.init)) <= limit
        }
        if removed.count == added.count {
            return zip(removed, added).allSatisfy { resembles($0, $1) }
        }
        return resembles(removed.joined(), added.joined())
    }

    /// Count of units that differ between two lists: the fewest single changes, each one a
    /// unit put in, taken out or replaced, that turn the first list into the second.
    static func changedUnits(_ first: [String], _ second: [String]) -> Int {
        if first.isEmpty { return second.count }
        if second.isEmpty { return first.count }
        var previous = Array(0...second.count)
        for i in 1...first.count {
            var current = [i] + Array(repeating: 0, count: second.count)
            for j in 1...second.count {
                let replace = previous[j - 1] + (first[i - 1] == second[j - 1] ? 0 : 1)
                current[j] = min(replace, previous[j] + 1, current[j - 1] + 1)
            }
            previous = current
        }
        return previous[second.count]
    }

    /// Gives a corrected word its capital when a symbol key took the place of its first letter
    /// at a place where the keyboard types a capital by itself, such as the start of a sentence.
    /// Automatic shift leaves a symbol key on its base character and then turns off, so the
    /// typed text "[lease" does not show that the person meant "Please".
    /// `textBefore` is the text of the field before `typed`.
    static func capitalizingRepairedFirstLetters(
        in corrected: String, from typed: String, textBefore: String, type: UITextAutocapitalizationType
    ) -> String {
        let typedWords = typed.split(separator: " ")
        var words = corrected.split(separator: " ").map(String.init)
        guard words.count == typedWords.count else { return corrected }
        var before = textBefore
        for index in words.indices {
            if let typedFirst = typedWords[index].first, symbolsBesideLetters.contains(typedFirst),
                let first = words[index].first, first.isLetter,
                shouldAutoCapitalize(before: before, type: type) {
                words[index] = words[index].prefix(1).uppercased() + words[index].dropFirst()
            }
            before += words[index] + " "
        }
        return words.joined(separator: " ")
    }

    /// The SF Symbol on the return key for the return key type the text field asks for. A
    /// symbol reads at a glance and keeps the key the same width in every field.
    static func returnKeySymbol(for type: UIReturnKeyType) -> String {
        switch type {
        case .go, .join, .continue: return "arrow.right"
        case .google, .search, .yahoo: return "magnifyingglass"
        case .next: return "arrow.down"
        case .route: return "arrow.triangle.turn.up.right.diamond"
        case .send: return "paperplane"
        case .done: return "checkmark"
        case .emergencyCall: return "phone"
        case .default: return "return.left"
        @unknown default: return "return.left"
        }
    }

    /// True when the return key does the field's action, such as search or send, in place of a
    /// line break. The keyboard draws that return key blue.
    static func returnKeyPerformsAction(for type: UIReturnKeyType) -> Bool {
        switch type {
        case .default: return false
        case .go, .google, .join, .next, .route, .search, .send, .yahoo, .done, .emergencyCall, .continue:
            return true
        // Only `.default` types a line break. A return key type that a later iOS adds names an
        // action too, as every type other than `.default` does, so it counts as an action.
        @unknown default: return true
        }
    }

    /// The Unicode character LINE SEPARATOR. A text view shows a line break at this character.
    static let lineSeparator = "\u{2028}"

    /// The SF Symbol on the newline key: the symbol of a return key that types a line break,
    /// because the two keys do the same there.
    static let newlineKeySymbol = returnKeySymbol(for: .default)

    /// The text that the newline key types. A field without an action takes "\n". A field with
    /// an action, such as send, reads "\n" as the request for that action, so the key types
    /// `lineSeparator` there.
    static func newlineText(for type: UIReturnKeyType) -> String {
        returnKeyPerformsAction(for: type) ? lineSeparator : "\n"
    }
}
