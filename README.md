# Insurance policy question answering

[Published evaluation dashboard](https://taha-saleem-43.github.io/Compliance-RAG/) · [GitHub repository](https://github.com/Taha-Saleem-43/Compliance-RAG)

The published page links to the externally shared Grafana dashboard. GitHub Pages serves the measurements independently of the development computer. The live panels require Grafana, its data sources and the Cloudflare tunnel to remain running. A new Quick Tunnel receives a new address.

This project implements the two RAG pipelines in the MLOps assignment. The bundled development corpus contains five UBL policy wordings, including three image-only PDFs. The offline worker applies English OCR to scanned pages. Document references use **one-based PDF page numbers**.

## Deploy

Install Docker Desktop with Linux containers or Docker Engine and the Compose plugin. Initial deployment requires internet access to pull images, download the embedding model and reach the LLM provider. The host needs free ports 8000, 3000 and 9090. Run the following from the repository root.

1. Copy `.env.example` to `.env` for a fresh checkout. Fill in `GRAFANA_PASSWORD`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` and the provider's token prices. The generation endpoint must support OpenAI-compatible chat completions and JSON object mode. For Groq use `https://api.groq.com/openai/v1` and a chat model available to your account. Keep the private configuration local.
2. Set `DATA_DIR` to the instructor-approved folder of PDFs or UTF-8 text files. The default is `./data/candidate`. The hashes and source URLs for that public snapshot are in [the manifest](data/candidate/manifest.json). Match the hashes before treating a teacher snapshot as equivalent. The public evaluation references apply to these exact documents.
3. Start the stack and follow publication progress.

```sh
docker compose up --build -d
docker compose ps
docker compose logs -f ingestion
```

The gateway becomes available before ingestion finishes. Check [indexed documents](http://localhost:8000/documents) for all expected files before evaluating. To ingest an additional file, copy it into the mounted directory using a temporary extension and rename it once copying is complete. Workers automatically scan subdirectories. Replacing a file publishes its new revision once all chunks have been acknowledged. Removing a file withdraws it from search on the next scan.

## API and dashboard

Open the [interactive API](http://localhost:8000/docs) to submit a `POST /query`. Use a nonblank `question`, optional `top_k` from 1 to 20 (default 5), and optional `include_context` for evaluation.

```json
{"question":"Does the motor policy cover flood damage?","top_k":5,"include_context":false}
```

The response includes the answer, abstention flag, numbered citations with source, PDF page, section and chunk ID, retrieved count, request ID, generation token usage, estimated USD cost and application latency. A successful abstention returns HTTP 200. Input validation returns 422. An unavailable upstream returns 503. A request ID also travels in the `X-Request-ID` response header. `GET /health` checks gateway process availability. `GET /documents` lists published revisions and chunk counts.

Open [Grafana](http://localhost:3000/d/policy-rag) with user `admin` and the configured password. The provisioned dashboard includes service metrics and centrally collected Docker logs. In Explore select Loki and run `{service="gateway"} | json` or filter by `request_id`. [Prometheus targets](http://localhost:9090/targets) shows scrape health and [alerts](http://localhost:9090/alerts) shows the three alert rules. These are local deployment URLs.

## Architecture

```mermaid
flowchart LR
  PDF[Policy snapshot] --> I[Ingestion workers and OCR]
  I --> OE[Offline embedding replicas]
  OE --> I
  I --> V[(Qdrant cluster)]
  I --> C[(Published revision catalog)]
  U[Client] --> LB[HAProxy]
  LB --> G[FastAPI gateway replicas]
  G --> R[Retrieval replicas]
  R --> QE[Query embedding replicas]
  R --> V
  R --> C
  G --> A[Generation replicas]
  A --> L[LLM API]
  P[Prometheus] --> S[Service and container metrics]
  D[Grafana] --> P
  D --> K[Loki]
  T[Alloy Docker logs] --> K
```

The Compose services share one application image with distinct roles. HAProxy resolves replica IPs through Docker DNS and round-robins healthy backends. Qdrant has three persistent peers, two shards and a requested replication factor of two. Use the collection cluster endpoint to verify actual placement. The gateway and retrieval use the shared SQLite catalog to exclude unpublished, superseded or removed revisions. This catalog and the ingestion lock directory reside on one Docker volume. Single-host Compose is the supported topology. For multi-host deployment these coordination mechanisms need a shared transactional store.

```sh
docker compose up -d --scale gateway=2 --scale retrieval=2 --scale generation=2 --scale embedding=2
docker compose up -d --scale ingestion=2 --scale offline_embedding=2
```

## Evaluation and submission evidence

Use Python 3.12. Create a virtual environment and install dependencies with `python -m pip install -r requirements.txt`. Run the commands below from the project root. The judge can use separate `JUDGE_BASE_URL`, `JUDGE_MODEL` and `JUDGE_API_KEY` settings. The default uses the generation provider. Evaluation sends the retrieved policy excerpts to that endpoint.

```sh
python -m unittest discover -s tests
python -m eval.run --questions eval/questions.jsonl --top-k 3 --workers 1 --out results/my-evaluation.json
python -m scripts.experiments --workers 1
python -m scripts.benchmark --mode simulated --seconds 60
python -m scripts.benchmark --mode simulated --scale-service gateway --seconds 15
```

The [50-case reference set](eval/questions.jsonl) contains 15 factual, 10 conditional, 10 cross-document, 5 exclusion, 5 unanswerable and 5 irrelevant questions. Each answerable case identifies the document and page. A human reviewer should sign off on these references against the instructor's edition. For another snapshot, provide matching references with `--questions` and pass the same corpus directory to `scripts.experiments --data`.

For a teacher run, set `DATA_DIR` in your local `.env` to the teacher's corpus, run `docker compose up -d ingestion`, and wait for `GET /documents` to list the expected files and revisions. Keep the teacher's question and reference file outside the ingestion folder. Use the same JSONL fields as the candidate file: a unique `id`, `category`, `question`, `reference_answer`, and `sources` with filenames and one-based PDF pages. The evaluator recognizes `unanswerable` and `irrelevant` as the two negative categories. Use a new output filename for each run.

On Windows, run the evaluator with `.venv\Scripts\python.exe` from the repository root. Read `summary.strict_accuracy` for full-credit answers and correct abstentions divided by **all** questions. Errors and partial answers earn zero on that measure. Read `summary.correctness` for the mean judge score on successfully graded answerable questions. Review `rows` for individual answers, citations, retrieved pages, abstentions and errors. A nonzero exit code means at least one case failed; the result file retains the other cases.

The evaluator stores per-question answers, citations' retrieval identifiers, application latency, error count, semantic quality metrics and two separate abstention rates. The parameter runner changes the ingestion configuration and waits for exact revision hashes before querying. It compares seven configurations varying token size, overlap and top-k. The load runner compares 1 and 2 replicas of each online service under 1, 10, 25, 50 and 100 users, saving raw k6 summaries, CSV and SVG charts in separate mode directories. The simulated endpoint emits representative response structure with fixed delay and zero token usage. To run paid-provider load tests, select `--mode real`. Account rate limits apply. To restore ordinary service after simulated testing:

```sh
docker compose up -d --scale gateway=1 --scale embedding=1 --scale retrieval=1 --scale generation=1 generation gateway embedding retrieval
```

To run the evaluator inside its own container, use `docker compose --profile tools run --rm evaluate`. For a lower-memory quality study, install `qdrant-client==1.14.3` in the Python environment and run `python -m eval.local_quality`. The latter uses an in-process Qdrant collection and real provider calls. Set `JUDGE_MODEL` to a separately available judge model and configure `EVAL_INTERVAL` in seconds to respect the provider's token limit. Its measurements exclude service networking and load balancing.

The online retriever expands the candidate pool for explicitly named products, then combines vector similarity with a BM25 term score and selects evidence from each matched product for comparisons. Evaluation prompts and reference answers are separate from indexing and serving.

Definition and territory questions also give weight to matching clause headings. When a claim-document question names multiple policies, the generator reads each policy separately and preserves its citation numbers. For linked procedural obligations within a single policy, it can select complete source sentences to preserve qualifications and follow-on duties. Abstaining responses include an `abstention_reason` identifying the generator or evidence check that stopped the answer.

For Python-only OCR on a fresh machine, install Tesseract's English language data and point `TESSDATA_PREFIX` at the directory containing `eng.traineddata`. The Docker image already includes this prerequisite. The exact-cosine parameter study runs with `python -m eval.retrieval_study`; pass `--model-path` to use an existing FastEmbed-compatible model directory.

[Technical report and measured results](REPORT.md) · [Candidate source index](https://ublinsurers.com/media/policy-wordings)

For live demonstrations on the candidate snapshot, run `python -m scripts.faults` to exercise replica failover and `python -m scripts.ingestion_demo` to test OCR, duplicate handling, malformed input and concurrent query availability. Both scripts restore their temporary changes. Run `python -m eval.live_retrieval` to audit retrieval against every answerable case without LLM calls.

