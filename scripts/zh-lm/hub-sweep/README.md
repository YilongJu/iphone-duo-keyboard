# Hub sweep for small Chinese language models

These scripts read Hugging Face Hub metadata, `config.json` files and tokenizer files. They download no model weights.

Run every script from a directory outside this folder, with `uv run --no-project python -I`.

| Step | Script | Input | Output in `outputs/` |
| --- | --- | --- | --- |
| 1 | `discover.py` | Hub search API | `hub_small.json` (5M to 700M parameters) |
| 2 | `analyze.py`, `analyze2.py` | `hub_small.json` | `analyze.txt`, `analyze2.txt` |
| 3 | `fetch.py` | `candidates.json` | `fetch_report.json`, plus config and tokenizer files in a download folder |
| 4 | `configs.py` | download folder | `configs.json` (layers, widths, vocabulary, parameter counts) |
| 5 | `measure_tokenizers.py` (add `--with tokenizers --with sentencepiece`) | download folder, `scripts/typing-evaluation/cases/pinyin.dev.jsonl` | `tokenizers.json` |
| 6 | `pretok_hash.py` (add `--with transformers --with tokenizers --with sentencepiece --with protobuf`) | b4846 `convert_hf_to_gguf.py`, download folder | `pretok_hash.json` |
| 7 | `cards.py` | `candidates.json`, download folder | model card lines about training data (printed) |

`discover.py` also writes `hub_all.json` (16 MB, every model the searches returned). That file is kept outside the repository.

Put each download in its own new folder, outside this folder, because the downloaded files are untrusted data.
