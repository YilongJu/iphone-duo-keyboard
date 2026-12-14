/*
 The typing engine of Duo Keyboard.

 The engine reads the keys a person typed as a noisy signal. It looks at every way to read the
 keys as words from a lexicon, charges a cost for each slip that reading assumes (a neighbor key,
 a missing letter, a doubled letter, two swapped letters, a slip around the space bar), adds how
 probable the words are, alone and after the one or two words before them, and returns the best
 reading.

 In English a neighbor key can also be a symbol or digit key: "[lease" reads as "please" and
 "2hat" as "what". Such a key stands only for a letter beside it. The engine never drops it,
 so punctuation that a person typed on purpose stays in the text.

 The reverse slip also happens: a letter typed in place of the comma key right after a word.
 "hellom" can read as "hello,", because "m" sits beside the comma key. The engine reads only the
 last typed letter this way, for text that the person ends with a space.

 One code base serves both languages. English: the words are English words and a space separates
 them. Pinyin: the words are Chinese words spelled in Pinyin letters, and they follow each other
 with nothing between them.

 scripts/typing-engine/lexicon_format.py describes the lexicon file.
 */
#ifndef DUO_ENGINE_H
#define DUO_ENGINE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* The longest typed span the engine reads, in bytes. */
#define DUO_MAX_TYPED 120
/* Size of a result's text buffer, in bytes. A Chinese character takes 3 bytes. */
#define DUO_TEXT_SIZE 512

/* A lexicon file in memory. The engine reads the caller's bytes in place and does not copy them,
   so the bytes must stay valid while the lexicon is in use. */
typedef struct duo_lexicon {
    const uint8_t *nodes;
    const uint8_t *words;
    const uint8_t *pair_index;
    const uint8_t *pairs;
    const uint8_t *contexts;
    const uint8_t *triples;
    const uint8_t *strings;
    uint32_t node_count;
    uint32_t word_count;
    uint32_t pair_count;
    /* Count of the pairs that open one or more triples, and count of the triples. Both are 0 in
       a file of version 2. */
    uint32_t context_count;
    uint32_t triple_count;
    uint32_t strings_size;
    /* 0: a word's chance after another is a fixed blend of the pair statistic and the word's
       own probability. 1: a back-off model. A listed triple gives the chance of its third word
       after the two words before it. Without a listed triple the chance is the back-off weight
       of those two words as a pair plus the chance after the one word before, and that chance
       is a listed pair's value, or the back-off weight of the word before plus the word's own
       log probability. */
    uint32_t model;
    /* The version of the file format, 2 or 3, and the size of one word record in that version. */
    uint32_t version;
    uint32_t word_bytes;
    /* A supplement: a second, small lexicon whose words the engine reads beside the words of
       this one, or NULL. duo_lexicon_set_supplement sets it. */
    const struct duo_lexicon *supplement;
} duo_lexicon;

/* The word number that stands for no word: the start of the text for the calls that take a
   previous word, and the answer for text that is not a lexicon word. */
#define DUO_NO_WORD 0xFFFFFFFFu
/* Set in the number of an English word that only the supplement holds. The rest of the number
   is the word's place in the supplement's word table. */
#define DUO_SUPPLEMENT_BIT 0x40000000u

/* The personal table: the words and word pairs of one person, each with a personal value. The
   keyboard builds it from the personal store (docs/personal-word-counts-design.md) and points
   duo_params.personal at it. The engine reads the arrays in place and does not copy them.

   A word number is the number that duo_word_number gives. Both arrays are sorted ascending, with
   no number or key twice. The word of every pair is also in `words`, with a value of 0 in mode 1
   when it has no value of its own. In mode 2 a value is the person's log probability, so a word
   without one of its own takes -INFINITY there. duo_personal_check checks these rules. */
typedef struct {
    const uint32_t *words;        /* ascending word numbers that have a value */
    const float *word_values;
    uint32_t word_count;
    const uint64_t *pairs;        /* ascending keys ((uint64_t)previous << 32) | word */
    const float *pair_values;
    uint32_t pair_count;
} duo_personal;

/* Costs are in natural-log units, the same scale as the word probabilities: a cost of 4.6 makes
   a reading 100 times less likely. */
typedef struct {
    /* A letter typed on a key next to the intended key, and on a key farther away. */
    float adjacent_substitution;
    float far_substitution;
    /* A letter of the word that the person did not type. The second of a doubled letter and an
       apostrophe are skipped more often, so they cost less. */
    float omission;
    float omission_of_double;
    float omission_of_apostrophe;
    /* A typed letter that the word does not have. A letter typed twice costs less. */
    float insertion;
    float insertion_of_double;
    /* Two letters typed in the wrong order. */
    float transposition;
    /* Added to the cost of an extra letter before a word and of a missing first letter. People
       mistype the first letter of a word less often than the letters after it. */
    float first_letter_extra;
    /* Added once to the cost of every word that the search reads with one or more slips. Most
       typed words do not hold a slip, and this cost states that share. */
    float slipped_word;
    /* The highest total slip cost inside one word: for words of 2 to 4 letters, and of 5 or more.
       A one-letter word must match exactly. */
    float short_word_budget;
    float long_word_budget;
    /* Slips around the space bar (English only). */
    float missing_space;      /* two words typed with nothing between them */
    float letter_for_space;   /* a letter from the row above the space bar typed in place of the space */
    float extra_space;        /* a space typed inside a word */
    float space_for_letter;   /* a space typed in place of a letter from the row above the space bar */
    float shifted_space;      /* a space typed one key early or one key late */
    /* A symbol or digit key that a person typed on purpose (English only). A key right before a
       word, as in "[note", ".net" and "-ish", and a digit right after a word, as in "mp3". Each
       cost states how seldom people type that key there on purpose. The text as typed is read
       as the word with this cost when the lexicon holds the word, and the reading that takes
       the key for a slip must be more likely than that. */
    float bracket_before_word;
    float dot_before_word;
    float comma_before_word;
    float semicolon_before_word;
    float dash_before_word;
    float digit_before_word;
    float digit_after_word;
    /* A letter key typed in place of the comma key beside it, right after the last typed word
       (English only), as in "hellom" for "hello,". The text is read as the text before that
       letter, read with or without slips, and a comma right after its last word, at this cost.
       The word before the comma must be a lexicon word of two letters or more, typed exactly. A
       last letter that repeats the letter before it or sits beside it gets no such reading,
       because a doubled letter or an extra key explains it as well. */
    float letter_for_comma;
    /* A semicolon key typed in place of the apostrophe key beside it, between two letters of a
       word (English only), as in "don;t" for "don't". The wide layout has the two keys side by
       side, each 0.7 key widths wide. */
    float semicolon_for_apostrophe;
    /* Share of the word-pair statistic in a word's probability, from 0 to 1. A lexicon with a
       back-off model does not use this share. */
    float pair_weight;
    /* Log probability of text that is not in the lexicon: unknown_word + unknown_letter * letters. */
    float unknown_word;
    float unknown_letter;
    /* The best reading replaces the typed text only when it is more likely by this much:
       margin_known when every typed word is in the lexicon, margin_unknown otherwise. */
    float margin_known;
    float margin_unknown;
    /* How much the chance of ending the sentence after the last word counts, from 0 to 1.
       Only a lexicon with a sentence-end mark has that chance. */
    float sentence_end_weight;
    /* How much a word's reading cost counts when a listed pair or triple gives the word's
       chance, from 0 to 1. A Chinese word with several Pinyin readings has a cost for each
       reading, the log of that reading's share. A word's own probability always holds the cost. */
    float reading_cost_weight;
    /* 1 when a space separates words (English), 0 when words follow each other directly (Pinyin). */
    int spaces_between_words;
    /* How many partial readings the search keeps at each position, from 1 to 64. */
    int beam;
    /* 1 adds to duo_english_readings the readings that differ from the typed text in one
       apostrophe of one word, such as "it's going" for "its going". 0 leaves them out. The
       choice of duo_correct_english is the same either way. */
    int apostrophe_readings;
    /* 1 reads the last typed letter also as a slip for the comma key beside it, at the cost
       letter_for_comma. This is for text that the person ends with a space. 0 leaves that reading
       out, for text that the person ends with a mark or a line break, where a comma right before
       that key makes no sense. */
    int last_letter_as_comma;
    /* The personal table, or NULL. NULL turns the personal values off, and every result is then
       the same as without these fields. With a table, the engine changes the log probability lp
       of each word w after the word p that its search, its single-word candidates, its scores of
       the text as typed and its predicted words read:
       mode 1 (additive): lp + word value of w + pair value of (p, w) when the pair is listed;
       mode 2 (interpolate): lp' = max(lp, log((1 - personal_lambda) e^lp + personal_lambda P)),
       with P = (1 - personal_beta) e^(word value of w) + personal_beta e^(pair value of (p, w)),
       and the pair term 0 when the pair is not listed. In mode 2, lp is the whole value that
       the search gives w after the words before it: the back-off weights and the reading cost
       included, because together they make the log probability of w (its letters and its
       text) in that place. Slip costs are not part of lp. A word that the table does not hold
       keeps lp in both modes, and text kept as typed gets no value. */
    const duo_personal *personal;
    int personal_mode;
    float personal_lambda;
    float personal_beta;
    /* The predicted words add this times the change that the personal value makes to the word's
       log probability to the value that orders them. */
    float personal_prediction_weight;
} duo_params;

typedef struct {
    char text[DUO_TEXT_SIZE];
    /* Count of typed bytes that the text stands for. */
    int consumed;
    /* Log probability of the reading, slips included. */
    float score;
    /* The personal part of the score: the sum of the changes that the personal values made to the
       log probabilities of the reading's words. 0 without a personal table. */
    float personal;
} duo_result;

/* Checks the bytes and fills `lexicon`. Returns 1 on success and 0 when the bytes are not a
   valid lexicon file. The check reads the whole file once. */
int duo_lexicon_open(duo_lexicon *lexicon, const void *data, size_t size);

/* Fills `lexicon` after a check of the header and the file size only. This is for a file that
   an earlier full check accepted, such as a file inside a signed app. It does not read the
   file's body, so a keyboard opens fast. Returns 1 on success and 0 on a wrong header or size. */
int duo_lexicon_open_checked_before(duo_lexicon *lexicon, const void *data, size_t size);

/* Lays a supplement over an English lexicon: a small lexicon file of words that the main file
   lacks or holds at too low a probability, such as the words of a work area or the words a
   person taught the keyboard. The engine then reads a word of the supplement as a known word:
   it stays as typed, and a slip can be corrected into it. A word that only the supplement holds
   has no word pairs, so it gets its own probability after any word, as a word of the main file
   without a listed pair does. A word that both files hold gets the higher of its two values.
   A word of the supplement never joins typed words that are all known words: "hard coded" stays
   two words, also when the supplement holds "hardcoded". NULL takes the supplement off again.

   Both files must use model 0 (the mixed model of English), and the supplement must be a file
   of version 2 without word pairs, with one word per spelling and no supplement of its own.
   The supplement's bytes must stay valid while the lexicon uses it. Returns 1, or 0 when a file
   does not meet these rules, and the lexicon then keeps the supplement it had. */
int duo_lexicon_set_supplement(duo_lexicon *lexicon, const duo_lexicon *supplement);

duo_params duo_english_params(void);
duo_params duo_pinyin_params(void);

/* Sets one parameter by its field name. Returns 1, or 0 for an unknown name. The names include
   personal_mode, personal_lambda, personal_beta and personal_prediction_weight. The table
   itself is a pointer, which the caller sets in the field `personal`. */
int duo_params_set(duo_params *params, const char *name, float value);

/* Returns 1 when params->personal is a table that meets the rules above for the settings in
   `params`, and 0 otherwise. The rules:
   - the table is not NULL, both arrays are ascending with no number twice, every pair's word is
     in `words`, and every word number is below the lexicon's word count (or, with
     DUO_SUPPLEMENT_BIT, below the supplement's);
   - personal_mode is 1 or 2, personal_lambda and personal_beta are numbers from 0 to 1, and
     personal_prediction_weight is a number of 0 or more (none of them NaN or infinite);
   - mode 2 needs reading_cost_weight 1, because it mixes the engine's value of a word as a log
     probability, and only the weight 1 makes that value the log probability of the word's
     letters and text after the words before it;
   - mode 1: every word value and pair value is a number of 0 or more;
   - mode 2: every value is a log probability, so 0 or less. A word value can be -INFINITY (a
     pair word without a value of its own); a pair value must be a number.
   The values depend on the mode, so a caller sets the mode, the floats and the table in
   `params` first, and checks again after a change of the mode. A caller checks a table once,
   when it builds it. The search calls check the settings (not the values) on every call and
   return no results when they break a rule. */
int duo_personal_check(const duo_lexicon *lexicon, const duo_params *params);

/* The number of the lexicon word with these letters and this text. Pinyin: `spelling` holds
   the letters of the word's Pinyin, as "nihao", and `text` the Chinese text. English:
   `spelling` holds the word in lower case and `text` the word as the lexicon holds it; the
   supplement is searched after the main lexicon, and a word that only the supplement holds
   gets DUO_SUPPLEMENT_BIT. A NULL `text` gives the word that the engine reads for the spelling
   when it reads the previous word of English text: the first word of the spelling. Returns 1
   and sets `number`, or 0 when the lexicon holds no such word. */
int duo_word_number(const duo_lexicon *lexicon, const char *spelling, const char *text, uint32_t *number);

/* A word's own log probability in the lexicon file (or the supplement, for a number with
   DUO_SUPPLEMENT_BIT), or NAN for a number that names no word. */
float duo_word_log_probability(const duo_lexicon *lexicon, uint32_t number);

/* Splits committed Pinyin into lexicon words. Finds the words whose spellings, one after the
   other, are exactly `letters`, and whose texts, one after the other, are exactly `text`. Of
   all such covers it takes the one with the highest sum of the words' own log probabilities.
   Writes the word numbers into `numbers`, and into `ends` the end offset in `letters` of each
   word. Returns the count of words, 0 when no cover exists or the input is bad, and -1 when the
   cover holds more than `capacity` words. `letters` holds 1 to DUO_MAX_TYPED letters a to z. */
int duo_pinyin_segment(
    const duo_lexicon *lexicon, const char *letters, const char *text,
    uint32_t *numbers, int *ends, int capacity);

/* Reads typed English text and writes the text the person most likely meant.
   `typed` holds one or a few words in lower case: letters, apostrophes and single spaces.
   A word of two or more letters may also hold one symbol or digit key that sits beside a
   letter key: a digit or "[" at any place, or one of "-" ";" "," "." in front of the word.
   A ";" may also stand between two letters of a word, as in "don;t": the engine reads it as a
   slip for the apostrophe key beside it, and never as a letter.
   `previous_word` is the word before the typed text, in lower case, or an empty string.
   The result equals `typed` when no other reading is clearly more likely. With
   last_letter_as_comma, the result can end in a comma that takes the place of the last typed
   letter, as "hello," for "hellom".
   Returns 1, or 0 when `typed` is empty, too long, or holds other characters. */
int duo_correct_english(
    const duo_lexicon *lexicon, const duo_params *params,
    const char *previous_word, const char *typed, duo_result *result);

/* One reading of typed English text, for a caller that ranks the readings itself. */
typedef struct {
    char text[DUO_TEXT_SIZE];
    /* Log probability of the reading, slips included, on the scale that duo_correct_english
       compares. The text as typed has the score of its words read exactly as typed. */
    float score;
    /* The part of the score that the assumed slips cost, as a positive number: the channel
       cost. The rest, score + slip_cost, is the lexicon's log probability of the words, with
       the price of text kept as typed and of a symbol key typed on purpose. */
    float slip_cost;
    /* 1 for the text exactly as typed. */
    int as_typed;
    /* 1 for the reading that duo_correct_english returns for the same input. */
    int chosen;
    /* The personal part of the score, as in duo_result. */
    float personal;
} duo_reading;

/* Writes the readings of typed English text that the search keeps, best score first, into
   `readings`: the text as typed, and for each search (the text as typed and each shifted space)
   the best reading for each last word, up to the beam. With last_letter_as_comma, the list
   also holds the reading with a comma in place of the last typed letter, when the engine reads
   one. The same text appears once, at its
   best score. A list cut at `capacity` still holds the text as typed and the chosen reading.
   The input rules and the choice are those of duo_correct_english, which this function does
   not change. Returns the count written, or 0 for bad input or a capacity under 2. */
int duo_english_readings(
    const duo_lexicon *lexicon, const duo_params *params,
    const char *previous_word, const char *typed, duo_reading *readings, int capacity);

/* Returns 1 when every word of typed English text is a word of the lexicon or of its
   supplement. A known word with a symbol or digit key beside it counts as known. Returns 0
   when a word is unknown, as "thst", and for text outside the input rules of
   duo_correct_english. A caller that ranks the readings itself uses the answer to decide
   whether the text as typed may replace a correction. */
int duo_english_words_known(const duo_lexicon *lexicon, const duo_params *params, const char *typed);

/* The most typed letters that duo_predict_english reads. */
#define DUO_MAX_TYPED_LETTERS 32
/* Size of a predicted word's text buffer, in bytes. */
#define DUO_PREDICTED_WORD_SIZE 48

/* The forms in which the prediction strip can write a word. */
#define DUO_FORM_LOWER 0     /* as the lexicon holds the word, with the capital of "I" and its contractions */
#define DUO_FORM_CAPITAL 1   /* the first letter as a capital */
#define DUO_FORM_PREFERRED 2 /* the preferred capitals of the work area, as "PyTorch" */

/* One word that starts with the typed letters. */
typedef struct {
    char text[DUO_PREDICTED_WORD_SIZE];
    /* The value that orders the words. duo_predict_english: the log probability of the word
       after the word before it, by the lexicon's word and word-pair statistics.
       duo_predict_english_with_model: the value that its comment describes. With a personal
       table, both add personal_prediction_weight times the change that the personal values
       make to the engine's log probability of the word. */
    float log_probability;
    /* The form with the highest value for the language model, one of DUO_FORM_*.
       duo_predict_english always gives DUO_FORM_LOWER. */
    int form;
} duo_predicted_word;

/* Writes the English words that start with the letters `typed` and are longer than `typed`
   into `words`, most probable first. The prediction strip of the keyboard shows these words.
   The words come from the lexicon and its supplement. A word that both hold appears once, at
   the higher of its two values. Words of one value keep the order of the letter tree.
   `typed` holds 0 to DUO_MAX_TYPED_LETTERS lower-case letters and apostrophes. Without a typed
   letter the list holds the most probable words after `previous_word`, and a word that starts
   with an apostrophe is left out.
   `previous_word` is the word before the typed letters, in lower case, or an empty string.
   A word of DUO_PREDICTED_WORD_SIZE bytes or more is left out.
   The lexicon must use model 0, the mixed model of English.
   Returns the count written, or 0 for input outside these rules or a capacity under 1. */
int duo_predict_english(
    const duo_lexicon *lexicon, const duo_params *params,
    const char *previous_word, const char *typed, duo_predicted_word *words, int capacity);

/* A word table in memory: for each word of a lexicon and of its supplement, and for each form
   of the word, the first token that a language model reads for the form after a space, and the
   word share. The word share is the word's probability over the summed probability of the
   forms that start with the same token. scripts/typing-engine/build_word_table.py writes the
   file and describes it. The engine reads the caller's bytes in place. */
typedef struct {
    const uint8_t *main_forms;
    const uint8_t *supplement_forms;
    /* Count of tokens of the model's vocabulary. */
    uint32_t vocabulary;
    uint32_t main_words;
    uint32_t supplement_words;
    /* A hash of the texts of all words, in the order of the two word tables. */
    uint32_t words_hash;
} duo_word_table;

/* Checks the header and the size of a word table file and fills `table`. Returns 1 on success
   and 0 when the bytes are not a word table file. */
int duo_word_table_open(duo_word_table *table, const void *data, size_t size);

/* The hash that a word table holds for this lexicon and its supplement: FNV-1a over the text
   of every word with its ending zero, the lexicon first. A table fits a lexicon when its
   `words_hash` and its word counts are those of the lexicon. */
uint32_t duo_word_table_hash(const duo_lexicon *lexicon);

/* The first token of a form of the word `word`, or -1 when the lexicon and its supplement do
   not hold the word, or the word has no such form. The tests of the keyboard build the
   numbers of a model with it. */
int duo_word_table_token(const duo_lexicon *lexicon, const duo_word_table *table, const char *word, int form);

/* duo_predict_english with the numbers of a language model: writes the English words that
   start with the letters `typed` and are longer than `typed` into `words`, highest value first.

   `next` holds the natural log of the probability of every token right after the text before
   the word, as duo_lm_scorer_next gives it, and `next_count` is its count of numbers. The model
   value of a form is the number of its first token plus the log of its word share. The model
   value of a word is the highest model value of its allowed forms, and `form` names that form.
   With `capital_only`, only a form that starts with a capital is allowed: the person typed the
   first letter as a capital.

   The value of a word is (1 - engine_weight) times its model value plus engine_weight times
   the value of duo_predict_english. An engine_weight of 0 gives the model's order alone.

   The table must fit the lexicon: the same count of words in the lexicon and in the supplement
   that is laid over it, and as many tokens as `next_count`. The other rules are those of
   duo_predict_english. Returns the count written, or 0 for input outside these rules. */
int duo_predict_english_with_model(
    const duo_lexicon *lexicon, const duo_params *params, const duo_word_table *table,
    const float *next, int next_count, float engine_weight,
    const char *previous_word, const char *typed, int capital_only, duo_predicted_word *words, int capacity);

/* Reads typed Pinyin letters and writes candidates into `results`.
   The first result is the most likely reading of all the letters. The results after it are
   words that stand for the first letters only, longest first, and `consumed` says how many
   letters each one covers. Returns the count of results written, or 0 for bad input. */
int duo_convert_pinyin(
    const duo_lexicon *lexicon, const duo_params *params,
    const char *typed, duo_result *results, int capacity);

/* duo_convert_pinyin after a known previous word: the search starts after the lexicon word
   `previous` (a number from duo_word_number) in place of the sentence start, so the word pairs
   and triples of the lexicon and the person's word pairs act across a commit. The single-word
   candidates take the person's pair values after `previous` too. DUO_NO_WORD gives the
   result of duo_convert_pinyin. Returns 0 also for a number that names no word. */
int duo_convert_pinyin_after(
    const duo_lexicon *lexicon, const duo_params *params, uint32_t previous,
    const char *typed, duo_result *results, int capacity);

/* The highest `keep_per_end` of duo_pinyin_readings. */
#define DUO_MAX_KEEP_PER_END 16

/* Reads typed Pinyin letters and writes up to `capacity` different readings of all the letters
   into `results`, best score first. A language model can then choose among them with the text
   before the cursor.

   The search is the search of duo_convert_pinyin, with the same beam and the same states at
   each position. A state stands for the readings that end in the same word, and in the same
   pair of words when a later word depends on that pair. duo_convert_pinyin keeps the best
   reading of each state. This function also keeps the next best readings of each state, up to
   `keep_per_end` readings in all, so readings that differ before the last word stay in the
   list. The readings of a state each have a different text. Two ways to one text, such as two
   splits into words, keep the better score.

   The first result has the text and the score of the first result of duo_convert_pinyin for
   the same input. Every `score` is on that scale: the log probability of the reading, slips
   included, plus the chance of the sentence end after the last word. `consumed` is the count of
   typed letters. With `keep_per_end` 1 the list holds at most one reading per state of the last
   position, so at most `beam` readings.

   `keep_per_end` runs from 1 to DUO_MAX_KEEP_PER_END, and the parameters must have
   spaces_between_words 0. Returns the count written, or 0 for bad input and when the search
   finds no reading of all the letters. */
int duo_pinyin_readings(
    const duo_lexicon *lexicon, const duo_params *params,
    const char *typed, duo_result *results, int capacity, int keep_per_end);

/* duo_pinyin_readings after a known previous word, as duo_convert_pinyin_after. Its first
   result is the first result of duo_convert_pinyin_after for the same input. */
int duo_pinyin_readings_after(
    const duo_lexicon *lexicon, const duo_params *params, uint32_t previous,
    const char *typed, duo_result *results, int capacity, int keep_per_end);

#ifdef __cplusplus
}
#endif

#endif
