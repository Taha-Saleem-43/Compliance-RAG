import os
import re
import threading
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from .common import (ROLE, MODEL, call, db, duration, hits, internal, log, new_id, qurl,
                     request_id, stage)
from .answer import generate

encoder = None
stop = threading.Event()


@asynccontextmanager
async def lifespan(app):
    global encoder
    worker = None
    if ROLE in {"embedding","offline_embedding"}:
        from fastembed import TextEmbedding
        encoder = TextEmbedding(MODEL,cache_dir=os.getenv("MODEL_CACHE","/models"),threads=2)
    if ROLE == "ingestion":
        from .index import watch
        stop.clear()
        worker = threading.Thread(target=watch,args=(stop,),daemon=True)
        worker.start()
    yield
    stop.set()
    if worker:
        worker.join(timeout=5)


app = FastAPI(title=f"Policy QA · {ROLE}",lifespan=lifespan)


@app.middleware("http")
async def observe(request: Request, call_next):
    rid = new_id(request.headers.get("X-Request-ID",""))
    token = request_id.set(rid)
    start = time.monotonic()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = rid
        return response
    finally:
        elapsed = time.monotonic()-start
        path = request.scope.get("route")
        route = getattr(path,"path","other")
        if route not in {"/metrics","/health"}:
            duration.labels(ROLE,route,str(status)).observe(elapsed)
            log("request",route=route,status=status,seconds=elapsed)
        request_id.reset(token)


@app.get("/health")
def health():
    return {"service":ROLE,"healthy":True}


@app.get("/metrics",include_in_schema=False)
def metrics():
    return Response(generate_latest(),headers={"Content-Type":CONTENT_TYPE_LATEST})


class Query(BaseModel):
    question: str = Field(min_length=1,max_length=4000)
    top_k: int = Field(default=5,ge=1,le=20)
    include_context: bool = False

    @field_validator("question")
    @classmethod
    def clean(cls,value):
        if not value.strip():
            raise ValueError("empty question")
        return value.strip()


class Batch(BaseModel):
    texts: list[str] = Field(min_length=1,max_length=32)
    query: bool = False


class Generation(BaseModel):
    question: str
    contexts: list[dict]


if ROLE in {"embedding","offline_embedding"}:
    @app.post("/embed")
    def embed(batch: Batch):
        import numpy as np
        from .index import TOKENIZER
        fragments, spans = [], []
        for text in batch.texts:
            offsets = TOKENIZER.encode(text,add_special_tokens=False).offsets
            if not offsets:
                raise HTTPException(422,"Empty embedding input")
            start = len(fragments)
            for j in range(0,len(offsets),480):
                window = offsets[j:j+480]
                fragments.append(text[window[0][0]:window[-1][1]])
            spans.append((start,len(fragments)))
        with stage.labels("embedding").time():
            encode = encoder.query_embed if batch.query else encoder.passage_embed
            vectors = list(encode(fragments))
            pooled = [np.mean(vectors[a:b],axis=0) for a,b in spans]
            return {"vectors":[(v/np.linalg.norm(v)).tolist() for v in pooled]}


def catalog():
    with closing(db()) as conn:
        return conn.execute("SELECT revision,MIN(name),MAX(chunks) FROM docs GROUP BY revision ORDER BY MIN(name)").fetchall()


if ROLE == "retrieval":
    @app.post("/retrieve")
    def retrieve(query: Query):
        rows = catalog()
        if not rows:
            return {"contexts":[]}
        vector = internal("embedding","/embed",{"texts":[query.question],"query":True})["vectors"][0]
        names = {r:n for r,n,_ in rows}
        def search(revisions,k):
            with stage.labels("qdrant").time():
                result = call("POST",qurl("/points/search"),dict(vector=vector,limit=k,with_payload=True,
                    filter={"must":[{"key":"revision","match":{"any":revisions}}]}))
            return [dict(**{**h["payload"],"source":names[h["payload"]["revision"]]},id=h["id"],score=h["score"])
                    for h in result["result"] if h["score"] >= float(os.getenv("MIN_SCORE","0.35"))]
        ranked = search(list(names),query.top_k)
        words = set(re.findall(r"[a-z]+",query.question.lower()))
        ignored = {"policy","wording","insurance","air","travel","the","and","a","of","countries"}
        groups = [rev for rev,name in names.items() if words & (set(re.findall("[a-z]+",name.lower()))-ignored)]
        # The publisher's international-travel filename omits its product name.
        if "international" in words:
            groups += [rev for rev,name in names.items() if "scheduleex" in name.lower()]
        if len(set(groups)) > 1:
            anchors = [h for rev in dict.fromkeys(groups) for h in search([rev],1)]
            ranked = list({h["id"]:h for h in anchors+ranked}.values())[:query.top_k]
        hits.observe(len(ranked))
        log("retrieval",document_ids=list(dict.fromkeys(h["document_id"] for h in ranked)))
        return {"contexts":ranked}


if ROLE == "generation":
    @app.post("/generate")
    def answer(payload: Generation):
        with stage.labels("generation").time():
            return generate(payload.question,payload.contexts)


if ROLE == "gateway":
    @app.get("/documents")
    def documents():
        return [dict(source=n,revision=r,chunks=c) for r,n,c in catalog()]

    @app.post("/query")
    def query(payload: Query):
        start = time.monotonic()
        contexts = internal("retrieval","/retrieve",payload.model_dump())["contexts"]
        result = internal("generation","/generate",dict(question=payload.question,contexts=contexts))
        result.update(request_id=request_id.get(),latency_seconds=time.monotonic()-start,retrieved=len(contexts))
        if payload.include_context:
            result["contexts"] = contexts
        return result


