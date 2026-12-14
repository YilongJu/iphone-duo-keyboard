/*
 Checks the personal table of the typing engine (docs/personal-word-counts-design.md, section
 "C engine interface") on the lexicon files that ship. Each check prints PASS or FAIL with the
 numbers it compared. The exit status is the count of failed checks.

 Build and run: bash scripts/personal-words/engine/run_check.sh (in WSL).
 */
#include "duo_engine.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define ROOT "/mnt/d/Github/iphone-duo-keyboard/"

static int failures = 0;

static void check(int passed, const char *name, const char *detail) {
    printf("%s  %s%s%s\n", passed ? "PASS" : "FAIL", name, detail[0] ? ": " : "", detail);
    if (!passed) failures++;
}

static void *read_file(const char *path, size_t *size) {
    FILE *file = fopen(path, "rb");
    if (file == NULL) return NULL;
    fseek(file, 0, SEEK_END);
    long length = ftell(file);
    fseek(file, 0, SEEK_SET);
    void *data = malloc((size_t)length);
    if (data == NULL || fread(data, 1, (size_t)length, file) != (size_t)length) abort();
    fclose(file);
    *size = (size_t)length;
    return data;
}

static void open_lexicon(duo_lexicon *lexicon, const char *path) {
    size_t size;
    void *data = read_file(path, &size);
    if (data == NULL || !duo_lexicon_open_checked_before(lexicon, data, size)) {
        fprintf(stderr, "cannot open %s\n", path);
        exit(100);
    }
}

static duo_lexicon zh, en, supplement;
static duo_word_table word_table;

/* duo_personal_check of the table and settings in `params`, in one place, so that a copy of this
   check can call an engine whose duo_personal_check has another signature. */
static int table_check(const duo_lexicon *lexicon, const duo_params *params) {
    return duo_personal_check(lexicon, params);
}

/* A personal table built from up to 8 words and 8 pairs, given in any order. */
typedef struct {
    uint32_t words[8];
    float word_values[8];
    uint64_t pairs[8];
    float pair_values[8];
    duo_personal table;
} small_table_t;

static void table_start(small_table_t *table) {
    memset(table, 0, sizeof *table);
    table->table.words = table->words;
    table->table.word_values = table->word_values;
    table->table.pairs = table->pairs;
    table->table.pair_values = table->pair_values;
}

static void table_word(small_table_t *table, uint32_t word, float value) {
    uint32_t place = table->table.word_count++;
    while (place > 0 && table->words[place - 1] > word) {
        table->words[place] = table->words[place - 1];
        table->word_values[place] = table->word_values[place - 1];
        place--;
    }
    table->words[place] = word;
    table->word_values[place] = value;
}

static void table_pair(small_table_t *table, uint32_t previous, uint32_t word, float value) {
    uint64_t key = ((uint64_t)previous << 32) | word;
    uint32_t place = table->table.pair_count++;
    while (place > 0 && table->pairs[place - 1] > key) {
        table->pairs[place] = table->pairs[place - 1];
        table->pair_values[place] = table->pair_values[place - 1];
        place--;
    }
    table->pairs[place] = key;
    table->pair_values[place] = value;
}

static uint32_t number(const duo_lexicon *lexicon, const char *spelling, const char *text) {
    uint32_t found;
    if (!duo_word_number(lexicon, spelling, text, &found)) {
        fprintf(stderr, "no word %s / %s\n", spelling, text ? text : "(first)");
        exit(101);
    }
    return found;
}

static int same_results(const duo_result *a, int a_count, const duo_result *b, int b_count) {
    if (a_count != b_count) return 0;
    for (int index = 0; index < a_count; index++) {
        if (strcmp(a[index].text, b[index].text) != 0 || a[index].consumed != b[index].consumed
            || memcmp(&a[index].score, &b[index].score, sizeof(float)) != 0) return 0;
    }
    return 1;
}

static void check_null_invariance(void) {
    char detail[256];
    small_table_t empty;
    table_start(&empty);
    duo_params plain = duo_pinyin_params();
    duo_params with_empty = plain;
    with_empty.personal = &empty.table;
    const char *inputs[] = { "shi", "woshixuesheng", "nihaoma", "zhongguorenminjiefangjun", "dianhus", "xainzai" };
    int same = 1;
    for (int index = 0; index < 6; index++) {
        duo_result a[20], b[20];
        int a_count = duo_convert_pinyin(&zh, &plain, inputs[index], a, 20);
        int b_count = duo_convert_pinyin(&zh, &with_empty, inputs[index], b, 20);
        same &= same_results(a, a_count, b, b_count);
        a_count = duo_pinyin_readings(&zh, &plain, inputs[index], a, 8, 4);
        b_count = duo_pinyin_readings(&zh, &with_empty, inputs[index], b, 8, 4);
        same &= same_results(a, a_count, b, b_count);
        for (int k = 0; k < b_count; k++) same &= b[k].personal == 0.0f;
    }
    check(same, "NULL table and empty table give the same Pinyin results", "6 inputs, candidates and readings");

    duo_params english = duo_english_params();
    duo_params english_empty = english;
    english_empty.personal = &empty.table;
    const char *typed[] = { "teh", "hwo", "ane", "thequick", "hellom", "don;t", "of teh" };
    same = 1;
    for (int index = 0; index < 7; index++) {
        duo_reading a[8], b[8];
        int a_count = duo_english_readings(&en, &english, "", typed[index], a, 8);
        int b_count = duo_english_readings(&en, &english_empty, "", typed[index], b, 8);
        same &= a_count == b_count;
        for (int k = 0; k < a_count && k < b_count; k++) {
            same &= strcmp(a[k].text, b[k].text) == 0 && memcmp(&a[k].score, &b[k].score, sizeof(float)) == 0
                && a[k].chosen == b[k].chosen && b[k].personal == 0.0f;
        }
    }
    duo_predicted_word pa[20], pb[20];
    int a_count = duo_predict_english(&en, &english, "thank", "y", pa, 20);
    int b_count = duo_predict_english(&en, &english_empty, "thank", "y", pb, 20);
    same &= a_count == b_count && memcmp(pa, pb, sizeof(duo_predicted_word) * (size_t)a_count) == 0;
    snprintf(detail, sizeof detail, "7 typed spans and one prediction");
    check(same, "NULL table and empty table give the same English results", detail);
}

static void check_mode_one_raises_a_word(void) {
    char detail[256];
    duo_params params = duo_pinyin_params();
    duo_result before[10];
    int count = duo_convert_pinyin(&zh, &params, "shi", before, 10);
    /* The sixth candidate is a word of the exact spelling "shi" well below the first. */
    uint32_t target = number(&zh, "shi", before[5].text);
    float gap = before[0].score - before[5].score;
    small_table_t table;
    table_start(&table);
    table_word(&table, target, gap + 1.0f);
    params.personal = &table.table;
    params.personal_mode = 1;
    check(table_check(&zh, &params), "the table passes duo_personal_check", "");
    duo_result after[10];
    duo_convert_pinyin(&zh, &params, "shi", after, 10);
    snprintf(detail, sizeof detail, "%d candidates, %s was 6th, gap %.3f; first now %s, personal %.3f",
             count, before[5].text, gap, after[0].text, after[0].personal);
    check(strcmp(after[0].text, before[5].text) == 0 && fabsf(after[0].personal - (gap + 1.0f)) < 1e-4f,
          "mode 1 lifts a lower word of \"shi\" to the first reading", detail);
    /* The first result holds the word, so the single-word list leaves it out (each text once). */
    int times = 0;
    for (int index = 0; index < 10; index++) times += strcmp(after[index].text, before[5].text) == 0;
    snprintf(detail, sizeof detail, "%s appears %d time(s) in 10 results", before[5].text, times);
    check(times == 1, "the raised word appears once in the results", detail);
    /* A smaller value lifts the word over the second candidate only: the single-word candidates
       are sorted by the new score, and the first reading stays. */
    table.word_values[0] = before[1].score - before[5].score + 0.5f;
    duo_convert_pinyin(&zh, &params, "shi", after, 10);
    snprintf(detail, sizeof detail, "value %.3f: results %s, %s (score %.3f, personal %.3f), %s",
             table.word_values[0], after[0].text, after[1].text, after[1].score, after[1].personal, after[2].text);
    check(strcmp(after[0].text, before[0].text) == 0 && strcmp(after[1].text, before[5].text) == 0
          && strcmp(after[2].text, before[1].text) == 0 && after[1].personal == table.word_values[0],
          "the single-word candidates are sorted by the new score", detail);
    duo_result readings[8];
    int found = duo_pinyin_readings(&zh, &params, "shi", readings, 8, 4);
    snprintf(detail, sizeof detail, "%d readings, first %s, personal %.3f", found, readings[0].text, readings[0].personal);
    check(found > 0 && strcmp(readings[0].text, after[0].text) == 0 && readings[0].score == after[0].score
          && readings[0].personal == after[0].personal, "the readings agree with the conversion, personal part too", detail);
}

static void check_pair_needs_its_previous_word(void) {
    char detail[512];
    duo_params params = duo_pinyin_params();
    uint32_t xue = number(&zh, "xue", "学"), dian = number(&zh, "dian", "电");
    uint32_t li_target = number(&zh, "li", "离");
    duo_result plain, after_xue, after_dian;
    duo_convert_pinyin(&zh, &params, "li", &plain, 1);
    duo_convert_pinyin_after(&zh, &params, xue, "li", &after_xue, 1);
    duo_convert_pinyin_after(&zh, &params, dian, "li", &after_dian, 1);
    small_table_t table;
    table_start(&table);
    table_word(&table, li_target, 0.0f);
    table_pair(&table, xue, li_target, 8.0f);
    params.personal = &table.table;
    check(table_check(&zh, &params), "the pair table passes duo_personal_check", "");
    duo_result plain2, after_xue2, after_dian2;
    duo_convert_pinyin(&zh, &params, "li", &plain2, 1);
    duo_convert_pinyin_after(&zh, &params, xue, "li", &after_xue2, 1);
    duo_convert_pinyin_after(&zh, &params, dian, "li", &after_dian2, 1);
    snprintf(detail, sizeof detail,
             "without table: alone %s, after 学 %s, after 电 %s; with pair (学, 离): alone %s, after 学 %s (personal %.2f), after 电 %s",
             plain.text, after_xue.text, after_dian.text, plain2.text, after_xue2.text, after_xue2.personal, after_dian2.text);
    check(strcmp(after_xue2.text, "离") == 0 && strcmp(after_xue.text, "离") != 0
          && strcmp(plain2.text, plain.text) == 0 && plain2.score == plain.score
          && strcmp(after_dian2.text, after_dian.text) == 0 && after_dian2.score == after_dian.score
          && after_xue2.personal == 8.0f,
          "a pair value acts only after its previous word", detail);
}

static void check_deep_word_is_scored(void) {
    char detail[512];
    duo_params params = duo_pinyin_params();
    /* The lowest word of the node "shi" among the first 200 single-word candidates with the exact
       spelling: a word far down the node, which the skip of estimated words would pass over. */
    static duo_result candidates[200];
    int count = duo_convert_pinyin(&zh, &params, "shi", candidates, 200);
    int deepest = -1;
    for (int index = 1; index < count; index++) {
        uint32_t found;
        if (candidates[index].consumed != 3 || !duo_word_number(&zh, "shi", candidates[index].text, &found)) continue;
        if (duo_word_log_probability(&zh, found) == candidates[index].score) deepest = index;
    }
    if (deepest < 0) {
        check(0, "a deep word of a node is still scored", "no deep word found");
        return;
    }
    uint32_t deep = number(&zh, "shi", candidates[deepest].text);
    duo_result plain;
    duo_convert_pinyin(&zh, &params, "woshi", &plain, 1);
    small_table_t table;
    table_start(&table);
    table_word(&table, deep, 25.0f);
    params.personal = &table.table;
    duo_result raised, readings[8];
    duo_convert_pinyin(&zh, &params, "woshi", &raised, 1);
    int found = duo_pinyin_readings(&zh, &params, "woshi", readings, 8, 4);
    char expected[64];
    snprintf(expected, sizeof expected, "我%s", candidates[deepest].text);
    snprintf(detail, sizeof detail,
             "%s is candidate %d of \"shi\" (own log probability %.2f); \"woshi\" reads %s without and %s with value 25 (personal %.2f); readings first %s",
             candidates[deepest].text, deepest + 1, candidates[deepest].score, plain.text, raised.text, raised.personal,
             found > 0 ? readings[0].text : "-");
    check(strcmp(raised.text, expected) == 0 && found > 0 && strcmp(readings[0].text, expected) == 0,
          "a word deep in a node with a personal value is still scored", detail);
}

static void check_mode_two(void) {
    char detail[512];
    duo_params params = duo_pinyin_params();
    duo_result before[12];
    duo_convert_pinyin(&zh, &params, "shi", before, 12);
    uint32_t target = number(&zh, "shi", before[10].text);
    float own = duo_word_log_probability(&zh, target);
    small_table_t table;
    table_start(&table);
    table_word(&table, target, logf(0.5f));
    params.personal = &table.table;
    params.personal_mode = 2;
    params.personal_lambda = 0.5f;
    params.personal_beta = 0.0f;
    duo_result after[12];
    duo_convert_pinyin(&zh, &params, "shi", after, 12);
    snprintf(detail, sizeof detail, "%s (own %.3f) with person P 0.5, lambda 0.5: first reading %s, personal %.3f",
             before[10].text, own, after[0].text, after[0].personal);
    check(strcmp(after[0].text, before[10].text) == 0 && after[0].personal > 0.0f,
          "mode 2 lifts a word to the first reading", detail);
    /* A person probability that lifts the word to the second single-word place. The single-word
       candidate starts from the word's own log probability, so lp' is exact there:
       log(0.5 e^own + 0.5 P) = -6 for P = 2 e^-6 - e^own. */
    double person = 2.0 * exp(-6.0) - exp((double)own);
    table.word_values[0] = (float)log(person);
    duo_convert_pinyin(&zh, &params, "shi", after, 12);
    double expected = log(0.5 * exp((double)own) + 0.5 * exp((double)table.word_values[0]));
    snprintf(detail, sizeof detail, "P %.5f: results %s, %s (score %.4f, expected %.4f, personal %.4f), %s",
             person, after[0].text, after[1].text, after[1].score, expected, after[1].personal, after[2].text);
    check(strcmp(after[0].text, before[0].text) == 0 && strcmp(after[1].text, before[10].text) == 0
          && fabs((double)after[1].score - expected) < 1e-4 && fabs((double)after[1].personal - (expected - own)) < 1e-4,
          "mode 2 gives lp' = log((1 - lambda) e^lp + lambda P)", detail);
    /* A low personal probability never lowers a word: lp' = max(lp, ...). */
    table.word_values[0] = -40.0f;
    duo_convert_pinyin(&zh, &params, "shi", after, 12);
    int same = 1;
    for (int index = 0; index < 12; index++) {
        same &= strcmp(after[index].text, before[index].text) == 0 && after[index].score == before[index].score
            && after[index].personal == 0.0f;
    }
    check(same, "mode 2 leaves a word whose personal probability is lower unchanged", "value -40");
    /* The pair term: with beta 1 only the pair counts, and only after its previous word. */
    uint32_t xue = number(&zh, "xue", "学");
    table.word_values[0] = -INFINITY;
    table_pair(&table, xue, target, logf(0.9f));
    params.personal_beta = 1.0f;
    duo_result plain, after_xue;
    duo_convert_pinyin(&zh, &params, "shi", &plain, 1);
    duo_convert_pinyin_after(&zh, &params, xue, "shi", &after_xue, 1);
    snprintf(detail, sizeof detail, "alone %s (personal %.3f), after 学 %s (personal %.3f)",
             plain.text, plain.personal, after_xue.text, after_xue.personal);
    check(strcmp(plain.text, before[0].text) == 0 && plain.personal == 0.0f
          && strcmp(after_xue.text, before[10].text) == 0 && after_xue.personal > 0.0f,
          "mode 2 pair term acts after its previous word only", detail);
}

static void check_segment(void) {
    struct { const char *letters, *text; } clauses[] = {
        { "woshixuesheng", "我是学生" },
        { "nihaoma", "你好吗" },
        { "zhongguorenmin", "中国人民" },
        { "jintiantianqihenhao", "今天天气很好" },
        { "womenyiqiqukandianying", "我们一起去看电影" },
    };
    for (int index = 0; index < 5; index++) {
        uint32_t numbers[32];
        int ends[32];
        int count = duo_pinyin_segment(&zh, clauses[index].letters, clauses[index].text, numbers, ends, 32);
        char detail[512];
        int used = snprintf(detail, sizeof detail, "%s -> %d words:", clauses[index].text, count);
        /* Rebuild the letters from the ends and check every word round trip. */
        int ok = count > 0 && ends[count - 1] == (int)strlen(clauses[index].letters);
        int start = 0;
        for (int word = 0; word < count && ok; word++) {
            char spelling[64];
            int length = ends[word] - start;
            memcpy(spelling, clauses[index].letters + start, (size_t)length);
            spelling[length] = 0;
            used += snprintf(detail + used, sizeof detail - (size_t)used, " %s#%u", spelling, numbers[word]);
            ok &= !isnan(duo_word_log_probability(&zh, numbers[word])) && length > 0;
            start = ends[word];
        }
        check(ok, "segment covers a real clause", detail);
    }
    uint32_t numbers[4];
    int ends[4];
    char detail[128];
    int none = duo_pinyin_segment(&zh, "nihao", "再见", numbers, ends, 4);
    int small = duo_pinyin_segment(&zh, "womenyiqiqukandianying", "我们一起去看电影", numbers, ends, 2);
    snprintf(detail, sizeof detail, "mismatch gives %d, capacity 2 gives %d", none, small);
    check(none == 0 && small == -1, "segment refuses a mismatch and a short capacity", detail);
}

static void check_word_numbers(void) {
    char detail[512];
    duo_params params = duo_pinyin_params();
    duo_result candidates[10];
    int count = duo_convert_pinyin(&zh, &params, "nihao", candidates, 10);
    int ok = 1, checked = 0;
    for (int index = 1; index < count; index++) {
        if (candidates[index].consumed != 5) continue;
        uint32_t found;
        ok &= duo_word_number(&zh, "nihao", candidates[index].text, &found);
        ok &= duo_word_log_probability(&zh, found) == candidates[index].score;
        checked++;
    }
    snprintf(detail, sizeof detail, "%d exact candidates of \"nihao\": number found and own log probability equals the candidate score", checked);
    check(ok && checked > 0, "Pinyin word number round trip", detail);

    uint32_t the = number(&en, "the", "the"), first = number(&en, "the", NULL);
    uint32_t missing;
    int absent = duo_word_number(&en, "qqqqz", NULL, &missing);
    int wrong_text = duo_word_number(&zh, "nihao", "再见", &missing);
    snprintf(detail, sizeof detail, "the=%u, first word of \"the\"=%u, log probability %.3f; unknown spelling %d, wrong text %d",
             the, first, duo_word_log_probability(&en, the), absent, wrong_text);
    check(the == first && !absent && !wrong_text && !isnan(duo_word_log_probability(&en, the))
          && isnan(duo_word_log_probability(&en, DUO_NO_WORD)), "English word number and refusals", detail);

    /* A word that only the supplement holds gets DUO_SUPPLEMENT_BIT. */
    const char *tries[] = { "pytorch", "huggingface", "kubernetes", "llm", "langchain", "numpy", "tensorflow", "ollama" };
    int seen = 0;
    for (int index = 0; index < 8 && !seen; index++) {
        uint32_t found;
        if (duo_word_number(&en, tries[index], NULL, &found) && (found & DUO_SUPPLEMENT_BIT)) {
            snprintf(detail, sizeof detail, "%s = supplement word %u, log probability %.3f", tries[index],
                     found & ~DUO_SUPPLEMENT_BIT, duo_word_log_probability(&en, found));
            seen = !isnan(duo_word_log_probability(&en, found));
        }
    }
    check(seen, "a supplement-only English word has DUO_SUPPLEMENT_BIT", seen ? detail : "none of the tried words");
}

static void check_after_calls(void) {
    char detail[512];
    duo_params params = duo_pinyin_params();
    uint32_t xue = number(&zh, "xue", "学");
    duo_result plain, after_none, after_xue, readings_after[8];
    duo_convert_pinyin(&zh, &params, "sheng", &plain, 1);
    duo_convert_pinyin_after(&zh, &params, DUO_NO_WORD, "sheng", &after_none, 1);
    duo_convert_pinyin_after(&zh, &params, xue, "sheng", &after_xue, 1);
    int found = duo_pinyin_readings_after(&zh, &params, xue, "sheng", readings_after, 8, 4);
    snprintf(detail, sizeof detail, "\"sheng\" alone %s (%.3f), after DUO_NO_WORD %s (%.3f), after 学 %s (%.3f), readings after 学 first %s (%.3f)",
             plain.text, plain.score, after_none.text, after_none.score, after_xue.text, after_xue.score,
             found > 0 ? readings_after[0].text : "-", found > 0 ? readings_after[0].score : 0.0f);
    check(strcmp(plain.text, after_none.text) == 0 && plain.score == after_none.score
          && strcmp(after_xue.text, plain.text) != 0 && found > 0
          && strcmp(readings_after[0].text, after_xue.text) == 0 && readings_after[0].score == after_xue.score,
          "the _after calls start after the previous word", detail);
    duo_result bad;
    check(duo_convert_pinyin_after(&zh, &params, zh.word_count, "sheng", &bad, 1) == 0,
          "a previous word number outside the lexicon is refused", "");
}

static void check_personal_part(void) {
    char detail[512];
    duo_params params = duo_pinyin_params();
    /* 我是 is two lexicon words (see the segment check), so the reading holds both values and
       the pair value: 1.25 + (0.5 + 2) = 3.75. */
    uint32_t wo = number(&zh, "wo", "我"), shi = number(&zh, "shi", "是");
    small_table_t table;
    table_start(&table);
    table_word(&table, wo, 1.25f);
    table_word(&table, shi, 0.5f);
    table_pair(&table, wo, shi, 2.0f);
    params.personal = &table.table;
    duo_result result, readings[8];
    duo_convert_pinyin(&zh, &params, "woshi", &result, 1);
    int found = duo_pinyin_readings(&zh, &params, "woshi", readings, 8, 4);
    float later = -1.0f;
    for (int index = 1; index < found; index++) {
        if (strncmp(readings[index].text, "我", strlen("我")) == 0 && later < 0.0f) later = readings[index].personal;
    }
    snprintf(detail, sizeof detail, "\"woshi\" reads %s with personal %.3f; readings first %s personal %.3f; next reading that starts with 我 personal %.3f (1.25 expected)",
             result.text, result.personal, found > 0 ? readings[0].text : "-", found > 0 ? readings[0].personal : 0.0f, later);
    check(strcmp(result.text, "我是") == 0 && result.personal == 3.75f && found > 0 && readings[0].personal == 3.75f
          && later == 1.25f, "the personal part is the sum of the values along the reading", detail);
    duo_convert_pinyin(&zh, &params, "wo", &result, 1);
    snprintf(detail, sizeof detail, "\"wo\" reads %s with personal %.3f", result.text, result.personal);
    check(strcmp(result.text, "我") == 0 && result.personal == 1.25f, "the personal part of one word is its value", detail);
}

static void check_english(void) {
    char detail[512];
    duo_params params = duo_english_params();
    duo_result plain;
    duo_correct_english(&en, &params, "", "hwo", &plain);
    uint32_t how = number(&en, "how", "how");
    small_table_t table;
    table_start(&table);
    table_word(&table, how, 1.0f);
    params.personal = &table.table;
    duo_result changed;
    duo_correct_english(&en, &params, "", "hwo", &changed);
    duo_reading readings[8];
    int count = duo_english_readings(&en, &params, "", "hwo", readings, 8);
    float chosen_personal = -1.0f;
    for (int index = 0; index < count; index++) if (readings[index].chosen) chosen_personal = readings[index].personal;
    snprintf(detail, sizeof detail, "\"hwo\" corrects to %s without and %s with value 1 on \"how\" (personal %.2f, chosen reading personal %.2f)",
             plain.text, changed.text, changed.personal, chosen_personal);
    check(strcmp(plain.text, "who") == 0 && strcmp(changed.text, "how") == 0 && changed.personal == 1.0f
          && chosen_personal == 1.0f, "a personal value changes the chosen correction", detail);

    duo_params protect = duo_english_params();
    duo_result corrected, kept;
    duo_correct_english(&en, &protect, "", "ane", &corrected);
    uint32_t ane = number(&en, "ane", "ane");
    small_table_t keep_table;
    table_start(&keep_table);
    table_word(&keep_table, ane, 3.0f);
    protect.personal = &keep_table.table;
    duo_correct_english(&en, &protect, "", "ane", &kept);
    count = duo_english_readings(&en, &protect, "", "ane", readings, 8);
    float typed_personal = -1.0f;
    int typed_chosen = 0;
    for (int index = 0; index < count; index++) {
        if (readings[index].as_typed) {
            typed_personal = readings[index].personal;
            typed_chosen = readings[index].chosen;
        }
    }
    snprintf(detail, sizeof detail, "\"ane\" (a lexicon word) corrects to %s without and stays %s with value 3 (typed reading personal %.2f, chosen %d)",
             corrected.text, kept.text, typed_personal, typed_chosen);
    check(strcmp(corrected.text, "and") == 0 && strcmp(kept.text, "ane") == 0 && typed_personal == 3.0f && typed_chosen,
          "a personal value protects a typed word through the margin rule", detail);

    /* A pair value acts after its previous word only: "hwo" after "i" with the pair (i, how). */
    duo_params pair_params = duo_english_params();
    uint32_t i_word = number(&en, "i", NULL);
    small_table_t pair_table;
    table_start(&pair_table);
    table_word(&pair_table, how, 0.0f);
    table_pair(&pair_table, i_word, how, 1.0f);
    pair_params.personal = &pair_table.table;
    duo_result alone, after_i;
    duo_correct_english(&en, &pair_params, "", "hwo", &alone);
    duo_correct_english(&en, &pair_params, "i", "hwo", &after_i);
    duo_result after_i_plain;
    duo_params bare = duo_english_params();
    duo_correct_english(&en, &bare, "i", "hwo", &after_i_plain);
    snprintf(detail, sizeof detail, "\"hwo\" alone %s, after \"i\" %s (without table after \"i\": %s)",
             alone.text, after_i.text, after_i_plain.text);
    check(strcmp(alone.text, "who") == 0 && strcmp(after_i.text, "how") == 0 && strcmp(after_i_plain.text, "how") != 0,
          "an English pair value acts after its previous word only", detail);
}

static void check_predictions(void) {
    char detail[512];
    duo_params params = duo_english_params();
    duo_predicted_word before[20], after[20];
    int count = duo_predict_english(&en, &params, "", "to", before, 20);
    int target = count > 12 ? 12 : count - 1;
    char target_text[64];
    snprintf(target_text, sizeof target_text, "%s", before[target].text);
    uint32_t word = number(&en, target_text, target_text);
    float gap = before[0].log_probability - before[target].log_probability;
    small_table_t table;
    table_start(&table);
    table_word(&table, word, gap + 0.5f);
    params.personal = &table.table;
    params.personal_prediction_weight = 1.0f;
    int found = duo_predict_english(&en, &params, "", "to", after, 20);
    snprintf(detail, sizeof detail, "\"%s\" was %d of %d (gap %.3f); with weight 1 first is %s at %.3f",
             target_text, target + 1, count, gap, found > 0 ? after[0].text : "-", found > 0 ? after[0].log_probability : 0.0f);
    check(found > 0 && strcmp(after[0].text, target_text) == 0, "a personal value moves a predicted word first", detail);
    params.personal_prediction_weight = 0.0f;
    found = duo_predict_english(&en, &params, "", "to", after, 20);
    int same = found == count;
    for (int index = 0; index < found && same; index++) {
        same = strcmp(before[index].text, after[index].text) == 0 && before[index].log_probability == after[index].log_probability;
    }
    check(same, "with personal_prediction_weight 0 the prediction order stays", "");

    /* A personal pair after "thank". */
    duo_params pair_params = duo_english_params();
    uint32_t thank = number(&en, "thank", NULL), yours = number(&en, "yours", "yours");
    small_table_t pair_table;
    table_start(&pair_table);
    table_word(&pair_table, yours, 0.0f);
    table_pair(&pair_table, thank, yours, 20.0f);
    pair_params.personal = &pair_table.table;
    duo_predicted_word thanks[5], alone[5];
    duo_predict_english(&en, &pair_params, "thank", "y", thanks, 5);
    duo_predict_english(&en, &pair_params, "", "y", alone, 5);
    snprintf(detail, sizeof detail, "after \"thank\" first %s, alone first %s", thanks[0].text, alone[0].text);
    check(strcmp(thanks[0].text, "yours") == 0 && strcmp(alone[0].text, "yours") != 0,
          "a personal pair orders the predicted words after its previous word", detail);

    /* The model order: made-up model numbers of 0 for every token. */
    float *next = calloc(word_table.vocabulary, sizeof(float));
    duo_params model_params = duo_english_params();
    int model_before = duo_predict_english_with_model(&en, &model_params, &word_table, next, (int)word_table.vocabulary,
                                                      0.3f, "", "to", 0, before, 20);
    int model_target = model_before > 12 ? 12 : model_before - 1;
    snprintf(target_text, sizeof target_text, "%s", before[model_target].text);
    word = number(&en, target_text, target_text);
    gap = before[0].log_probability - before[model_target].log_probability;
    table_start(&table);
    table_word(&table, word, gap + 0.5f);
    model_params.personal = &table.table;
    found = duo_predict_english_with_model(&en, &model_params, &word_table, next, (int)word_table.vocabulary,
                                           0.3f, "", "to", 0, after, 20);
    snprintf(detail, sizeof detail, "model order: \"%s\" was %d (gap %.3f); first now %s", target_text, model_target + 1,
             gap, found > 0 ? after[0].text : "-");
    check(found > 0 && strcmp(after[0].text, target_text) == 0, "a personal value moves a word first in the model order", detail);
    free(next);
}

static void check_bad_settings(void) {
    small_table_t table;
    table_start(&table);
    duo_params params = duo_pinyin_params();
    params.personal = &table.table;
    params.personal_mode = 3;
    duo_result result;
    duo_reading readings[4];
    duo_predicted_word words[4];
    duo_params english = duo_english_params();
    english.personal = &table.table;
    english.personal_mode = 0;
    int refused = duo_convert_pinyin(&zh, &params, "shi", &result, 1) == 0
        && duo_correct_english(&en, &english, "", "teh", &result) == 0
        && duo_english_readings(&en, &english, "", "teh", readings, 4) == 0
        && duo_predict_english(&en, &english, "", "to", words, 4) == 0;
    check(refused, "a table with a mode other than 1 or 2 is refused", "");
    duo_params valid = duo_pinyin_params();
    valid.personal = &table.table;
    table_word(&table, 5, 1.0f);
    table.words[1] = 4;
    table.table.word_count = 2;
    int unsorted = table_check(&zh, &valid);
    table_start(&table);
    table_pair(&table, 1, 2, 1.0f);
    int missing_word = table_check(&zh, &valid);
    char detail[128];
    snprintf(detail, sizeof detail, "unsorted words %d, pair word not in words %d", unsorted, missing_word);
    check(!unsorted && !missing_word, "duo_personal_check refuses broken tables", detail);
    int set = duo_params_set(&params, "personal_lambda", 0.25f) && duo_params_set(&params, "personal_beta", 0.5f)
        && duo_params_set(&params, "personal_prediction_weight", 2.0f) && duo_params_set(&params, "personal_mode", 2.0f);
    check(set && params.personal_lambda == 0.25f && params.personal_beta == 0.5f && params.personal_prediction_weight == 2.0f
          && params.personal_mode == 2, "duo_params_set knows the personal fields", "");
}

/* One case of check_bad_values: a table of one word (and one pair after the word 学 when
   has_pair) with these values and settings, and whether duo_personal_check must accept it. */
typedef struct {
    const char *name;
    int mode;
    float word_value;
    int has_pair;
    float pair_value;
    float lambda, beta, prediction_weight;
    int accepted;
} value_case_t;

static void check_bad_values(void) {
    uint32_t word = number(&zh, "shi", "是"), xue = number(&zh, "xue", "学");
    const float nan = NAN, inf = INFINITY;
    const value_case_t cases[] = {
        /* name                              mode word   pair?  pair   lambda beta pred  accepted */
        { "mode 1 value 0",                     1, 0.0f,  1, 2.5f,  0.0f, 0.0f, 1.0f, 1 },
        { "mode 1 value NaN",                   1, nan,   0, 0.0f,  0.0f, 0.0f, 1.0f, 0 },
        { "mode 1 value +inf",                  1, inf,   0, 0.0f,  0.0f, 0.0f, 1.0f, 0 },
        { "mode 1 value -inf",                  1, -inf,  0, 0.0f,  0.0f, 0.0f, 1.0f, 0 },
        { "mode 1 value -1",                    1, -1.0f, 0, 0.0f,  0.0f, 0.0f, 1.0f, 0 },
        { "mode 1 pair value -1",               1, 1.0f,  1, -1.0f, 0.0f, 0.0f, 1.0f, 0 },
        { "mode 1 pair value NaN",              1, 1.0f,  1, nan,   0.0f, 0.0f, 1.0f, 0 },
        { "mode 2 value -3, pair log 0.9",      2, -3.0f, 1, -0.10536f, 0.3f, 0.5f, 1.0f, 1 },
        { "mode 2 value -inf (pair word only)", 2, -inf,  1, -0.10536f, 0.3f, 0.5f, 1.0f, 1 },
        { "mode 2 value 0, lambda 1, beta 1",   2, 0.0f,  0, 0.0f,  1.0f, 1.0f, 0.0f, 1 },
        { "mode 2 value NaN",                   2, nan,   0, 0.0f,  0.3f, 0.5f, 1.0f, 0 },
        { "mode 2 value +inf",                  2, inf,   0, 0.0f,  0.3f, 0.5f, 1.0f, 0 },
        { "mode 2 value 0.5 (above log 1)",     2, 0.5f,  0, 0.0f,  0.3f, 0.5f, 1.0f, 0 },
        { "mode 2 pair value -inf",             2, -3.0f, 1, -inf,  0.3f, 0.5f, 1.0f, 0 },
        { "mode 2 pair value NaN",              2, -3.0f, 1, nan,   0.3f, 0.5f, 1.0f, 0 },
        { "mode 2 pair value 0.5",              2, -3.0f, 1, 0.5f,  0.3f, 0.5f, 1.0f, 0 },
        { "lambda 1.5",                         2, -3.0f, 0, 0.0f,  1.5f, 0.5f, 1.0f, 0 },
        { "lambda -0.1",                        2, -3.0f, 0, 0.0f, -0.1f, 0.5f, 1.0f, 0 },
        { "lambda NaN",                         2, -3.0f, 0, 0.0f,  nan,  0.5f, 1.0f, 0 },
        { "beta 1.5",                           2, -3.0f, 0, 0.0f,  0.3f, 1.5f, 1.0f, 0 },
        { "beta NaN",                           2, -3.0f, 0, 0.0f,  0.3f, nan,  1.0f, 0 },
        { "lambda 1.5 in mode 1",               1, 1.0f,  0, 0.0f,  1.5f, 0.0f, 1.0f, 0 },
        { "prediction weight -1",               1, 1.0f,  0, 0.0f,  0.0f, 0.0f, -1.0f, 0 },
        { "prediction weight +inf",             1, 1.0f,  0, 0.0f,  0.0f, 0.0f, inf,  0 },
        { "prediction weight NaN",              1, 1.0f,  0, 0.0f,  0.0f, 0.0f, nan,  0 },
        { "mode 3",                             3, 1.0f,  0, 0.0f,  0.0f, 0.0f, 1.0f, 0 },
    };
    char wrong[1024] = "";
    int case_count = (int)(sizeof cases / sizeof cases[0]), right = 0;
    for (int index = 0; index < case_count; index++) {
        const value_case_t *c = &cases[index];
        small_table_t table;
        table_start(&table);
        table_word(&table, word, c->word_value);
        if (c->has_pair) table_pair(&table, xue, word, c->pair_value);
        duo_params params = duo_pinyin_params();
        params.personal = &table.table;
        params.personal_mode = c->mode;
        params.personal_lambda = c->lambda;
        params.personal_beta = c->beta;
        params.personal_prediction_weight = c->prediction_weight;
        int accepted = table_check(&zh, &params) == 1;
        if (accepted == c->accepted) {
            right++;
        } else {
            size_t used = strlen(wrong);
            snprintf(wrong + used, sizeof wrong - used, "%s%s (%s)", used > 0 ? "; " : "", c->name,
                     accepted ? "accepted" : "refused");
        }
    }
    char detail[1200];
    snprintf(detail, sizeof detail, "%d of %d cases right; wrong: %s", right, case_count, wrong);
    check(right == case_count, "duo_personal_check refuses NaN, infinite and out-of-range values and settings", detail);

    /* Mode 2 mixes the engine's value as a log probability, which needs reading_cost_weight 1.
       Mode 1 adds a value and accepts any weight. */
    {
        small_table_t cost_table;
        table_start(&cost_table);
        table_word(&cost_table, word, -3.0f);
        duo_params cost = duo_pinyin_params();
        cost.personal = &cost_table.table;
        cost.personal_mode = 2;
        cost.personal_lambda = 0.3f;
        cost.personal_beta = 0.5f;
        int mode_two_default = table_check(&zh, &cost);
        cost.reading_cost_weight = 0.5f;
        duo_result cost_result;
        int mode_two_half = table_check(&zh, &cost);
        int mode_two_search = duo_convert_pinyin(&zh, &cost, "shi", &cost_result, 1);
        cost_table.word_values[0] = 1.0f;
        cost.personal_mode = 1;
        int mode_one_half = table_check(&zh, &cost);
        snprintf(detail, sizeof detail,
                 "mode 2 weight 1 accepted %d, weight 0.5 accepted %d, search results %d; mode 1 weight 0.5 accepted %d",
                 mode_two_default, mode_two_half, mode_two_search, mode_one_half);
        check(mode_two_default && !mode_two_half && mode_two_search == 0 && mode_one_half,
              "mode 2 needs reading_cost_weight 1", detail);
    }

    /* A setting broken after the check: the search calls refuse it on every call. */
    small_table_t table;
    table_start(&table);
    table_word(&table, word, 1.0f);
    duo_params params = duo_pinyin_params();
    params.personal = &table.table;
    int checked = table_check(&zh, &params);
    params.personal_lambda = 1.5f;
    duo_result result;
    duo_reading readings[4];
    duo_predicted_word words[4];
    duo_params english = duo_english_params();
    english.personal = &table.table;
    english.personal_beta = NAN;
    int refused = duo_convert_pinyin(&zh, &params, "shi", &result, 1) == 0
        && duo_pinyin_readings(&zh, &params, "shi", &result, 1, 1) == 0
        && duo_correct_english(&en, &english, "", "teh", &result) == 0
        && duo_english_readings(&en, &english, "", "teh", readings, 4) == 0
        && duo_predict_english(&en, &english, "", "to", words, 4) == 0;
    snprintf(detail, sizeof detail, "check before the change %d, searches refused %d", checked, refused);
    check(checked && refused, "the searches refuse a lambda or beta outside 0 to 1 set after the check", detail);
}

int main(void) {
    open_lexicon(&zh, ROOT "Shared/lexicon-pinyin.bin");
    open_lexicon(&en, ROOT "Shared/lexicon-english.bin");
    open_lexicon(&supplement, ROOT "Shared/supplement-ai-software.bin");
    if (!duo_lexicon_set_supplement(&en, &supplement)) return 100;
    size_t size;
    void *table_bytes = read_file(ROOT "Shared/word-table-smollm2.bin", &size);
    if (table_bytes == NULL || !duo_word_table_open(&word_table, table_bytes, size)) return 100;

    check_null_invariance();
    check_mode_one_raises_a_word();
    check_pair_needs_its_previous_word();
    check_deep_word_is_scored();
    check_mode_two();
    check_segment();
    check_word_numbers();
    check_after_calls();
    check_personal_part();
    check_english();
    check_predictions();
    check_bad_settings();
    check_bad_values();
    printf("%d failed\n", failures);
    return failures;
}
