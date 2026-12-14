"""Turns the typing-evaluation cases into the tab-separated inputs of duo_cli and invariance_dump.

Usage: python3 make_inputs.py CASES_DIR OUT_DIR

Writes:
  pinyin.tsv   id <TAB> typed letters             (from pinyin.dev.jsonl)
  english.tsv  id <TAB> previous word <TAB> typed (from english.dev.jsonl; the previous word is
                                                    the last word of the case's context)
  predict.tsv  id <TAB> previous word <TAB> first letters of the intended word (0 to 3 letters)
"""
import json
import pathlib
import sys


def main() -> None:
    cases = pathlib.Path(sys.argv[1])
    out = pathlib.Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "pinyin.tsv", "w", encoding="utf-8", newline="\n") as pinyin:
        for line in open(cases / "pinyin.dev.jsonl", encoding="utf-8"):
            case = json.loads(line)
            pinyin.write(f"{case['id']}\t{case['typed']}\n")
    with open(out / "english.tsv", "w", encoding="utf-8", newline="\n") as english, \
            open(out / "predict.tsv", "w", encoding="utf-8", newline="\n") as predict:
        for number, line in enumerate(open(cases / "english.dev.jsonl", encoding="utf-8")):
            case = json.loads(line)
            words = case["context"].split()
            previous = words[-1] if words else ""
            english.write(f"{case['id']}\t{previous}\t{case['typed']}\n")
            intended = case["intended"].split()
            first = intended[0] if intended else ""
            letters = "".join(c for c in first[: number % 4] if "a" <= c <= "z" or c == "'")
            predict.write(f"{case['id']}\t{previous}\t{letters}\n")


if __name__ == "__main__":
    main()
