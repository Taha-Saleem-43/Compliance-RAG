"""Audit production retrieval on the published snapshot without calling the LLM."""
import argparse
import json
import statistics
import subprocess
from pathlib import Path


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--questions",default="eval/questions.jsonl")
    parser.add_argument("--out",default="results/live-retrieval.json")
    args=parser.parse_args()
    rows=[json.loads(s) for s in Path(args.questions).read_text(encoding="utf8").splitlines()]
    answerable=[r for r in rows if r["sources"]]
    # Execute inside the retrieval container so no internal endpoint needs a public port.
    command="""
import json,sys,time
from rag.service import retrieve,Query,catalog
rows=json.load(sys.stdin)
results=[]
for r in rows:
    start=time.monotonic()
    hit=retrieve(Query(question=r["question"]))["contexts"]
    found=[(h["source"],h["page"]) for h in hit]
    expected={(s["source"],s["page"]) for s in r["sources"]}
    results.append(dict(id=r["id"],expected=sorted(expected),found=found,
                        recall=len(expected.intersection(found))/len(expected),
                        precision=sum(p in expected for p in found)/max(1,len(found)),
                        seconds=time.monotonic()-start))
print(json.dumps(dict(snapshot=catalog(),rows=results)))
"""
    proc=subprocess.run(["docker","compose","exec","-T","retrieval","python","-c",command],
                        input=json.dumps(answerable),text=True,capture_output=True,timeout=1200)
    proc.check_returncode()
    data=json.loads(proc.stdout.splitlines()[-1])
    data["summary"]={k:statistics.mean(r[k] for r in data["rows"]) for k in ("recall","precision","seconds")}
    data["summary"]["cases"]=len(data["rows"])
    Path(args.out).write_text(json.dumps(data,indent=2),encoding="utf8")
    print(data["summary"])


if __name__=="__main__":
    main()
