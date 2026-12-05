"""Isolated exact-cosine study on the candidate corpus. No generation or Qdrant timing."""
import argparse
import json
import os
import statistics
import time
from pathlib import Path

import numpy as np
from fastembed import TextEmbedding

from rag.common import MODEL
from rag.documents import pages, chunks, digest
from rag.index import TOKENIZER


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model-path")
    p.add_argument("--data",default="data/candidate")
    p.add_argument("--questions",default="eval/questions.jsonl")
    args = p.parse_args()
    model = TextEmbedding(MODEL,specific_model_path=args.model_path,threads=2,cache_dir=".local/models")
    rows = [json.loads(s) for s in Path(args.questions).read_text(encoding="utf8").splitlines()]
    rows = [r for r in rows if r["sources"]]
    corpus = {}
    cache = Path(".local/study")
    cache.mkdir(parents=True,exist_ok=True)
    for f in sorted(Path(args.data).rglob("*")):
        if f.suffix.lower() not in (".pdf",".txt"):
            continue
        content = f.read_bytes()
        file = cache/(digest(content)+".json")
        if not file.exists():
            file.write_text(json.dumps(list(pages(content,f.name)),ensure_ascii=False),encoding="utf8")
        corpus[f.relative_to(args.data).as_posix()] = json.loads(file.read_text(encoding="utf8"))
    vectors = np.asarray(list(model.query_embed([r["question"] for r in rows])))
    results = []
    for size,overlap in [(512,.1),(256,.1),(1024,.1),(512,0),(512,.2)]:
        start = time.perf_counter()
        keys,fragments,spans = [],[],[]
        for name,document in corpus.items():
            for page,text in document:
                for _,excerpt in chunks(text,size,overlap,TOKENIZER):
                    keys.append((name,page))
                    offsets = TOKENIZER.encode(excerpt,add_special_tokens=False).offsets
                    begin = len(fragments)
                    for j in range(0,len(offsets),480):
                        win = offsets[j:j+480]
                        fragments.append(excerpt[win[0][0]:win[-1][1]])
                    spans.append((begin,len(fragments)))
        fragment_vectors = list(model.passage_embed(fragments,batch_size=8))
        matrix = np.array([np.mean(fragment_vectors[a:b],axis=0) for a,b in spans])
        matrix /= np.linalg.norm(matrix,axis=1,keepdims=True)
        build = time.perf_counter()-start
        for k in ([3,5,10] if size==512 and overlap==.1 else [5]):
            recalls,precisions,timings = [],[],[]
            for r,q in zip(rows,vectors):
                start = time.perf_counter()
                ranked = np.argsort(-(matrix@q))[:k]
                timings.append(time.perf_counter()-start)
                expected = {(s["source"],s["page"]) for s in r["sources"]}
                found = [keys[i] for i in ranked]
                recalls.append(len(expected & set(found))/len(expected))
                precisions.append(sum(key in expected for key in found)/len(found))
            results.append(dict(chunk_size=size,overlap=overlap,top_k=k,documents=len(corpus),questions=len(rows),
                                chunks=len(keys),vector_bytes=matrix.nbytes,embedding_build_seconds=build,
                                mean_page_recall=statistics.mean(recalls),mean_chunk_page_precision=statistics.mean(precisions),
                                mean_exact_search_ms=1000*statistics.mean(timings)))
        Path("results").mkdir(exist_ok=True)
        Path("results/retrieval-study.json").write_text(json.dumps(results,indent=2))
        print(size,overlap,len(keys),flush=True)


if __name__=="__main__":
    main()

