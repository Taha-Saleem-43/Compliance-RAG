"""Re-evaluate past abstentions with their original retrieved chunks and the working-tree generator."""
import argparse
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from eval.run import evaluate
from rag.answer import generate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="results/quality-revised.json")
    parser.add_argument("--questions", default="eval/questions.jsonl")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    baseline = json.loads(Path(args.baseline).read_text(encoding="utf8"))
    cases = {r["id"]: r for r in baseline["rows"] if r.get("abstained") and "error" not in r}
    questions = [json.loads(line) for line in Path(args.questions).read_text(encoding="utf8").splitlines() if line.strip()]
    selected = [q for q in questions if q["id"] in cases]
    if len(selected) != len(cases) or {q["id"] for q in selected} != set(cases):
        raise ValueError("The question file must contain each baseline abstention exactly once")
    ids = sorted({h["id"] for r in cases.values() for h in r["retrieved"]})
    fetch = """
import json,sys
from rag.common import call,qurl
points=call("POST",qurl("/points"),{"ids":json.load(sys.stdin),"with_payload":True})["result"]
print(json.dumps({p["id"]:p["payload"] for p in points}))
"""
    proc = subprocess.run(["docker","compose","exec","-T","retrieval","python","-c",fetch],
                          input=json.dumps(ids),text=True,encoding="utf8",capture_output=True,check=True)
    points = json.loads(proc.stdout.strip().splitlines()[-1])
    if set(ids) != set(points):
        raise ValueError("Some original chunks are unavailable. Restore the evaluated snapshot before replay.")
    # Each evaluation call gets the ordered chunks from the corresponding original request.
    rows = iter(selected)
    def ask(question,k):
        case = next(rows)
        if question != case["question"]:
            raise RuntimeError("Replay order differs from the selected question file")
        contexts = [{**points[h["id"]],**h} for h in cases[case["id"]]["retrieved"]]
        started = time.monotonic()
        result = generate(question,contexts)
        return dict(**result,contexts=contexts,request_id="replay-"+case["id"],latency_seconds=time.monotonic()-started)

    os.environ["EVAL_ATTEMPTS"] = "1"
    out = Path(args.out)
    if out.resolve() == Path(args.baseline).resolve():
        raise ValueError("Choose a separate replay output file")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)/"questions.jsonl"
        path.write_text("\n".join(json.dumps(q) for q in selected),encoding="utf8")
        summary = evaluate(path,None,baseline["summary"]["top_k"],1,out,ask=ask,
                           snapshot=baseline["configuration"]["snapshot"])
    data = json.loads(out.read_text(encoding="utf8"))
    data["configuration"].update(topology="Fixed-context abstention replay",baseline=Path(args.baseline).name)
    out.write_text(json.dumps(data,indent=2)+"\n",encoding="utf8")
    return bool(summary["errors"])


if __name__ == "__main__":
    raise SystemExit(main())
