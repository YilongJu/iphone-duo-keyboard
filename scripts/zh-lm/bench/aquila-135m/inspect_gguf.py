"""Prints the tokenizer keys, special token types and the large tensors of build/zh-lm/models/aquila-135m/model.Q4_K_M.gguf."""
from pathlib import Path

import gguf

ROOT = Path(__file__).resolve().parents[4]
reader = gguf.GGUFReader(ROOT / "build" / "zh-lm" / "models" / "aquila-135m" / "model.Q4_K_M.gguf")


def value(key):
    field = reader.fields[key]
    if len(field.data) == 1:
        part = field.parts[field.data[0]]
        return bytes(part).decode("utf-8") if field.types[0] == gguf.GGUFValueType.STRING else part.tolist()
    return len(field.data)


for key in ["general.architecture", "tokenizer.ggml.model", "tokenizer.ggml.pre", "tokenizer.ggml.bos_token_id",
            "tokenizer.ggml.eos_token_id", "tokenizer.ggml.tokens", "tokenizer.ggml.merges", "llama.vocab_size",
            "llama.block_count", "llama.embedding_length"]:
    print(key, value(key) if key in reader.fields else "MISSING")
tokens = reader.fields["tokenizer.ggml.tokens"]
types = reader.fields["tokenizer.ggml.token_type"]
for index in [0, 2, 151642, 151643, 151644, 151645, 151646, 151849, 151850]:
    text = bytes(tokens.parts[tokens.data[index]]).decode("utf-8")
    print(index, repr(text), "type", int(types.parts[types.data[index]][0]))
counts = {}
for index in range(len(types.data)):
    kind = int(types.parts[types.data[index]][0])
    counts[kind] = counts.get(kind, 0) + 1
print("token type counts (1 normal, 3 control, 5 unused)", counts)
names = [tensor.name for tensor in reader.tensors]
print("output.weight present:", "output.weight" in names, "; tensors", len(names))
for tensor in reader.tensors:
    if tensor.name in ("token_embd.weight", "output.weight"):
        print(tensor.name, tensor.tensor_type.name, int(tensor.n_bytes))
print("all tensor bytes", sum(int(tensor.n_bytes) for tensor in reader.tensors))
