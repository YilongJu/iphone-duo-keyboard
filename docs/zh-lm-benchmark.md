# Chinese Re-ranker Benchmark

A Chinese language model re-ranks the engine's readings and raises top-1 from 0.5103 to as much as 0.6119 on 21,040 test cases. The English model that ships today reaches 0.5329 on the same cases. All three options below fit the phone's size budget, and each one needs app work before it ships.

Glossary:

- **engine**: The keyboard's own pinyin decoder. For each typed pinyin it gives up to 8 readings with a score each.
- **reading**: One Chinese text that the engine offers for the typed pinyin.
- **candidate list**: The engine's 8 best readings for one typed pinyin, best first.
- **top-1**: Share of test cases where the reading the keyboard shows first equals the intended text. Range 0 to 1.
- **gain**: Top-1 of the model minus top-1 of the engine alone, on the same cases.
- **oracle**: Share of cases where the intended text is anywhere in the candidate list. No re-ranker can go above it.
- **w and m**: The choice rule: score = engine score + w x model log-probability. The keyboard shows the best reading only when it beats the engine's first reading by more than m.
- **twin group**: One clean test case plus its slip and fuzzy_sound copies. They share a context and an intended text, so the 95% intervals resample whole groups.
- **paired difference**: Fine-tuned top-1 minus base top-1 on the same test cases, with a 95% interval from resampling twin groups.
- **slip**: A test case whose pinyin has a typing slip: a neighbor key, a missing, doubled or swapped letter.
- **fuzzy_sound**: A test case typed with a common sound confusion, such as zh for z or ing for in.
- **BPC**: Bits per character on 991,000 characters of held-out Chinese text. Lower is better. It compares models with the same tokenizer only.
- **full fine-tune**: Training that changes every weight of the model.
- **LoRA**: Low-rank adaptation: training small added matrices (2.4M weights here) and merging them into the model after training.
- **GGUF Q4_K_M**: The llama.cpp file format at about 4.5 bits per weight. The keyboard ships its English model in this format.
- **ids mode**: The app turns text into token ids itself and hands the ids to llama.cpp, because llama.cpp b4846 cannot run this tokenizer.
- **governor**: A script that paused every one of our jobs while whole-machine CPU load stayed above 85%, and resumed them below 75%.

```mermaid
flowchart LR
  P["Typed pinyin"] --> E["Keyboard engine"]
  E --> L["Candidate list: 8 readings with engine scores"]
  X["Text before the cursor"] --> M["Chinese language model"]
  L --> M
  M --> S["Score = engine score + w x log-probability"]
  S --> D{"Beats the first reading by more than m?"}
  D -->|yes| R1["Show the best reading"]
  D -->|no| R2["Show the engine's first reading"]
```

## Options to pick from

**A. gpt2-zh-21k, full fine-tune** (Highest accuracy)

- Top-1 0.6119, gain +0.1016 over the engine.
- Fine-tuning added +0.0100 [+0.0043, +0.0160] over its own base.
- File 80.5 MB. Desktop time 0.48 of the shipped model's time.
- License CC BY-NC-SA 4.0 allows TestFlight use and blocks a paid or App Store release.
- App work: a WordPiece tokenizer in Swift, and token ids into lm_score.

**B. wenzhong2-gpt2-110m, full fine-tune** (Open license, least app work)

- Top-1 0.5861, which is 0.0258 below option A.
- Fine-tuning added +0.0031 [-0.0035, +0.0098], so the base model is about as good.
- File 80.5 MB. Desktop time 0.47 of the shipped model's time.
- License Apache-2.0 allows any release.
- App work: one id per character in Swift, and token ids into lm_score.

**C. vimeml-tiny-zh-v1** (Smallest model)

- Top-1 0.5987 with 20.0M weights, a sixth of the GPT-2 models.
- The only base model with no loss on short readings: +0.0060 on 2-3 characters.
- Our fine-tune gave no gain on the validation list, so this option is the released model.
- License GPL-3.0-or-later with an App Store exception, and an attribution screen.
- App work: a new runtime (Core ML), a SentencePiece tokenizer. Phone speed is unknown.

## Re-ranking task

| Item | Definition |
|---|---|
| Input | Typed pinyin (clean, with a slip, or with a sound confusion) and the text before the cursor (0 to 128 tokens). Also the engine's candidate list of 8 readings with their scores. |
| Model | A small Chinese language model: GGUF Q4_K_M in llama.cpp b4846, the keyboard's runtime. vimeml-tiny-zh-v1 runs in PyTorch FP32. |
| Output | One log-probability per reading, given the text before the cursor. Natural log, at most 0. |
| Target | The index of the intended text in the candidate list (0 to 7). The intended text is missing from the list in 28.7% of zh-context.test cases and 21.4% of tatoeba.test cases. |
| Training signal | Next-token loss on 111.85M characters of Chinese text, plus a list loss (cross entropy over the 8 combined scores) on 101,032 engine candidate lists. |
| Negatives | The other 7 readings in the same candidate list. |
| Split | Training lists come from the training text and unused Tatoeba sentences. A 2,000-case validation list picks the checkpoint. w and m are tuned on 21,050 dev cases. The test sets are read once. |
| Eval | Top-1 on zh-context.test (15,263 cases: chat, web, news, wiki) and tatoeba.test (5,777 short sentences without context), range 0 to 1. |

## Accuracy on the test sets

Every Chinese model gains at least 2.8 times as much as the shipped English model on zh-context.test: +0.0757 to +0.1130, against +0.0268.

| Model | Group | Setting | zh-context.test top-1 (gain [95%]) | tatoeba.test top-1 (gain [95%]) | Both test sets top-1 (gain [95%]) | Paired difference vs base [95%] |
|---|---|---|---|---|---|---|
| Engine alone |  |  | 0.4964 | 0.5468 | 0.5103 |  |
| gpt2-zh-21k, full fine-tune | Chinese model, fine-tuned here | w=1 m=1 | 0.6094 (+0.1130 [+0.1013, +0.1247]) | 0.6185 (+0.0717 [+0.0526, +0.0902]) | 0.6119 (+0.1016 [+0.0917, +0.1118]) | +0.0100 [+0.0043, +0.0160] |
| gpt2-zh-21k, LoRA fine-tune | Chinese model, fine-tuned here | w=1 m=0 | 0.6034 (+0.1069 [+0.0951, +0.1190]) | 0.6161 (+0.0692 [+0.0505, +0.0890]) | 0.6068 (+0.0966 [+0.0858, +0.1073]) | +0.0050 [-0.0000, +0.0103] |
| gpt2-zh-21k | Chinese model, as released | w=0.75 m=0 | 0.5999 (+0.1035 [+0.0917, +0.1149]) | 0.6071 (+0.0602 [+0.0410, +0.0790]) | 0.6019 (+0.0916 [+0.0814, +0.1026]) | n/a |
| vimeml-tiny-zh-v1 | Chinese model, as released | w=0.75 m=0 | 0.5975 (+0.1011 [+0.0888, +0.1125]) | 0.6019 (+0.0550 [+0.0370, +0.0733]) | 0.5987 (+0.0885 [+0.0786, +0.0986]) | n/a |
| Qwen2.5-0.5B | reference, too large to ship | w=0.5 m=0 | 0.5929 (+0.0964 [+0.0848, +0.1080]) | 0.5955 (+0.0486 [+0.0275, +0.0713]) | 0.5936 (+0.0833 [+0.0726, +0.0939]) | n/a |
| wenzhong2-gpt2-110m, full fine-tune | Chinese model, fine-tuned here | w=0.5 m=0 | 0.5805 (+0.0841 [+0.0732, +0.0956]) | 0.6008 (+0.0540 [+0.0378, +0.0702]) | 0.5861 (+0.0758 [+0.0664, +0.0854]) | +0.0031 [-0.0035, +0.0098] |
| wenzhong2-gpt2-110m | Chinese model, as released | w=0.5 m=0 | 0.5798 (+0.0834 [+0.0723, +0.0948]) | 0.5913 (+0.0445 [+0.0266, +0.0615]) | 0.5830 (+0.0727 [+0.0633, +0.0820]) | n/a |
| Aquila-135M | Chinese model, as released | w=0.5 m=0 | 0.5722 (+0.0757 [+0.0642, +0.0873]) | 0.5501 (+0.0033 [-0.0187, +0.0261]) | 0.5661 (+0.0558 [+0.0448, +0.0665]) | n/a |
| SmolLM2-135M, English fine-tune (ships today) | English model family in the keyboard today | w=0.1 m=0 | 0.5232 (+0.0268 [+0.0198, +0.0344]) | 0.5584 (+0.0116 [-0.0007, +0.0243]) | 0.5329 (+0.0226 [+0.0165, +0.0292]) | n/a |
| SmolLM2-135M | English model family in the keyboard today | w=0.2 m=0 | 0.5258 (+0.0294 [+0.0204, +0.0381]) | 0.5454 (-0.0014 [-0.0165, +0.0134]) | 0.5312 (+0.0210 [+0.0132, +0.0285]) | n/a |

gain is over the engine alone. The paired difference compares a fine-tune with its base on the same cases. Every interval resamples twin groups. Each model uses its own dev-tuned w and m.

## Short readings and missing context

On short readings without context, four released Chinese models lose to the engine. Fine-tuning turns the loss into a small gain: gpt2-zh-21k goes from -0.0318 to +0.0179.

| Model | tatoeba.test, 2-3 characters (engine 0.5298; 1,006 cases) | zh-context.test without context (engine 0.4919) | zh-context.test with context (engine 0.4979) |
|---|---|---|---|
| gpt2-zh-21k, full fine-tune | 0.5477 (+0.0179 [-0.0117, +0.0492]) | 0.5676 (+0.0758) | 0.6233 (+0.1253) |
| gpt2-zh-21k, LoRA fine-tune | 0.5457 (+0.0159 [-0.0187, +0.0535]) | 0.5585 (+0.0666) | 0.6183 (+0.1204) |
| gpt2-zh-21k | 0.4980 (-0.0318 [-0.0637, +0.0010]) | 0.5537 (+0.0619) | 0.6153 (+0.1173) |
| vimeml-tiny-zh-v1 | 0.5358 (+0.0060 [-0.0217, +0.0350]) | 0.5558 (+0.0640) | 0.6114 (+0.1135) |
| Qwen2.5-0.5B | 0.4821 (-0.0477 [-0.0911, -0.0049]) | 0.5273 (+0.0354) | 0.6147 (+0.1168) |
| wenzhong2-gpt2-110m, full fine-tune | 0.5447 (+0.0149 [-0.0129, +0.0481]) | 0.5391 (+0.0472) | 0.5943 (+0.0963) |
| wenzhong2-gpt2-110m | 0.5089 (-0.0209 [-0.0475, +0.0069]) | 0.5357 (+0.0438) | 0.5945 (+0.0966) |
| Aquila-135M | 0.4463 (-0.0835 [-0.1279, -0.0395]) | 0.5068 (+0.0149) | 0.5939 (+0.0960) |
| SmolLM2-135M, English fine-tune (ships today) | 0.5358 (+0.0060 [-0.0193, +0.0335]) | 0.5052 (+0.0134) | 0.5292 (+0.0313) |
| SmolLM2-135M | 0.5089 (-0.0209 [-0.0490, +0.0061]) | 0.4777 (-0.0142) | 0.5419 (+0.0439) |

## Fine-tuning runs

Only the full fine-tune of gpt2-zh-21k has a paired difference whose interval is above zero: +0.0100 [+0.0043, +0.0160].

| Base model | Method | Trained weights | Steps | Learning rate | Kept step | Validation top-1 | Minutes on the GPU | GPU memory (GiB) | Paired difference vs base [95%] |
|---|---|---|---|---|---|---|---|---|---|
| gpt2-zh-21k | full | 102.1M | 8,000 | 3e-05 | 4,000 | 0.5905 | 29 | 6.3 | +0.0100 [+0.0043, +0.0160] |
| gpt2-zh-21k | lora | 2.4M | 6,000 | 0.0002 | 1,000 | 0.5820 | 44 | 4.5 | +0.0050 [-0.0000, +0.0103] |
| wenzhong2-gpt2-110m | full | 102.1M | 8,000 | 3e-05 | 5,000 | 0.5600 | 86 | 5.4 | +0.0031 [-0.0035, +0.0098] |
| vimeml-tiny-zh-v1 | full | 20.0M | 12,000 | 0.0001 | 0 | 0.5615 | 60 | 2.0 | no model (step 0 kept) |

## Size, speed and app work

Every Chinese model under 200M weights takes 0.42 to 0.54 of the shipped model's desktop time. Each needs 36% to 53% of the shipped model's tokens for the same request.

| Model | Weights | File (MB) | BPC | Desktop ms, median / p95 | Time vs shipped model | Desktop memory (MB) | License | App work to ship |
|---|---|---|---|---|---|---|---|---|
| gpt2-zh-21k, full fine-tune | 102.1M | 80.5 | 4.5253 | 149.0 / 315.4 | 0.48 | 189 | CC BY-NC-SA 4.0 | WordPiece tokenizer in Swift, ids input to lm_score |
| gpt2-zh-21k, LoRA fine-tune | 102.1M | 80.5 | 4.5258 | 132.1 / 275.8 | 0.43 | 189 | CC BY-NC-SA 4.0 | WordPiece tokenizer in Swift, ids input to lm_score |
| gpt2-zh-21k | 114.7M | 80.5 | 4.7610 | 129.7 / 274.0 | 0.42 | 188 | CC BY-NC-SA 4.0 | WordPiece tokenizer in Swift, ids input to lm_score |
| vimeml-tiny-zh-v1 | 20.0M | 22.8 (Core ML INT8) | 5.9370 | n/a (no llama.cpp graph) | n/a | n/a | GPL-3.0-or-later, App Store exception | new runtime (Core ML), SentencePiece tokenizer, attribution screen |
| Qwen2.5-0.5B | 494.0M | 397.8 | 5.0510 | 369.9 / 736.9 | 1.20 | 243 | Apache-2.0 | too large to ship |
| wenzhong2-gpt2-110m, full fine-tune | 102.1M | 80.5 | 5.2742 | 144.8 / 307.3 | 0.47 | 188 | Apache-2.0 | one id per character in Swift, ids input to lm_score |
| wenzhong2-gpt2-110m | 114.7M | 80.5 | 5.2540 | 136.4 / 278.9 | 0.44 | 188 | Apache-2.0 | one id per character in Swift, ids input to lm_score |
| Aquila-135M | 193.7M | 172.5 | 5.5190 | 168.0 / 351.1 | 0.54 | 285 | Apache-2.0 | too large (172.5 MB), Qwen tokenizer in Swift |
| SmolLM2-135M, English fine-tune (ships today) | 134.5M | 105.5 | n/a | 309.0 / 658.7 | 1.00 | 238 | Apache-2.0 | none |
| SmolLM2-135M | 134.5M | 105.5 | 6.8744 | 321.7 / 718.4 | 1.04 | 238 | Apache-2.0 | none |

Desktop times are one Chinese request (32 characters of context and 8 readings) on 2 CPU threads. The shipped model takes 309.0 ms for the same request. Two models with the same network measured 13% apart under different machine load, so smaller differences mean nothing.

## Machine load during fine-tuning

Load went over 85% in 228 of 2,743 samples (8.3%). 191 of those fell inside a pause, while every one of our jobs was stopped. Mean load was 50.2%. The governor paused our jobs 16 times for 38 minutes in all. Each CPU job held one lock, so only one ran at a time, with 8 threads at most.

## Method

Test cases. zh-context cases are clauses from chat, web, news and wiki text, and 75% of them have the text before them as context. Tatoeba cases are short sentences with no context. Each clean case has slip and fuzzy_sound copies.

Engine lists. The keyboard engine gives its 8 best readings for each typed pinyin (duo_cli pinyin-nbest nbest=8 keep=4).

Scoring. Each model scores every reading after the text before the cursor, with the same token ids the phone would use. The GGUF files run in the keyboard's llama.cpp build.

Choice rule. For each model, a grid search on the dev sets picks w and m. The grid is w from 0 to 3 and m from 0 to 8. The test sets are then read once.

Intervals. Every 95% interval comes from 2,000 resamples of twin groups.

Fine-tuning. Each run mixes the next-token loss with the list loss in every step. Each step holds 32 lists and 32 text windows. The checkpoint with the highest validation top-1 is kept and converted with the base model's own converter.

Checks. A separate script recomputed every top-1, gain and paired interval of the fine-tuned models from the raw score files and found the same values. GGUF and PyTorch log-probabilities agree within the base models' own quantization gap.

## Not measured

- Phone speed and phone memory have no measurement for any Chinese model. Desktop times compare models with each other only.
- The vimeml-tiny-zh-v1 fine-tune made no model. Every checkpoint after step 0 scored lower on the validation list than the released model.
- SmolLM-Chinese-180M has no benchmark. Its file is 144.8 MB, over the size budget, so we stopped before scoring.
- Four test cases (one twin group of news boilerplate) also appear inside a training context. They can move a union top-1 by at most 0.0004.
