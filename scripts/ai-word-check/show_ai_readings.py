"""Prints the engine's readings of the typed word "ai" after a text, with the engine score, the
model score and the combined score of the keyboard's rule. It prints the reading the rule picks
from all the readings, and the reading it picks after the step `keeping_typed_words`.

Usage, from the repository root, on Linux:
    python3 scripts/ai-word-check/show_ai_readings.py --shim SHIM.so --lm LM_SCORE --model MODEL.gguf
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "lm-rerank"))
sys.path.insert(0, str(ROOT / "scripts" / "a-slip-check"))
import rerank  # noqa: E402
from check_a_slips import KEYBOARD_RULE  # noqa: E402

# Texts before the typed word "ai".
TEXTS = ["", "the", "I can't believe in the world of", "use the", "call the", "an", "with", "how does",
         "the new", "REST", "the OpenAI", "an OpenAI", "send it to the", "write code with", "this is an"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--shim", type=Path, required=True)
    parser.add_argument("--lm", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    arguments = parser.parse_args()

    engine = rerank.Engine(arguments.shim, rerank.LEXICON, rerank.SUPPLEMENT)
    model = rerank.LanguageModel(arguments.lm, arguments.model, 4, False, "typed")
    rule = KEYBOARD_RULE
    for text in TEXTS:
        previous = text.split()[-1].lower() if text else ""
        readings = engine.readings(previous, "ai", True)
        scores = model.reading_scores(text, readings, "ai")
        picked_from_all = rerank.choose(readings, text, rule, model, "ai")
        picked = rerank.choose(rerank.keeping_typed_words(readings, "ai"), text, rule, model, "ai")
        print(f"text before: {text!r}  picked from all readings: {picked_from_all!r}  picked after the step: {picked!r}")
        for reading in readings:
            log_probability, space_after = scores[reading["text"]]
            combined = reading["score"] + rule.weight * (log_probability + (space_after if rule.space_after else 0.0))
            mark = "*" if reading["chosen"] else " "
            print(f"   {mark} {reading['text']:<10} engine {reading['score']:7.2f}  model {log_probability:7.2f}"
                  f"  space {space_after:6.2f}  combined {combined:7.2f}")
    model.close()


if __name__ == "__main__":
    main()
