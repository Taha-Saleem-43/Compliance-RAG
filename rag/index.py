import os
import time
import uuid
from contextlib import closing
from pathlib import Path

from filelock import FileLock, Timeout
from tokenizers import Tokenizer

from .common import (SIZE, OVERLAP, STATE, SIGNATURE, call, db, internal, qurl, client,
                     chunks_indexed, docs_indexed, request_id, log, stage)
from .documents import pages, chunks, digest

TOKENIZER = Tokenizer.from_file(str(Path(__file__).with_name("tokenizer.json")))
TOKENIZER.no_truncation()
TOKENIZER.no_padding()
DATA = Path(os.getenv("DATA_DIR","/data"))


def ensure_collection():
    response = client.get(qurl(), timeout=5)
    if response.status_code == 404:
        settings = dict(vectors=dict(size=384, distance="Cosine"),
                        shard_number=int(os.getenv("SHARDS","2")),
                        replication_factor=int(os.getenv("REPLICAS","2")), write_consistency_factor=1)
        response = client.put(qurl(), json=settings)
        if response.status_code not in (200,409):
            response.raise_for_status()
    else:
        response.raise_for_status()


def index(path):
    name = path.relative_to(DATA).as_posix()
    content = path.read_bytes()
    revision = digest(content + SIGNATURE.encode())
    with closing(db()) as conn:
        row = conn.execute("SELECT revision FROM docs WHERE name=?", (name,)).fetchone()
        if row == (revision,):
            return
        log("document_started",document_id=revision)
        count = 0
        # A second filename containing identical bytes reuses the published points.
        previous = conn.execute("SELECT chunks FROM docs WHERE revision=?",(revision,)).fetchone()
        if previous:
            count = previous[0]
        else:
            pending = []
            def flush():
                vectors = internal("offline_embedding","/embed",{"texts":[p["payload"]["text"] for p in pending]})["vectors"]
                for point, vector in zip(pending, vectors, strict=True):
                    point["vector"] = vector
                call("PUT", qurl("/points?wait=true"), {"points":pending})
                pending.clear()
            for page, text in pages(content, name):
                for section, excerpt in chunks(text,SIZE,OVERLAP,TOKENIZER):
                    pending.append(dict(id=str(uuid.uuid5(uuid.NAMESPACE_URL,f"{revision}/{count}")),
                                        payload=dict(revision=revision,document_id=digest(content),source=name,
                                                     page=page,section=section,text=excerpt)))
                    count += 1
                    if len(pending) == 16:
                        flush()
            if pending:
                flush()
        if not count:
            raise ValueError("document contains no readable text")
        if digest(path.read_bytes()) != digest(content):
            raise ValueError("source changed during indexing")
        with conn:
            conn.execute("INSERT OR REPLACE INTO docs VALUES(?,?,?)",(name,revision,count))
        chunks_indexed.inc(0 if previous else count)
        docs_indexed.inc()
        log("document_published",document_id=revision,chunks=count)


def watch(stop):
    STATE.mkdir(parents=True,exist_ok=True)
    seen = {}
    while not stop.is_set():
        try:
            ensure_collection()
            files = sorted(p for p in DATA.rglob("*") if p.suffix.lower() in {".pdf",".txt"} and p.is_file())
            names = {p.relative_to(DATA).as_posix() for p in files}
            with closing(db()) as conn, conn:
                for (name,) in conn.execute("SELECT name FROM docs").fetchall():
                    if name not in names and not (DATA/name).exists():
                        conn.execute("DELETE FROM docs WHERE name=?", (name,))
            for path in files:
                if stop.is_set():
                    return
                stamp = (path.stat().st_size,path.stat().st_mtime_ns)
                if seen.get(path) == stamp:
                    continue
                request_id.set(str(uuid.uuid4()))
                started = time.monotonic()
                try:
                    with FileLock(str(STATE/(digest(str(path).encode())+".lock")),timeout=0):
                        with stage.labels("ingestion").time():
                            index(path)
                        seen[path] = stamp
                except Timeout:
                    continue
                except Exception as exc:
                    log("ingestion_failure",document_id=digest(str(path).encode()),error=type(exc).__name__,
                        seconds=time.monotonic()-started)
            seen = {p:v for p,v in seen.items() if p in files}
        except Exception as exc:
            log("ingestion_scan_failure",error=type(exc).__name__)
        stop.wait(float(os.getenv("SCAN_SECONDS","10")))

