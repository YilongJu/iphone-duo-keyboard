# The typed word "ai"

## Summary

The keyboard now keeps a typed "ai" as typed. Before, the language model changed "ai" to "api",
"air" or "aid" in 9 of 15 texts. The step `WordsKeptAsTyped` of `Shared/EnglishReranking.swift`
drops each reading that loses a typed "ai", so neither the engine nor the model can change it.

## Terms

| Term | Meaning |
| --- | --- |
| engine | The typing engine of `Engine/duo_engine.c`. The engine reads the typed text and chooses a correction. |
| reading | One way to read the typed span as words. The engine gives 8 readings. The text as typed is always one of them. |
| rule | `KeyboardLanguageModel.rule`. The rule picks one reading from the engine score and the language model score. |
| lead | How much higher the combined score of another reading must be before it replaces the engine's choice. Away from the text as typed, the rule needs a lead of 1. |
| step | `WordsKeptAsTyped.keeping`, and `keeping_typed_words` of `scripts/lm-rerank/rerank.py`. |

## What went wrong

The lexicon holds "ai", and the engine keeps a typed "ai" by itself after a single word. The
model gives "api" a much higher space-after score, because "API" is frequent in its text. With
a lead of only 1, "api" replaced "ai" after "use the", "an", "the new", "send it to the",
"write code with", "REST" and "the OpenAI". "air" replaced it after "the" and "this is an", and
"aid" after "call the".

The engine alone also changed "ai" in two-word readings: "ai work" became "a work", and
"ai is" after "the" became "air is".

## The measurement

`show_ai_readings.py` prints the 8 readings of a typed "ai" after 15 texts, with the rule's
pick from all readings and the pick after the step. `check_ai_sentences.py` types 69 sentences
through the Linux copy of the keyboard rules, with the engine alone and with the model that the
keyboard ships.

Table 1. Texts and sentences where the keyboard changes a typed "ai".

| Check | Without the step | With the step |
| --- | --- | --- |
| Single-word readings, model picks, of 15 texts | 9 changed | 0 changed |
| Typed sentences, engine alone, of 69 | 2 changed | 0 changed |
| Typed sentences, with the model, of 69 | 0 changed | 0 changed |

In typed sentences the keyboard reads "ai" together with the word before it, and there the
model kept "ai". A single-word reading happens on the phone after a tapped prediction, after a
punctuation mark, or after a move of the cursor.

The typing evaluation holds 54 cases that type "ai", all in the domain sets. Each one intends
"ai", so the step changes no right case into a wrong one.

## Limits

- The list holds only "ai". Other short words of the work area "AI and software" can meet the
  same lead of 1. No check has measured them.
- The step keeps the capitals as typed. A typed "ai" stays in lower case.

## How to run

From the repository root, in WSL, with the tools of the worktree `typo-set`
(`build/lm-rerank/lm_score`, its llama libraries, and the shipped model file):

```sh
gcc -O2 -shared -fPIC -I Engine Engine/duo_engine.c scripts/lm-rerank/engine_shim.c -lm -o build/ai-check/libduo_shim.so
export LD_LIBRARY_PATH=$T/build/lm-rerank/llama/lib
python3 scripts/ai-word-check/check_ai_sentences.py --shim build/ai-check/libduo_shim.so \
    --lm $T/build/lm-rerank/lm_score --model $T/Shared/smollm2-lora-domain-s100-seed1.Q4_K_M.gguf
python3 scripts/ai-word-check/show_ai_readings.py --shim build/ai-check/libduo_shim.so \
    --lm $T/build/lm-rerank/lm_score --model $T/Shared/smollm2-lora-domain-s100-seed1.Q4_K_M.gguf
```

`$T` is the path of the worktree `typo-set`.
