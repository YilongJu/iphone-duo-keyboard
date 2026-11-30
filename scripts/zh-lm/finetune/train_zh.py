"""Fine-tunes a small Chinese language model as a re-ranker of the Pinyin engine's readings.

Models (the folder build/zh-lm/models/NAME/spec.json of the benchmark gives the files):
    gpt2-zh-21k, wenzhong2-gpt2-110m   Hugging Face GPT-2, --method full or lora
    vimeml-tiny-zh-v1                  our own PyTorch module (scripts/zh-lm/bench/vimeml/), --method full

Scoring format. Every sequence is built exactly as the benchmark scores text, with the code of the
benchmark: the context and each candidate are cut into ids SEPARATELY with the adapter of
spec.json (bench_common.Adapter, or vimeml_model.Tokenizer), and the model reads
start_token_id + context ids + candidate ids. For GPT-2 the context keeps its last 128 ids, as
bench_common.Request does. For vimeml the context keeps its last 128 - L ids (L = ids of the
longest candidate), as vimeml_model.build_rows does.

Objective. Each step mixes two parts:
 (a) LM part: --lm-windows-per-step windows of build/zh-lm/data/train.txt. A window takes one
     random line, one random message or paragraph of it (the tab-separated parts), and one random
     clause of 2 to 20 Chinese characters (zh_text.clause_spans, the rule that made the bench
     cases). The context is the text before the clause in the same message or paragraph, without
     leading whitespace. The window is start + context ids + clause ids in the scoring format, and
     the loss is the mean next-id cross-entropy over all its targets.
 (b) Re-rank part: --lists-per-step lists of --train-lists (fields of build/zh-lm/bench/lists).
     Only lists that hold the intended reading train. logit_i = engine_i + w0 * logprob_i, where
     logprob_i is the sum of the natural-log probabilities of candidate i's ids after the context
     and w0 is the tuned w of the base model in build/zh-lm/bench/results/NAME.json. The loss is
     the cross-entropy against the intended reading, as a mean over the lists.
 loss = re-rank loss + --lm-weight * LM loss.

Training: bf16 autocast on CUDA over float32 weights, AdamW (betas 0.9/0.999, eps 1e-8, weight
decay 0.01), linear warm-up then cosine decay to 0 over --steps, gradient clipping at 1.0, micro-
batches of at most --micro-tokens padded ids (a list's rows stay in one micro-batch, so the step's
gradient does not depend on the split). LoRA (peft): r 16, alpha 32, dropout 0.05 on c_attn, c_proj
(attention and MLP) and c_fc, merged after training. These settings come from the English recipe
scripts/lm-finetune/train.py of the worktree lm-domain.

Evaluation every --eval-every steps, at step 0 and at the last step, in float32 without autocast:
 - --val-lists: top-1 share with the benchmark rule at the base model's tuned (w, m), the engine's
   top-1, the best (w, m) of the benchmark grid on these lists, and the mean re-rank loss.
 - build/zh-lm/data/heldout.txt: bits per character with the chunks and sums of bpc.py (GPT-2) or
   vimeml_bpc.py (vimeml). At step 0 this must equal build/zh-lm/bench/results/NAME.bpc.json.
The bench dev and test lists are refused, except the smoke-test slice with --smoke.

State. A checkpoint (weights, optimizer, schedule, every random state, the list order) is written
every --checkpoint-every steps; a new start with the same arguments resumes from it. A file STOP
in --out ends the run at the next checkpoint (exit code 3). The losses go to train-log.jsonl; the
run summary with throughput and GPU memory to train-result.json. The trained model goes to
OUT/hf (GPT-2, merged, safetensors) or OUT/vimeml (weights.pt and config.json); export.py reads it.

Load rules: the job holds the GPU lock (gpu_lock.py of the worktree lm-domain), registers its PID
with the governor (scripts/zh-lm/finetune/governor.py), uses 4 CPU threads and no loader workers,
caps the PyTorch allocator at --memory-gb, and stops when the GPU has less free memory.

Usage, from PowerShell (Windows Python of the worktree lm-domain):
    & D:\\Github\\iphone-duo-keyboard\\build\\worktrees\\lm-domain\\build\\lm-domain\\venv\\Scripts\\python.exe -I `
        D:\\Github\\iphone-duo-keyboard\\build\\worktrees\\zh-lm\\scripts\\zh-lm\\finetune\\train_zh.py `
        --model gpt2-zh-21k --method lora --seed 1 --steps 6000 --warmup-steps 300 --learning-rate 2e-4 `
        --lists-per-step 32 --lm-windows-per-step 32 --lm-weight 1.0 --micro-tokens 8192 --memory-gb 7 `
        --eval-every 1000 --checkpoint-every 500 `
        --train-lists D:\\...\\build\\zh-lm\\finetune\\data\\train_lists.jsonl `
        --val-lists D:\\...\\build\\zh-lm\\finetune\\data\\train_val_lists.jsonl `
        --out D:\\...\\build\\zh-lm\\finetune\\runs\\RUN
"""
import os

CPU_THREADS = 4
for _name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_name] = str(CPU_THREADS)
os.environ["TOKENIZERS_PARALLELISM"] = "false"

import argparse  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import random  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BENCH_SCRIPTS = ROOT / "scripts" / "zh-lm" / "bench"
GPU_LOCK_DIR = Path(r"D:\Github\iphone-duo-keyboard\build\worktrees\lm-domain\scripts\lm-finetune2")
GPU_LOCK_FILE = Path("D:/Github/iphone-duo-keyboard/build/gpu.lock")
for _path in (ROOT / "scripts" / "zh-lm" / "data", BENCH_SCRIPTS, BENCH_SCRIPTS / "vimeml", HERE):
    sys.path.insert(0, str(_path))
sys.path.append(str(GPU_LOCK_DIR))

from bench_common import BENCH, LISTS, MAX_CANDIDATE_IDS, MAX_CONTEXT_IDS, Adapter, load_spec, read_jsonl  # noqa: E402
import bpc as bench_bpc  # noqa: E402
import vimeml_model  # noqa: E402
from evaluate import M_GRID, W_GRID  # noqa: E402
import zh_text  # noqa: E402
import governor  # noqa: E402
import gpu_lock  # noqa: E402

gpu_lock.NAME = "zh-lm finetune (Claude agent, Chinese re-ranker fine-tune)"
TRAIN_TEXT = ROOT / "build" / "zh-lm" / "data" / "train.txt"
TRAIN_INDEX = ROOT / "build" / "zh-lm" / "data" / "train.index.tsv"
SMOKE_DIR = ROOT / "build" / "zh-lm" / "finetune" / "smoke"
MODEL_KINDS = {"gpt2-zh-21k": "gpt2", "wenzhong2-gpt2-110m": "gpt2", "vimeml-tiny-zh-v1": "vimeml"}
LORA = {"rank": 16, "alpha": 32, "dropout": 0.05, "targets": ["c_attn", "c_proj", "c_fc"]}
WEIGHT_DECAY = 0.01
GRADIENT_CLIP = 1.0
FREE_MEMORY_MARGIN_MIB = 1024
MAX_SAMPLE_TRIES = 1000


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def lower_priority() -> None:
    import ctypes
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    if not kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x4000):  # BELOW_NORMAL_PRIORITY_CLASS
        raise SystemExit("SetPriorityClass failed")


def gpu_memory_used_mib() -> int:
    answer = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits", "-i", "0"],
                            capture_output=True, text=True, check=True)
    return int(answer.stdout.strip())


# ---- the model kinds ----------------------------------------------------------------------------

class Gpt2Kind:
    """A Hugging Face GPT-2 with the bench adapter of its spec.json."""

    def __init__(self, spec: dict, method: str):
        from transformers import AutoModelForCausalLM
        self.spec, self.start = spec, spec["start_token_id"]
        adapter_kind, _, adapter_path = spec["tokenizer"].partition(":")
        self.adapter = Adapter(f"{adapter_kind}:{vimeml_model.windows_path(adapter_path)}")
        self.hf_dir = Path(vimeml_model.windows_path(spec["hf_local_dir"]))
        model = self.load_base()
        if model.config.model_type != "gpt2":
            raise SystemExit(f"{self.hf_dir} is a {model.config.model_type}, not a gpt2")
        self.vocabulary = model.config.vocab_size
        if method == "lora":
            model = self.add_lora(model)
        self.model, self.method = model, method

    def load_base(self):
        from transformers import AutoModelForCausalLM
        return AutoModelForCausalLM.from_pretrained(self.hf_dir, local_files_only=True, trust_remote_code=False,
                                                    use_safetensors=True, dtype=torch.float32, attn_implementation="sdpa")

    @staticmethod
    def add_lora(model):
        from peft import LoraConfig, get_peft_model
        config = LoraConfig(r=LORA["rank"], lora_alpha=LORA["alpha"], lora_dropout=LORA["dropout"],
                            target_modules=LORA["targets"], fan_in_fan_out=True, bias="none", task_type="CAUSAL_LM")
        return get_peft_model(model, config)

    def encode(self, text: str) -> list[int]:
        return self.adapter.encode(text)

    def rows(self, context_ids: list[int], candidate_ids: list[list[int]]) -> list[list[int]]:
        """bench_common.Request: start + last 128 context ids + candidate ids."""
        for ids in candidate_ids:
            if not 1 <= len(ids) <= MAX_CANDIDATE_IDS:
                raise SystemExit(f"a candidate gives {len(ids)} ids")
        prefix = [self.start, *context_ids[-MAX_CONTEXT_IDS:]]
        return [prefix + ids for ids in candidate_ids]

    def logits(self, inputs: torch.Tensor) -> torch.Tensor:
        # Right padding needs no mask: causal attention keeps the padding out of every real position.
        return self.model(input_ids=inputs).logits

    def heldout_bits(self, chunks, device) -> dict[str, float]:
        return bench_bpc.score(self.model, chunks, self.start, device)

    def save(self, folder: Path) -> None:
        model = self.model.merge_and_unload() if self.method == "lora" else self.model
        model.to("cpu").save_pretrained(folder, safe_serialization=True)

    def snapshot(self, folder: Path) -> None:
        """Saves the current full model as save() does, without moving it off the GPU. Tensors that share
        storage on the GPU (the tied embedding) share one CPU copy, so save_pretrained drops the tied key.
        LoRA: a fresh CPU copy of the base model gets the same LoRA layers and the current LoRA weights,
        and save() merges and writes it. The base weights never train, so the copy equals the GPU model.
        fork_rng keeps the random start of the copy's LoRA layers out of the CPU random state of the run."""
        if self.method == "lora":
            trained = {name: value.detach().to("cpu", copy=True)
                       for name, value in self.model.named_parameters() if value.requires_grad}
            with torch.random.fork_rng(devices=[]):
                copy = self.add_lora(self.load_base())
            named = dict(copy.named_parameters())
            if set(trained) != {name for name, value in named.items() if value.requires_grad}:
                raise SystemExit("the LoRA copy of the snapshot has other trainable weights than the run")
            with torch.no_grad():
                for name, value in trained.items():
                    named[name].copy_(value)
            copy.merge_and_unload().save_pretrained(folder, safe_serialization=True)
            return
        copies, state = {}, {}
        for name, value in self.model.state_dict().items():
            pointer = value.data_ptr()
            if pointer not in copies:
                copies[pointer] = value.detach().to("cpu", copy=True)
            state[name] = copies[pointer]
        self.model.save_pretrained(folder, state_dict=state, safe_serialization=True)


class VimemlKind:
    """vimeml-tiny-zh-v1 in our module vimeml_model.TinyGPT."""

    def __init__(self, spec: dict, method: str):
        if method != "full":
            raise SystemExit("vimeml-tiny-zh-v1 trains with --method full only")
        self.spec, self.start, self.method = spec, spec["start_token_id"], method
        self.weights_dir = Path(vimeml_model.windows_path(spec["weights_dir"]))
        self.model = vimeml_model.load_model(self.weights_dir, spec["weights_sha256"])
        self.tokenizer = vimeml_model.Tokenizer(Path(vimeml_model.windows_path(spec["tokenizer"].partition(":")[2])))
        self.vocabulary = self.model.config["vocab_size"]

    def encode(self, text: str) -> list[int]:
        return self.tokenizer.encode(text)

    def rows(self, context_ids: list[int], candidate_ids: list[list[int]]) -> list[list[int]]:
        sequences, _ = vimeml_model.build_rows(context_ids, candidate_ids, self.start)
        return sequences

    def logits(self, inputs: torch.Tensor) -> torch.Tensor:
        return self.model(inputs)

    def heldout_bits(self, chunks, device) -> dict[str, float]:
        """vimeml_bpc.py: a chunk of more than 127 ids is scored in parts of at most 127 targets."""
        limit = vimeml_model.POSITIONS - 1
        rows, owners = [], []
        for number, (_, _, ids) in enumerate(chunks):
            for begin in range(0, len(ids), limit):
                part = ids[begin:begin + limit]
                before = ids[max(0, begin - (limit - len(part))):begin]
                rows.append(([self.start, *before, *part], len(part)))
                owners.append(number)
        values = vimeml_model.score_rows(self.model, rows, device)
        bits = {}
        for owner, value in zip(owners, values):
            style = chunks[owner][0]
            bits[style] = bits.get(style, 0.0) - value / math.log(2)
        return bits

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        state = {name: value.detach().to("cpu", copy=True) for name, value in self.model.state_dict().items()}
        torch.save(state, folder / "weights.pt")
        shutil.copyfile(self.weights_dir / "config.json", folder / "config.json")

    snapshot = save  # save() copies the weights and leaves the model on the GPU


def keep_best(kind, out: Path, evaluation: dict) -> None:
    """Keeps OUT/best/ (OUT/best/hf or OUT/best/vimeml, plus best.json) for the evaluation with the highest
    val top-1 at the best (w, m) of the grid. A tie keeps the earlier step."""
    best, temporary = out / "best", out / "best.tmp"
    value = evaluation["val"]["best_setting"]["top1"]
    if (best / "best.json").exists():
        kept = json.loads((best / "best.json").read_text(encoding="utf-8"))
        if value <= kept["val"]["best_setting"]["top1"]:
            return
    if temporary.exists():
        shutil.rmtree(temporary)
    kind.snapshot(temporary / ("hf" if isinstance(kind, Gpt2Kind) else "vimeml"))
    (temporary / "best.json").write_text(json.dumps({"rule": "highest val best_setting top1, earlier step on a tie",
                                                     **evaluation}, indent=1) + "\n", encoding="utf-8")
    if best.exists():
        shutil.rmtree(best)
    os.replace(temporary, best)
    print(f"{now()} kept the model of step {evaluation['step']} in {best} (val top-1 {value})", flush=True)


# ---- data ---------------------------------------------------------------------------------------

class Encoder:
    """Ids of a text, cached, so a context shared by twin cases is cut once."""

    def __init__(self, kind):
        self.kind, self.cache = kind, {}

    def __call__(self, text: str) -> list[int]:
        if text not in self.cache:
            self.cache[text] = self.kind.encode(text)
        return self.cache[text]


def list_unit(kind, encode: Encoder, case: dict) -> dict:
    candidates = case["candidates"]
    if not candidates or "\t" in case["context"]:
        raise SystemExit(f"{case['id']}: no readings, or a tab in the context")
    rows = kind.rows(encode(case["context"]), [encode(text) for text in candidates])
    return {"rows": [np.asarray(row, dtype=np.int32) for row in rows],
            "counts": [len(encode(text)) for text in candidates],
            "engine": [float(value) for value in case["engine_scores"]], "target": case["intended_rank"]}


class TrainText:
    """Random clause windows of train.txt, read from one bytes buffer with line offsets."""

    def __init__(self, kind, rng: random.Random):
        self.kind, self.rng = kind, rng
        self.data = TRAIN_TEXT.read_bytes()
        if not self.data.endswith(b"\n"):
            raise SystemExit(f"{TRAIN_TEXT} does not end with a line break")
        ends = np.flatnonzero(np.frombuffer(self.data, dtype=np.uint8) == 10)
        self.starts = np.concatenate([[0], ends[:-1] + 1])
        self.ends = ends
        with open(TRAIN_INDEX, "rb") as file:
            index_lines = sum(block.count(b"\n") for block in iter(lambda: file.read(1 << 24), b"")) - 1
        if index_lines != len(ends):
            raise SystemExit(f"{TRAIN_INDEX} has {index_lines} rows and {TRAIN_TEXT} has {len(ends)} lines")

    def sample(self) -> dict:
        for _ in range(MAX_SAMPLE_TRIES):
            number = self.rng.randrange(len(self.ends))
            line = self.data[self.starts[number]:self.ends[number]].decode("utf-8")
            parts = [part for part in line.split("\t") if part]
            if not parts:
                continue
            part = self.rng.choice(parts)
            spans = list(zh_text.clause_spans(part))
            if not spans:
                continue
            start, end = self.rng.choice(spans)
            context, clause = part[:start].lstrip(), part[start:end]
            clause_ids = self.kind.encode(clause)
            row = self.kind.rows(self.kind.encode(context), [clause_ids])[0]
            return {"rows": [np.asarray(row, dtype=np.int32)], "counts": [len(row) - 1], "lm": True}
        raise SystemExit(f"{MAX_SAMPLE_TRIES} random lines of {TRAIN_TEXT} held no clause")


def micro_batches(units: list[dict], budget: int) -> list[list[dict]]:
    """Units (a list's rows, or one LM window) shortest first; a micro-batch grows while its padded
    size (rows x longest input) stays within the budget. A unit is never split."""
    def width(unit):
        return max(len(row) for row in unit["rows"]) - 1

    batches, current, rows, longest = [], [], 0, 0
    for unit in sorted(units, key=width):
        size, wide = len(unit["rows"]), width(unit)
        if current and (rows + size) * max(longest, wide) > budget:
            batches.append(current)
            current, rows, longest = [], 0, 0
        current.append(unit)
        rows += size
        longest = max(longest, wide)
    if current:
        batches.append(current)
    return batches


def row_logprobs(kind, units: list[dict], device) -> tuple[torch.Tensor, int, int]:
    """The sum of log p over the last `count` targets of every row of the units, in unit order, and
    the real and padded input ids."""
    rows = [(row, count) for unit in units for row, count in zip(unit["rows"], unit["counts"])]
    width = max(len(row) for row, _ in rows) - 1
    inputs = torch.zeros((len(rows), width), dtype=torch.long)
    targets = torch.zeros((len(rows), width), dtype=torch.long)
    mask = torch.zeros((len(rows), width), dtype=torch.float32)
    for place, (row, count) in enumerate(rows):
        length = len(row) - 1
        tensor = torch.from_numpy(row.astype(np.int64))
        inputs[place, :length] = tensor[:-1]
        targets[place, :length] = tensor[1:]
        mask[place, length - count:length] = 1.0
    logits = kind.logits(inputs.to(device, non_blocking=True))
    negative = F.cross_entropy(logits.float().reshape(-1, logits.shape[-1]), targets.to(device).reshape(-1),
                               reduction="none").view(len(rows), width)
    real = sum(len(row) - 1 for row, _ in rows)
    return -(negative * mask.to(device)).sum(1), real, len(rows) * width


def list_table(units: list[dict], values: torch.Tensor, w0: float, device) -> tuple[torch.Tensor, torch.Tensor]:
    """engine_i + w0 * logprob_i per list, padded with -inf; and the targets."""
    longest = max(len(unit["rows"]) for unit in units)
    table = torch.full((len(units), longest), -torch.inf, device=device)
    place = 0
    for index, unit in enumerate(units):
        count = len(unit["rows"])
        engine = torch.tensor(unit["engine"], dtype=torch.float32, device=device)
        table[index, :count] = engine + w0 * values[place:place + count]
        place += count
    targets = torch.tensor([unit["target"] for unit in units], device=device)
    return table, targets


# ---- evaluation ---------------------------------------------------------------------------------

def choose(engine: np.ndarray, lm: np.ndarray, w: float, m: float) -> np.ndarray:
    """evaluate.py Cases.choose: the first best c_i = e_i + w l_i when it beats c_0 by more than m."""
    combined = np.where(np.isfinite(engine), engine + w * lm, -np.inf)
    best = np.argmax(combined, axis=1)
    rows = np.arange(len(engine))
    return np.where(combined[rows, best] > combined[:, 0] + m, best, 0)


@torch.no_grad()
def evaluate_lists(kind, units: list[dict], all_cases: int, w0: float, m0: float, budget: int, device) -> dict:
    """units: the val lists that hold the intended reading. A list without it is wrong whatever is
    chosen, so it counts only in the denominator."""
    values = [None] * len(units)
    order = {id(unit): index for index, unit in enumerate(units)}
    loss_sum = 0.0
    for batch in micro_batches(units, budget):
        logprobs, _, _ = row_logprobs(kind, batch, device)
        table, targets = list_table(batch, logprobs, w0, device)
        loss_sum += float(F.cross_entropy(table, targets, reduction="sum"))
        place = 0
        for unit in batch:
            count = len(unit["rows"])
            values[order[id(unit)]] = logprobs[place:place + count].double().cpu().numpy()
            place += count
    longest = max(len(unit["rows"]) for unit in units)
    engine = np.full((len(units), longest), -np.inf)
    lm = np.zeros((len(units), longest))
    for index, (unit, value) in enumerate(zip(units, values)):
        engine[index, :len(value)] = unit["engine"]
        lm[index, :len(value)] = value
    rank = np.array([unit["target"] for unit in units])
    grid = {}
    for w in W_GRID:
        for m in M_GRID:
            grid[(w, m)] = int((choose(engine, lm, w, m) == rank).sum())
    best = max(grid, key=lambda setting: (grid[setting], -setting[0], setting[1]))
    base_right = int((choose(engine, lm, w0, m0) == rank).sum())
    return {"cases": all_cases, "cases_with_intended": len(units),
            "top1_base_setting": base_right / all_cases, "engine_top1": int((rank == 0).sum()) / all_cases,
            "best_setting": {"w": best[0], "m": best[1], "top1": grid[best] / all_cases},
            "rerank_loss": loss_sum / len(units)}


def heldout_chunks(kind) -> list[tuple[str, int, list[int]]]:
    """bpc.py: each document cut into chunks of 128 characters, each scored on its own."""
    chunks = []
    for style, text in bench_bpc.read_documents():
        for begin in range(0, len(text), bench_bpc.CHUNK):
            piece = text[begin:begin + bench_bpc.CHUNK]
            ids = kind.encode(piece)
            if not ids:
                raise SystemExit(f"a heldout chunk gives no ids: {piece!r}")
            chunks.append((style, len(piece), ids))
    return chunks


def evaluate_bpc(kind, chunks, device) -> dict:
    bits = kind.heldout_bits(chunks, device)
    characters = {}
    for style, length, _ in chunks:
        characters[style] = characters.get(style, 0) + length
    return {"bpc": sum(bits.values()) / sum(characters.values()),
            "per_style": {style: bits[style] / characters[style] for style in sorted(bits)}}


# ---- the run ------------------------------------------------------------------------------------

def parse_arguments():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--model", choices=sorted(MODEL_KINDS), required=True)
    parser.add_argument("--method", choices=["full", "lora"], required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--steps", type=int, required=True, help="steps of the run; the cosine decay ends here")
    parser.add_argument("--warmup-steps", type=int, required=True)
    parser.add_argument("--learning-rate", type=float, required=True)
    parser.add_argument("--lists-per-step", type=int, required=True)
    parser.add_argument("--lm-windows-per-step", type=int, required=True)
    parser.add_argument("--lm-weight", type=float, required=True)
    parser.add_argument("--micro-tokens", type=int, required=True, help="padded input ids per micro-batch")
    parser.add_argument("--memory-gb", type=float, required=True, help="cap of the PyTorch allocator on the GPU")
    parser.add_argument("--eval-every", type=int, required=True)
    parser.add_argument("--checkpoint-every", type=int, required=True)
    parser.add_argument("--log-every", type=int, default=10, help="steps per line of train-log.jsonl")
    parser.add_argument("--train-lists", type=Path, required=True)
    parser.add_argument("--val-lists", type=Path, required=True)
    parser.add_argument("--smoke", action="store_true", help="allow the smoke-test slice of zh-context.dev")
    parser.add_argument("--keep-best", action="store_true",
                        help="keep OUT/best/: the model of the evaluation (step 0 included) with the highest val top-1 "
                             "at the best (w, m) of the grid; export.py --best reads it")
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    if arguments.lists_per_step < 0 or arguments.lm_windows_per_step < 0 or \
            arguments.lists_per_step + arguments.lm_windows_per_step == 0:
        raise SystemExit("--lists-per-step and --lm-windows-per-step must be 0 or more, and not both 0")
    if not 0 <= arguments.warmup_steps < arguments.steps:
        raise SystemExit("--warmup-steps must be under --steps")
    for path in (arguments.train_lists, arguments.val_lists):
        resolved = path.resolve()
        if resolved.parent == LISTS.resolve():
            raise SystemExit(f"{path} is a bench list; the bench dev and test sets never train or evaluate a run")
        if arguments.smoke != (resolved.parent == SMOKE_DIR.resolve()):
            raise SystemExit(f"{path}: --smoke goes with the lists of {SMOKE_DIR} and only with them")
    return arguments


def run_key(arguments) -> dict:
    """The arguments that a resumed run must share with the run that wrote the checkpoint."""
    key = {name: getattr(arguments, name) for name in
           ("model", "method", "seed", "steps", "warmup_steps", "learning_rate", "lists_per_step",
            "lm_windows_per_step", "lm_weight")}
    for name in ("train_lists", "val_lists"):
        path = getattr(arguments, name)
        key[name] = [str(path.resolve()), path.stat().st_size]
    return key


def main():
    arguments = parse_arguments()
    if (arguments.out / "train-result.json").exists():
        print(f"{arguments.out} already holds a finished run; nothing to do", flush=True)
        return
    lower_priority()
    torch.set_num_threads(CPU_THREADS)
    random.seed(arguments.seed)
    np.random.seed(arguments.seed)
    torch.manual_seed(arguments.seed)
    if not torch.cuda.is_available():
        raise SystemExit("CUDA is not available")
    label = f"train-{arguments.out.name}"
    governor.register(label, {"windows_pid": os.getpid()})
    try:
        with gpu_lock.GpuLock(GPU_LOCK_FILE, f"train_zh.py {arguments.out.name}"):
            run(arguments)
    finally:
        governor.unregister(label)


def run(arguments) -> None:
    used_before = gpu_memory_used_mib()
    total = torch.cuda.get_device_properties(0).total_memory
    free_mib = total / 2**20 - used_before
    if free_mib < arguments.memory_gb * 1024 + FREE_MEMORY_MARGIN_MIB:
        raise SystemExit(f"the GPU has {free_mib:.0f} MiB free, under the cap of {arguments.memory_gb} GB plus {FREE_MEMORY_MARGIN_MIB} MiB")
    torch.cuda.set_per_process_memory_fraction(arguments.memory_gb * 2**30 / total, 0)
    device = torch.device("cuda", 0)

    spec = load_spec(arguments.model)
    base_result = json.loads((BENCH / "results" / f"{arguments.model}.json").read_text(encoding="utf-8"))
    w0, m0 = float(base_result["setting"]["w"]), float(base_result["setting"]["m"])
    bench_bpc_value = json.loads((BENCH / "results" / f"{arguments.model}.bpc.json").read_text(encoding="utf-8"))["bpc"]
    kind = (Gpt2Kind if MODEL_KINDS[arguments.model] == "gpt2" else VimemlKind)(spec, arguments.method)
    model = kind.model
    model.to(device)
    parameters = [p for p in model.parameters() if p.requires_grad]
    trained = sum(p.numel() for p in parameters)
    every = sum(p.numel() for p in model.parameters())

    started = time.monotonic()
    encode = Encoder(kind)
    train_cases = read_jsonl(arguments.train_lists)
    val_cases = read_jsonl(arguments.val_lists)
    train_units = [list_unit(kind, encode, case) for case in train_cases if case["intended_rank"] >= 0]
    val_units = [list_unit(kind, encode, case) for case in val_cases if case["intended_rank"] >= 0]
    if arguments.lists_per_step and not train_units:
        raise SystemExit(f"{arguments.train_lists} has no list that holds the intended reading")
    if not val_units:
        raise SystemExit(f"{arguments.val_lists} has no list that holds the intended reading")
    chunks = heldout_chunks(kind)
    encode.cache.clear()
    lm_rng = random.Random(f"{arguments.seed}:lm")
    text = TrainText(kind, lm_rng) if arguments.lm_windows_per_step else None
    encode_seconds = time.monotonic() - started
    print(f"{now()} {len(train_units)} of {len(train_cases)} train lists and {len(val_units)} of {len(val_cases)} "
          f"val lists hold the intended reading; {len(chunks)} heldout chunks; {trained} of {every} weights train; "
          f"w0={w0} m0={m0}; prepared in {encode_seconds:.0f} s", flush=True)

    from transformers import get_cosine_schedule_with_warmup
    optimizer = torch.optim.AdamW(parameters, lr=arguments.learning_rate, betas=(0.9, 0.999), eps=1e-8,
                                  weight_decay=WEIGHT_DECAY)
    schedule = get_cosine_schedule_with_warmup(optimizer, arguments.warmup_steps, arguments.steps)

    def evaluate_all(step: int) -> dict:
        model.eval()
        begin = time.monotonic()
        result = {"step": step, "val": evaluate_lists(kind, val_units, len(val_cases), w0, m0, arguments.micro_tokens, device),
                  "heldout": evaluate_bpc(kind, chunks, device)}
        result["eval_seconds"] = round(time.monotonic() - begin, 1)
        model.train()
        return result

    out = arguments.out
    out.mkdir(parents=True, exist_ok=True)
    checkpoint_path, stop_request = out / "checkpoint.pt", out / "STOP"
    rng = random.Random(arguments.seed)
    order = list(range(len(train_units)))
    key = run_key(arguments)
    if checkpoint_path.exists():
        saved = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
        if saved["run_key"] != key:
            raise SystemExit(f"{checkpoint_path} belongs to another run: {saved['run_key']} against {key}")
        with torch.no_grad():
            named = dict(model.named_parameters())
            if set(saved["trainable"]) != {name for name, p in named.items() if p.requires_grad}:
                raise SystemExit(f"{checkpoint_path} holds other trainable weights")
            for name, value in saved["trainable"].items():
                named[name].copy_(value.to(device))
        optimizer.load_state_dict(saved["optimizer"])
        schedule.load_state_dict(saved["schedule"])
        rng.setstate(saved["rng"])
        lm_rng.setstate(saved["lm_rng"])
        torch.set_rng_state(saved["torch_rng"])
        torch.cuda.set_rng_state_all(saved["cuda_rng"])
        order, position, step, first = saved["order"], saved["position"], saved["step"], json.loads(saved["first"])
        counters = dict(saved["counters"])
        resumed_from = list(saved["resumed_from"]) + [step]
        log = (out / "train-log.jsonl").open("a", encoding="utf-8")
        print(f"{now()} resumed at step {step}", flush=True)
    else:
        (out / "arguments.json").write_text(json.dumps({**key, "micro_tokens": arguments.micro_tokens,
                                                        "memory_gb": arguments.memory_gb}, indent=1) + "\n", encoding="utf-8")
        log = (out / "train-log.jsonl").open("w", encoding="utf-8")
        first = evaluate_all(0)
        first["bench_bpc"] = bench_bpc_value
        log.write(json.dumps(first) + "\n")
        log.flush()
        print(f"{now()} step 0 {json.dumps(first)}", flush=True)
        step, position, resumed_from = 0, len(order), []
        counters = {"train_seconds": 0.0, "real_ids": 0, "padded_ids": 0, "lm_windows": 0, "lists": 0}
        if arguments.keep_best:
            keep_best(kind, out, first)
    last = first
    peak_used = used_before
    window = {"rerank": 0.0, "rerank_lists": 0, "lm": 0.0, "lm_ids": 0, "steps": 0, "seconds": 0.0}
    model.train()
    while step < arguments.steps:
        step_begin = time.monotonic()
        units = []
        for _ in range(arguments.lists_per_step):
            if position >= len(order):
                rng.shuffle(order)
                position = 0
            units.append(train_units[order[position]])
            position += 1
        lm_units = [text.sample() for _ in range(arguments.lm_windows_per_step)]
        lm_ids = sum(unit["counts"][0] for unit in lm_units)
        optimizer.zero_grad(set_to_none=True)
        rerank_sum, lm_sum = 0.0, 0.0
        for batch in micro_batches(units + lm_units, arguments.micro_tokens):
            with torch.autocast("cuda", dtype=torch.bfloat16):
                logprobs, real, padded = row_logprobs(kind, batch, device)
            lists = [unit for unit in batch if "lm" not in unit]
            windows = [unit for unit in batch if "lm" in unit]
            # row_logprobs keeps the unit order of the batch; split it into list rows and window rows.
            list_values, window_values, place = [], [], 0
            for unit in batch:
                count = len(unit["rows"])
                (window_values if "lm" in unit else list_values).append(logprobs[place:place + count])
                place += count
            loss = logprobs.new_zeros(())
            if lists:
                table, targets = list_table(lists, torch.cat(list_values), w0, device)
                rerank = F.cross_entropy(table, targets, reduction="sum")
                loss = loss + rerank / arguments.lists_per_step
                rerank_sum += float(rerank.detach())
            if windows:
                lm = -torch.cat(window_values).sum()
                loss = loss + arguments.lm_weight * lm / lm_ids
                lm_sum += float(lm.detach())
            loss.backward()
            counters["real_ids"] += real
            counters["padded_ids"] += padded
        norm = torch.nn.utils.clip_grad_norm_(parameters, GRADIENT_CLIP)
        optimizer.step()
        schedule.step()
        torch.cuda.synchronize()
        step += 1
        seconds = time.monotonic() - step_begin
        counters["train_seconds"] += seconds
        counters["lists"] += len(units)
        counters["lm_windows"] += len(lm_units)
        window["rerank"] += rerank_sum
        window["rerank_lists"] += len(units)
        window["lm"] += lm_sum
        window["lm_ids"] += lm_ids
        window["steps"] += 1
        window["seconds"] += seconds
        if step % arguments.log_every == 0 or step == arguments.steps:
            peak_used = max(peak_used, gpu_memory_used_mib())
            line = {"step": step, "lr": schedule.get_last_lr()[0], "grad_norm": float(norm),
                    "rerank_loss": window["rerank"] / window["rerank_lists"] if window["rerank_lists"] else None,
                    "lm_loss": window["lm"] / window["lm_ids"] if window["lm_ids"] else None,
                    "seconds_per_step": window["seconds"] / window["steps"]}
            log.write(json.dumps(line) + "\n")
            log.flush()
            print(f"{now()} {json.dumps(line)}", flush=True)
            window = {k: 0 if isinstance(v, int) else 0.0 for k, v in window.items()}
        if step % arguments.eval_every == 0 or step == arguments.steps:
            last = evaluate_all(step)
            log.write(json.dumps(last) + "\n")
            log.flush()
            print(f"{now()} evaluate {json.dumps(last)}", flush=True)
            if arguments.keep_best:
                keep_best(kind, out, last)
        if step % arguments.checkpoint_every == 0 and step < arguments.steps:
            temporary = out / "checkpoint.tmp"
            torch.save({"trainable": {n: p.detach().to("cpu", copy=True) for n, p in model.named_parameters() if p.requires_grad},
                        "optimizer": optimizer.state_dict(), "schedule": schedule.state_dict(),
                        "rng": rng.getstate(), "lm_rng": lm_rng.getstate(), "torch_rng": torch.get_rng_state(),
                        "cuda_rng": torch.cuda.get_rng_state_all(), "order": order, "position": position,
                        "step": step, "first": json.dumps(first), "counters": counters,
                        "resumed_from": resumed_from, "run_key": key}, temporary)
            os.replace(temporary, checkpoint_path)
            print(f"{now()} checkpoint at step {step}", flush=True)
            if stop_request.exists():
                stop_request.unlink()
                log.close()
                print(f"{now()} stopped at the checkpoint of step {step}", flush=True)
                raise SystemExit(3)
    log.close()

    folder = out / ("hf" if MODEL_KINDS[arguments.model] == "gpt2" else "vimeml")
    kind.save(folder)
    train_seconds = counters["train_seconds"]
    result = {
        "model": arguments.model, "method": arguments.method, "arguments": key,
        "micro_tokens": arguments.micro_tokens, "memory_gb": arguments.memory_gb,
        "lora": LORA if arguments.method == "lora" else None, "weight_decay": WEIGHT_DECAY, "gradient_clip": GRADIENT_CLIP,
        "w0": w0, "m0": m0, "start_token_id": spec["start_token_id"],
        "train_lists": len(train_cases), "train_lists_with_intended": len(train_units),
        "val_lists": len(val_cases), "val_lists_with_intended": len(val_units),
        "times_each_train_list_is_seen": round(counters["lists"] / len(train_units), 3) if train_units else 0,
        "trained_weights": trained, "all_weights": every, "steps": step, "resumed_from_steps": resumed_from,
        "eval_first": first, "eval_last": last, "output": str(folder),
        "best_step": (json.loads((out / "best" / "best.json").read_text(encoding="utf-8"))["step"]
                      if arguments.keep_best else None),
        "prepare_seconds": round(encode_seconds, 1), "train_seconds": round(train_seconds, 1),
        "seconds_per_step": train_seconds / step,
        "real_ids_per_second": counters["real_ids"] / train_seconds,
        "padded_ids_per_second": counters["padded_ids"] / train_seconds,
        "lists_per_second": counters["lists"] / train_seconds,
        "torch_peak_allocated_mib": round(torch.cuda.max_memory_allocated(device) / 2**20),
        "torch_peak_reserved_mib": round(torch.cuda.max_memory_reserved(device) / 2**20),
        "gpu_used_before_mib": used_before, "gpu_used_peak_mib": peak_used,
        "gpu_used_by_run_peak_mib": peak_used - used_before,
        "torch": torch.__version__, "gpu": torch.cuda.get_device_name(0),
    }
    (out / "train-result.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    checkpoint_path.unlink(missing_ok=True)
    print(f"{now()} done: {json.dumps({k: v for k, v in result.items() if k not in ('eval_first', 'eval_last')})}", flush=True)


if __name__ == "__main__":
    main()
