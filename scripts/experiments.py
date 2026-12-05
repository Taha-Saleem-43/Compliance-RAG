"""Run one-factor-at-a-time end-to-end quality experiments on the mounted snapshot."""
import argparse
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

import httpx
from eval.run import evaluate
from rag.common import MODEL, INDEX_VERSION


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data",default="data/candidate")
    parser.add_argument("--questions",default="eval/questions.jsonl")
    parser.add_argument("--workers",type=int,default=2)
    a=parser.parse_args()
    corpus=Path(a.data).resolve()
    files=[p for p in corpus.rglob("*") if p.suffix.lower() in (".pdf",".txt")]
    if not files:
        raise ValueError("No source documents")
    cases=[(256,.1,[5]),(1024,.1,[5]),(512,0.,[5]),(512,.2,[5]),(512,.1,[3,5,10])]
    for size,overlap,ks in cases:
        env={**os.environ,"CHUNK_SIZE":str(size),"OVERLAP":str(overlap),"DATA_DIR":str(corpus)}
        subprocess.run(["docker","compose","up","-d","ingestion"],env=env,check=True)
        signature=f"{MODEL}:{size}:{overlap}:{INDEX_VERSION}".encode()
        expected={hashlib.sha256(p.read_bytes()+signature).hexdigest() for p in files}
        deadline=time.monotonic()+1800
        while time.monotonic()<deadline:
            rows=httpx.get("http://localhost:8000/documents").raise_for_status().json()
            if {d["revision"] for d in rows}==expected:
                break
            time.sleep(5)
        else:
            raise TimeoutError("Published revisions do not match experiment configuration")
        for k in ks:
            output=f"results/quality-{size}-{overlap}-{k}.json"
            if evaluate(a.questions,"http://localhost:8000",k,a.workers,output)["errors"]:
                raise RuntimeError("Evaluation contains errors: "+output)


if __name__=="__main__":
    main()

