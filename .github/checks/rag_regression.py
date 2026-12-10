"""Offline CI regression fixtures and consistency checks for public quality results."""
from pathlib import Path
import json
import math
from unittest.mock import patch

from fastapi.testclient import TestClient

from eval.run import summarize
from rag import answer, ranking, service


def check_gateway():
    # Fixed embeddings (tied scores) isolate the lexical ranker. The fixture
    # provider deliberately attaches a claim to a nonexistent source.
    contexts = [
        dict(id="a", revision="r", source="guide.txt", page=1,
             score=0.8, text="Store the optical sensor indoors."),
        dict(id="b", revision="r", source="guide.txt", page=2,
             score=0.8, text="Recalibrate the barometer every six months."),
    ]

    def dispatch(role, route, payload):
        if role == "retrieval":
            if payload["question"] == "No indexed documents":
                return {"contexts": []}
            return {"contexts": ranking.order(payload["question"], contexts, [], payload["top_k"])}
        assert role == "generation" and route == "/generate"
        return answer.generate(payload["question"], payload["contexts"])

    with TestClient(service.app) as client, patch.object(service, "internal", side_effect=dispatch):
        # Supply deterministic model outputs; the actual selector, verifier
        # validation, provenance assembly and HTTP gateway run unmodified.
        quote = contexts[1]["text"]
        claim = {"claims": [{"text": quote, "evidence": [1]}]}
        proof = {"proofs": [{"claim": 1, "spans": [1]}]}
        with patch.object(answer, "completion", side_effect=[(claim, {}, 0), (proof, {}, 0)]):
            response = client.post("/query", json={
                "question": "How often should a barometer be recalibrated?", "top_k": 1, "include_context": True,
            })
            response.raise_for_status()
            result = response.json()
            assert [c["id"] for c in result["contexts"]] == ["b"], "Top-1 retrieval regression"
            assert not result["abstained"] and result["answer"] == quote + " [1]", "Grounded answer regression"
            assert result["citations"][0]["id"] == "b" and result["citations"][0]["quotes"] == [quote], "Grounding regression"
        with patch.object(answer, "completion", return_value=({"claims": [{"text": "Unsupported.", "evidence": [2]}]}, {}, 0)):
            response = client.post("/query", json={"question": "How often should a barometer be recalibrated?", "top_k": 1})
            assert response.status_code == 502, "Gateway accepted an out-of-range citation"
        with patch.object(answer, "completion", side_effect=AssertionError("Unexpected provider call")):
            response = client.post("/query", json={"question": "No indexed documents"})
            response.raise_for_status()
            assert response.json()["abstained"] and not response.json()["citations"], "Empty-context abstention regression"
    print("Passed offline gateway retrieval, invalid-citation, and abstention checks.")


def check_report(path):
    report = json.loads(path.read_text(encoding="utf-8"))
    rows = report["rows"]
    saved = report["summary"]
    assert rows and len({row["id"] for row in rows}) == len(rows), f"Missing or duplicate rows in {path}"
    for name, computed in summarize(rows, saved["top_k"]).items():
        recorded = saved[name]
        if computed is None:
            assert recorded is None, f"{path} {name}: expected null"
        else:
            assert math.isclose(recorded, computed, rel_tol=1e-9, abs_tol=1e-9), f"{path} {name}: {recorded} != {computed}"
    for row in rows:
        if "error" in row:
            continue
        retrieved = {(item["id"], item["source"], item["page"]) for item in row["retrieved"]}
        cited = {(item["id"], item["source"], item["page"]) for item in row["citations"]}
        assert cited <= retrieved, f"{path}: untraceable citation in {row['id']}"
        assert bool(cited) != row["abstained"], f"{path}: inconsistent abstention in {row['id']}"
    print(f"Validated {len(rows)} public evaluation rows in {path}.")


if __name__ == "__main__":
    check_gateway()
    check_report(Path("results/quality-claims.json"))
    for name in ("quality-generalized.json", "quality-holdout.json",
                 "quality-hosted-candidate.json", "quality-hosted-holdout.json"):
        path = Path("results") / name
        if path.exists():
            check_report(path)
