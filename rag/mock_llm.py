"""Infrastructure benchmark only. Its responses carry no answer-quality meaning."""
import asyncio
import json
from fastapi import FastAPI

app = FastAPI()


@app.post("/v1/chat/completions")
async def completion(body: dict):
    await asyncio.sleep(0.15)
    context = json.loads(body["messages"][-1]["content"])["excerpts"]
    claims = [{"text":"Synthetic benchmark response.","evidence":[1]}] if context else []
    return {"choices":[{"message":{"content":json.dumps({"claims":claims})}}],
            "usage":{"prompt_tokens":0,"completion_tokens":0}}

