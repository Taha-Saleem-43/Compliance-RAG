"""Read-only acceptance checks for the Compose deployment and shared Grafana dashboard."""
import argparse
import collections
import json
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def docker(*args):
    return subprocess.check_output(["docker", "compose", *args], text=True)


def verify_routing(client, gateway):
    tag = "verify-" + uuid.uuid4().hex[:12]
    for number in range(12):
        client.get(gateway + "/documents", headers={"X-Request-ID": f"{tag}-{number}"}).raise_for_status()
    logs = docker("logs", "--since", "2m", "gateway")
    return collections.Counter(
        line.split("|", 1)[0].strip() for line in logs.splitlines()
        if tag in line and '"request"' in line
    )


def verify_public_dashboard(client, public_url):
    client.get(public_url).raise_for_status()
    parsed = urlsplit(public_url)
    api = parsed.scheme + "://" + parsed.netloc + parsed.path.replace("/public-dashboards/", "/api/public/dashboards/")
    client.get(api).raise_for_status()
    end = int(time.time() * 1000)
    query = {"timeRange": {"from": str(end - 3600000), "to": str(end), "timezone": "utc"},
             "intervalMs": 15000, "maxDataPoints": 200}
    panels = {}
    for number in (1, 20):
        response = client.post(api + f"/panels/{number}/query", json=query).raise_for_status().json()
        entries = response.get("results", {})
        panels[str(number)] = bool(entries) and all(not value.get("error") for value in entries.values())
    return panels


def storage_and_logs():
    # Qdrant and Loki are private to the Compose network.
    probe = """import json
import httpx
from rag.common import COLLECTION
with httpx.Client(timeout=12) as client:
    cluster = client.get("http://qdrant1:6333/collections/" + COLLECTION + "/cluster").raise_for_status().json()["result"]
    peers = client.get("http://qdrant1:6333/cluster").raise_for_status().json()["result"]["peers"]
    labels = client.get("http://loki:3100/loki/api/v1/label/service/values", params={"since":"24h"}).raise_for_status().json()["data"]
    shards = cluster["local_shards"] + cluster["remote_shards"]
    print(json.dumps({"peers": len(peers), "shards": cluster["shard_count"], "loki_services": labels,
                      "copies": [{"shard_id": s["shard_id"], "state": s["state"]} for s in shards]}))
"""
    return json.loads(docker("exec", "-T", "retrieval", "python", "-c", probe))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=Path("data/candidate/manifest.json"),
                        help="Expected published files, in the same format as the candidate manifest.")
    parser.add_argument("--public-url", required=True, help="Current Grafana public dashboard URL.")
    args = parser.parse_args()
    expected = {item["file"] for item in json.loads(args.manifest.read_text(encoding="utf8"))}
    gateway = "http://127.0.0.1:8000"
    prometheus = "http://127.0.0.1:9090/api/v1/"
    public = args.public_url
    with httpx.Client(timeout=25) as client:
        docs = client.get(gateway + "/documents").raise_for_status().json()
        distribution = verify_routing(client, gateway)
        targets = client.get(prometheus + "targets").raise_for_status().json()["data"]["activeTargets"]
        groups = client.get(prometheus + "rules").raise_for_status().json()["data"]["groups"]
        alerts = [rule["name"] for group in groups for rule in group["rules"] if rule["type"] == "alerting"]
        panels = verify_public_dashboard(client, public)
    storage = storage_and_logs()
    copies = collections.Counter(s["shard_id"] for s in storage["copies"] if s["state"] == "Active")
    services = {"gateway", "retrieval", "generation", "ingestion", "embedding", "offline_embedding"}
    checks = {
        "balanced": len(distribution) >= 2 and sum(distribution.values()) == 12,
        "sources": bool(expected) and {doc["source"] for doc in docs} == expected and all(doc["chunks"] > 0 for doc in docs),
        "targets": bool(targets) and all(target["health"] == "up" for target in targets),
        "alerts": len(alerts) >= 3,
        "persistence": storage["peers"] == 3 and storage["shards"] == 2 and copies == {0: 2, 1: 2},
        "central_logs": services.issubset(storage["loki_services"]),
        "public_panels": all(panels.values()),
    }
    result = {"timestamp": datetime.now(timezone.utc).isoformat(), "documents": docs,
              "gateway_request_distribution": distribution, "alerts": alerts,
              "prometheus_targets": [{"job": t["labels"]["job"], "health": t["health"]} for t in targets],
              "external_grafana": public, "external_panel_queries": panels, **storage, "checks": checks}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    print(checks)
    return int(not all(checks.values()))


if __name__ == "__main__":
    raise SystemExit(main())
