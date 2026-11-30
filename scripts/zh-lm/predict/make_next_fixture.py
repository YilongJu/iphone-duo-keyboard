"""Writes build/zh-lm/predict/next_fixture.json: for 12 dev contexts, the context text, its ids
(the last 96), the 10 ids with the highest log probability from zh_predict_cli, and the
characters that design C of the prediction benchmark shows there. make_test_fixture.py copies
the file into Tests/chinese-model-fixture.json.

Usage, in WSL from the worktree root: python3 scripts/zh-lm/predict/make_next_fixture.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import simulate  # noqa: E402

OUT = simulate.ROOT / "build" / "zh-lm" / "predict" / "next_fixture.json"

encode, lines = simulate.read_vocabulary()
dictionary = simulate.Dictionary()
model = simulate.Model(2)
predictor = simulate.Predictor(dictionary, encode, lines, model)
cases = simulate.read_cases("dev")
chosen = [case for case in cases if case["context"]][::150][:10] + [case for case in cases if not case["context"]][:1]
contexts = [case["context"] for case in chosen] + ["我今天"]
rows = []
for context in contexts:
    ids = encode(context)[-simulate.CONTEXT_IDS:]
    top = model.next(ids)[:10]
    rows.append({"context": context, "ids": ids, "top": [[token, value] for token, value in top],
                 "design_c": predictor.predict("C", context)})
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding="utf-8")
print(f"{OUT}: {len(rows)} contexts")
model.process.stdin.close()
model.process.wait()
