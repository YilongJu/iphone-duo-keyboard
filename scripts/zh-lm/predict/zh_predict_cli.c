/*
 The keyboard's scorer (LanguageModel/duo_lm_scorer.c) in its token-id mode, for the Chinese
 prediction benchmark (docs/zh-prediction-benchmark-design.md). The scorer keeps the cache of
 the last window (DUO_LM_REUSE_PREFIX, one slot), as the keyboard does.

 Usage: zh_predict_cli MODEL.gguf THREADS START_TOKEN TOP < requests > answers

 Request lines, with the ids of the context (the start token left out) as numbers with one space
 between them, or an empty field for an empty context:
   N <TAB> context ids
       Answer: the TOP ids with the highest log probability right after the context
       (duo_lm_scorer_next_ids), best first, as "id:log probability" with one space between them.
   S <TAB> context ids <TAB> candidate 1 ids <TAB> candidate 2 ids ...   (1 to 8 candidates)
       Answer: the log probability of each candidate (duo_lm_scorer_score_ids), one tab between them.
 Each number has 9 significant digits. The program writes "ready vocabulary=V" first.
 */
#define _POSIX_C_SOURCE 200809L

#include "duo_lm_scorer.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_LINE 65536
#define MAX_IDS 4096

static int read_ids(char *field, int *ids, int capacity) {
    int count = 0;
    char *save = NULL;
    for (char *part = strtok_r(field, " ", &save); part != NULL; part = strtok_r(NULL, " ", &save)) {
        char *end;
        long value = strtol(part, &end, 10);
        if (*end != 0 || count >= capacity) return -1;
        ids[count++] = (int)value;
    }
    return count;
}

static int compare_down(const void *a, const void *b, void *numbers) {
    const float *values = (const float *)numbers;
    float x = values[*(const int *)a], y = values[*(const int *)b];
    return x < y ? 1 : x > y ? -1 : (*(const int *)a - *(const int *)b);
}

/* The TOP best ids of `values`, by a partial selection: one pass keeps the best TOP seen. */
static void best_ids(const float *values, int vocabulary, int *order, int top) {
    int kept = 0;
    for (int id = 0; id < vocabulary; id++) {
        if (kept < top) {
            order[kept++] = id;
            if (kept == top) {
                /* Sort the first TOP once, worst last. */
                for (int i = 1; i < kept; i++) {
                    int value = order[i], j = i;
                    while (j > 0 && compare_down(&order[j - 1], &value, (void *)values) > 0) {
                        order[j] = order[j - 1];
                        j--;
                    }
                    order[j] = value;
                }
            }
            continue;
        }
        if (compare_down(&id, &order[top - 1], (void *)values) >= 0) continue;
        int j = top - 1;
        while (j > 0 && compare_down(&order[j - 1], &id, (void *)values) > 0) {
            order[j] = order[j - 1];
            j--;
        }
        order[j] = id;
    }
    if (kept < top) {
        for (int i = 1; i < kept; i++) {
            int value = order[i], j = i;
            while (j > 0 && compare_down(&order[j - 1], &value, (void *)values) > 0) {
                order[j] = order[j - 1];
                j--;
            }
            order[j] = value;
        }
    }
}

int main(int argc, char **argv) {
    if (argc != 5) {
        fprintf(stderr, "usage: zh_predict_cli MODEL.gguf THREADS START_TOKEN TOP\n");
        return 2;
    }
    duo_lm_reuse reuse = {DUO_LM_REUSE_PREFIX, 1};
    char error[DUO_LM_ERROR_SIZE];
    duo_lm_scorer *scorer = duo_lm_scorer_open_ids(argv[1], atoi(argv[2]), reuse, DUO_LM_DEVICE_CPU, atoi(argv[3]),
                                                   error, sizeof error);
    if (scorer == NULL) {
        fprintf(stderr, "zh_predict_cli: %s\n", error);
        return 1;
    }
    int vocabulary = duo_lm_scorer_get_info(scorer).vocabulary;
    int top = atoi(argv[4]);
    if (top < 1 || top > vocabulary) {
        fprintf(stderr, "zh_predict_cli: TOP must be 1 to %d\n", vocabulary);
        return 2;
    }
    float *next = (float *)malloc(sizeof(float) * (size_t)vocabulary);
    int *order = (int *)malloc(sizeof(int) * (size_t)top);
    if (next == NULL || order == NULL) {
        fprintf(stderr, "zh_predict_cli: out of memory\n");
        return 1;
    }
    printf("ready vocabulary=%d\n", vocabulary);
    fflush(stdout);

    static char line[MAX_LINE];
    static int context[MAX_IDS];
    static int candidate_ids[DUO_LM_MAX_CANDIDATES][MAX_IDS];
    long number = 0;
    while (fgets(line, sizeof line, stdin) != NULL) {
        number++;
        size_t length = strlen(line);
        if (length > 0 && line[length - 1] == '\n') line[--length] = 0;
        char *fields[DUO_LM_MAX_CANDIDATES + 3];
        int field_count = 0;
        for (char *place = line; field_count < DUO_LM_MAX_CANDIDATES + 3;) {
            fields[field_count++] = place;
            char *tab = strchr(place, '\t');
            if (tab == NULL) break;
            *tab = 0;
            place = tab + 1;
        }
        if (field_count < 2) {
            fprintf(stderr, "zh_predict_cli: line %ld has no context field\n", number);
            return 1;
        }
        int context_count = read_ids(fields[1], context, MAX_IDS);
        if (context_count < 0) {
            fprintf(stderr, "zh_predict_cli: line %ld has a bad context\n", number);
            return 1;
        }
        if (strcmp(fields[0], "N") == 0 && field_count == 2) {
            if (duo_lm_scorer_next_ids(scorer, context, context_count, next, vocabulary, error, sizeof error) != 1) {
                fprintf(stderr, "zh_predict_cli: line %ld: %s\n", number, error);
                return 1;
            }
            best_ids(next, vocabulary, order, top);
            for (int index = 0; index < top; index++) {
                printf(index == 0 ? "%d:%.9g" : " %d:%.9g", order[index], (double)next[order[index]]);
            }
            printf("\n");
        } else if (strcmp(fields[0], "S") == 0 && field_count >= 3) {
            int count = field_count - 2;
            const int *candidates[DUO_LM_MAX_CANDIDATES];
            int counts[DUO_LM_MAX_CANDIDATES];
            for (int candidate = 0; candidate < count; candidate++) {
                counts[candidate] = read_ids(fields[candidate + 2], candidate_ids[candidate], MAX_IDS);
                if (counts[candidate] < 1) {
                    fprintf(stderr, "zh_predict_cli: line %ld has a bad candidate %d\n", number, candidate);
                    return 1;
                }
                candidates[candidate] = candidate_ids[candidate];
            }
            duo_lm_score scores[DUO_LM_MAX_CANDIDATES];
            if (duo_lm_scorer_score_ids(scorer, context, context_count, candidates, counts, count, scores, error,
                                        sizeof error) != 1) {
                fprintf(stderr, "zh_predict_cli: line %ld: %s\n", number, error);
                return 1;
            }
            for (int candidate = 0; candidate < count; candidate++) {
                printf(candidate == 0 ? "%.9g" : "\t%.9g", scores[candidate].log_probability);
            }
            printf("\n");
        } else {
            fprintf(stderr, "zh_predict_cli: line %ld is not an N or an S request\n", number);
            return 1;
        }
        fflush(stdout);
    }
    duo_lm_scorer_info info = duo_lm_scorer_get_info(scorer);
    fprintf(stderr, "requests %ld, window tokens %ld, reused %ld\n", info.requests, info.window_tokens,
            info.window_tokens_reused);
    duo_lm_scorer_close(scorer);
    free(next);
    free(order);
    return 0;
}
