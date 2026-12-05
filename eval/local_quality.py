"""Resource-limited, in-process semantic evaluation with Qdrant's exact local engine."""
import argparse
import json
import os
import time
import uuid
from pathlib import Path

from fastembed import TextEmbedding
from qdrant_client import QdrantClient, models
from rag.answer import generate
from rag.common import MODEL, request_id
from rag.documents import chunks, digest, pages
from rag.index import TOKENIZER
from eval.run import evaluate


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data",default="data/candidate")
    p.add_argument("--questions",default="eval/questions.jsonl")
    p.add_argument("--model-path")
    p.add_argument("--size",type=int,choices=[256],default=256)
    p.add_argument("--top-k",type=int,default=5)
    p.add_argument("--out",default="results/quality-local.json")
    args=p.parse_args()
    encoder=TextEmbedding(MODEL,specific_model_path=args.model_path,threads=1,cache_dir=".local/models")
    client=QdrantClient(":memory:")
    client.create_collection("policy",vectors_config=models.VectorParams(size=384,distance=models.Distance.COSINE))
    points=[]
    snapshot=[]
    for f in sorted(Path(args.data).rglob("*")):
        if f.suffix.lower() not in (".pdf",".txt"):
            continue
        raw=f.read_bytes()
        sha=digest(raw)
        cache=Path(".local/study")/(sha+".json")
        source=f.relative_to(args.data).as_posix()
        document=json.loads(cache.read_text(encoding="utf8")) if cache.exists() else pages(raw,f.name)
        start=len(points)
        for page,text in document:
            for section,excerpt in chunks(text,args.size,.1,TOKENIZER):
                points.append(dict(source=source,document_id=sha,page=page,section=section,text=excerpt))
        snapshot.append(dict(source=source,sha256=sha,chunks=len(points)-start,chunk_size=args.size,overlap=.1))
    vectors=encoder.passage_embed([p["text"] for p in points],batch_size=4)
    client.upsert("policy",points=[models.PointStruct(id=i,vector=v.tolist(),payload=data)
                                   for i,(data,v) in enumerate(zip(points,vectors,strict=True))])
    def ask(question,k):
        start=time.monotonic()
        rid=str(uuid.uuid4())
        request_id.set(rid)
        vector=next(encoder.query_embed(question))
        found=client.query_points("policy",query=vector.tolist(),limit=k,score_threshold=.35).points
        contexts=[dict(**p.payload,id=p.id,score=p.score) for p in found]
        answer=generate(question,contexts)
        return dict(**answer,contexts=contexts,request_id=rid,latency_seconds=time.monotonic()-start)
    summary=evaluate(args.questions,None,args.top_k,1,args.out,ask=ask,snapshot=snapshot)
    raise SystemExit(bool(summary["errors"]))


if __name__=="__main__":
    main()

