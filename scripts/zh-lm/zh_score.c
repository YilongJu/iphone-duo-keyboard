/*
 Scores Chinese candidate texts with a language model through llama.cpp b4846, for the re-ranking
 of the readings of the Pinyin engine (duo_pinyin_readings in Engine/duo_engine.c). The program
 comes from scripts/lm-rerank/lm_score.c, changed for Chinese text.

 Usage: zh_score MODEL.gguf THREADS < requests > answers
        zh_score MODEL.gguf THREADS tokens < requests > token lines
        zh_score MODEL.gguf THREADS ids < token lines > answers

 Request line:  context <TAB> candidate 1 <TAB> candidate 2 ...
 Answer line:   log probability 1 <SPACE> token count 1 <TAB> log probability 2 <SPACE> token count 2 ...
 Token line:    the token ids that the model reads, as numbers with one space between them: first the
                start token and the context, then one field per candidate. With "tokens" the program
                loads the vocabulary only and writes one token line per request line.
 With "ids":    every input line is a token line, and the program reads the ids as they are. The first
                field holds the ids before the candidates, from 1 to 129 of them, with the start token
                if the model needs one. The program adds no start token in this mode. Each later field
                holds the ids of one candidate. A caller can so score with a model whose tokenizer
                llama.cpp b4846 does not have, such as a character-level BERT vocabulary. The token
                line that "tokens" writes for a request line gives the same answer line in "ids" as
                the request line gives without a mode.

 The context is the text before the candidates. The model reads the start-of-text token, then the
 last 128 tokens of the context. A candidate follows the context directly, with no space, because
 Chinese text has no space between words. With an empty context the candidate follows the start
 token. "log probability" is the natural log of the probability of the candidate's tokens after
 the context. "token count" is the count of those tokens, from 1 to 128. The program cuts the
 context and the candidates into tokens one by one, so a token never spans the place where a
 candidate starts.

 Each candidate is its own sequence that shares the stored state of the context, as in
 LanguageModel/duo_lm_probe.c. Candidates that do not fit one batch go to the model in more
 batches. The weights stay mapped from the file, on the processor only.

 At the end the program writes four lines to the error stream: the tokens read and the time the
 model took, the median and the 95th percentile of the time per request line, the highest
 anonymous resident memory of the process (RssAnon on Linux), and the count of repaired tokens.
 */
#define _POSIX_C_SOURCE 200809L

#include "llama.h"

#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MAX_LINE 65536
#define MAX_CANDIDATES 64
#define MAX_CANDIDATE_TOKENS 128
/* The context keeps its last tokens up to this count, after the start token. */
#define MAX_CONTEXT_TOKENS 128
#define BATCH_SIZE 2048
/* Room for the start token and the context, and one full batch of candidate tokens. */
#define CONTEXT_SIZE 4096
/* Tokens of one step of llama.cpp. */
#ifndef UBATCH_SIZE
#define UBATCH_SIZE 512
#endif

static double now_ms(void) {
    struct timespec moment;
    clock_gettime(CLOCK_MONOTONIC, &moment);
    return (double)moment.tv_sec * 1000.0 + (double)moment.tv_nsec / 1e6;
}

static void quiet_log(enum ggml_log_level level, const char *text, void *user_data) {
    (void)user_data;
    if (level == GGML_LOG_LEVEL_ERROR && text != NULL) fputs(text, stderr);
}

/* RssAnon of this process in kB, or -1 when /proc/self/status does not hold it. */
static long rss_anon_kb(void) {
    FILE *file = fopen("/proc/self/status", "r");
    if (file == NULL) return -1;
    char line[256];
    long value = -1;
    while (fgets(line, sizeof line, file) != NULL) {
        if (strncmp(line, "RssAnon:", 8) == 0) {
            value = strtol(line + 8, NULL, 10);
            break;
        }
    }
    fclose(file);
    return value;
}

static void die(const char *message) {
    fprintf(stderr, "zh_score: %s\n", message);
    exit(1);
}

static void add_token(struct llama_batch *batch, llama_token token, llama_pos position, llama_seq_id sequence,
                      int wants_scores) {
    int32_t index = batch->n_tokens;
    batch->token[index] = token;
    batch->pos[index] = position;
    batch->n_seq_id[index] = 1;
    batch->seq_id[index][0] = sequence;
    batch->logits[index] = (int8_t)wants_scores;
    batch->n_tokens = index + 1;
}

static double log_of_sum(const float *scores, int vocabulary) {
    float highest = scores[0];
    for (int index = 1; index < vocabulary; index++) {
        if (scores[index] > highest) highest = scores[index];
    }
    double sum = 0;
    for (int index = 0; index < vocabulary; index++) sum += exp((double)(scores[index] - highest));
    return (double)highest + log(sum);
}

/* The token whose text is one space. llama.cpp b4846 (src/llama-vocab.cpp, the BPE session)
   writes the token of "[UNK]" for a word piece that is a lone space, and a GPT-2 style
   vocabulary has no "[UNK]", so the tokenizer gives -1. The text of this program holds no line
   break, so -1 can only stand for a lone space, and the space token takes its place, as in the
   Hugging Face tokenizer: " ich" is the space token and then "ich". Chinese text holds a space
   only around Latin words. See scripts/lm-rerank/README.md, "Tokenizer defect in llama.cpp b4846". */
static llama_token space_token = LLAMA_TOKEN_NULL;
static long space_repairs = 0;

static int tokenize(const struct llama_vocab *vocab, const char *text, llama_token *tokens, int capacity) {
    int count = llama_tokenize(vocab, text, (int32_t)strlen(text), tokens, capacity, false, false);
    if (count < 0) die("a text gives more tokens than the buffer holds");
    int vocabulary = llama_vocab_n_tokens(vocab);
    for (int index = 0; index < count; index++) {
        if (tokens[index] == LLAMA_TOKEN_NULL && space_token != LLAMA_TOKEN_NULL) {
            tokens[index] = space_token;
            space_repairs++;
            /* The first repairs go to the error stream with their tokens, for a check against
               the Hugging Face tokenizer of the model. */
            if (space_repairs <= 30) {
                fprintf(stderr, "zh_score: repaired \"%s\":", text);
                for (int shown = 0; shown < count; shown++) {
                    fprintf(stderr, " %d", tokens[shown] == LLAMA_TOKEN_NULL ? space_token : tokens[shown]);
                }
                fprintf(stderr, "\n");
            }
        }
        if (tokens[index] < 0 || tokens[index] >= vocabulary) {
            fprintf(stderr, "zh_score: the text \"%s\" gives token %d at place %d of %d\n", text, tokens[index], index, count);
            die("a token is outside the vocabulary");
        }
    }
    return count;
}

/* Reads the ids of one field of a token line: numbers with one space between them. Returns the
   count. Stops the program on a field that is not such a list, holds more than `capacity` ids,
   or holds an id outside the vocabulary. */
static int read_ids(const char *field, llama_token *tokens, int capacity, int vocabulary) {
    int count = 0;
    const char *cursor = field;
    while (*cursor != 0) {
        char *end;
        errno = 0;
        long value = strtol(cursor, &end, 10);
        if (end == cursor || errno != 0) {
            fprintf(stderr, "zh_score: the field \"%s\" is not a list of token ids\n", field);
            die("a token line holds something other than ids");
        }
        if (value < 0 || value >= vocabulary) {
            fprintf(stderr, "zh_score: the field \"%s\" holds the id %ld, and the vocabulary has %d tokens\n",
                    field, value, vocabulary);
            die("an id is outside the vocabulary");
        }
        if (count == capacity) {
            fprintf(stderr, "zh_score: the field \"%s\" holds more than %d ids\n", field, capacity);
            die("a field of a token line holds more ids than the limit");
        }
        tokens[count++] = (llama_token)value;
        cursor = end;
        if (*cursor == ' ') {
            cursor++;
            if (*cursor == 0 || *cursor == ' ') die("a field of a token line has a space too many");
        } else if (*cursor != 0) {
            fprintf(stderr, "zh_score: the field \"%s\" holds the byte '%c' after an id\n", field, *cursor);
            die("a token line holds something other than ids");
        }
    }
    return count;
}

static int compare_doubles(const void *first, const void *second) {
    double a = *(const double *)first;
    double b = *(const double *)second;
    return a < b ? -1 : (a > b ? 1 : 0);
}

/* The value at `share` (0 to 1) of the sorted values, by the nearest-rank rule. */
static double nearest_rank(const double *sorted, long count, double share) {
    long rank = (long)ceil(share * (double)count);
    if (rank < 1) rank = 1;
    return sorted[rank - 1];
}

int main(int argc, char **argv) {
    int tokens_only = argc == 4 && strcmp(argv[3], "tokens") == 0;
    int ids_mode = argc == 4 && strcmp(argv[3], "ids") == 0;
    if (argc != 3 && !tokens_only && !ids_mode) {
        fprintf(stderr, "usage: zh_score MODEL.gguf THREADS [tokens|ids]\n");
        return 2;
    }
    int threads = atoi(argv[2]);
    if (threads < 1) die("THREADS must be 1 or more");
    llama_log_set(quiet_log, NULL);
    llama_backend_init();

    ggml_backend_dev_t devices[2] = {ggml_backend_dev_by_type(GGML_BACKEND_DEVICE_TYPE_CPU), NULL};
    if (devices[0] == NULL) die("llama.cpp does not offer the processor as a device");
    struct llama_model_params model_settings = llama_model_default_params();
    model_settings.devices = devices;
    model_settings.n_gpu_layers = 0;
    model_settings.split_mode = LLAMA_SPLIT_MODE_NONE;
    model_settings.use_mmap = true;
    model_settings.use_mlock = false;
    model_settings.vocab_only = tokens_only;
    struct llama_model *model = llama_model_load_from_file(argv[1], model_settings);
    if (model == NULL) die("the model did not load");
    const struct llama_vocab *vocab = llama_model_get_vocab(model);
    int vocabulary = llama_vocab_n_tokens(vocab);

    llama_token start = llama_vocab_bos(vocab);
    if (start == LLAMA_TOKEN_NULL) start = llama_vocab_eos(vocab);
    if (start == LLAMA_TOKEN_NULL && !ids_mode) die("the vocabulary has neither a start token nor an end token");

    /* The token whose text is one space, for the repair in tokenize. A vocabulary without one
       gets no repair, and a token -1 then stops the program. */
    for (llama_token token = 0; token < vocabulary && space_token == LLAMA_TOKEN_NULL; token++) {
        char piece[64];
        int32_t length = llama_token_to_piece(vocab, token, piece, (int32_t)sizeof piece, 0, false);
        if (length == 1 && piece[0] == ' ') space_token = token;
    }

    struct llama_context *model_context = NULL;
    struct llama_batch batch = {0};
    if (!tokens_only) {
        struct llama_context_params context_settings = llama_context_default_params();
        context_settings.n_ctx = CONTEXT_SIZE;
        context_settings.n_batch = BATCH_SIZE;
        context_settings.n_ubatch = UBATCH_SIZE;
        context_settings.n_seq_max = MAX_CANDIDATES + 1;
        context_settings.n_threads = threads;
        context_settings.n_threads_batch = threads;
        context_settings.offload_kqv = false;
        context_settings.flash_attn = true;
        context_settings.no_perf = true;
        model_context = llama_init_from_model(model, context_settings);
        if (model_context == NULL) die("the model state did not set up");
        batch = llama_batch_init(BATCH_SIZE, 0, 1);
    }

    fprintf(stdout, "ready vocabulary=%d start=%d space_token=%d\n", vocabulary, start, space_token);
    fflush(stdout);

    static char line[MAX_LINE];
    static llama_token tokens[MAX_LINE / 2];
    static llama_token candidate_tokens[MAX_CANDIDATES][MAX_CANDIDATE_TOKENS];
    static int rows[MAX_CANDIDATES][MAX_CANDIDATE_TOKENS];
    llama_token context_tokens[MAX_CONTEXT_TOKENS + 1];
    int candidate_lengths[MAX_CANDIDATES];
    double first_token[MAX_CANDIDATES];
    double totals[MAX_CANDIDATES];
    long tokens_read = 0, highest_anon = rss_anon_kb();
    double model_ms = 0;
    long request_count = 0, request_capacity = 0;
    double *request_ms = NULL;

    while (fgets(line, sizeof line, stdin) != NULL) {
        size_t line_length = strcspn(line, "\r\n");
        if (line_length + 1 >= sizeof line) die("a request line is too long");
        line[line_length] = 0;
        char *fields[MAX_CANDIDATES + 1];
        int field_count = 0;
        char *cursor = line;
        for (;;) {
            if (field_count == MAX_CANDIDATES + 1) die("a request holds more candidates than the limit");
            fields[field_count++] = cursor;
            char *tab = strchr(cursor, '\t');
            if (tab == NULL) break;
            *tab = 0;
            cursor = tab + 1;
        }
        if (field_count < 2) die("a request needs a context and one candidate or more");
        int candidates = field_count - 1;

        int context_count = 0;
        if (ids_mode) {
            context_count = read_ids(fields[0], context_tokens, MAX_CONTEXT_TOKENS + 1, vocabulary);
            if (context_count < 1) die("the first field of a token line needs one id or more");
            for (int candidate = 0; candidate < candidates; candidate++) {
                int count = read_ids(fields[candidate + 1], candidate_tokens[candidate], MAX_CANDIDATE_TOKENS, vocabulary);
                if (count < 1) die("a candidate of a token line holds no id");
                candidate_lengths[candidate] = count;
            }
        } else {
            /* The start token, then the last tokens of the context. */
            const char *context = fields[0];
            context_tokens[context_count++] = start;
            if (context[0] != 0) {
                int count = tokenize(vocab, context, tokens, (int)(sizeof tokens / sizeof tokens[0]));
                int first = count > MAX_CONTEXT_TOKENS ? count - MAX_CONTEXT_TOKENS : 0;
                for (int index = first; index < count; index++) context_tokens[context_count++] = tokens[index];
            }
            for (int candidate = 0; candidate < candidates; candidate++) {
                if (fields[candidate + 1][0] == 0) die("a candidate is empty");
                int count = tokenize(vocab, fields[candidate + 1], tokens, (int)(sizeof tokens / sizeof tokens[0]));
                if (count < 1) die("a candidate gives no token");
                if (count > MAX_CANDIDATE_TOKENS) die("a candidate gives more tokens than the limit");
                memcpy(candidate_tokens[candidate], tokens, sizeof(llama_token) * (size_t)count);
                candidate_lengths[candidate] = count;
            }
        }

        if (tokens_only) {
            for (int index = 0; index < context_count; index++) printf("%s%d", index == 0 ? "" : " ", context_tokens[index]);
            for (int candidate = 0; candidate < candidates; candidate++) {
                printf("\t");
                for (int index = 0; index < candidate_lengths[candidate]; index++) {
                    printf("%s%d", index == 0 ? "" : " ", candidate_tokens[candidate][index]);
                }
            }
            printf("\n");
            fflush(stdout);
            continue;
        }

        double started = now_ms();
        llama_kv_cache_clear(model_context);
        batch.n_tokens = 0;
        for (int index = 0; index < context_count; index++) {
            add_token(&batch, context_tokens[index], index, 0, index == context_count - 1);
        }
        if (llama_decode(model_context, batch) != 0) die("the model did not read a context");
        const float *after_context = llama_get_logits_ith(model_context, context_count - 1);
        if (after_context == NULL) die("the model gave no scores after a context");
        double context_all = log_of_sum(after_context, vocabulary);
        for (int candidate = 0; candidate < candidates; candidate++) {
            first_token[candidate] = (double)after_context[candidate_tokens[candidate][0]] - context_all;
        }
        tokens_read += context_count;

        /* The candidates, each in its own sequence after the context, as many in one call as
           one batch holds. */
        int next = 0;
        while (next < candidates) {
            int first = next;
            int used = 0;
            while (next < candidates && used + candidate_lengths[next] <= BATCH_SIZE) used += candidate_lengths[next++];
            batch.n_tokens = 0;
            for (int candidate = first; candidate < next; candidate++) {
                llama_kv_cache_seq_cp(model_context, 0, candidate + 1, -1, -1);
                for (int index = 0; index < candidate_lengths[candidate]; index++) {
                    rows[candidate][index] = batch.n_tokens;
                    add_token(&batch, candidate_tokens[candidate][index], context_count + index, candidate + 1, 1);
                }
            }
            if (llama_decode(model_context, batch) != 0) die("the model did not read the candidates");
            tokens_read += batch.n_tokens;
            for (int candidate = first; candidate < next; candidate++) {
                double total = first_token[candidate];
                for (int index = 1; index < candidate_lengths[candidate]; index++) {
                    const float *scores = llama_get_logits_ith(model_context, rows[candidate][index - 1]);
                    if (scores == NULL) die("the model gave no scores for a candidate");
                    total += (double)scores[candidate_tokens[candidate][index]] - log_of_sum(scores, vocabulary);
                }
                totals[candidate] = total;
                if (!llama_kv_cache_seq_rm(model_context, candidate + 1, -1, -1)) die("a candidate sequence did not clear");
            }
        }
        for (int candidate = 0; candidate < candidates; candidate++) {
            if (!isfinite(totals[candidate])) die("a candidate got a log probability that is not a finite number");
            printf("%s%.5f %d", candidate == 0 ? "" : "\t", totals[candidate], candidate_lengths[candidate]);
        }
        printf("\n");
        fflush(stdout);
        double elapsed = now_ms() - started;
        model_ms += elapsed;
        if (request_count == request_capacity) {
            request_capacity = request_capacity == 0 ? 1024 : request_capacity * 2;
            request_ms = (double *)realloc(request_ms, sizeof(double) * (size_t)request_capacity);
            if (request_ms == NULL) die("out of memory");
        }
        request_ms[request_count++] = elapsed;
        long anon = rss_anon_kb();
        if (anon > highest_anon) highest_anon = anon;
    }

    fprintf(stderr, "zh_score: %ld tokens read, %.1f ms in the model and the scores\n", tokens_read, model_ms);
    if (request_count > 0) {
        qsort(request_ms, (size_t)request_count, sizeof(double), compare_doubles);
        fprintf(stderr, "zh_score: %ld requests, median %.2f ms, 95th percentile %.2f ms per request\n", request_count,
                nearest_rank(request_ms, request_count, 0.5), nearest_rank(request_ms, request_count, 0.95));
    }
    fprintf(stderr, "zh_score: highest RssAnon %ld kB\n", highest_anon);
    fprintf(stderr, "zh_score: %ld lone-space tokens put in place of -1\n", space_repairs);
    if (!tokens_only) {
        llama_batch_free(batch);
        llama_free(model_context);
    }
    llama_model_free(model);
    free(request_ms);
    return 0;
}
