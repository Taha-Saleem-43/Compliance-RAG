"""Run the existing live-gateway evaluator using CPU inference on one Actions runner."""
import hashlib
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

import httpx
from eval.run import evaluate, summarize

DATASETS = {"candidate": ("eval/questions.jsonl", 50), "holdout": ("eval/holdout-v1.jsonl", 10)}
TOP_K = 3
GATEWAY = "http://router:8000"
OLLAMA = "http://ollama:11434"


def load_snapshot():
    directory = Path("data/candidate")
    manifest = json.loads((directory / "manifest.json").read_text())
    for document in manifest:
        assert hashlib.sha256((directory / document["file"]).read_bytes()).hexdigest() == document["sha256"]
    expected = {r["file"] for r in manifest}
    for _ in range(120):
        try:
            snapshot = httpx.get(GATEWAY + "/documents", timeout=8).raise_for_status().json()
            if {r["source"] for r in snapshot} == expected and all(r["chunks"] > 0 for r in snapshot):
                return snapshot, manifest
        except httpx.HTTPError:
            pass
        time.sleep(5)
    raise RuntimeError("Live gateway did not publish all five checked-in PDF revisions")


def model_metadata():
    assert {os.environ["LLM_BASE_URL"], os.environ["JUDGE_BASE_URL"]} == {OLLAMA + "/v1"}
    models = [os.environ["LLM_MODEL"], os.environ["JUDGE_MODEL"]]
    tags = httpx.get(OLLAMA + "/api/tags", timeout=15).raise_for_status().json()["models"]
    details = {t["name"].lower(): t for t in tags}
    for model in models:
        info = details[model.lower()]
        assert info["details"]["quantization_level"].upper() == "Q4_K_M"
        # Exercise the same OpenAI-compatible transport before the measured requests.
        payload = {"model": model, "messages": [{"role":"user", "content":"Return a JSON object with ok set to true."}],
                   "temperature":0, "response_format":{"type":"json_schema","json_schema":{"name":"probe","strict":True,
                       "schema":{"type":"object","properties":{"ok":{"type":"boolean"}},"required":["ok"],"additionalProperties":False}}}}
        result = httpx.post(OLLAMA + "/v1/chat/completions", json=payload, timeout=240).raise_for_status().json()
        assert json.loads(result["choices"][0]["message"]["content"]) == {"ok": True}
    records = [details[m.lower()] for m in models]
    assert records[0]["digest"] != records[1]["digest"]
    return {"generator_and_verifier": records[0], "judge": records[1],
            "runtime_version":httpx.get(OLLAMA + "/api/version", timeout=15).raise_for_status().json()["version"]}


def main():
    models = model_metadata()
    snapshot, manifest = load_snapshot()
    github = os.environ
    errors = 0
    seen_questions = set()
    for name, (path, count) in DATASETS.items():
        source = Path(path)
        questions = [json.loads(line) for line in source.read_text(encoding="utf8").splitlines() if line.strip()]
        ids = [item["id"] for item in questions]
        assert len(ids) == len(set(ids)) == count
        texts = {item["question"].strip().casefold() for item in questions}
        assert len(texts) == count and not seen_questions.intersection(texts)
        seen_questions.update(texts)
        out = Path(f"results/quality-hosted-{name}.json")
        start = time.monotonic()
        summary = evaluate(path, GATEWAY, TOP_K, 1, out, snapshot=snapshot)
        report = json.loads(out.read_text(encoding="utf8"))
        rows = report["rows"]
        assert [r["id"] for r in rows] == ids and summary == summarize(rows, TOP_K)
        for question, row in zip(questions, rows):
            row.update({key: question[key] for key in ("question", "reference_answer", "sources")})
        report["configuration"].update({
            "dataset":{"name":name,"path":path,"sha256":hashlib.sha256(source.read_bytes()).hexdigest(),
                       "categories":dict(Counter(q["category"] for q in questions)), "teacher_dataset":False},
            "models":models, "runner":"GitHub-hosted ubuntu-latest CPU, one worker",
            "context_tokens":8192, "temperature":0, "structured_output":"JSON schema at temperature zero",
            "corpus_manifest":manifest, "commit":github["GITHUB_SHA"], "actions_run_id":github["GITHUB_RUN_ID"], "run_attempt":github["GITHUB_RUN_ATTEMPT"],
            "elapsed_seconds":round(time.monotonic()-start,3),
            "cost_basis":"Zero external provider token charges. Runner compute and infrastructure costs excluded.",
            "evaluation":"Candidate-authored references scored by an independent model. Strict accuracy uses every case in the denominator.",
        })
        out.write_text(json.dumps(report, indent=2), encoding="utf8")
        errors += summary["errors"]
        print(f"{name}: {count - summary['errors']}/{count} cases scored.", flush=True)
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
