/*
 A small shared library over Engine/duo_engine.c for the personal-word benchmark. personal_engine.py
 loads it with ctypes. The library holds the Pinyin lexicon, the English lexicon with its
 supplement, the English word table, the parameters of each language, and one personal table per
 language, so the Python side does not mirror the C structs.

 Language numbers: 0 is Pinyin, 1 is English.

 Build (in WSL, see README.md):
     gcc -std=c11 -O2 -shared -fPIC -I Engine Engine/duo_engine.c \
         scripts/personal-words/engine/personal_shim.c -lm -o libpersonal_shim.so

 Text outputs are lines in `out`, one per result, with fields separated by tabs. A call returns the
 count of results, 0 for input outside the engine, or -1 when `out` is too small.
 */
#include "duo_engine.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PINYIN 0
#define ENGLISH 1

typedef struct {
    uint32_t *words;
    float *word_values;
    uint64_t *pairs;
    float *pair_values;
    duo_personal table;
} owned_table_t;

static duo_lexicon lexicons[2];
static duo_lexicon supplement;
static int opened[2];
static duo_params params[2];
static owned_table_t tables[2];
static duo_word_table word_table;
static int has_word_table;

static void *read_file(const char *path, size_t *size) {
    FILE *file = fopen(path, "rb");
    if (file == NULL) return NULL;
    fseek(file, 0, SEEK_END);
    long length = ftell(file);
    fseek(file, 0, SEEK_SET);
    void *bytes = length > 0 ? malloc((size_t)length) : NULL;
    int read = bytes != NULL && fread(bytes, 1, (size_t)length, file) == (size_t)length;
    fclose(file);
    if (!read) {
        free(bytes);
        return NULL;
    }
    *size = (size_t)length;
    return bytes;
}

static int valid_language(int language) {
    return (language == PINYIN || language == ENGLISH) && opened[language];
}

/* Opens the Pinyin lexicon with the full check and sets the Pinyin parameters. Returns 1 or 0. */
int shim_open_pinyin(const char *path) {
    size_t size;
    void *bytes = read_file(path, &size);
    if (bytes == NULL || !duo_lexicon_open(&lexicons[PINYIN], bytes, size)) return 0;
    params[PINYIN] = duo_pinyin_params();
    opened[PINYIN] = 1;
    return 1;
}

/* Opens the English lexicon with the full check, lays the supplement over it (an empty path for
   none), and sets the English parameters, as EnglishTypingEngine does. Returns 1 or 0. */
int shim_open_english(const char *path, const char *supplement_path) {
    size_t size;
    void *bytes = read_file(path, &size);
    if (bytes == NULL || !duo_lexicon_open(&lexicons[ENGLISH], bytes, size)) return 0;
    if (supplement_path != NULL && supplement_path[0] != 0) {
        void *extra = read_file(supplement_path, &size);
        if (extra == NULL || !duo_lexicon_open(&supplement, extra, size)) return 0;
        if (!duo_lexicon_set_supplement(&lexicons[ENGLISH], &supplement)) return 0;
    }
    params[ENGLISH] = duo_english_params();
    opened[ENGLISH] = 1;
    return 1;
}

/* Opens the word table of duo_predict_english_with_model. It must fit the English lexicon and
   its supplement. Returns 1 or 0. */
int shim_open_word_table(const char *path) {
    size_t size;
    void *bytes = read_file(path, &size);
    if (!opened[ENGLISH] || bytes == NULL || !duo_word_table_open(&word_table, bytes, size)) return 0;
    if (word_table.words_hash != duo_word_table_hash(&lexicons[ENGLISH])) return 0;
    has_word_table = 1;
    return (int)word_table.vocabulary;
}

/* Sets one parameter of a language by its field name. Returns 1, or 0 for an unknown name. */
int shim_set(int language, const char *name, float value) {
    if (!valid_language(language)) return 0;
    return duo_params_set(&params[language], name, value);
}

static void free_table(owned_table_t *table) {
    free(table->words);
    free(table->word_values);
    free(table->pairs);
    free(table->pair_values);
    memset(table, 0, sizeof *table);
}

/* Copies a personal table for a language and turns it on. The arrays follow the rules of
   duo_personal_check in Engine/duo_engine.h for the language's settings. Returns 1, or 0 when the
   table breaks a rule, and the language then has no table. */
int shim_set_table(
    int language, const uint32_t *words, const float *word_values, uint32_t word_count,
    const uint64_t *pairs, const float *pair_values, uint32_t pair_count) {
    if (!valid_language(language)) return 0;
    params[language].personal = NULL;
    owned_table_t *table = &tables[language];
    free_table(table);
    table->words = malloc(sizeof(uint32_t) * (word_count > 0 ? word_count : 1));
    table->word_values = malloc(sizeof(float) * (word_count > 0 ? word_count : 1));
    table->pairs = malloc(sizeof(uint64_t) * (pair_count > 0 ? pair_count : 1));
    table->pair_values = malloc(sizeof(float) * (pair_count > 0 ? pair_count : 1));
    if (table->words == NULL || table->word_values == NULL || table->pairs == NULL || table->pair_values == NULL) abort();
    if (word_count > 0) {
        memcpy(table->words, words, sizeof(uint32_t) * word_count);
        memcpy(table->word_values, word_values, sizeof(float) * word_count);
    }
    if (pair_count > 0) {
        memcpy(table->pairs, pairs, sizeof(uint64_t) * pair_count);
        memcpy(table->pair_values, pair_values, sizeof(float) * pair_count);
    }
    table->table.words = table->words;
    table->table.word_values = table->word_values;
    table->table.word_count = word_count;
    table->table.pairs = table->pairs;
    table->table.pair_values = table->pair_values;
    table->table.pair_count = pair_count;
    /* The value rules depend on the mode, so the check runs on the language's settings: set
       personal_mode, personal_lambda and personal_beta before the table. */
    params[language].personal = &table->table;
    if (!duo_personal_check(&lexicons[language], &params[language])) {
        params[language].personal = NULL;
        free_table(table);
        return 0;
    }
    return 1;
}

/* Turns the personal table of a language off. */
int shim_clear_table(int language) {
    if (!valid_language(language)) return 0;
    params[language].personal = NULL;
    free_table(&tables[language]);
    return 1;
}

/* duo_word_number. `text` NULL gives the first word of the spelling. Returns 1 and sets `number`, or 0. */
int shim_word_number(int language, const char *spelling, const char *text, uint32_t *number) {
    if (!valid_language(language)) return 0;
    return duo_word_number(&lexicons[language], spelling, text, number);
}

/* duo_word_log_probability: NAN for a number that names no word. */
float shim_word_log_probability(int language, uint32_t number) {
    if (!valid_language(language)) return NAN;
    return duo_word_log_probability(&lexicons[language], number);
}

/* duo_pinyin_segment. */
int shim_segment(const char *letters, const char *text, uint32_t *numbers, int *ends, int capacity) {
    if (!valid_language(PINYIN)) return 0;
    return duo_pinyin_segment(&lexicons[PINYIN], letters, text, numbers, ends, capacity);
}

/* Writes results as lines: text <TAB> score <TAB> personal <TAB> consumed. */
static int write_results(const duo_result *results, int count, char *out, int out_size) {
    int used = 0;
    out[0] = 0;
    for (int index = 0; index < count; index++) {
        int wrote = snprintf(out + used, (size_t)(out_size - used), "%s\t%.6f\t%.6f\t%d\n", results[index].text,
                             (double)results[index].score, (double)results[index].personal, results[index].consumed);
        if (wrote < 0 || wrote >= out_size - used) return -1;
        used += wrote;
    }
    return count;
}

/* duo_pinyin_readings_after: `count` readings, `keep` per end state. */
int shim_pinyin_readings(uint32_t previous, const char *letters, int count, int keep, char *out, int out_size) {
    if (!valid_language(PINYIN) || count < 1) return 0;
    duo_result *results = malloc(sizeof(duo_result) * (size_t)count);
    if (results == NULL) abort();
    int found = duo_pinyin_readings_after(&lexicons[PINYIN], &params[PINYIN], previous, letters, results, count, keep);
    int written = write_results(results, found, out, out_size);
    free(results);
    return written;
}

/* duo_convert_pinyin_after with `capacity` results. */
int shim_convert_pinyin(uint32_t previous, const char *letters, int capacity, char *out, int out_size) {
    if (!valid_language(PINYIN) || capacity < 1) return 0;
    duo_result *results = malloc(sizeof(duo_result) * (size_t)capacity);
    if (results == NULL) abort();
    int found = duo_convert_pinyin_after(&lexicons[PINYIN], &params[PINYIN], previous, letters, results, capacity);
    int written = write_results(results, found, out, out_size);
    free(results);
    return written;
}

/* duo_correct_english. Writes "text <TAB> score <TAB> personal" into `out`. Returns 1, or 0. */
int shim_correct(const char *previous_word, const char *typed, int ends_with_space, char *out, int out_size) {
    if (!valid_language(ENGLISH)) return 0;
    duo_params call = params[ENGLISH];
    call.last_letter_as_comma = ends_with_space ? 1 : 0;
    duo_result result;
    if (!duo_correct_english(&lexicons[ENGLISH], &call, previous_word, typed, &result)) return 0;
    int wrote = snprintf(out, (size_t)out_size, "%s\t%.6f\t%.6f", result.text, (double)result.score, (double)result.personal);
    return wrote >= 0 && wrote < out_size ? 1 : -1;
}

/* duo_english_words_known. */
int shim_words_known(const char *typed) {
    if (!valid_language(ENGLISH)) return 0;
    return duo_english_words_known(&lexicons[ENGLISH], &params[ENGLISH], typed);
}

/* duo_english_readings, as EnglishTypingEngine.readings calls it: last_letter_as_comma follows
   `ends_with_space`. Lines: text <TAB> score <TAB> slip cost <TAB> as typed <TAB> chosen <TAB> personal. */
int shim_english_readings(
    const char *previous_word, const char *typed, int capacity, int ends_with_space, char *out, int out_size) {
    if (!valid_language(ENGLISH) || capacity < 2) return 0;
    duo_params call = params[ENGLISH];
    call.last_letter_as_comma = ends_with_space ? 1 : 0;
    duo_reading *readings = malloc(sizeof(duo_reading) * (size_t)capacity);
    if (readings == NULL) abort();
    int count = duo_english_readings(&lexicons[ENGLISH], &call, previous_word, typed, readings, capacity);
    int used = 0;
    out[0] = 0;
    for (int index = 0; index < count; index++) {
        int wrote = snprintf(out + used, (size_t)(out_size - used), "%s\t%.6f\t%.6f\t%d\t%d\t%.6f\n", readings[index].text,
                             (double)readings[index].score, (double)readings[index].slip_cost,
                             readings[index].as_typed, readings[index].chosen, (double)readings[index].personal);
        if (wrote < 0 || wrote >= out_size - used) {
            free(readings);
            return -1;
        }
        used += wrote;
    }
    free(readings);
    return count;
}

static int write_words(const duo_predicted_word *words, int count, char *out, int out_size) {
    int used = 0;
    out[0] = 0;
    for (int index = 0; index < count; index++) {
        int wrote = snprintf(out + used, (size_t)(out_size - used), "%s\t%.6f\t%d\n", words[index].text,
                             (double)words[index].log_probability, words[index].form);
        if (wrote < 0 || wrote >= out_size - used) return -1;
        used += wrote;
    }
    return count;
}

/* duo_predict_english. Lines: text <TAB> value <TAB> form. */
int shim_predict(const char *previous_word, const char *typed, int capacity, char *out, int out_size) {
    if (!valid_language(ENGLISH) || capacity < 1) return 0;
    duo_predicted_word *words = malloc(sizeof(duo_predicted_word) * (size_t)capacity);
    if (words == NULL) abort();
    int count = duo_predict_english(&lexicons[ENGLISH], &params[ENGLISH], previous_word, typed, words, capacity);
    int written = write_words(words, count, out, out_size);
    free(words);
    return written;
}

/* duo_predict_english_with_model, after shim_open_word_table. Lines: text <TAB> value <TAB> form. */
int shim_predict_with_model(
    const float *next, int next_count, float engine_weight, const char *previous_word, const char *typed,
    int capital_only, int capacity, char *out, int out_size) {
    if (!valid_language(ENGLISH) || !has_word_table || capacity < 1) return 0;
    duo_predicted_word *words = malloc(sizeof(duo_predicted_word) * (size_t)capacity);
    if (words == NULL) abort();
    int count = duo_predict_english_with_model(
        &lexicons[ENGLISH], &params[ENGLISH], &word_table, next, next_count, engine_weight, previous_word, typed,
        capital_only, words, capacity);
    int written = write_words(words, count, out, out_size);
    free(words);
    return written;
}
