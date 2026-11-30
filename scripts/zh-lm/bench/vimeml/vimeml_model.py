"""Our own PyTorch module for Voltline/vimeml-tiny-zh-v1, and the zh_score scoring rule on top of it.

No code from the model repository runs. The module is written from inference/config.json, the
architecture text of the model card and the state-dict names of inference/weights.pt:
    token_embedding.weight [12288, 384]; position_embedding.weight [128, 384] (learned positions)
    blocks.N.attention_norm.weight, blocks.N.attention.qkv.weight [1152, 384] (q, k, v stacked),
    blocks.N.attention.projection.weight, blocks.N.ffn_norm.weight,
    blocks.N.ffn.gate/up.weight [960, 384], blocks.N.ffn.down.weight [384, 960], N = 0..8
    final_norm.weight; the output head is token_embedding.weight (tied, stored once)
Pre-norm blocks: h += proj(causal_attention(qkv(rms(h)))); h += down(silu(gate(rms(h))) * up(rms(h))).
RMSNorm eps 1e-5, 6 heads of 64, no biases, dropout 0.

Scoring rule (the rule of zh_score, with one change forced by the model). The context and each
candidate are cut into ids SEPARATELY with the SentencePiece tokenizer of the model. The model reads
start id + context ids + candidate ids, and the score of a candidate is the sum of the natural-log
softmax over the candidate ids. zh_score keeps the last 128 context ids; this model has 128 learned
positions in all, so the script keeps the last 128 - L context ids, where L is the id count of the
longest candidate of the request. Every candidate of one request therefore sees the same context.
"""
import hashlib
import json
import math
import sys
from pathlib import Path

import torch
from torch import nn
from torch.nn import functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench_common import MODELS  # noqa: E402

POSITIONS = 128
EXPECTED_PARAMS = 20_036_736


def pin_process() -> None:
    """Windows: keep this process on cores 0-15 at below-normal priority (the machine rule)."""
    import ctypes
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    kernel.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    handle = kernel.GetCurrentProcess()
    if not kernel.SetProcessAffinityMask(handle, 0xFFFF):
        raise SystemExit("SetProcessAffinityMask failed")
    if not kernel.SetPriorityClass(handle, 0x4000):  # BELOW_NORMAL_PRIORITY_CLASS
        raise SystemExit("SetPriorityClass failed")


def windows_path(path: str) -> str:
    """spec.json holds WSL paths (/mnt/c/...); these scripts run in Windows Python."""
    if path.startswith("/mnt/") and len(path) > 6 and path[6] == "/":
        return path[5].upper() + ":\\" + path[7:].replace("/", "\\")
    return path


class RMSNorm(nn.Module):
    def __init__(self, width: int, eps: float):
        super().__init__()
        self.weight = nn.Parameter(torch.ones(width))
        self.eps = eps

    def forward(self, hidden):
        value = hidden.float()
        value = value * torch.rsqrt(value.pow(2).mean(-1, keepdim=True) + self.eps)
        return value.to(hidden.dtype) * self.weight


class Attention(nn.Module):
    def __init__(self, width: int, heads: int):
        super().__init__()
        self.heads = heads
        self.qkv = nn.Linear(width, 3 * width, bias=False)
        self.projection = nn.Linear(width, width, bias=False)
        self.manual = False

    def forward(self, hidden):
        batch, length, width = hidden.shape
        qkv = self.qkv(hidden).view(batch, length, 3, self.heads, width // self.heads)
        query, key, value = qkv.permute(2, 0, 3, 1, 4).unbind(0)
        if self.manual:
            scores = query @ key.transpose(-2, -1) / math.sqrt(width // self.heads)
            causal = torch.ones(length, length, dtype=torch.bool, device=hidden.device).tril()
            attended = torch.softmax(scores.masked_fill(~causal, -torch.inf), dim=-1) @ value
        else:
            attended = F.scaled_dot_product_attention(query, key, value, is_causal=True)
        return self.projection(attended.transpose(1, 2).reshape(batch, length, width))


class FeedForward(nn.Module):
    def __init__(self, width: int, inner: int):
        super().__init__()
        self.gate = nn.Linear(width, inner, bias=False)
        self.up = nn.Linear(width, inner, bias=False)
        self.down = nn.Linear(inner, width, bias=False)

    def forward(self, hidden):
        return self.down(F.silu(self.gate(hidden)) * self.up(hidden))


class Block(nn.Module):
    def __init__(self, config: dict):
        super().__init__()
        self.attention_norm = RMSNorm(config["d_model"], config["norm_eps"])
        self.attention = Attention(config["d_model"], config["n_heads"])
        self.ffn_norm = RMSNorm(config["d_model"], config["norm_eps"])
        self.ffn = FeedForward(config["d_model"], config["d_ff"])

    def forward(self, hidden):
        hidden = hidden + self.attention(self.attention_norm(hidden))
        return hidden + self.ffn(self.ffn_norm(hidden))


class TinyGPT(nn.Module):
    def __init__(self, config: dict):
        super().__init__()
        expected = {"norm": "rmsnorm", "activation": "swiglu", "bias": False, "tie_embeddings": True,
                    "position_embedding": "learned", "dropout": 0.0, "context_length": POSITIONS}
        for key, value in expected.items():
            if config.get(key) != value:
                raise SystemExit(f"config {key} is {config.get(key)!r}; this module is written for {value!r}")
        self.config = config
        self.token_embedding = nn.Embedding(config["vocab_size"], config["d_model"])
        self.position_embedding = nn.Embedding(config["context_length"], config["d_model"])
        self.blocks = nn.ModuleList(Block(config) for _ in range(config["n_layers"]))
        self.final_norm = RMSNorm(config["d_model"], config["norm_eps"])

    def set_manual_attention(self, manual: bool) -> None:
        for block in self.blocks:
            block.attention.manual = manual

    def forward(self, input_ids):
        if input_ids.ndim != 2 or not 1 <= input_ids.shape[1] <= POSITIONS:
            raise ValueError(f"input shape {tuple(input_ids.shape)} is outside [batch, 1..{POSITIONS}]")
        positions = torch.arange(input_ids.shape[1], device=input_ids.device)
        hidden = self.token_embedding(input_ids) + self.position_embedding(positions)
        for block in self.blocks:
            hidden = block(hidden)
        return self.final_norm(hidden) @ self.token_embedding.weight.T


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_spec_pytorch(name: str) -> dict:
    spec = json.loads((MODELS / name / "spec.json").read_text(encoding="utf-8"))
    if spec.get("runtime") != "pytorch":
        raise SystemExit(f"{name} is not a PyTorch-runtime model")
    return spec


def load_model(inference_dir: Path, weights_sha256: str | None = None) -> TinyGPT:
    config = json.loads((inference_dir / "config.json").read_text(encoding="utf-8"))
    model = TinyGPT(config)
    path = inference_dir / "weights.pt"
    if weights_sha256 is not None and sha256(path) != weights_sha256:
        raise SystemExit(f"{path} does not have the sha256 {weights_sha256}")
    state = torch.load(path, map_location="cpu", weights_only=True)
    ours = set(model.state_dict())
    if set(state) != ours:
        raise SystemExit(f"state-dict names differ: missing {sorted(ours - set(state))}, extra {sorted(set(state) - ours)}")
    model.load_state_dict(state, strict=True)
    params = sum(p.numel() for p in model.parameters())
    if params != EXPECTED_PARAMS:
        raise SystemExit(f"{params} weights, the manifest says {EXPECTED_PARAMS}")
    return model.eval()


class Tokenizer:
    """The SentencePiece model of the release (plain .model file; sentencepiece package, no model code)."""

    def __init__(self, path: Path):
        import sentencepiece as spm
        self.processor = spm.SentencePieceProcessor(model_file=str(path))

    def encode(self, text: str) -> list[int]:
        return self.processor.encode(text, out_type=int)


def build_rows(context_ids: list[int], candidate_ids: list[list[int]], start: int) -> tuple[list[list[int]], int]:
    """The id sequence of every candidate (start + kept context + candidate) and the kept context length."""
    longest = max(len(ids) for ids in candidate_ids)
    if not 1 <= min(len(ids) for ids in candidate_ids) or longest > POSITIONS:
        raise SystemExit(f"a candidate gives {longest} ids; the model has {POSITIONS} positions")
    keep = min(len(context_ids), POSITIONS - longest)
    kept = context_ids[len(context_ids) - keep:]
    return [[start, *kept, *ids] for ids in candidate_ids], keep


@torch.inference_mode()
def score_rows(model: TinyGPT, rows: list[tuple[list[int], int]], device: str, tokens_per_batch: int = 8192) -> list[float]:
    """rows: (sequence, candidate id count). The sequence is fed without its last id; the score is the
    sum of log-softmax over the last `count` targets. Rows are right-padded with id 0; causal
    attention keeps the padding out of every real position."""
    order = sorted(range(len(rows)), key=lambda index: len(rows[index][0]))
    out = [0.0] * len(rows)
    index = 0
    while index < len(order):
        size = 1
        while (index + size < len(order)
               and (size + 1) * (len(rows[order[index + size]][0]) - 1) <= tokens_per_batch):
            size += 1
        batch = [order[place] for place in range(index, index + size)]
        width = max(len(rows[row][0]) for row in batch) - 1
        inputs = torch.zeros((size, width), dtype=torch.long)
        targets = torch.zeros((size, width), dtype=torch.long)
        mask = torch.zeros((size, width), dtype=torch.bool)
        for place, row in enumerate(batch):
            sequence, count = rows[row]
            length = len(sequence) - 1
            inputs[place, :length] = torch.tensor(sequence[:-1])
            targets[place, :length] = torch.tensor(sequence[1:])
            mask[place, length - count:length] = True
        logits = model(inputs.to(device)).float()
        values = logits.log_softmax(-1).gather(-1, targets.to(device).unsqueeze(-1)).squeeze(-1)
        sums = (values * mask.to(device)).sum(-1).double().cpu()
        for place, row in enumerate(batch):
            out[row] = float(sums[place])
        index += size
    for value in out:
        if not math.isfinite(value):
            raise SystemExit(f"a non-finite score: {value}")
    return out


def score_requests(model, tokenizer, requests: list[tuple[str, list[str]]], start: int, device: str):
    """Scores (context, candidates) requests. Returns per request (logprobs, candidate id counts, kept
    context ids, all context ids)."""
    rows, owners, info = [], [], []
    for number, (context, candidates) in enumerate(requests):
        context_ids = tokenizer.encode(context)
        candidate_ids = [tokenizer.encode(candidate) for candidate in candidates]
        sequences, keep = build_rows(context_ids, candidate_ids, start)
        for sequence, ids in zip(sequences, candidate_ids):
            rows.append((sequence, len(ids)))
            owners.append(number)
        info.append(([len(ids) for ids in candidate_ids], keep, len(context_ids)))
    values = score_rows(model, rows, device)
    logprobs = [[] for _ in requests]
    for owner, value in zip(owners, values):
        logprobs[owner].append(value)
    return [(logprobs[number], *info[number]) for number in range(len(requests))]
