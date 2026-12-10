"""One-factor-at-a-time quality study using an isolated cosine index and deployed embeddings."""
import argparse
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
import uuid

import numpy as np

from eval.run import score, summarize
from rag.answer import generate
from rag.common import INDEX_VERSION, MODEL, client
from rag.documents import chunks, digest, pages
from rag.index import TOKENIZER
from rag.ranking import order, product_revisions


CONFIGS = [(512, .10, 5), (256, .10, 5), (1024, .10, 5), (512, 0., 5), (512, .20, 5), (512, .10, 3), (512, .10, 10)]
EMBED = """
import json,sys,time
from rag.common import internal
texts,query=json.load(sys.stdin)
start=time.monotonic()
vectors=[]
for i in range(0,len(texts),8):
    role='embedding' if query else 'offline_embedding'
    vectors.extend(internal(role,'/embed',{'texts':texts[i:i+8],'query':query})['vectors'])
print(json.dumps([vectors,time.monotonic()-start]))
"""


def embed(texts, query=False):
    runner = [sys.executable] if os.getenv('STUDY_PRIVATE_HTTP') == '1' else ['docker', 'compose', 'exec', '-T', 'retrieval', 'python']
    process = subprocess.run([*runner, '-c', EMBED],
                             input=json.dumps([texts,query]),capture_output=True,text=True,
                             encoding="utf-8",check=True,timeout=900)
    vectors, seconds = json.loads(process.stdout.strip().splitlines()[-1])
    return np.asarray(vectors,dtype=np.float32), seconds


def load_corpus(directory):
    documents = {}
    hashes = {}
    cache = Path(".local/study")
    cache.mkdir(parents=True,exist_ok=True)
    for file in sorted(directory.rglob("*")):
        if file.suffix.lower() not in {".pdf",".txt"}:
            continue
        name = file.relative_to(directory).as_posix()
        content = file.read_bytes()
        hashes[name] = digest(content)
        cached = cache/(hashes[name]+".json")
        if not cached.exists():
            cached.write_text(json.dumps(list(pages(content,name))),encoding="utf8")
        documents[name] = json.loads(cached.read_text(encoding="utf8"))
    if not documents:
        raise ValueError("No source files")
    return documents, hashes


def build_index(size, overlap, documents, hashes):
    start = time.monotonic()
    points = []
    for name,document in documents.items():
        for page,text in document:
            for ordinal,(section,excerpt) in enumerate(chunks(text,size,overlap,TOKENIZER)):
                points.append(dict(source=name,revision=hashes[name],page=page,section=section,
                                   text=excerpt,id=f"{hashes[name]}:{page}:{ordinal}:{size}:{overlap}"))
    # Hash the actual ordered passages as well as the model and indexing version.
    cache_key = digest(json.dumps([MODEL,INDEX_VERSION,points],sort_keys=True).encode())
    cache = Path(".local/parameter-vectors")
    cache.mkdir(parents=True,exist_ok=True)
    file = cache/(cache_key+".npz")
    if file.exists():
        with np.load(file,allow_pickle=False) as saved:
            return points,saved["vectors"],float(saved["build_seconds"])
    vectors,_ = embed([p["text"] for p in points])
    elapsed = time.monotonic()-start
    tmp = file.with_suffix(".partial.npz")
    np.savez(tmp,vectors=vectors,build_seconds=elapsed)
    tmp.replace(file)
    return points,vectors,elapsed


def retrieve(question, k, query_vector, points, matrix, names):
    scores = matrix @ query_vector
    groups = product_revisions(question,names)
    window = max(20,3*k)
    ranked = [int(i) for i in np.argsort(-scores) if scores[i]>=float(os.getenv("MIN_SCORE",".35"))]
    candidates = ranked[:window]
    for group in groups:
        candidates.extend([i for i in ranked if points[i]["revision"]==group][:window])
    hits = [dict(points[i],score=float(scores[i])) for i in dict.fromkeys(candidates)]
    return order(question,hits,groups,k)


def persist(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,indent=2)+"\n",encoding="utf8")
    tmp.replace(path)


def update_coverage(report):
    rows = [row for run in report['runs'] for row in run['rows']]
    completed = [row for row in rows if 'error' not in row]
    planned = len(CONFIGS) * len(report['configuration']['questions'])
    report['coverage'] = {
        'planned': planned, 'attempted': len(rows), 'graded': len(completed),
        'errors': len(rows) - len(completed), 'unattempted': planned - len(rows),
    }
    for run in report['runs']:
        graded = [row for row in run['rows'] if 'error' not in row]
        summary = summarize(run['rows'], run['parameters']['top_k'])
        summary['strict_accuracy_graded_only'] = summarize(graded, run['parameters']['top_k'])['strict_accuracy']
        run['summary'] = summary


def measure_retrieval(selected, documents, hashes, output, metadata):
    names = {sha: name for name, sha in hashes.items()}
    vectors, batch_seconds = embed([row['question'] for row in selected], query=True)
    report = {
        'configuration': metadata,
        'query_embedding_batch_seconds': batch_seconds,
        'runs': [],
    }
    for size, overlap, k in CONFIGS:
        points, matrix, build_seconds = build_index(size, overlap, documents, hashes)
        rows = []
        for row, vector in zip(selected, vectors, strict=True):
            started = time.perf_counter()
            hits = retrieve(row['question'], k, vector, points, matrix, names)
            search_ms = (time.perf_counter() - started) * 1000
            expected = {(s['source'], s['page']) for s in row['sources']}
            retrieved = [(hit['source'], hit['page']) for hit in hits]
            matched = len(expected.intersection(retrieved))
            rows.append({
                'id': row['id'], 'category': row['category'], 'search_ms': search_ms,
                'reference_pages': sorted(expected), 'retrieved_pages': retrieved,
                'reference_page_recall': matched / len(expected) if expected else None,
                'reference_page_precision': (sum(ref in expected for ref in retrieved) / max(1, len(retrieved))) if expected else None,
            })
        labelled = [r for r in rows if r['reference_pages']]
        summary = {'reference_labelled_cases': len(labelled),
                   'mean_search_ms': statistics.mean(r['search_ms'] for r in rows)}
        for field in ('reference_page_recall', 'reference_page_precision'):
            summary[field] = statistics.mean(r[field] for r in labelled) if labelled else None
        report['runs'].append({'parameters': {'chunk_size': size, 'overlap': overlap, 'top_k': k},
                               'chunks': len(points), 'vector_bytes': matrix.nbytes,
                               'build_seconds': build_seconds, 'rows': rows, 'summary': summary})
        persist(output, report)
        print('Measured retrieval', size, overlap, k, summary, flush=True)


def main(argv=None, provenance=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data",type=Path,default=Path("data/candidate"))
    parser.add_argument("--questions",type=Path,default=Path("eval/questions.jsonl"))
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--prepare-only",action="store_true",help="Precompute local isolated indexes without any paid provider calls.")
    parser.add_argument("--retrieval-only", action="store_true", help="Measure labelled source/page retrieval without generation or judging. Defaults to all questions.")
    parser.add_argument("--categories",nargs="+",help="Prespecified subset. Default: first question in every category.")
    parser.add_argument("--interval",type=float,default=30.)
    parser.add_argument("--resume",action="store_true",help="Skip already graded rows, retry errors, preserve original config.")
    args = parser.parse_args(argv)
    if args.prepare_only and args.retrieval_only:
        parser.error('Select one study mode.')
    if Path(".env").exists():
        for line in Path(".env").read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key,value=line.split("=",1)
                os.environ.setdefault(key.strip(),value.strip().strip('"').strip("'"))
    questions = [json.loads(line) for line in args.questions.read_text(encoding="utf8").splitlines() if line.strip()]
    first = {}
    for row in questions:
        first.setdefault(row["category"],row)
    selected = [first[c] for c in args.categories] if args.categories else list(first.values())
    documents, hashes = load_corpus(args.data)
    if args.retrieval_only:
        if args.out.exists():
            parser.error('Use a new output path for the retrieval study.')
        selected = selected if args.categories else questions
        metadata = {
            'topology': 'Isolated exact cosine search with production embeddings and reranker. No generator or judge calls.',
            'selection': 'First case per requested category by original order.' if args.categories else 'All questions in file order.',
            'questions': [r['id'] for r in selected], 'questions_sha256': digest(args.questions.read_bytes()),
            'corpus_sha256': hashes, 'embedding': MODEL,
            'metrics': 'Recall counts distinct annotated source/page pairs found. Precision counts retrieved chunks on an annotated page divided by chunks returned. Unlabelled questions are excluded from both means. Page matches do not establish semantic relevance.',
            'timing': 'Search includes exact cosine scoring and reranking. Query embedding batch and original vector-build times are recorded separately. Vector bytes exclude metadata and indexes.',
        }
        measure_retrieval(selected, documents, hashes, args.out, metadata)
        return 0
    names = {sha:name for name,sha in hashes.items()}
    metadata = dict(topology="Isolated exact cosine index plus production reranker, local Docker embedding REST pools, real external generator, verifier and judge.",
                    selection="First row in each specified category by original file order; no score selection.",
                    questions=[r["id"] for r in selected],categories=[r["category"] for r in selected],
                    questions_sha256=digest(args.questions.read_bytes()),corpus_sha256=hashes,
                    generator=os.getenv("LLM_MODEL"),judge=os.getenv("JUDGE_MODEL") or os.getenv("LLM_MODEL"),
                    embedding=MODEL,latency="Per-case local embedding service time + retrieval and generation. Excludes Docker CLI launch, network to a public gateway, and judging.",
                    cost="Application's configured estimate for generation and verification. Excludes judging.",
                    cache="Content-hashed OCR and matrix cache; query embeddings timed once per case then reused. No provider result caching across configurations.")
    data = {"configuration":metadata,"runs":[]}
    if provenance is not None:
        metadata.update(provenance)
    if args.out.exists() and not args.prepare_only:
        if not args.resume:
            parser.error("Use a new --out path or --resume.")
        data=json.loads(args.out.read_text(encoding="utf8"))
        if metadata != data["configuration"]:
            parser.error("Output belongs to a different corpus, selection or model.")
    limits={}
    limits_by_model={}
    minute_errors=0
    def observe(response):
        if response.request.url.host != "api.groq.com":
            return
        limits.clear()
        limits.update({k:v for k,v in response.headers.items() if k.startswith("x-ratelimit-")})
        if response.status_code==429:
            response.read()
            message=response.json().get("error",{}).get("message","").lower()
            limits["period"]="day" if "per day" in message else "minute" if "per minute" in message else "unspecified"
            wait=re.search(r"try again in ([\d.hms]+)",message)
            limits["retry_after"]=wait.group(1).rstrip('.') if wait else response.headers.get("retry-after")
        model=json.loads(response.request.content).get("model")
        limits_by_model[model]=dict(limits)
    client.event_hooks["response"].append(observe)
    if args.prepare_only:
        for size,overlap in dict.fromkeys((s,o) for s,o,_ in CONFIGS):
            points,_,_=build_index(size,overlap,documents,hashes)
            print("Index ready",size,overlap,len(points),flush=True)
        return
    queries={r["question"]:embed([r["question"]],query=True) for r in selected}
    for size,overlap,k in CONFIGS:
        points,matrix,elapsed=build_index(size,overlap,documents,hashes)
        cfg = dict(chunk_size=size,overlap=overlap,top_k=k)
        run = next((a for a in data["runs"] if a["parameters"]==cfg),None)
        if run is None:
            run = dict(parameters=cfg,chunks=len(points),vector_bytes=matrix.nbytes,build_seconds=elapsed,rows=[])
            data["runs"].append(run)
        rows={r["id"]:r for r in run["rows"]}
        def ask(question,top_k):
            vectors,embed_seconds=queries[question]
            start=time.monotonic()
            context=retrieve(question,top_k,vectors[0],points,matrix,names)
            result=generate(question,context)
            return dict(result,contexts=context,request_id=str(uuid.uuid4()),latency_seconds=embed_seconds+time.monotonic()-start)
        for row in selected:
            if row["id"] in rows and "error" not in rows[row["id"]]:
                continue
            start=time.monotonic()
            result=score(row,None,k,ask=ask)
            rows[row["id"]]=result
            run["rows"]=[rows[q["id"]] for q in selected if q["id"] in rows]
            update_coverage(data)
            data["last_provider_limits"]=dict(limits)
            data["last_limits_by_model"]=limits_by_model
            persist(args.out,data)
            print(cfg,row["id"],result.get("error","graded"),flush=True)
            if limits.get("period")=="minute" and "error" in result:
                minute_errors+=1
            elif "error" not in result:
                minute_errors=0
            if limits.get("period")=="day" or minute_errors>=2:
                print("Provider quota stop:",limits.get("period"),limits.get("retry_after"),flush=True)
                return 2
            time.sleep(max(0,args.interval-(time.monotonic()-start)))
    return int(any("error" in r for run in data["runs"] for r in run["rows"]))


if __name__=="__main__":
    raise SystemExit(main())
