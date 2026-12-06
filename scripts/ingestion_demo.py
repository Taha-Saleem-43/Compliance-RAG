"""Check a live query during OCR, duplicate upserts and failure isolation."""
import hashlib
import json
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pymupdf


def events(since):
    logs=subprocess.check_output(["docker","compose","logs","--since",since,"--no-log-prefix","ingestion"],text=True)
    return [json.loads(line) for line in logs.splitlines() if line.startswith("{")]


def main():
    root=Path("data/candidate").resolve()
    initial=httpx.get("http://localhost:8000/documents").raise_for_status().json()
    if len(initial)!=5:
        raise RuntimeError("Run this demonstration against the five-file candidate snapshot")
    since=datetime.now(timezone.utc).isoformat()
    with tempfile.TemporaryDirectory(prefix=".ingestion-demo-",dir=root) as temp:
        folder=Path(temp)
        with pymupdf.open() as original:
            page=original.new_page()
            page.insert_text((60,90),"Temporary OCR demonstration. Reference "+folder.name[-8:],fontsize=17)
            img=page.get_pixmap(dpi=120).tobytes("png")
        with pymupdf.open() as doc:
            for _ in range(12):
                page=doc.new_page()
                page.insert_image(page.rect,stream=img)
            content=doc.tobytes()
        for name,data in (("a.pdf",content),("b.pdf",content),("broken.pdf",b"not a PDF")):
            pending=folder/(name+".part")
            pending.write_bytes(data)
            pending.rename(folder/name)
        from rag.common import SIGNATURE
        revision=hashlib.sha256(content+SIGNATURE.encode()).hexdigest()
        bad_id=hashlib.sha256(f"/data/{folder.name}/broken.pdf".encode()).hexdigest()
        deadline=time.monotonic()+240
        while time.monotonic()<deadline:
            if any(e.get("event")=="document_started" and e.get("document_id")==revision for e in events(since)):
                break
            time.sleep(.5)
        else:
            raise TimeoutError("Fixture never started ingestion")
        before=datetime.now(timezone.utc)
        result=httpx.post("http://localhost:8000/query",json={"question":"Does the motor policy cover flooding?"},timeout=100).raise_for_status().json()
        after=datetime.now(timezone.utc)
        while time.monotonic()<deadline:
            history=events(since)
            published=[e for e in history if e.get("event")=="document_published" and e.get("document_id")==revision]
            invalid=any(e.get("event")=="ingestion_failure" and e.get("document_id")==bad_id for e in history)
            if len(published)>=2 and invalid:
                break
            time.sleep(1)
        else:
            raise TimeoutError("Duplicate or invalid fixture not processed")
        program="""from rag.common import qurl,call
import sys
print(call('POST',qurl('/points/count'),{'exact':True,'filter':{'must':[{'key':'revision','match':{'value':sys.argv[1]}}]}})['result']['count'])"""
        count=int(subprocess.check_output(["docker","compose","exec","-T","gateway","python","-c",program,revision],text=True))
        started=next(datetime.fromisoformat(e["timestamp"]) for e in history if e.get("event")=="document_started" and e.get("document_id")==revision)
        finished=datetime.fromisoformat(published[0]["timestamp"])
        report=dict(query_id=result["request_id"],cited_answer=result["answer"],query_latency_seconds=result["latency_seconds"],
                    query_during_indexing=before<finished and after>started,
                    invalid_document_logged=invalid,input_copies=2,physical_points=count,chunks_per_copy=published[0]["chunks"])
        assert count==published[0]["chunks"] and not result["abstained"]
    for _ in range(30):
        if httpx.get("http://localhost:8000/documents").json()==initial:
            break
        time.sleep(2)
    else:
        raise RuntimeError("Fixture removal did not restore the original catalog")
    Path("results/ingestion-demo.json").write_text(json.dumps(report,indent=2))
    print(report)


if __name__=="__main__":
    main()
