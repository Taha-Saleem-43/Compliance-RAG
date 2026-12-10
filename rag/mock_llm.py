"""Infrastructure benchmark only. Its responses carry no answer-quality meaning."""
import asyncio
import json
from fastapi import FastAPI

app = FastAPI()


@app.post("/v1/chat/completions")
async def completion(body: dict):
    await asyncio.sleep(0.15)
    payload = json.loads(body["messages"][-1]["content"])
    context = payload["excerpts"]
    if "claims" in payload:
        quote = " ".join(context[0]["text"].split()[:5])
        result = {"proofs":[{"evidence":context[0]["number"],"quote":quote}]}
    else:
        result = {"claims":[{"text":"Synthetic benchmark response.","evidence":[1]}] if context else []}
    return {"choices":[{"message":{"content":json.dumps(result)}}],
            "usage":{"prompt_tokens":0,"completion_tokens":0}}

