/*
 Dumps every output of the typing engine for many inputs, with each float as an exact hex value
 (%a), so two builds of the engine can be compared bit for bit. The program uses only the calls
 and fields that the engine had before the personal table, so it builds against the engine at
 git HEAD and against the engine with the personal table.

 Usage:
     invariance_dump pinyin LEXICON < pinyin.tsv > out.txt
     invariance_dump english LEXICON SUPPLEMENT < english.tsv > out.txt
     invariance_dump predict LEXICON SUPPLEMENT WORD_TABLE < predict.tsv > out.txt

 Pinyin: duo_convert_pinyin with 20 candidates, and duo_pinyin_readings with 8 readings and 4
 per end (ChineseLanguageModel.readingCount and readingsPerEnd).
 English: duo_correct_english, duo_english_readings with 8 readings (EnglishReranker.readingCount)
 and duo_english_words_known, with the supplement laid over the lexicon.
 Predict: duo_predict_english with 20 words, and duo_predict_english_with_model with 20 words,
 engine weight 0.3 and made-up model numbers (a fixed function of the token and the case).

 Built with -DPERSONAL_API, the program also reads the environment variable PERSONAL_TABLE as
 "WORDS,PAIRS,SEED,MODE" and sets a personal table of that many random word numbers and random
 pairs, for the timing with a table. Its outputs then differ from the outputs without a table.

 The last line on the error stream gives the count of inputs and the processor time per input.
 */
#include "duo_engine.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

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

static void open_lexicon(duo_lexicon *lexicon, const char *path) {
    size_t size;
    void *data = read_file(path, &size);
    if (data == NULL || !duo_lexicon_open(lexicon, data, size)) {
        fprintf(stderr, "invariance_dump: %s is not a valid lexicon\n", path);
        exit(1);
    }
}

static int split_tabs(char *line, char **fields, int capacity) {
    int count = 0;
    char *cursor = line;
    while (count < capacity) {
        fields[count++] = cursor;
        char *tab = strchr(cursor, '\t');
        if (tab == NULL) break;
        *tab = 0;
        cursor = tab + 1;
    }
    return count;
}

#ifdef PERSONAL_API
static uint64_t random_state;
static uint64_t next_random(void) {
    random_state ^= random_state << 13;
    random_state ^= random_state >> 7;
    random_state ^= random_state << 17;
    return random_state;
}

static int compare_u32(const void *a, const void *b) {
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return (x > y) - (x < y);
}

static int compare_u64(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

/* A table of random word numbers below the lexicon's word count, and random pairs whose second
   word is one of those words. Values are random from 0 to 3 in mode 1, and log probabilities
   from -12 to -4 in mode 2. */
static void set_random_table(duo_params *params, const duo_lexicon *lexicon) {
    const char *setting = getenv("PERSONAL_TABLE");
    if (setting == NULL || setting[0] == 0) return;
    unsigned words_wanted, pairs_wanted, seed;
    int mode;
    if (sscanf(setting, "%u,%u,%u,%d", &words_wanted, &pairs_wanted, &seed, &mode) != 4) {
        fprintf(stderr, "invariance_dump: PERSONAL_TABLE must be WORDS,PAIRS,SEED,MODE\n");
        exit(2);
    }
    random_state = 0x9E3779B97F4A7C15ull ^ seed;
    uint32_t *words = malloc(sizeof(uint32_t) * words_wanted);
    uint64_t *pairs = malloc(sizeof(uint64_t) * pairs_wanted);
    for (unsigned index = 0; index < words_wanted; index++) words[index] = (uint32_t)(next_random() % lexicon->word_count);
    qsort(words, words_wanted, sizeof(uint32_t), compare_u32);
    unsigned word_count = 0;
    for (unsigned index = 0; index < words_wanted; index++) {
        if (word_count == 0 || words[index] != words[word_count - 1]) words[word_count++] = words[index];
    }
    for (unsigned index = 0; index < pairs_wanted; index++) {
        uint32_t previous = (uint32_t)(next_random() % lexicon->word_count);
        uint32_t word = words[next_random() % word_count];
        pairs[index] = ((uint64_t)previous << 32) | word;
    }
    qsort(pairs, pairs_wanted, sizeof(uint64_t), compare_u64);
    unsigned pair_count = 0;
    for (unsigned index = 0; index < pairs_wanted; index++) {
        if (pair_count == 0 || pairs[index] != pairs[pair_count - 1]) pairs[pair_count++] = pairs[index];
    }
    float *word_values = malloc(sizeof(float) * word_count);
    float *pair_values = malloc(sizeof(float) * pair_count);
    for (unsigned index = 0; index < word_count; index++) {
        double unit = (double)(next_random() % 1000000) / 1000000.0;
        word_values[index] = (float)(mode == 2 ? -12.0 + 8.0 * unit : 3.0 * unit);
    }
    for (unsigned index = 0; index < pair_count; index++) {
        double unit = (double)(next_random() % 1000000) / 1000000.0;
        pair_values[index] = (float)(mode == 2 ? -8.0 + 6.0 * unit : 3.0 * unit);
    }
    static duo_personal personal;
    personal.words = words;
    personal.word_values = word_values;
    personal.word_count = word_count;
    personal.pairs = pairs;
    personal.pair_values = pair_values;
    personal.pair_count = pair_count;
    params->personal = &personal;
    params->personal_mode = mode;
    params->personal_lambda = 0.3f;
    params->personal_beta = 0.5f;
    if (!duo_personal_check(lexicon, params)) {
        fprintf(stderr, "invariance_dump: the random table fails duo_personal_check\n");
        exit(1);
    }
    fprintf(stderr, "invariance_dump: personal table of %u words and %u pairs, mode %d\n", word_count, pair_count, mode);
}
#endif

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: invariance_dump pinyin|english|predict LEXICON [SUPPLEMENT [WORD_TABLE]]\n");
        return 2;
    }
    const char *mode = argv[1];
    int pinyin = strcmp(mode, "pinyin") == 0;
    int english = strcmp(mode, "english") == 0;
    int predict = strcmp(mode, "predict") == 0;
    if (!pinyin && !english && !predict) return 2;
    static duo_lexicon lexicon, supplement;
    open_lexicon(&lexicon, argv[2]);
    if ((english || predict) && argc >= 4) {
        open_lexicon(&supplement, argv[3]);
        if (!duo_lexicon_set_supplement(&lexicon, &supplement)) {
            fprintf(stderr, "invariance_dump: %s is not a valid supplement\n", argv[3]);
            return 1;
        }
    }
    duo_word_table table;
    float *next = NULL;
    if (predict) {
        if (argc < 5) return 2;
        size_t size;
        void *data = read_file(argv[4], &size);
        if (data == NULL || !duo_word_table_open(&table, data, size)) {
            fprintf(stderr, "invariance_dump: %s is not a valid word table\n", argv[4]);
            return 1;
        }
        next = malloc(sizeof(float) * table.vocabulary);
    }
    duo_params params = pinyin ? duo_pinyin_params() : duo_english_params();
#ifdef PERSONAL_API
    set_random_table(&params, &lexicon);
#endif

    char line[4096];
    long inputs = 0;
    clock_t started = clock();
    while (fgets(line, sizeof line, stdin) != NULL) {
        inputs++;
        line[strcspn(line, "\r\n")] = 0;
        char *fields[3];
        int count = split_tabs(line, fields, 3);
        if (pinyin) {
            if (count != 2) return 1;
            static duo_result results[20];
            int found = duo_convert_pinyin(&lexicon, &params, fields[1], results, 20);
            printf("%s\tC", fields[0]);
            for (int index = 0; index < found; index++) {
                printf("\t%s|%d|%a", results[index].text, results[index].consumed, (double)results[index].score);
            }
            found = duo_pinyin_readings(&lexicon, &params, fields[1], results, 8, 4);
            printf("\tR");
            for (int index = 0; index < found; index++) {
                printf("\t%s|%d|%a", results[index].text, results[index].consumed, (double)results[index].score);
            }
            printf("\n");
        } else if (english) {
            if (count != 3) return 1;
            duo_result result;
            int ok = duo_correct_english(&lexicon, &params, fields[1], fields[2], &result);
            printf("%s\tC\t%d", fields[0], ok);
            if (ok) printf("\t%s|%d|%a", result.text, result.consumed, (double)result.score);
            static duo_reading readings[8];
            int found = duo_english_readings(&lexicon, &params, fields[1], fields[2], readings, 8);
            printf("\tR");
            for (int index = 0; index < found; index++) {
                printf("\t%s|%a|%a|%d|%d", readings[index].text, (double)readings[index].score,
                       (double)readings[index].slip_cost, readings[index].as_typed, readings[index].chosen);
            }
            printf("\tK\t%d\n", duo_english_words_known(&lexicon, &params, fields[2]));
        } else {
            if (count != 3) return 1;
            static duo_predicted_word words[20];
            int found = duo_predict_english(&lexicon, &params, fields[1], fields[2], words, 20);
            printf("%s\tP", fields[0]);
            for (int index = 0; index < found; index++) {
                printf("\t%s|%a|%d", words[index].text, (double)words[index].log_probability, words[index].form);
            }
            /* Made-up model numbers: a fixed function of the token and the input number. */
            for (uint32_t token = 0; token < table.vocabulary; token++) {
                uint32_t mixed = (token * 2654435761u) ^ (uint32_t)(inputs * 40503u);
                next[token] = -1.0f - (float)(mixed % 20000u) / 1000.0f;
            }
            found = duo_predict_english_with_model(
                &lexicon, &params, &table, next, (int)table.vocabulary, 0.3f, fields[1], fields[2], 0, words, 20);
            printf("\tM");
            for (int index = 0; index < found; index++) {
                printf("\t%s|%a|%d", words[index].text, (double)words[index].log_probability, words[index].form);
            }
            printf("\n");
        }
    }
    double milliseconds = 1000.0 * (double)(clock() - started) / CLOCKS_PER_SEC;
    fprintf(stderr, "invariance_dump %s: %ld inputs, %.3f ms of processor time per input\n", mode, inputs,
            inputs > 0 ? milliseconds / (double)inputs : 0.0);
    free(next);
    return 0;
}
