/*
 Reads typed segments and writes what the shipped engine says about each one, for the
 engine_native detectors of the auto language benchmark (detectors/engine_native.py).

 Usage:
     engine_native_features PINYIN_LEXICON ENGLISH_LEXICON < segments.tsv > features.tsv

 Input lines:   key <TAB> previous segment (may be empty) <TAB> segment <TAB> 1 when the segment is
                still being typed (no space after it yet), else 0
 Output lines:  a first line that names the fields, then one line per input: key <TAB> one field
                per name in FIELDS below, in that order. A missing number is "nan".

 The Pinyin engine reads the segment without its apostrophes, because duo_convert_pinyin takes
 letters only. The English engine reads the segment as typed, after the previous segment.

 Each engine call is timed on its own with CLOCK_MONOTONIC, so the detector can add up the time
 of the calls that one variant uses. The program writes a summary line to the error stream.

 Fields:
   py_*     duo_convert_pinyin with the shipped Pinyin parameters, 16 candidates: count of results,
            score (log probability) and letters covered of the first result, letters that the
            first result keeps as typed, letters covered by the second result (the longest word
            at the start), count of results that cover every letter.
   pyx_*    the same search with a slip budget of 0, so only exact spellings: score and letters
            kept as typed of the first result.
   en_*     duo_english_readings with the shipped English parameters: the text of the chosen
            reading (the reading of duo_correct_english), the score of the best reading, of the
            text as typed and of the chosen reading, the slip cost of the chosen reading, and
            duo_english_words_known.
   enx_*    duo_english_readings with no slips (slip budgets 0, every space slip at a huge cost):
            the score of the text as typed.
   pred_*   for a segment still being typed, duo_predict_english with one word: the count (0 or 1)
            and the log probability of the most probable longer word that starts with the segment.
   ns_*     nanoseconds of each call.
 */
#define _POSIX_C_SOURCE 199309L
#include "duo_engine.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define CANDIDATES 16
#define READINGS 16
#define HUGE_COST 1.0e9f

static const char *FIELDS =
    "py_count\tpy_score\tpy_consumed\tpy_kept\tpy_first_word_consumed\tpy_full_count"
    "\tpyx_score\tpyx_kept"
    "\ten_text\ten_best\ten_as_typed\ten_chosen\ten_chosen_slip\ten_known"
    "\tenx_as_typed"
    "\tpred_count\tpred_best"
    "\tns_py\tns_pyx\tns_en_readings\tns_en_known\tns_enx\tns_pred\tpy_text";

static void *read_file(const char *path, size_t *size) {
    FILE *file = fopen(path, "rb");
    if (file == NULL) return NULL;
    fseek(file, 0, SEEK_END);
    long length = ftell(file);
    fseek(file, 0, SEEK_SET);
    void *data = length > 0 ? malloc((size_t)length) : NULL;
    if (data != NULL && fread(data, 1, (size_t)length, file) != (size_t)length) {
        free(data);
        data = NULL;
    }
    fclose(file);
    *size = data != NULL ? (size_t)length : 0;
    return data;
}

static long long now_ns(void) {
    struct timespec moment;
    clock_gettime(CLOCK_MONOTONIC, &moment);
    return (long long)moment.tv_sec * 1000000000LL + moment.tv_nsec;
}

/* Count of ASCII letters in a Pinyin reading: the typed letters that the lexicon could not read
   and that the reading keeps as typed. */
static int kept_letters(const char *text) {
    int count = 0;
    for (const char *cursor = text; *cursor; cursor++) {
        if (*cursor >= 'a' && *cursor <= 'z') count++;
    }
    return count;
}

static void print_number(double value) {
    if (isnan(value)) printf("\tnan");
    else printf("\t%.4f", value);
}

/* The score of the reading that is the text as typed, or NAN when the list has none. */
static double as_typed_score(const duo_reading *readings, int count) {
    for (int index = 0; index < count; index++) {
        if (readings[index].as_typed) return readings[index].score;
    }
    return NAN;
}

static duo_params without_slips(duo_params params) {
    params.short_word_budget = 0.0f;
    params.long_word_budget = 0.0f;
    params.missing_space = HUGE_COST;
    params.letter_for_space = HUGE_COST;
    params.extra_space = HUGE_COST;
    params.space_for_letter = HUGE_COST;
    params.shifted_space = HUGE_COST;
    params.letter_for_comma = HUGE_COST;
    params.semicolon_for_apostrophe = HUGE_COST;
    return params;
}

int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: engine_native_features PINYIN_LEXICON ENGLISH_LEXICON < segments.tsv\n");
        return 2;
    }
    size_t pinyin_size, english_size;
    void *pinyin_data = read_file(argv[1], &pinyin_size);
    void *english_data = read_file(argv[2], &english_size);
    duo_lexicon pinyin, english;
    if (pinyin_data == NULL || !duo_lexicon_open(&pinyin, pinyin_data, pinyin_size)) {
        fprintf(stderr, "engine_native_features: %s is not a valid lexicon file\n", argv[1]);
        return 1;
    }
    if (english_data == NULL || !duo_lexicon_open(&english, english_data, english_size)) {
        fprintf(stderr, "engine_native_features: %s is not a valid lexicon file\n", argv[2]);
        return 1;
    }
    duo_params pinyin_params = duo_pinyin_params();
    /* A slip budget of 0 keeps only exact spellings. Letters that no exact spelling covers stay
       as typed at the price of unknown_letter. */
    duo_params pinyin_exact = without_slips(duo_pinyin_params());
    /* A space ends a finished segment, so the comma reading of the last letter applies. A segment
       still being typed has no such reading. */
    duo_params english_closed = duo_english_params();
    duo_params english_open = duo_english_params();
    english_open.last_letter_as_comma = 0;
    duo_params english_exact = without_slips(duo_english_params());
    english_exact.last_letter_as_comma = 0;

    printf("key\t%s\n", FIELDS);

    static char line[4096];
    static duo_result candidates[CANDIDATES];
    static duo_result exact[1];
    static duo_reading readings[READINGS];
    static duo_reading exact_readings[READINGS];
    static duo_predicted_word predicted[1];
    char letters[DUO_MAX_TYPED + 1];
    long inputs = 0;
    long long total_ns = 0;
    while (fgets(line, sizeof line, stdin) != NULL) {
        line[strcspn(line, "\r\n")] = 0;
        char *fields[4];
        int count = 0;
        char *cursor = line;
        while (count < 4) {
            fields[count++] = cursor;
            char *tab = strchr(cursor, '\t');
            if (tab == NULL) break;
            *tab = 0;
            cursor = tab + 1;
        }
        if (count != 4 || (strcmp(fields[3], "0") != 0 && strcmp(fields[3], "1") != 0)) {
            fprintf(stderr, "engine_native_features: expected key, previous, segment, 0 or 1: %s\n", line);
            return 1;
        }
        const char *previous = fields[1];
        const char *segment = fields[2];
        int open = fields[3][0] == '1';
        const duo_params *english_params = open ? &english_open : &english_closed;
        size_t length = 0;
        for (const char *letter = segment; *letter; letter++) {
            if (*letter == '\'') continue;
            if (length >= DUO_MAX_TYPED) {
                fprintf(stderr, "engine_native_features: segment too long: %s\n", segment);
                return 1;
            }
            letters[length++] = *letter;
        }
        letters[length] = 0;
        inputs++;

        long long start = now_ns();
        int py_count = length > 0 ? duo_convert_pinyin(&pinyin, &pinyin_params, letters, candidates, CANDIDATES) : 0;
        long long ns_py = now_ns() - start;

        start = now_ns();
        int pyx_count = length > 0 ? duo_convert_pinyin(&pinyin, &pinyin_exact, letters, exact, 1) : 0;
        long long ns_pyx = now_ns() - start;

        start = now_ns();
        int reading_count = duo_english_readings(&english, english_params, previous, segment, readings, READINGS);
        long long ns_en_readings = now_ns() - start;

        start = now_ns();
        int known = duo_english_words_known(&english, english_params, segment);
        long long ns_en_known = now_ns() - start;

        start = now_ns();
        int exact_count = duo_english_readings(&english, &english_exact, previous, segment, exact_readings, READINGS);
        long long ns_enx = now_ns() - start;

        int predicted_count = 0;
        long long ns_pred = 0;
        if (open) {
            start = now_ns();
            predicted_count = duo_predict_english(&english, english_params, previous, segment, predicted, 1);
            ns_pred = now_ns() - start;
        }
        total_ns += ns_py + ns_pyx + ns_en_readings + ns_en_known + ns_enx + ns_pred;

        printf("%s", fields[0]);
        /* Pinyin with slips. */
        printf("\t%d", py_count);
        if (py_count >= 1) {
            int first_word = py_count >= 2 ? candidates[1].consumed : 0;
            int full = 0;
            for (int index = 0; index < py_count; index++) full += candidates[index].consumed == (int)length;
            print_number(candidates[0].score);
            printf("\t%d\t%d\t%d\t%d", candidates[0].consumed, kept_letters(candidates[0].text), first_word, full);
        } else {
            printf("\tnan\tnan\tnan\tnan\tnan");
        }
        /* Pinyin without slips. */
        if (pyx_count >= 1) {
            print_number(exact[0].score);
            printf("\t%d", kept_letters(exact[0].text));
        } else {
            printf("\tnan\tnan");
        }
        /* English with slips. */
        const char *chosen_text = segment;
        double best = NAN, chosen = NAN, chosen_slip = NAN;
        if (reading_count >= 1) best = readings[0].score;
        for (int index = 0; index < reading_count; index++) {
            if (readings[index].chosen) {
                chosen_text = readings[index].text;
                chosen = readings[index].score;
                chosen_slip = readings[index].slip_cost;
            }
        }
        printf("\t%s", chosen_text);
        print_number(best);
        print_number(as_typed_score(readings, reading_count));
        print_number(chosen);
        print_number(chosen_slip);
        printf("\t%d", known);
        /* English without slips. */
        print_number(as_typed_score(exact_readings, exact_count));
        /* English completions. */
        printf("\t%d", predicted_count);
        print_number(predicted_count >= 1 ? predicted[0].log_probability : NAN);
        printf("\t%lld\t%lld\t%lld\t%lld\t%lld\t%lld", ns_py, ns_pyx, ns_en_readings, ns_en_known, ns_enx, ns_pred);
        printf("\t%s\n", py_count >= 1 ? candidates[0].text : "");
    }
    fprintf(stderr, "engine_native_features: %ld inputs, %.1f us of engine time per input\n", inputs,
            inputs > 0 ? (double)total_ns / 1000.0 / (double)inputs : 0.0);
    free(pinyin_data);
    free(english_data);
    return 0;
}
