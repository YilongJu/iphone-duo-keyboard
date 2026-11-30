/*
 The keyboard's scorer (LanguageModel/duo_lm_scorer.c) in its token-id mode, behind the ids mode
 of scripts/zh-lm/zh_score.c, so both programs read the same token lines and their answers can be
 compared.

 Usage: scorer_ids_cli MODEL.gguf THREADS START_TOKEN [prefix] [check] < token lines > answers

 Token line:   the ids of the start token and the context, then one field per candidate, as
               scripts/zh-lm/bench/bench_common.py Request.line writes them. The first id must be
               START_TOKEN. The scorer adds the start token itself, so the program drops that id.
 Answer line:  log probability 1 <SPACE> token count 1 <TAB> ..., as zh_score writes it.

 Without "prefix" the scorer reads every request from an empty cache (DUO_LM_REUSE_NONE). With
 "prefix" it keeps the cache of the last window (DUO_LM_REUSE_PREFIX, one slot), as the keyboard
 does. With "check" the scorer also reads every request again from an empty cache and stops on a
 difference above 1e-9.
 */
#define _POSIX_C_SOURCE 200809L

#include "duo_lm_scorer.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_LINE 65536
#define MAX_IDS 4096

/* Reads the ids of one field, separated by single spaces, into `ids`. Returns the count, or -1. */
static int read_ids(char *field, int *ids, int capacity) {
    int count = 0;
    for (char *part = strtok(field, " "); part != NULL; part = strtok(NULL, " ")) {
        char *end;
        long value = strtol(part, &end, 10);
        if (*end != 0 || count >= capacity) return -1;
        ids[count++] = (int)value;
    }
    return count;
}

int main(int argc, char **argv) {
    if (argc < 4) {
        fprintf(stderr, "usage: scorer_ids_cli MODEL.gguf THREADS START_TOKEN [prefix] [check]\n");
        return 2;
    }
    duo_lm_reuse reuse = {DUO_LM_REUSE_NONE, 1};
    int check = 0;
    for (int index = 4; index < argc; index++) {
        if (strcmp(argv[index], "prefix") == 0) {
            reuse.mode = DUO_LM_REUSE_PREFIX;
        } else if (strcmp(argv[index], "check") == 0) {
            check = 1;
        } else {
            fprintf(stderr, "scorer_ids_cli: unknown word %s\n", argv[index]);
            return 2;
        }
    }
    int start = atoi(argv[3]);
    char error[DUO_LM_ERROR_SIZE];
    duo_lm_scorer *scorer = duo_lm_scorer_open_ids(argv[1], atoi(argv[2]), reuse, DUO_LM_DEVICE_CPU, start, error,
                                                   sizeof error);
    if (scorer == NULL) {
        fprintf(stderr, "scorer_ids_cli: %s\n", error);
        return 1;
    }
    if (check && duo_lm_scorer_set_check(scorer, 1e-9, error, sizeof error) != 1) {
        fprintf(stderr, "scorer_ids_cli: %s\n", error);
        return 1;
    }
    printf("ready start=%d\n", duo_lm_scorer_start_token(scorer));
    fflush(stdout);

    static char line[MAX_LINE];
    static int context[MAX_IDS];
    static int candidate_ids[DUO_LM_MAX_CANDIDATES][MAX_IDS];
    long number = 0;
    while (fgets(line, sizeof line, stdin) != NULL) {
        number++;
        size_t length = strlen(line);
        if (length > 0 && line[length - 1] == '\n') line[--length] = 0;
        char *fields[DUO_LM_MAX_CANDIDATES + 2];
        int field_count = 0;
        for (char *place = line; field_count < DUO_LM_MAX_CANDIDATES + 2;) {
            fields[field_count++] = place;
            char *tab = strchr(place, '\t');
            if (tab == NULL) break;
            *tab = 0;
            place = tab + 1;
        }
        int count = field_count - 1;
        if (count < 1 || count > DUO_LM_MAX_CANDIDATES) {
            fprintf(stderr, "scorer_ids_cli: line %ld holds %d candidates\n", number, count);
            return 1;
        }
        int context_count = read_ids(fields[0], context, MAX_IDS);
        if (context_count < 1 || context[0] != start) {
            fprintf(stderr, "scorer_ids_cli: line %ld does not start with the start token %d\n", number, start);
            return 1;
        }
        const int *candidates[DUO_LM_MAX_CANDIDATES];
        int counts[DUO_LM_MAX_CANDIDATES];
        for (int candidate = 0; candidate < count; candidate++) {
            counts[candidate] = read_ids(fields[candidate + 1], candidate_ids[candidate], MAX_IDS);
            if (counts[candidate] < 1) {
                fprintf(stderr, "scorer_ids_cli: line %ld has a bad candidate %d\n", number, candidate);
                return 1;
            }
            candidates[candidate] = candidate_ids[candidate];
        }
        duo_lm_score scores[DUO_LM_MAX_CANDIDATES];
        int result = duo_lm_scorer_score_ids(scorer, context + 1, context_count - 1, candidates, counts, count, scores,
                                             error, sizeof error);
        if (result != 1) {
            fprintf(stderr, "scorer_ids_cli: line %ld: %s\n", number, error);
            return 1;
        }
        for (int candidate = 0; candidate < count; candidate++) {
            printf(candidate == 0 ? "%.17g %d" : "\t%.17g %d", scores[candidate].log_probability, counts[candidate]);
        }
        printf("\n");
        fflush(stdout);
    }
    duo_lm_scorer_info info = duo_lm_scorer_get_info(scorer);
    fprintf(stderr, "requests %ld, window tokens %ld, reused %ld, checked %ld, widest difference %.3g\n", info.requests,
            info.window_tokens, info.window_tokens_reused, info.checked_requests, info.checked_widest);
    duo_lm_scorer_close(scorer);
    return 0;
}
