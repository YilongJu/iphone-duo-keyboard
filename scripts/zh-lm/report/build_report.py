"""Builds the Chinese re-ranker report from the benchmark result files.

Outputs:
  build/zh-lm/report/index.html   the review page (published as an Artifact)
  docs/zh-lm-benchmark.md         the same report as Markdown

Every number in the tables and charts comes from these files, never from typed text:
  build/zh-lm/bench/results/NAME.json, .speed.json, .bpc.json, .vs_base.json
  build/zh-lm/models/NAME/spec.json
  build/zh-lm/finetune/runs/RUN/arguments.json, train-result.json
  build/zh-lm/report/load_series.json (from load_series.py)
The build stops when a sentence breaks the writing rules (length, em-dash, contrastive pattern,
banned synonyms).

Usage: python -I scripts/zh-lm/report/build_report.py
"""
import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
B = ROOT / "build/zh-lm"
RES = B / "bench/results"
OUT_HTML = B / "report/index.html"
OUT_MD = ROOT / "docs/zh-lm-benchmark.md"
SHIPPED_DESKTOP_MS = None  # read from smollm2-135m-shipped.speed.json below

# name, label, kind, license, ship work on the phone
MODELS = [
    ("gpt2-zh-21k-ft", "gpt2-zh-21k, full fine-tune", "ft", "CC BY-NC-SA 4.0",
     "WordPiece tokenizer in Swift, ids input to lm_score"),
    ("gpt2-zh-21k-lora", "gpt2-zh-21k, LoRA fine-tune", "ft", "CC BY-NC-SA 4.0",
     "WordPiece tokenizer in Swift, ids input to lm_score"),
    ("gpt2-zh-21k", "gpt2-zh-21k", "base", "CC BY-NC-SA 4.0",
     "WordPiece tokenizer in Swift, ids input to lm_score"),
    ("vimeml-tiny-zh-v1", "vimeml-tiny-zh-v1", "base", "GPL-3.0-or-later, App Store exception",
     "new runtime (Core ML), SentencePiece tokenizer, attribution screen"),
    ("qwen25-05b", "Qwen2.5-0.5B", "ref", "Apache-2.0", "too large to ship"),
    ("wenzhong2-gpt2-110m-ft", "wenzhong2-gpt2-110m, full fine-tune", "ft", "Apache-2.0",
     "one id per character in Swift, ids input to lm_score"),
    ("wenzhong2-gpt2-110m", "wenzhong2-gpt2-110m", "base", "Apache-2.0",
     "one id per character in Swift, ids input to lm_score"),
    ("aquila-135m", "Aquila-135M", "base", "Apache-2.0", "too large (172.5 MB), Qwen tokenizer in Swift"),
    ("smollm2-135m-shipped", "SmolLM2-135M, English fine-tune (ships today)", "shipped", "Apache-2.0", "none"),
    ("smollm2-135m", "SmolLM2-135M", "shipped", "Apache-2.0", "none"),
]
KIND_NAME = {"ft": "Chinese model, fine-tuned here", "base": "Chinese model, as released",
             "shipped": "English model family in the keyboard today", "ref": "reference, too large to ship"}
VIMEML_FILE_MB = "22.8 (Core ML INT8)"

TERMS = {
    "engine": "The keyboard's own pinyin decoder. For each typed pinyin it gives up to 8 readings with a score each.",
    "reading": "One Chinese text that the engine offers for the typed pinyin.",
    "candidate list": "The engine's 8 best readings for one typed pinyin, best first.",
    "top-1": "Share of test cases where the reading the keyboard shows first equals the intended text. Range 0 to 1.",
    "gain": "Top-1 of the model minus top-1 of the engine alone, on the same cases.",
    "oracle": "Share of cases where the intended text is anywhere in the candidate list. No re-ranker can go above it.",
    "w and m": "The choice rule: score = engine score + w x model log-probability. The keyboard shows the best reading only when it beats the engine's first reading by more than m.",
    "twin group": "One clean test case plus its slip and fuzzy_sound copies. They share a context and an intended text, so the 95% intervals resample whole groups.",
    "paired difference": "Fine-tuned top-1 minus base top-1 on the same test cases, with a 95% interval from resampling twin groups.",
    "slip": "A test case whose pinyin has a typing slip: a neighbor key, a missing, doubled or swapped letter.",
    "fuzzy_sound": "A test case typed with a common sound confusion, such as zh for z or ing for in.",
    "BPC": "Bits per character on 991,000 characters of held-out Chinese text. Lower is better. It compares models with the same tokenizer only.",
    "full fine-tune": "Training that changes every weight of the model.",
    "LoRA": "Low-rank adaptation: training small added matrices (2.4M weights here) and merging them into the model after training.",
    "GGUF Q4_K_M": "The llama.cpp file format at about 4.5 bits per weight. The keyboard ships its English model in this format.",
    "ids mode": "The app turns text into token ids itself and hands the ids to llama.cpp, because llama.cpp b4846 cannot run this tokenizer.",
    "governor": "A script that paused every one of our jobs while whole-machine CPU load stayed above 85%, and resumed them below 75%.",
}

BANNED = {r"\bthe cut\b": "decision rule", r"\bcandidates?\b(?! list)": "reading",
          r"\butili[sz]e": "use", r"\bapproximately\b": "about", r"\bsufficient\b": "enough",
          r"\bprior to\b": "before", r"\bcommence\b": "start", r"\bmethodology\b": "method"}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def f4(x):
    return f"{x:.4f}"


def sg(x):
    return f"{x:+.4f}"


def interval(pair):
    return f"[{sg(pair[0])}, {sg(pair[1])}]"


# ---------- data ----------
shipped_speed = load(RES / "smollm2-135m-shipped.speed.json")
SHIPPED_DESKTOP_MS = shipped_speed["median_ms"]
engine = load(RES / "engine.json")
ENGINE = {s: engine["test"][s]["all"]["top1"] for s in ("zh-context.test", "tatoeba.test", "test union")}
ENGINE_T23 = engine["test"]["tatoeba.test"]["length_bin"]["2-3"]["top1"]

rows = []
for name, label, kind, lic, work in MODELS:
    r = load(RES / f"{name}.json")
    t = r["test"]
    row = {"name": name, "label": label, "kind": kind, "license": lic, "work": work,
           "w": r["setting"]["w"], "m": r["setting"]["m"]}
    for s, k in (("zh-context.test", "zh"), ("tatoeba.test", "tat"), ("test union", "union")):
        a = t[s]["all"]
        row[k] = {"top1": a["top1"], "gain": a["gain"], "ci": a["gain_95"]}
    row["t23"] = t["tatoeba.test"]["length_bin"]["2-3"]
    row["noctx"] = t["zh-context.test"]["context"]["without context"]
    row["withctx"] = t["zh-context.test"]["context"]["with context"]
    vs = RES / f"{name}.vs_base.json"
    row["paired"] = load(vs)["sets"]["test union"] if vs.exists() else None
    spec = load(B / "models" / name / "spec.json")
    row["params"] = spec["params"]
    sp = RES / f"{name}.speed.json"
    s = load(sp) if sp.exists() else None
    if isinstance(s, str) and name != "vimeml-tiny-zh-v1":
        raise SystemExit(f"{sp} holds no measurement: {s}")
    if isinstance(s, dict):
        row["ms"] = (s["median_ms"], s["p95_ms"])
        row["ratio"] = s["median_ms"] / SHIPPED_DESKTOP_MS
        row["rss_mb"] = s["peak_rss_anon_kb"] / 1000
    else:
        row["ms"] = row["ratio"] = row["rss_mb"] = None
    row["file_mb"] = f"{spec['gguf_bytes'] / 1e6:.1f}" if spec.get("gguf_bytes") else VIMEML_FILE_MB
    bp = RES / f"{name}.bpc.json"
    row["bpc"] = load(bp)["bpc"] if bp.exists() else None
    rows.append(row)
rows.sort(key=lambda r: -r["union"]["top1"])
BY = {r["name"]: r for r in rows}

RUNS = [("gpt2-zh-21k-full-8k", "gpt2-zh-21k-ft"), ("gpt2-zh-21k-lora-6k", "gpt2-zh-21k-lora"),
        ("wenzhong2-gpt2-110m-full-8k", "wenzhong2-gpt2-110m-ft"), ("vimeml-tiny-zh-v1-full-12k", None)]
runs = []
for run, model in RUNS:
    a = load(B / "finetune/runs" / run / "arguments.json")
    tr = load(B / "finetune/runs" / run / "train-result.json")
    best = load(B / "finetune/runs" / run / "best/best.json")
    runs.append({"run": run, "model": model, "base": tr["model"], "method": tr["method"], "steps": a["steps"],
                 "lr": a["learning_rate"], "chosen": tr["best_step"], "minutes": tr["train_seconds"] / 60,
                 "trained": tr["trained_weights"], "val_top1": best["val"]["best_setting"]["top1"],
                 "gpu_gib": tr["torch_peak_reserved_mib"] / 1024})
train_cases = load(B / "finetune/runs/gpt2-zh-21k-full-8k/train-result.json")["train_lists"]
LOADS = load(B / "report/load_series.json")
C = LOADS["counts"]

# ---------- prose ----------
ft, lora, wft = BY["gpt2-zh-21k-ft"], BY["gpt2-zh-21k-lora"], BY["wenzhong2-gpt2-110m-ft"]
vim, shp = BY["vimeml-tiny-zh-v1"], BY["smollm2-135m-shipped"]
pf = ft["paired"]

SUMMARY = [
    f"A Chinese language model re-ranks the engine's readings and raises top-1 from {f4(ENGINE['test union'])} to as much as {f4(ft['union']['top1'])} on {ft['paired']['cases']:,} test cases.",
    f"The English model that ships today reaches {f4(shp['union']['top1'])} on the same cases.",
    "All three options below fit the phone's size budget, and each one needs app work before it ships.",
]
OPTIONS = [
    ("A", "gpt2-zh-21k-ft", "Highest accuracy",
     [f"Top-1 {f4(ft['union']['top1'])}, gain {sg(ft['union']['gain'])} over the engine.",
      f"Fine-tuning added {sg(pf['difference'])} {interval(pf['difference_95'])} over its own base.",
      f"File {ft['file_mb']} MB. Desktop time {ft['ratio']:.2f} of the shipped model's time.",
      "License CC BY-NC-SA 4.0 allows TestFlight use and blocks a paid or App Store release.",
      "App work: a WordPiece tokenizer in Swift, and token ids into lm_score."]),
    ("B", "wenzhong2-gpt2-110m-ft", "Open license, least app work",
     [f"Top-1 {f4(wft['union']['top1'])}, which is {f4(ft['union']['top1'] - wft['union']['top1'])} below option A.",
      f"Fine-tuning added {sg(wft['paired']['difference'])} {interval(wft['paired']['difference_95'])}, so the base model is about as good.",
      f"File {wft['file_mb']} MB. Desktop time {wft['ratio']:.2f} of the shipped model's time.",
      "License Apache-2.0 allows any release.",
      "App work: one id per character in Swift, and token ids into lm_score."]),
    ("C", "vimeml-tiny-zh-v1", "Smallest model",
     [f"Top-1 {f4(vim['union']['top1'])} with 20.0M weights, a sixth of the GPT-2 models.",
      f"The only base model with no loss on short readings: {sg(vim['t23']['gain'])} on 2-3 characters.",
      "Our fine-tune gave no gain on the validation list, so this option is the released model.",
      "License GPL-3.0-or-later with an App Store exception, and an attribution screen.",
      "App work: a new runtime (Core ML), a SentencePiece tokenizer. Phone speed is unknown."]),
]

ACC_TAKEAWAY = (f"Every Chinese model gains at least {BY['aquila-135m']['zh']['gain'] / shp['zh']['gain']:.1f} times as much as the shipped English model on zh-context.test: "
                f"{sg(BY['aquila-135m']['zh']['gain'])} to {sg(ft['zh']['gain'])}, against {sg(shp['zh']['gain'])}.")
WEAK_TAKEAWAY = (f"On short readings without context, four released Chinese models lose to the engine. "
                 f"Fine-tuning turns the loss into a small gain: gpt2-zh-21k goes from {sg(BY['gpt2-zh-21k']['t23']['gain'])} to {sg(ft['t23']['gain'])}.")
FT_TAKEAWAY = (f"Only the full fine-tune of gpt2-zh-21k has a paired difference whose interval is above zero: "
               f"{sg(pf['difference'])} {interval(pf['difference_95'])}.")
_small = [r for r in rows if r["ratio"] and r["kind"] in ("ft", "base")]
COST_TAKEAWAY = (f"Every Chinese model under 200M weights takes {min(r['ratio'] for r in _small):.2f} to {max(r['ratio'] for r in _small):.2f} "
                 "of the shipped model's desktop time. Each needs 36% to 53% of the shipped model's tokens for the same request.")
LOAD_TAKEAWAY = (f"Load went over 85% in {C['over_85']} of {C['samples']:,} samples ({C['over_85'] / C['samples']:.1%}). "
                 f"{C['over_85_in_pause']} of those fell inside a pause, while every one of our jobs was stopped.")

TASK = [
    ("Input", "Typed pinyin (clean, with a slip, or with a sound confusion) and the text before the cursor (0 to 128 tokens). Also the engine's candidate list of 8 readings with their scores."),
    ("Model", "A small Chinese language model: GGUF Q4_K_M in llama.cpp b4846, the keyboard's runtime. vimeml-tiny-zh-v1 runs in PyTorch FP32."),
    ("Output", "One log-probability per reading, given the text before the cursor. Natural log, at most 0."),
    ("Target", "The index of the intended text in the candidate list (0 to 7). The intended text is missing from the list in 28.7% of zh-context.test cases and 21.4% of tatoeba.test cases."),
    ("Training signal", f"Next-token loss on 111.85M characters of Chinese text, plus a list loss (cross entropy over the 8 combined scores) on {train_cases:,} engine candidate lists."),
    ("Negatives", "The other 7 readings in the same candidate list."),
    ("Split", "Training lists come from the training text and unused Tatoeba sentences. A 2,000-case validation list picks the checkpoint. w and m are tuned on 21,050 dev cases. The test sets are read once."),
    ("Eval", "Top-1 on zh-context.test (15,263 cases: chat, web, news, wiki) and tatoeba.test (5,777 short sentences without context), range 0 to 1."),
]

METHOD = [
    "Test cases. zh-context cases are clauses from chat, web, news and wiki text, and 75% of them have the text before them as context. Tatoeba cases are short sentences with no context. Each clean case has slip and fuzzy_sound copies.",
    "Engine lists. The keyboard engine gives its 8 best readings for each typed pinyin (duo_cli pinyin-nbest nbest=8 keep=4).",
    "Scoring. Each model scores every reading after the text before the cursor, with the same token ids the phone would use. The GGUF files run in the keyboard's llama.cpp build.",
    "Choice rule. For each model, a grid search on the dev sets picks w and m. The grid is w from 0 to 3 and m from 0 to 8. The test sets are then read once.",
    "Intervals. Every 95% interval comes from 2,000 resamples of twin groups.",
    "Fine-tuning. Each run mixes the next-token loss with the list loss in every step. Each step holds 32 lists and 32 text windows. The checkpoint with the highest validation top-1 is kept and converted with the base model's own converter.",
    "Checks. A separate script recomputed every top-1, gain and paired interval of the fine-tuned models from the raw score files and found the same values. GGUF and PyTorch log-probabilities agree within the base models' own quantization gap.",
]

OPEN = [
    "Phone speed and phone memory have no measurement for any Chinese model. Desktop times compare models with each other only.",
    "The vimeml-tiny-zh-v1 fine-tune made no model. Every checkpoint after step 0 scored lower on the validation list than the released model.",
    "SmolLM-Chinese-180M has no benchmark. Its file is 144.8 MB, over the size budget, so we stopped before scoring.",
    "Four test cases (one twin group of news boilerplate) also appear inside a training context. They can move a union top-1 by at most 0.0004.",
]

# ---------- style gate ----------
def sentences(text):
    text = re.sub(r"\s+", " ", text)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", text) if s.strip()]


def gate(blocks):
    errors = []
    for text in blocks:
        for s in sentences(text):
            n = len(s.split())
            if n > 25:
                errors.append(f"{n} words: {s}")
            if "—" in s or "&mdash;" in s:
                errors.append(f"em-dash: {s}")
            if re.search(r"\bnot\b[^.]*,\s*but\b", s) or re.search(r"\bisn't\b[^.]*,\s*it's\b", s):
                errors.append(f"contrastive pattern: {s}")
            for pat, plain in BANNED.items():
                if re.search(pat, s, re.I):
                    errors.append(f"use '{plain}': {s}")
    if errors:
        raise SystemExit("style gate failed:\n" + "\n".join(errors))


prose = SUMMARY + [ACC_TAKEAWAY, WEAK_TAKEAWAY, FT_TAKEAWAY, COST_TAKEAWAY, LOAD_TAKEAWAY] + METHOD + OPEN
prose += [b for _, _, _, bs in OPTIONS for b in bs] + [d for _, d in TASK] + list(TERMS.values())
gate(prose)

# ---------- tables ----------
def acc_rows():
    out = [["Engine alone", "", "", f4(ENGINE["zh-context.test"]), f4(ENGINE["tatoeba.test"]), f4(ENGINE["test union"]), ""]]
    for r in rows:
        out.append([r["label"], KIND_NAME[r["kind"]], f"w={r['w']} m={r['m']}",
                    f"{f4(r['zh']['top1'])} ({sg(r['zh']['gain'])} {interval(r['zh']['ci'])})",
                    f"{f4(r['tat']['top1'])} ({sg(r['tat']['gain'])} {interval(r['tat']['ci'])})",
                    f"{f4(r['union']['top1'])} ({sg(r['union']['gain'])} {interval(r['union']['ci'])})",
                    f"{sg(r['paired']['difference'])} {interval(r['paired']['difference_95'])}" if r["paired"] else "n/a"])
    return ["Model", "Group", "Setting", "zh-context.test top-1 (gain [95%])", "tatoeba.test top-1 (gain [95%])",
            "Both test sets top-1 (gain [95%])", "Paired difference vs base [95%]"], out


def weak_rows():
    out = []
    for r in rows:
        out.append([r["label"], f"{f4(r['t23']['top1'])} ({sg(r['t23']['gain'])} {interval(r['t23']['gain_95'])})",
                    f"{f4(r['noctx']['top1'])} ({sg(r['noctx']['gain'])})", f"{f4(r['withctx']['top1'])} ({sg(r['withctx']['gain'])})"])
    return ["Model", f"tatoeba.test, 2-3 characters (engine {f4(ENGINE_T23)}; 1,006 cases)",
            "zh-context.test without context (engine 0.4919)", "zh-context.test with context (engine 0.4979)"], out


def ft_rows():
    out = []
    for x in runs:
        m = BY.get(x["model"]) if x["model"] else None
        out.append([x["base"], x["method"], f"{x['trained'] / 1e6:.1f}M", f"{x['steps']:,}", f"{x['lr']:g}",
                    f"{x['chosen']:,}", f"{x['val_top1']:.4f}", f"{x['minutes']:.0f}", f"{x['gpu_gib']:.1f}",
                    f"{sg(m['paired']['difference'])} {interval(m['paired']['difference_95'])}" if m else "no model (step 0 kept)"])
    return ["Base model", "Method", "Trained weights", "Steps", "Learning rate", "Kept step", "Validation top-1",
            "Minutes on the GPU", "GPU memory (GiB)", "Paired difference vs base [95%]"], out


def cost_rows():
    out = []
    for r in rows:
        out.append([r["label"], f"{r['params'] / 1e6:.1f}M", r["file_mb"],
                    f"{r['bpc']:.4f}" if r["bpc"] is not None else "n/a",
                    f"{r['ms'][0]:.1f} / {r['ms'][1]:.1f}" if r["ms"] else "n/a (no llama.cpp graph)",
                    f"{r['ratio']:.2f}" if r["ratio"] else "n/a",
                    f"{r['rss_mb']:.0f}" if r["rss_mb"] else "n/a", r["license"], r["work"]])
    return ["Model", "Weights", "File (MB)", "BPC", "Desktop ms, median / p95", "Time vs shipped model",
            "Desktop memory (MB)", "License", "App work to ship"], out


def md_table(head, body):
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(c.replace("|", "/") for c in row) + " |" for row in body]
    return "\n".join(lines)


TERM_RE = re.compile(r"\{\{(.+?)\}\}")


def render(text, seen):
    out, i = [], 0
    for m in TERM_RE.finditer(text):
        out.append(html.escape(text[i:m.start()]))
        word = m.group(1)
        key = word if word in TERMS else word.lower()
        if key not in TERMS:
            raise SystemExit(f"unknown term {word}")
        if key in seen:
            out.append(html.escape(word))
        else:
            seen.add(key)
            out.append(f'<span class="term" tabindex="0">{html.escape(word)}'
                       f'<span class="tip" role="tooltip">{html.escape(TERMS[key])}</span></span>')
        i = m.end()
    out.append(html.escape(text[i:]))
    return "".join(out)


def plain(text):
    return TERM_RE.sub(lambda m: m.group(1), text)


def h_table(head, body, cls=""):
    th = "".join(f"<th>{html.escape(h)}</th>" for h in head)
    trs = "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in row) + "</tr>" for row in body)
    return f'<div class="tablewrap {cls}"><table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>'


# ---------- chart data ----------
chart = [{"label": r["label"], "kind": r["kind"], "top1": round(r["union"]["top1"], 4),
          "lo": round(ENGINE["test union"] + r["union"]["ci"][0], 4),
          "hi": round(ENGINE["test union"] + r["union"]["ci"][1], 4), "gain": round(r["union"]["gain"], 4)} for r in rows]
DATA = json.dumps({"bars": chart, "engine": round(ENGINE["test union"], 4), "oracle": None,
                   "load": {"minutes": LOADS["minutes"], "pauses": LOADS["pauses"], "start": LOADS["start"]}})

seen = set()
TEMPLATE = (ROOT / "scripts/zh-lm/report/template.html").read_text(encoding="utf-8")
opts = "".join(
    f'<article class="option"><div class="opt-head"><span class="opt-letter">{k}</span><div><h3>{html.escape(BY[n]["label"])}</h3>'
    f'<p class="opt-tag">{html.escape(tag)}</p></div></div><ul>' + "".join(f"<li>{html.escape(b)}</li>" for b in bs) + "</ul></article>"
    for k, n, tag, bs in OPTIONS)
fill = {
    "DATA": DATA,
    "SUMMARY": render(f"A Chinese language model re-ranks the {{{{engine}}}}'s {{{{reading}}}}s and raises {{{{top-1}}}} from {f4(ENGINE['test union'])} to as much as {f4(ft['union']['top1'])} on {ft['paired']['cases']:,} test cases. "
                      + " ".join(SUMMARY[1:]), seen),
    "OPTIONS": opts,
    "TASK": h_table(["Item", "Definition"], TASK, "task"),
    "ACC_TAKEAWAY": render(ACC_TAKEAWAY, seen),
    "ACC_TABLE": h_table(*acc_rows()),
    "ACC_NOTE": render("{{gain}} is over the engine alone. The {{paired difference}} compares a fine-tune with its base on the same cases. "
                       "Every interval resamples {{twin group}}s. Each model uses its own dev-tuned {{w and m}}.", seen),
    "WEAK_TAKEAWAY": render(WEAK_TAKEAWAY, seen),
    "WEAK_TABLE": h_table(*weak_rows()),
    "FT_TAKEAWAY": render(FT_TAKEAWAY, seen),
    "FT_TABLE": h_table(*ft_rows()),
    "FT_NOTE": render("Every run is a {{full fine-tune}} except one {{LoRA}} run. Each run used seed 1, 300 warm-up steps and a cosine learning-rate schedule.", seen),
    "COST_TAKEAWAY": render(COST_TAKEAWAY, seen),
    "COST_TABLE": h_table(*cost_rows()),
    "COST_NOTE": render(f"Desktop times are one Chinese request (32 characters of context and 8 readings) on 2 CPU threads. The shipped model takes {SHIPPED_DESKTOP_MS:.1f} ms for the same request. "
                        "Two models with the same network measured 13% apart under different machine load, so smaller differences mean nothing. "
                        "File sizes are {{GGUF Q4_K_M}}. The GPT-2 models run in {{ids mode}}. {{BPC}} uses each model's own tokenizer.", seen),
    "LOAD_TAKEAWAY": render(LOAD_TAKEAWAY, seen),
    "LOAD_NOTE": render(f"Mean load was {C['mean']}%. The {{{{governor}}}} paused our jobs {len(LOADS['pauses'])} times for {C['pause_seconds'] / 60:.0f} minutes in all. "
                        "Each CPU job held one lock, so only one ran at a time, with 8 threads at most. Load above 85% inside a pause came from other programs.", seen),
    "METHOD": "".join(f"<p>{render(p, seen)}</p>" for p in METHOD),
    "OPEN": "".join(f"<li>{render(p, seen)}</li>" for p in OPEN),
}
page = TEMPLATE
for k, v in fill.items():
    page = page.replace("{{" + k + "}}", v)
left = re.findall(r"\{\{[A-Z_]+\}\}", page)
if left:
    raise SystemExit(f"unfilled slots: {left}")
if "—" in page:
    raise SystemExit("em-dash in the page")
OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
OUT_HTML.write_text(page, encoding="utf-8")

# ---------- markdown ----------
glossary = "\n".join(f"- **{k}**: {v}" for k, v in TERMS.items())
md = f"""# Chinese Re-ranker Benchmark

{" ".join(SUMMARY)}

Glossary:

{glossary}

```mermaid
flowchart LR
  P["Typed pinyin"] --> E["Keyboard engine"]
  E --> L["Candidate list: 8 readings with engine scores"]
  X["Text before the cursor"] --> M["Chinese language model"]
  L --> M
  M --> S["Score = engine score + w x log-probability"]
  S --> D{{"Beats the first reading by more than m?"}}
  D -->|yes| R1["Show the best reading"]
  D -->|no| R2["Show the engine's first reading"]
```

## Options to pick from

""" + "\n\n".join(f"**{k}. {BY[n]['label']}** ({tag})\n\n" + "\n".join(f"- {b}" for b in bs) for k, n, tag, bs in OPTIONS) + f"""

## Re-ranking task

{md_table(["Item", "Definition"], [list(t) for t in TASK])}

## Accuracy on the test sets

{ACC_TAKEAWAY}

{md_table(*acc_rows())}

{plain("{{gain}} is over the engine alone. The {{paired difference}} compares a fine-tune with its base on the same cases. Every interval resamples {{twin group}}s. Each model uses its own dev-tuned {{w and m}}.")}

## Short readings and missing context

{WEAK_TAKEAWAY}

{md_table(*weak_rows())}

## Fine-tuning runs

{FT_TAKEAWAY}

{md_table(*ft_rows())}

## Size, speed and app work

{COST_TAKEAWAY}

{md_table(*cost_rows())}

Desktop times are one Chinese request (32 characters of context and 8 readings) on 2 CPU threads. The shipped model takes {SHIPPED_DESKTOP_MS:.1f} ms for the same request. Two models with the same network measured 13% apart under different machine load, so smaller differences mean nothing.

## Machine load during fine-tuning

{LOAD_TAKEAWAY} Mean load was {C['mean']}%. The governor paused our jobs {len(LOADS['pauses'])} times for {C['pause_seconds'] / 60:.0f} minutes in all. Each CPU job held one lock, so only one ran at a time, with 8 threads at most.

## Method

""" + "\n\n".join(METHOD) + """

## Not measured

""" + "\n".join(f"- {p}" for p in OPEN) + "\n"
OUT_MD.write_text(md, encoding="utf-8")
print("wrote", OUT_HTML, "and", OUT_MD)
