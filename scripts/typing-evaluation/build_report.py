"""Builds docs/typing-evaluation-report.md from the score summaries in results/.

Usage: python scripts/typing-evaluation/build_report.py --half dev

Inputs:
- results/ENGINE/TASK.HALF.summary.json, written by score.py, for every engine in results/engines.json.
- results/engines.json: one object per engine with `folder`, `label`, `kind` ("ours", "before",
  "open source" or "apple"), `tasks`, `what` and `why`.
- report_text.json: the sentences of the report that a person wrote. The generator puts the
  numbers in, so a number in the report always comes from a summary file.

The build stops when a summary is missing, when an engine folder has no entry in engines.json,
or when the text breaks a style rule: a sentence over 20 words, a long dash, a banned word.
"""

import argparse
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
OUTPUT = HERE.parent.parent / "docs" / "typing-evaluation-report.md"

GROUPS = {
    "english": [("clean", "Clean input kept"), ("letter_slips", "Letter slips repaired"), ("space_slips", "Space slips repaired")],
    "pinyin": [("clean", "Clean input converted"), ("finger_slips", "Finger slips repaired")],
}
KIND_ORDER = ["ours", "before", "apple", "open source"]
BANNED_WORDS = [
    "fail", "fails", "failed", "failure", "succeed", "success", "win", "wins", "lose", "loses", "beat",
    "beats", "best", "worst", "broken", "worthless", "dramatic", "remarkable", "striking", "utilise",
    "utilize", "approximately", "sufficient", "prior to", "methodology", "commence",
]
SENTENCE_LIMIT = 20


def load_engines() -> list[dict]:
    engines = json.loads((RESULTS / "engines.json").read_text(encoding="utf-8"))
    listed = {engine["folder"] for engine in engines}
    on_disk = {path.name for path in RESULTS.iterdir() if path.is_dir()}
    if listed != on_disk:
        raise SystemExit(f"engines.json and results/ differ: only listed {sorted(listed - on_disk)}, only on disk {sorted(on_disk - listed)}")
    return engines


def load_summary(engine: dict, task: str, half: str) -> dict:
    path = RESULTS / engine["folder"] / f"{task}.{half}.summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    if "groups" not in summary:
        raise SystemExit(f"{path} is a summary of the first test set")
    return summary


def share(value: float) -> str:
    return f"{value:.4f}"


def rows_for(task: str, half: str, engines: list[dict]) -> list[dict]:
    """One row per engine of the task, the engine with the highest slip repair first."""
    rows = []
    for engine in engines:
        if task not in engine["tasks"]:
            continue
        groups = load_summary(engine, task, half)["groups"]
        rows.append({"engine": engine, "groups": groups})
    slip_group = GROUPS[task][1][0]
    rows.sort(key=lambda row: -row["groups"][slip_group]["accuracy"])
    return rows


def chart(title: str, rows: list[dict], group: str, axis: str) -> list[str]:
    """A Mermaid bar chart of one group's accuracy, in the order of `rows`."""
    labels = ", ".join(f'"{row["engine"]["label"]}"' for row in rows)
    values = ", ".join(share(row["groups"][group]["accuracy"]) for row in rows)
    return [
        "```mermaid",
        "xychart-beta horizontal",
        f'    title "{title}"',
        f"    x-axis [{labels}]",
        f'    y-axis "{axis}" 0 --> 1',
        f"    bar [{values}]",
        "```",
    ]


def results_table(task: str, rows: list[dict]) -> list[str]:
    header = ["Engine"] + [name for _, name in GROUPS[task]]
    if task == "pinyin":
        header.append("Finger slips repaired when the clean twin is right")
    lines = ["| " + " | ".join(header) + " |", "| --- |" + " ---: |" * (len(header) - 1)]
    for row in rows:
        cells = [row["engine"]["label"]]
        for group, _ in GROUPS[task]:
            data = row["groups"][group]
            cells.append(f'{share(data["accuracy"])} ({data["right"]} of {data["cases"]})')
        if task == "pinyin":
            data = row["groups"]["finger_slips"]
            cells.append(f'{share(data["accuracy_when_twin_right"])} of {data["twin_right_cases"]}')
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def category_table(task: str, half: str, engines: list[dict], folders: list[str]) -> list[str]:
    """Accuracy per case category for the named engines."""
    chosen = [engine for folder in folders for engine in engines if engine["folder"] == folder]
    summaries = [load_summary(engine, task, half)["categories"] for engine in chosen]
    lines = ["| Category | Cases | " + " | ".join(engine["label"] for engine in chosen) + " |",
             "| --- | ---: |" + " ---: |" * len(chosen)]
    for category, data in summaries[0].items():
        cells = [f"`{category}`", str(data["cases"])] + [share(summary[category]["accuracy"]) for summary in summaries]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def fill(text: str, values: dict) -> str:
    """Puts the numbers into a sentence template. A name without a value stops the build."""
    def replace(match: re.Match) -> str:
        name = match.group(1)
        if name not in values:
            raise SystemExit(f"report_text.json uses {{{name}}}, and the generator does not compute it")
        return values[name]
    return re.sub(r"\{([a-z_0-9.]+)\}", replace, text)


def check_style(lines: list[str]) -> None:
    """Stops the build when the prose breaks a writing rule. Tables, code and charts are data."""
    problems = []
    in_block = False
    for number, line in enumerate(lines, start=1):
        if line.startswith("```"):
            in_block = not in_block
            continue
        if in_block or line.startswith("|"):
            continue
        if "—" in line or "&mdash;" in line:
            problems.append(f"line {number}: long dash")
        if line.startswith("#") and re.search(r"[,:?]", line):
            problems.append(f"line {number}: heading with a comma, a colon or a question mark")
        plain = re.sub(r"`[^`]*`", "code", line)
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", plain)
        for word in BANNED_WORDS:
            if re.search(rf"\b{re.escape(word)}\b", plain, flags=re.IGNORECASE):
                problems.append(f"line {number}: banned word '{word}'")
        if re.search(r"\b(has|have|shows?|gives?|holds?|uses?|makes?) no\b", plain, flags=re.IGNORECASE) or re.match(r"\s*(\d+\.\s+|- )?No\b", plain):
            problems.append(f"line {number}: verb + no + noun")
        if line.startswith("#"):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", re.sub(r"^\s*(\d+\.|-)\s+", "", plain)):
            words = [word for word in sentence.split() if re.search(r"\w", word)]
            if len(words) > SENTENCE_LIMIT:
                problems.append(f"line {number}: sentence of {len(words)} words: {sentence[:70]}")
    if problems:
        raise SystemExit("Style check:\n  " + "\n  ".join(problems))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--half", required=True, choices=["dev", "test"])
    arguments = parser.parse_args()
    half = arguments.half

    engines = load_engines()
    engines.sort(key=lambda engine: KIND_ORDER.index(engine["kind"]))
    text = json.loads((HERE / "report_text.json").read_text(encoding="utf-8"))
    english = rows_for("english", half, engines)
    pinyin = rows_for("pinyin", half, engines)

    # Every number that a sentence may use, by name.
    values = {"half": half}
    for task, rows in (("english", english), ("pinyin", pinyin)):
        for row in rows:
            for group, data in row["groups"].items():
                key = f'{task}.{row["engine"]["folder"]}.{group}'
                values[key] = share(data["accuracy"])
                values[key + ".cases"] = f'{data["cases"]:,}'
                if "accuracy_when_twin_right" in data:
                    values[key + ".twin"] = share(data["accuracy_when_twin_right"])

    def paragraph(name: str) -> list[str]:
        return [fill(line, values) for line in text[name]] + [""]

    lines = [f'# {text["title"]}', ""]
    lines += ["## Summary", ""] + paragraph("summary")
    lines += paragraph("object")
    lines += [f'## {text["engines_heading"]}', ""] + paragraph("engines_opening")
    lines += ["Table 1. The engines in the comparison.", "", "| Label | Engine in plain words | Reason for its place here |", "| --- | --- | --- |"]
    lines += [f'| {engine["label"]} | {engine["what"]} | {engine["why"]} |' for engine in engines] + [""]

    for number, (task, rows, slip_group, slip_axis) in enumerate(
        (("english", english, "letter_slips", "Share of letter-slip cases repaired"),
         ("pinyin", pinyin, "finger_slips", "Share of finger-slip cases repaired")), start=1):
        lines += [f'## {text[task + "_heading"]}', ""] + paragraph(task + "_opening")
        lines += paragraph(task + "_task_table")
        lines += chart(fill(text[task + "_chart_title"], values), rows, slip_group, slip_axis) + [""]
        lines += paragraph(task + "_chart_caption")
        lines += [fill(text[task + "_table_caption"], values), ""] + results_table(task, rows) + [""]
        lines += paragraph(task + "_takeaway")
        lines += [f'### {text[task + "_categories_heading"]}', ""] + paragraph(task + "_categories_opening")
        lines += [fill(text[task + "_categories_caption"], values), ""]
        lines += category_table(task, half, engines, text[task + "_category_engines"]) + [""]
        lines += paragraph(task + "_categories_takeaway")

    for section in text["closing_sections"]:
        lines += [f'## {section["heading"]}', ""] + [fill(line, values) for line in section["lines"]] + [""]

    check_style(lines)
    OUTPUT.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT} with {len(lines)} lines for the {half} half")


if __name__ == "__main__":
    main()
