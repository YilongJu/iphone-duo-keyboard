"""Makes the per-model converter build/zh-lm/convert/patched-gpt2-zh-21k/convert_hf_to_gguf.py.

aihijo/gpt2-zh-21k is a GPT-2 (GPT2LMHeadModel) with a BERT WordPiece vocabulary (vocab.txt,
21,128 entries). The b4846 converter sends every GPT2LMHeadModel to _set_vocab_gpt2, which needs
BPE merges and stops on the unknown pre-tokenizer hash of this tokenizer. The patch gives
GPT2Model a set_vocab that writes the vocabulary the way BertModel.set_vocab does (tokenizer
model "bert", phantom-space tokens) and sets the pre-tokenizer name to "default" instead of
checking the hash. The benchmark runs this model in zh_score's ids mode, so the GGUF tokenizer
only has to load; it never cuts text.

The source build/zh-lm/convert/convert_hf_to_gguf.py stays unchanged. The patched copy has no
gguf-py folder beside it, so it imports the editable gguf 0.16.0 of the converter venv, which is
build/zh-lm/convert/gguf-py.

Usage (WSL, converter venv): python patch_converter_gpt2_zh_21k.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "build" / "zh-lm" / "convert" / "convert_hf_to_gguf.py"
TARGET = ROOT / "build" / "zh-lm" / "convert" / "patched-gpt2-zh-21k" / "convert_hf_to_gguf.py"

ANCHOR = """class GPT2Model(Model):
    model_arch = gguf.MODEL_ARCH.GPT2
"""

METHOD = '''
    def set_vocab(self):
        # Patch for aihijo/gpt2-zh-21k: BERT WordPiece vocabulary, as in BertModel.set_vocab.
        # The pre-tokenizer hash of this tokenizer is unknown to b4846; name it "default".
        self.get_vocab_base_pre = lambda tokenizer: "default"
        tokens, toktypes, tokpre = self.get_vocab_base()

        def phantom(tok):
            if tok.startswith("[") and tok.endswith("]"):
                return tok
            if tok.startswith("##"):
                return tok[2:]
            return "\\u2581" + tok
        tokens = list(map(phantom, tokens))

        self.gguf_writer.add_tokenizer_model("bert")
        self.gguf_writer.add_tokenizer_pre(tokpre)
        self.gguf_writer.add_token_list(tokens)
        self.gguf_writer.add_token_types(toktypes)

        special_vocab = gguf.SpecialVocab(self.dir_model, n_vocab=len(tokens))
        special_vocab.add_to_gguf(self.gguf_writer)
'''


def main():
    text = SOURCE.read_text(encoding="utf-8")
    if text.count(ANCHOR) != 1:
        raise SystemExit(f"the GPT2Model anchor occurs {text.count(ANCHOR)} times in {SOURCE}")
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(text.replace(ANCHOR, ANCHOR + METHOD), encoding="utf-8", newline="\n")
    print(f"wrote {TARGET}")


if __name__ == "__main__":
    main()
