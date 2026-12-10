"""Run the predeclared isolated-index parameter comparison on the Actions CPU runner."""
import json
import os
from pathlib import Path

from hosted.hosted_quality import model_metadata
from scripts.parameter_study import CONFIGS, main as study


def main():
    expected = json.loads(Path("/app/study-reference.json").read_text())["configuration"]
    models = model_metadata()
    output = Path("results/generalized-parameter-hosted.json")
    categories = expected["categories"]
    if categories != ["simple", "cross", "irrelevant"] or len(set(CONFIGS)) != 7:
        raise ValueError("The study must retain the prespecified categories and seven configurations.")
    declared = [(512, .1, 5), (256, .1, 5), (1024, .1, 5), (512, 0, 5), (512, .2, 5), (512, .1, 3), (512, .1, 10)]
    if CONFIGS != declared:
        raise ValueError("The independent comparison must use the declared parameter values.")
    for setting in ("PRICE_INPUT_PER_M", "PRICE_OUTPUT_PER_M"):
        if float(os.environ[setting]) != 0:
            raise ValueError("Runner-local inference requires zero provider charges.")
    provenance = {
        "topology": "Isolated exact cosine search with the production reranker, direct private embedding HTTP and runner-local Ollama generation, verification and judging.",
        "cost": "Zero external provider token charges. Runner compute and infrastructure costs excluded.",
        "latency": "Per-case embedding service time plus local search, generation and verification. Excludes model warmup, judge and gateway.",
        "runtime": "GitHub-hosted ubuntu-latest CPU, one evaluation worker",
        "models": models, "context_tokens": 8192, "temperature": 0,
        "price_input_usd_per_million": 0, "price_output_usd_per_million": 0,
        "commit": os.environ["GITHUB_SHA"], "actions_run_id": os.environ["GITHUB_RUN_ID"],
        "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"],
        "dataset": "Three candidate-authored cases selected by category and original order. Repeated measures across seven configurations.",
    }
    result = study(["--out", str(output), "--categories", *categories, "--interval", "0"], provenance)
    report = json.loads(output.read_text())
    configuration = report["configuration"]
    assert configuration["questions"] == expected["questions"]
    assert configuration["corpus_sha256"] == expected["corpus_sha256"]
    assert report["coverage"]["planned"] == report["coverage"]["attempted"] == 21
    for run in report["runs"]:
        assert [r["id"] for r in run["rows"]] == expected["questions"]
    print("Parameter study coverage", report["coverage"], flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
