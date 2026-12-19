"""Checks Shared/keyboard-layout.json against the layout rules.

Usage, from the repository root:
    python scripts/keyboard-preview/check_layout.py [path to a layout file]

The script exits with an error and lists every broken rule. The rules:
1. Every row is as wide as the layout or narrower. A narrower row is centered.
2. Every layer has a space bar, a backspace key and a return key.
3. Every layer has exactly one key for each other layer it leads to. In particular a symbol
   layer has exactly one key that returns to the letters.
4. A character is the main character of at most one key in a layer. The upper character of a
   two-character key does not count, because the compact number row repeats those on purpose.
5. Each layout style reaches all 32 ASCII punctuation characters and all 10 digits.
6. Every wide row names the key where the split layout puts its empty middle.
7. A slide character (the "a" of a key such as {"c": "a", "a": "@"}) sits only on a letter key
   of the letters layer, and that key has no upper character. A slide character is one
   character, and it is not a letter, a digit or a space.
8. A character is the slide character of at most one key in a layer. It is not the main
   character of a key in that layer, because a tap on that key already types it. It is not the
   upper character of a two-character key in that layer either, because a slide on that key
   already types it. The compact number row holds ! @ # $ % ^ & * ( ), so the slide
   characters of the compact letters are other characters.
9. The first row of every layer holds exactly one prediction strip, and no other row holds one.
   The strip is a place for the emoji and the predicted words, and no key. A wide first row
   names the strip as its split point, because the strip crosses the empty middle of the split
   layout.
10. The first row of every layer of the wide layout holds exactly one typing speed, and no other
    row holds one. The typing speed is a place for a number, and no key. The compact layout has
    no typing speed and no Cut key, so its prediction strip is wider.
11. Every layer of the wide layout has exactly one newline key. The return key of the wide
    layout does the field's action, so the newline key is the key for a line break.
12. The first row of every layer holds exactly one Backward key ("undo") and exactly one Redo
    key ("redo"), and no other row holds one. The typing speed (where the layout has one), the
    Backward key, the Redo key and the prediction strip stand in this order, each right after the
    one before. The Redo key is hidden while the keyboard has no step to redo, and the strip then
    takes its width, so the Redo key must stand right beside the strip.
13. Select All, the Backward key, the Redo key, Cut, Copy and Paste of one first row have the
    same width.
"""
import json
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LAYOUT = ROOT / "Shared" / "keyboard-layout.json"
LAYERS = ("letters", "symbols", "more")
LAYER_KEYS = {"letters", "symbols", "more"}
# The function name of the prediction strip's place in the first row.
STRIP = "predictionStrip"
# The function name of the typing speed's place in the first row.
SPEED = "typingSpeed"
# The function names of the Backward key and the Redo key in the first row.
UNDO = "undo"
REDO = "redo"
# The keys of the first row that have one width (rule 13).
SMALL_KEYS = ("selectAll", UNDO, REDO, "cut", "copy", "paste")
# The layer keys each layer must hold, with the count of each.
EXPECTED_LAYER_KEYS = {
    "letters": {"symbols": 1},
    "symbols": {"letters": 1, "more": 1},
    "more": {"letters": 1, "symbols": 1},
}


def key_parts(key):
    """Returns (function name or None, main character or None, all characters the key types, width)."""
    if isinstance(key, str):
        return None, key, [key], 1
    if isinstance(key, list):
        return None, key[0], list(key), 1
    if "c" in key:
        typed = [key["c"]] + [key[name] for name in ("s", "a") if name in key]
        return None, key["c"], typed, key.get("w", 1)
    return key["f"], None, [], key.get("w", 1)


def is_letter_key(character):
    """True for the main character of a letter key: one letter in lower case."""
    return len(character) == 1 and character.isalpha() and character == character.lower()


def slide_problems(key, layer_name):
    """The broken parts of rule 7 for one key that holds a slide character."""
    slide = key["a"]
    problems = []
    if "c" not in key or "s" in key or "f" in key:
        problems.append(f"the key {key} holds a slide character and must hold \"c\" and no \"s\" or \"f\"")
    elif layer_name != "letters" or not is_letter_key(key["c"]):
        problems.append(f"the slide character {slide!r} sits on {key['c']!r}, which is not a letter key of the letters layer")
    if not isinstance(slide, str) or len(slide) != 1 or slide.isalnum() or slide.isspace():
        problems.append(f"the slide character {slide!r} is not one character that is no letter, digit or space")
    return problems


def check(layout):
    problems = []
    for style_name in ("wide", "compact"):
        style = layout[style_name]
        units = style["units"]
        reachable = set()
        for layer_name in LAYERS:
            if layer_name not in style:
                problems.append(f"{style_name}: layer '{layer_name}' is missing")
                continue
            where = f"{style_name}/{layer_name}"
            functions = []
            main_characters = []
            upper_characters = []
            slide_characters = []
            for row_index, row in enumerate(style[layer_name]):
                width = 0
                for key in row["keys"]:
                    if isinstance(key, dict) and "a" in key:
                        problems.extend(f"{where} row {row_index}: {problem}" for problem in slide_problems(key, layer_name))
                        slide_characters.append(key["a"])
                    function, main, typed, key_width = key_parts(key)
                    width += key_width
                    if function:
                        functions.append(function)
                    if function == STRIP and row_index != 0:
                        problems.append(f"{where} row {row_index}: the prediction strip sits outside the first row")
                    if function == SPEED and row_index != 0:
                        problems.append(f"{where} row {row_index}: the typing speed sits outside the first row")
                    if function in (UNDO, REDO) and row_index != 0:
                        problems.append(f"{where} row {row_index}: the '{function}' key sits outside the first row")
                    if main is not None:
                        main_characters.append(main)
                    if isinstance(key, dict) and "s" in key:
                        upper_characters.append(key["s"])
                    elif isinstance(key, list) and len(key) > 1:
                        upper_characters.extend(key[1:])
                    reachable.update(typed)
                if row_index == 0:
                    strips = [index for index, key in enumerate(row["keys"]) if key_parts(key)[0] == STRIP]
                    if len(strips) != 1:
                        problems.append(f"{where} row 0: {len(strips)} prediction strips, expected 1")
                    elif style_name == "wide" and row.get("split") != strips[0]:
                        problems.append(f"{where} row 0: the split value {row.get('split')!r} is not the place of the prediction strip")
                    speeds = [index for index, key in enumerate(row["keys"]) if key_parts(key)[0] == SPEED]
                    wanted_speeds = 1 if style_name == "wide" else 0
                    if len(speeds) != wanted_speeds:
                        problems.append(f"{where} row 0: {len(speeds)} typing speeds, expected {wanted_speeds}")
                    names = [key_parts(key)[0] for key in row["keys"]]
                    for name in (UNDO, REDO):
                        if names.count(name) != 1:
                            problems.append(f"{where} row 0: {names.count(name)} '{name}' keys, expected 1")
                    order = [SPEED, UNDO, REDO, STRIP] if style_name == "wide" else [UNDO, REDO, STRIP]
                    if all(names.count(name) == 1 for name in order):
                        start = names.index(order[0])
                        if names[start:start + len(order)] != order:
                            problems.append(
                                f"{where} row 0: the typing speed, the Backward key, the Redo key and the "
                                "prediction strip do not stand in this order, each right after the one before")
                    widths = {name: key_parts(key)[3] for key in row["keys"] for name in [key_parts(key)[0]] if name in SMALL_KEYS}
                    if len({round(width, 6) for width in widths.values()}) > 1:
                        shown = ", ".join(f"{name} {width:g}" for name, width in widths.items())
                        problems.append(f"{where} row 0: the small keys differ in width: {shown}")
                if style_name == "wide":
                    split = row.get("split")
                    if not isinstance(split, int) or not 0 < split < len(row["keys"]):
                        problems.append(f"{where} row {row_index}: the split value {split!r} is not a key position")
                    # The split layout puts its empty middle into every row, so every row must
                    # fill the layout's width, or its two halves do not line up with the others.
                    if abs(width - units) > 1e-6:
                        problems.append(f"{where} row {row_index}: width {width:g} is not the {units:g} units of the layout")
                if width > units + 1e-9:
                    problems.append(f"{where} row {row_index}: width {width:g} is over {units:g} units")
            for required in ("space", "backspace", "return"):
                if required not in functions:
                    problems.append(f"{where}: the '{required}' key is missing")
            if style_name == "wide" and functions.count("newline") != 1:
                problems.append(f"{where}: {functions.count('newline')} newline keys, expected 1")
            for target in sorted(LAYER_KEYS):
                found = functions.count(target)
                wanted = EXPECTED_LAYER_KEYS[layer_name].get(target, 0)
                if found != wanted:
                    problems.append(f"{where}: {found} '{target}' layer keys, expected {wanted}")
            repeated = sorted({c for c in main_characters if main_characters.count(c) > 1})
            if repeated:
                problems.append(f"{where}: characters appear more than once: {' '.join(repeated)}")
            repeated_slides = sorted({c for c in slide_characters if slide_characters.count(c) > 1})
            if repeated_slides:
                problems.append(f"{where}: slide characters appear more than once: {' '.join(repeated_slides)}")
            tapped_slides = sorted(set(slide_characters) & set(main_characters))
            if tapped_slides:
                problems.append(f"{where}: slide characters that a tap on another key already types: {' '.join(tapped_slides)}")
            upper_slides = sorted(set(slide_characters) & set(upper_characters))
            if upper_slides:
                problems.append(f"{where}: slide characters that a two-character key already types: {' '.join(upper_slides)}")
        missing = sorted(set(string.punctuation + string.digits) - reachable)
        if missing:
            problems.append(f"{style_name}: characters out of reach: {' '.join(missing)}")
    return problems


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_LAYOUT
    found = check(json.loads(path.read_text(encoding="utf-8")))
    for problem in found:
        print("PROBLEM", problem)
    if found:
        raise SystemExit(f"{len(found)} layout problem(s) in {path}")
    print(f"layout rules hold for {path}")
