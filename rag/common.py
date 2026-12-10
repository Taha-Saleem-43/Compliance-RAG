import contextvars
import json
import os
import re
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import HTTPException
from prometheus_client import Counter, Histogram

ROLE = os.getenv("ROLE", "gateway")
STATE = Path(os.getenv("STATE", "/state"))
MODEL = "BAAI/bge-small-en-v1.5"
COLLECTION = os.getenv("COLLECTION", "insurance_v1")
SIZE = int(os.getenv("CHUNK_SIZE", "512"))
OVERLAP = float(os.getenv("OVERLAP", "0.1"))
INDEX_VERSION = "v2"
SIGNATURE = f"{MODEL}:{SIZE}:{OVERLAP}:{INDEX_VERSION}"
request_id = contextvars.ContextVar("request_id", default="")
duration = Histogram("rag_request_seconds", "Service request latency", ["service","route","status"],
                     buckets=(.01,.05,.1,.25,.5,1,2,4,8,16,32,64,128))
chunks_indexed = Counter("rag_indexed_chunks", "Published chunks")
docs_indexed = Counter("rag_indexed_documents", "Published documents")
tokens = Counter("rag_llm_tokens", "Provider tokens", ["direction"])
cost = Counter("rag_llm_cost_usd", "Estimated generation cost in USD")
hits = Histogram("rag_retrieved_chunks", "Chunks returned", buckets=(0,1,3,5,10,20))
stage = Histogram("rag_stage_seconds", "Stage wall time", ["stage"], buckets=(.01,.05,.1,.25,.5,1,2,4,8,16,32,64,128))


def log(event, **fields):
    print(json.dumps(dict(timestamp=datetime.now(timezone.utc).isoformat(), service=ROLE,
                          request_id=request_id.get(), event=event, **fields)), flush=True)


def new_id(value=""):
    return value if re.fullmatch(r"[a-zA-Z0-9-]{1,64}", value) else str(uuid.uuid4())


def db():
    STATE.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(STATE / "catalog.sqlite", timeout=20)
    conn.execute("CREATE TABLE IF NOT EXISTS docs (name TEXT PRIMARY KEY, revision TEXT, chunks INTEGER)")
    return conn


client = httpx.Client(timeout=httpx.Timeout(45, connect=3), trust_env=False)


class InvalidProviderJSON(HTTPException):
    def __init__(self):
        super().__init__(503, "Provider could not produce valid JSON")


def call(method, url, body=None, *, attempts=2, **kwargs):
    for attempt in range(attempts):
        try:
            headers = {"X-Request-ID":request_id.get(), **kwargs.get("headers", {})}
            response = client.request(method, url, json=body, headers=headers, timeout=kwargs.get("timeout",45))
            if response.is_success:
                return response.json()
            status = response.status_code
            if status == 400 and "Authorization" in headers:
                try:
                    error = response.json().get("error")
                except (AttributeError, ValueError):
                    error = None
                if isinstance(error,dict) and error.get("code") == "json_validate_failed":
                    raise InvalidProviderJSON()
            if status == 429 and "Authorization" in headers:
                # Leave a throttled provider call for a later request instead of
                # consuming another attempt within the same quota window.
                break
            if status not in (429,502,503,504,500):
                break
        except httpx.TransportError:
            status = 503
        if attempt + 1 < attempts:
            time.sleep(.25 * (attempt + 1))
    log("upstream_failure", status=status, attempts=attempt+1)
    raise HTTPException(503, "Upstream service temporarily unavailable")


def internal(service, route, payload):
    base = os.getenv(service.upper()+"_URL", f"http://router:8080/{service}")
    return call("POST", base.rstrip("/") + route, payload, attempts=1,
                timeout=float(os.getenv("RAG_INTERNAL_TIMEOUT_SECONDS","90")))


def qurl(path=""):
    return os.getenv("QDRANT_URL","http://router:6333") + "/collections/" + COLLECTION + path

