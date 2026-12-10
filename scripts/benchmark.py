"""Benchmark five concurrency levels with one and two service replicas."""
import argparse
import csv
import json
import os
import subprocess
import time
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
ROLES = ["gateway","embedding","retrieval","generation"]


def prom(expr):
    url = "http://localhost:9090/api/v1/query?"+urlencode({"query":expr})
    result = json.load(urlopen(url,timeout=8))["data"]["result"]
    return float(result[0]["value"][1]) if result else None


def graph(rows,directory):
    for field in ("throughput","successful_rps","p95_ms","error_rate","cpu_cores","memory_mib"):
        series = [[r for r in rows if r["replicas"]==n and r[field] is not None] for n in (1,2,4)]
        maximum = max([r[field] for group in series for r in group]+[.001])
        colors = ["#0072b2","#d55e00","#008659"]
        parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="680" height="320" viewBox="0 0 680 320">',
                 '<rect width="100%" height="100%" fill="white"/>',f'<text x="40" y="25">{field} by concurrent users</text>']
        for i in range(5):
            y=250-48*i
            parts.append(f'<path d="M65 {y} H625" stroke="#ddd"/><text x="3" y="{y}">{maximum*i/4:.2g}</text>')
        for i,u in enumerate((1,10,25,50,100)):
            parts.append(f'<text x="{65+135*i}" y="273">{u}</text>')
        for n,group,color in zip((1,2,4),series,colors):
            if not group:
                continue
            points=" ".join(f'{65+135*(1,10,25,50,100).index(r["users"]):.1f},{250-192*r[field]/maximum:.1f}' for r in group)
            parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="3" points="{points}"/>')
            parts.append(f'<text x="{65+135*(1,2,4).index(n)}" y="303" fill="{color}">{n} replicas</text>')
        (directory/(field+".svg")).write_text("".join(parts)+"</svg>")


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--mode",choices=["real","simulated"],required=True)
    p.add_argument("--seconds",type=int,default=60)
    p.add_argument("--max-replicas",type=int,choices=[2,4],default=2,help="Use 4 on a suitably provisioned benchmark host")
    p.add_argument("--scale-service",choices=ROLES,help="Scale one service while holding the other stages at one replica")
    a=p.parse_args()
    if a.seconds<15:
        p.error("Use at least 15 seconds to cover multiple Prometheus scrapes")
    compose=["docker","compose","-f","compose.yaml"]
    if a.mode=="simulated":
        compose+=["-f","compose.simulated.yaml"]
    suffix="-"+a.scale_service if a.scale_service else ""
    out=ROOT/"results"/("load-"+a.mode+suffix+f"-max{a.max_replicas}")
    out.mkdir(parents=True,exist_ok=True)
    rows=[]
    for count in ((1,2,4) if a.max_replicas==4 else (1,2)):
        scale=[v for role in ROLES for v in ("--scale",f"{role}={count if not a.scale_service or a.scale_service==role else 1}")]
        services=ROLES+(["mock-llm"] if a.mode=="simulated" else [])
        subprocess.run(compose+["up","-d","--wait","--wait-timeout","240",*scale,*services],check=True)
        if not json.load(urlopen("http://localhost:8000/documents",timeout=5)):
            raise RuntimeError("Publish the snapshot before benchmarking")
        time.sleep(5)
        for users in (1,10,25,50,100):
            name=f"r{count}-u{users}.json"
            user=["--user",str(os.getuid())] if hasattr(os,"getuid") else []
            subprocess.run(["docker","run","--rm",*user,"--network","policy-rag_default",
                            "-v",f"{ROOT/'eval'}:/tests:ro","-v",f"{out}:/out",
                            "-e",f"USERS={users}","-e",f"DURATION={a.seconds}s","grafana/k6:0.58.0",
                            "run","--summary-export","/out/"+name,"/tests/load.js"],check=True)
            metrics=json.loads((out/name).read_text())["metrics"]
            online='job=~"gateway|embedding|retrieval|generation"'
            cpu=prom(f'sum(rate(process_cpu_seconds_total{{{online}}}[{a.seconds}s]))')
            mem=prom(f'sum(avg_over_time(process_resident_memory_bytes{{{online}}}[{a.seconds}s]))')
            rows.append(dict(replicas=count,users=users,mode=a.mode,scaled_service=a.scale_service or "all online services",throughput=metrics["http_reqs"]["rate"],
                             successful_rps=metrics["http_reqs"]["rate"]*metrics["checks"]["value"],
                             avg_ms=metrics["http_req_duration"]["avg"],p95_ms=metrics["http_req_duration"]["p(95)"],
                             error_rate=metrics["http_req_failed"]["value"],cpu_cores=cpu,memory_mib=mem/2**20 if mem else None))
            with (out/"summary.csv").open("w",newline="") as f:
                writer=csv.DictWriter(f,fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            graph(rows,out)


if __name__=="__main__":
    main()

