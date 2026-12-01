"""Types whole sentences with the word "ai" in them and reports the text the keyboard shows.

The script types every character of each sentence of SENTENCES through the Linux copy of the
keyboard rules (scripts/lm-rerank/rerank.py), with the engine alone and with the language model.
A sentence is right when the shown text holds "ai" or "AI" at the place of each typed "ai".

Usage, from the repository root, on Linux:
    python3 scripts/ai-word-check/check_ai_sentences.py --shim SHIM.so --lm LM_SCORE --model MODEL.gguf
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "lm-rerank"))
sys.path.insert(0, str(ROOT / "scripts" / "a-slip-check"))
import rerank  # noqa: E402
from check_a_slips import KEYBOARD_RULE  # noqa: E402

# Typed sentences, most in lower case as a person types them without capitals.
SENTENCES = [
    "ai is everywhere now", "i use ai every day", "the ai said no", "we need better ai tools",
    "is this ai", "ai", "generative ai is hard", "how does ai work", "ask the ai", "an ai model",
    "open ai released a new model", "ai and ml", "i love ai", "ai safety matters",
    "the world of ai", "with ai we can do more", "can ai write code", "talk to ai",
    "my ai assistant", "use ai for this", "what is ai", "ai agents are useful", "build an ai app",
    "the api and the ai", "ai will help", "about ai", "thanks ai", "ai ai ai",
    "please make sure you don't auto correct ai into api or something else",
    "i can't believe in the world of ai i can't type it freely",
    "in the world of ai", "the world of ai i can't type", "i built it with ai", "call the ai",
    "the ai api", "an ai api", "using ai", "ai tools", "ai is", "ai can", "the ai is good",
    "i asked ai", "ai helps me code", "local ai", "ai for good", "the new ai",
    "the world of ai.", "is it ai?", "ai, ml and data", "i like ai!", "the world of AI",
    "AI is here", "use AI", "about AI.", "AI, ML", "the ai,", "of ai. it is", "with ai; then",
    "use the ai", "an ai", "the new ai", "send it to the ai", "write code with ai", "call the ai",
    "the ai", "this is an ai", "the openai ai", "rest ai", "how does ai",
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--shim", type=Path, required=True)
    parser.add_argument("--lm", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    arguments = parser.parse_args()

    engine = rerank.Engine(arguments.shim, rerank.LEXICON, rerank.SUPPLEMENT)
    capitals = rerank.PreferredCapitals(rerank.CAPITALS_TABLE)
    model = rerank.LanguageModel(arguments.lm, arguments.model, 4, False, "typed")
    with_model = rerank.setting_chooser(KEYBOARD_RULE, model)
    wrong_alone = 0
    wrong_model = 0
    for sentence in SENTENCES:
        case = {"context": "", "typed": sentence}
        alone = rerank.type_case(case, engine, rerank.engine_choice, capitals, keep_capitals=True).strip()
        shown = rerank.type_case(case, engine, with_model, capitals, keep_capitals=True).strip()
        alone_right = alone.lower() == sentence.lower()
        shown_right = shown.lower() == sentence.lower()
        wrong_alone += not alone_right
        wrong_model += not shown_right
        mark = "ok   " if shown_right and alone_right else "WRONG"
        print(f"{mark} typed: {sentence!r}  engine alone: {alone!r}  with model: {shown!r}")
    model.close()
    print(f"{len(SENTENCES)} sentences, {wrong_alone} wrong with the engine alone, {wrong_model} wrong with the model")


if __name__ == "__main__":
    main()
