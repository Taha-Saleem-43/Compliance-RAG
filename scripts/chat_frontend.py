"""Public chat frontend with temporary, browser-scoped PDF collections."""
import asyncio
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np
import pymupdf
from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from rag.documents import chunks, pages
from rag.index import TOKENIZER
from rag.ranking import order

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
worker = ThreadPoolExecutor(max_workers=1)
jobs = {}
query_slots = asyncio.Semaphore(3)
MAX_BYTES = 60 * 1024 * 1024
TTL = 3600
CHAT_TOP_K = 3


def prune():
    now = time.monotonic()
    for key, job in list(jobs.items()):
        if job["future"].done() and now - job["created"] > TTL:
            del jobs[key]


def index_pdf(raw, name):
    with pymupdf.open(stream=raw, filetype="pdf") as pdf:
        if pdf.needs_pass or len(pdf) > 150:
            raise ValueError("Use an unlocked PDF of at most 150 pages.")
    passages = []
    for page, text in pages(raw, name):
        for section, excerpt in chunks(text, 512, .1, TOKENIZER):
            passages.append(dict(source=name, page=page, section=section, text=excerpt))
            if len(passages) > 400:
                raise ValueError("Document exceeds the 400-chunk upload limit.")
    if not passages:
        raise ValueError("No readable policy text found.")
    vectors = []
    with httpx.Client(timeout=90) as client:
        for i in range(0, len(passages), 16):
            batch = passages[i:i + 16]
            res = client.post("http://offline_embedding:8000/embed", json={"texts":[p["text"] for p in batch]})
            res.raise_for_status()
            vectors.extend(res.json()["vectors"])
    return passages, np.asarray(vectors, dtype=np.float32)


@app.post("/ingest/upload")
async def upload(request: Request, name: str):
    prune()
    if len(jobs) >= 32 or sum(not j["future"].done() for j in jobs.values()) >= 2:
        raise HTTPException(429, "Upload capacity reached. Please try again later.")
    name = Path(name.replace("\\", "/")).name
    if not name.lower().endswith(".pdf") or len(name) > 180:
        raise HTTPException(422, "Choose a PDF with a valid filename.")
    raw = bytearray()
    async for block in request.stream():
        if len(raw) + len(block) > MAX_BYTES:
            raise HTTPException(413, "Maximum file size is 60 MB.")
        raw.extend(block)
    if b"%PDF-" not in raw[:1024]:
        raise HTTPException(422, "Choose a PDF document.")
    if len(jobs) >= 32 or sum(not j["future"].done() for j in jobs.values()) >= 2:
        raise HTTPException(429, "Upload capacity reached.")
    key = secrets.token_urlsafe(32)
    jobs[key] = {"created":time.monotonic(), "future":worker.submit(index_pdf, raw, name)}
    return {"job_id":key}


@app.get("/ingest/jobs/{key}")
async def job_state(key: str):
    prune()
    if key not in jobs:
        raise HTTPException(404, "Upload expired.")
    future = jobs[key]["future"]
    if not future.done():
        return {"status":"running" if future.running() else "queued"}
    try:
        passages, _ = future.result()
    except Exception as exc:
        return {"status":"failed", "error":str(exc) if isinstance(exc, ValueError) else "Could not index this PDF."}
    return {"status":"indexed", "chunks":len(passages)}


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    uploads: list[str] = Field(default_factory=list, max_length=32)


@app.post("/query")
async def answer(payload: Question):
    prune()
    if query_slots.locked():
        raise HTTPException(429, "All chat workers are busy.")
    async with query_slots, httpx.AsyncClient(timeout=90) as client:
        async def post(url, body):
            try:
                response = await client.post(url, json=body)
                response.raise_for_status()
                return response.json()
            except httpx.HTTPError as exc:
                raise HTTPException(503, "The policy service is unavailable.") from exc

        question = {"question":payload.question}
        if not payload.uploads:
            return await post("http://router:8000/query", {**question, "top_k": CHAT_TOP_K})
        start = time.monotonic()
        vector = (await post("http://embedding:8000/embed", {"texts":[payload.question],"query":True}))["vectors"][0]
        candidates = []
        for key in set(payload.uploads):
            state = await job_state(key)
            if state["status"] != "indexed":
                raise HTTPException(409, "Wait for your uploaded policy to finish indexing.")
            passages, matrix = jobs[key]["future"].result()
            scores = matrix @ vector
            for i in np.argsort(scores)[-20:]:
                if scores[i] >= .35:
                    candidates.append(dict(passages[i], id=f"{key[:8]}-{i}", revision="upload", score=float(scores[i])))
        contexts = order(payload.question, candidates, [], CHAT_TOP_K)
        result = await post("http://generation:8000/generate", {**question,"contexts":contexts})
        result["latency_seconds"] = time.monotonic() - start
        return result


app.mount("/", StaticFiles(directory="/app/frontend", html=True))
