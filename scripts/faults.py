"""Exercise live failover in the local assignment stack. Restore all stopped containers."""
import json
import subprocess
import time
from pathlib import Path
from urllib.request import Request, urlopen

COMPOSE=["docker","compose"]


def docker(*args):
    return subprocess.check_output(["docker",*args],text=True).strip()


def local_query():
    body=json.dumps({"question":"Does the motor policy cover flooding?"}).encode()
    req=Request("http://localhost:8000/query",data=body,headers={"Content-Type":"application/json"})
    with urlopen(req,timeout=100) as res:
        result=json.load(res)
    if result["abstained"] or not result["citations"]:
        raise RuntimeError("Missing cited answer")
    return {"request_id":result["request_id"],"latency":result["latency_seconds"],"answer":result["answer"]}


def main():
    output={}
    baseline=docker("compose","ps","-q","embedding").splitlines()
    try:
        docker("compose","up","-d","--wait","--scale","embedding=2","embedding")
        for service in ["embedding","qdrant1"]:
            container=docker("compose","ps","-q",service).splitlines()[0]
            docker("pause",container)
            try:
                time.sleep(12)
                output[service+"_paused"]=local_query()
            finally:
                docker("unpause",container)
            time.sleep(8)
    finally:
        docker("compose","up","-d","--wait","--scale",f"embedding={len(baseline)}","embedding")
        Path("results/faults.json").write_text(json.dumps(output,indent=2))
    print(json.dumps(output,indent=2))


if __name__=="__main__":
    main()

