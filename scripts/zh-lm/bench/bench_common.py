"""Shared parts of the benchmark scripts: paths, the model folder, the tokenizer adapters and
the zh_score process.

A model folder build/zh-lm/models/NAME/ holds model.Q4_K_M.gguf and spec.json (see
prepare_model.py). spec.json gives tokenizer_mode:
    "text"  zh_score cuts the text into tokens itself and adds its own start token; spec.json
            gives that start token as start_token_id, and the driver checks it against the
            "ready" line of zh_score.
    "ids"   the driver cuts the context and each candidate into ids SEPARATELY with the adapter
            named by spec "tokenizer", puts start_token_id first, keeps the last 128 context ids,
            and runs zh_score in its "ids" mode. Adapters:
              "hf:DIR"              transformers AutoTokenizer from DIR, local files only, no
                                    model code; encode(text, add_special_tokens=False)
              "bert-chars:VOCAB"    one id per character from a BERT vocab.txt (line number = id);
                                    whitespace is dropped; a character outside the vocabulary
                                    takes the id of [UNK], as the BERT tokenizer does
              "spm:MODEL"           a SentencePiece .model file (sentencepiece package),
                                    encode(text) with no BOS or EOS
A spec with "runtime": "pytorch" has no GGUF; vimeml/vimeml_score.py writes its scores.
"""
import json
import subprocess
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BENCH = ROOT / "build" / "zh-lm" / "bench"
LISTS = BENCH / "lists"
MODELS = ROOT / "build" / "zh-lm" / "models"
ZH_SCORE = ROOT / "build" / "zh-lm" / "tools" / "zh_score"
PIN = ["taskset", "-c", "0-15", "nice", "-n", "10"]
MAX_CONTEXT_IDS = 128
MAX_CANDIDATE_IDS = 128
SETS = ["zh-context.dev", "zh-context.test", "tatoeba.dev", "tatoeba.test"]


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def read_list(set_name: str) -> list[dict]:
    if set_name not in SETS:
        raise SystemExit(f"unknown set {set_name}; the sets are {', '.join(SETS)}")
    return read_jsonl(LISTS / f"{set_name}.jsonl")


def load_spec(name: str) -> dict:
    folder = MODELS / name
    spec = json.loads((folder / "spec.json").read_text(encoding="utf-8"))
    for key in ("hf_repo", "revision", "params", "tokenizer_mode", "start_token_id", "tokenizer", "license", "notes"):
        if key not in spec:
            raise SystemExit(f"{folder / 'spec.json'} has no {key}")
    if spec["tokenizer_mode"] not in ("text", "ids"):
        raise SystemExit(f"tokenizer_mode must be text or ids in {folder / 'spec.json'}")
    if spec["tokenizer_mode"] == "ids" and (spec["tokenizer"] is None or spec["start_token_id"] is None):
        raise SystemExit("ids mode needs a tokenizer adapter and a start_token_id")
    if spec.get("runtime") == "pytorch":
        # No GGUF: the model runs in its own PyTorch module (vimeml/vimeml_score.py writes its scores).
        spec["gguf"] = None
        return spec
    spec["gguf"] = str(folder / "model.Q4_K_M.gguf")
    if not Path(spec["gguf"]).is_file():
        raise SystemExit(f"{spec['gguf']} does not exist")
    return spec


class Adapter:
    """Cuts text into ids for ids mode."""

    def __init__(self, description: str):
        kind, _, path = description.partition(":")
        if kind == "hf":
            from transformers import AutoTokenizer
            self.tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True, trust_remote_code=False)
            self.encode = lambda text: self.tokenizer.encode(text, add_special_tokens=False)
        elif kind == "bert-chars":
            with open(path, encoding="utf-8") as file:
                vocabulary = {line.rstrip("\n"): index for index, line in enumerate(file)}
            if "[UNK]" not in vocabulary:
                raise SystemExit(f"{path} has no [UNK]")
            unknown = vocabulary["[UNK]"]
            self.encode = lambda text: [vocabulary.get(char, unknown) for char in text if not char.isspace()]
        elif kind == "spm":
            import sentencepiece
            self.processor = sentencepiece.SentencePieceProcessor(model_file=path)
            self.encode = lambda text: self.processor.encode(text, out_type=int)
        else:
            raise SystemExit(f"unknown tokenizer adapter {description!r}")


def check_field(text: str, where: str) -> None:
    if "\t" in text or "\n" in text or "\r" in text:
        raise SystemExit(f"{where} holds a tab or a line break: {text!r}")


class Request:
    """Makes the zh_score input line of one (context, candidates) request for a model."""

    def __init__(self, spec: dict):
        self.spec = spec
        self.adapter = Adapter(spec["tokenizer"]) if spec["tokenizer_mode"] == "ids" else None

    def line(self, context: str, candidates: list[str]) -> str:
        check_field(context, "a context")
        for candidate in candidates:
            check_field(candidate, "a candidate")
            if candidate == "":
                raise SystemExit("a candidate is empty")
        if self.adapter is None:
            return "\t".join([context, *candidates])
        context_ids = [self.spec["start_token_id"], *self.adapter.encode(context)[-MAX_CONTEXT_IDS:]]
        fields = [" ".join(map(str, context_ids))]
        for candidate in candidates:
            ids = self.adapter.encode(candidate)
            if not 1 <= len(ids) <= MAX_CANDIDATE_IDS:
                raise SystemExit(f"the candidate {candidate!r} gives {len(ids)} ids")
            fields.append(" ".join(map(str, ids)))
        return "\t".join(fields)

    def mode_arguments(self) -> list[str]:
        return ["ids"] if self.adapter is not None else []


class ZhScore:
    """A running zh_score process. A writer thread feeds the requests, and the caller reads the
    answers in order with answers()."""

    def __init__(self, gguf: str, threads: int, mode: list[str], error_log: Path, pin: list[str] = PIN):
        self.error_file = open(error_log, "w", encoding="utf-8")
        self.process = subprocess.Popen([*pin, str(ZH_SCORE), gguf, str(threads), *mode], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=self.error_file, encoding="utf-8",
                                        bufsize=1)
        ready = self.process.stdout.readline()
        if not ready.startswith("ready "):
            raise SystemExit(f"zh_score did not start: {ready!r}; see {error_log}")
        self.ready = dict(part.split("=", 1) for part in ready.split()[1:])

    def run(self, lines: list[str]):
        def feed():
            for line in lines:
                self.process.stdin.write(line + "\n")
            self.process.stdin.close()

        writer = threading.Thread(target=feed, daemon=True)
        writer.start()
        for _ in lines:
            answer = self.process.stdout.readline()
            if answer == "":
                raise SystemExit(f"zh_score stopped early; see {self.error_file.name}")
            yield answer.rstrip("\n")
        writer.join()
        if self.process.wait() != 0:
            raise SystemExit(f"zh_score exited with {self.process.returncode}; see {self.error_file.name}")
        self.error_file.close()


def parse_answer(answer: str, count: int) -> tuple[list[float], list[int]]:
    parts = answer.split("\t")
    if len(parts) != count:
        raise SystemExit(f"zh_score answered {len(parts)} values for {count} candidates: {answer!r}")
    values = [part.split(" ") for part in parts]
    return [float(value) for value, _ in values], [int(tokens) for _, tokens in values]
