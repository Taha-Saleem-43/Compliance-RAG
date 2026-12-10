# Policy Atlas · Insurance policy RAG

Ask questions about an indexed policy collection and inspect the PDF page and source text behind each answer. For grading, start with the [technical report (PDF)](output/pdf/technical%20report.pdf), [engineering evidence](REPORT.md), [50 questions and reference answers](eval/questions.jsonl), and [recorded evaluation results](#recorded-evaluation-results).

The [public Grafana dashboard](https://clevermeadow2695.grafana.net/public-dashboards/0a3b7a0be69d47ebbba245c7df828547) opens without an account. It shows telemetry from the shared deployment. A fresh clone starts its own local Grafana instance.

## Run the system

Use Docker Desktop with Linux containers or Docker Engine with Compose. Allow internet access for the first image and BGE model downloads and for provider calls. Ports 8000, 3000 and 9090 must be available on the host.

On Windows, start Docker Desktop, then run these commands in PowerShell for a fresh checkout:

```powershell
git clone https://github.com/Taha-Saleem-43/Compliance-RAG.git
cd Compliance-RAG
Copy-Item .env.example .env
notepad .env
```

1. Choose your own `GRAFANA_PASSWORD` for the local `admin` login. Set `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` for a provider with available quota. The endpoint must support OpenAI-compatible chat completions with JSON output. Set `PRICE_INPUT_PER_M` and `PRICE_OUTPUT_PER_M` to the generator's USD rates per million tokens. Generation and verification use the same model. Verification can use a separate credential through `VERIFIER_API_KEY`.
2. For grading, set `JUDGE_MODEL`, `JUDGE_API_KEY` and optionally `JUDGE_BASE_URL`. Unset values fall back to the corresponding generator settings. The reported Groq diagnostic used GPT-OSS 20B for generation and verification and GPT-OSS 120B for grading. Keep credentials in the local environment.
3. Set `DATA_DIR` to the PDF or UTF-8 text collection. The default contains five public UBL policy wordings, three of which require OCR. The manifest identifies the exact candidate edition. References use one-based PDF pages. [Corpus manifest](data/candidate/manifest.json)
4. Save `.env`. From the repository root, run the following commands for a single-replica deployment. To reproduce the two-replica demonstration, append `--scale gateway=2 --scale retrieval=2 --scale generation=2 --scale embedding=2` to the first command.

```sh
docker compose up --build -d --wait
docker compose ps
docker compose logs --tail 50 ingestion
```

Wait for every expected source to appear in the published catalog. On the default 512-token, 10%-overlap candidate configuration, five documents have 98 active chunks. The gateway's health endpoint indicates process availability. The catalog shows which revisions are searchable. [Published documents](http://localhost:8000/documents) · [Health endpoint](http://localhost:8000/health)

## Ask a question

To use the browser chatbot with the running stack, run `docker compose -f compose.yaml -f compose.chat.yaml up -d chatbot` and open [Policy Assistant](http://localhost:8083). Select a sample question or enter your own. Open a numbered citation to see its source and page. Upload a PDF to ask about it in the current tab.

Open the local API, expand `POST /query`, select **Try it out**, enter a question, and select **Execute**. Set `top_k` from 1 to 20 (default 5), and request `include_context` to inspect the passages considered. [Interactive API](http://localhost:8000/docs)

```json
{
  "question": "Does the motor wording cover flood damage?",
  "top_k": 3,
  "include_context": true
}
```

Match each numbered claim to the citation's source, PDF page, section, chunk ID and supporting quote. An HTTP 200 with `abstained: true` means the system withheld an answer because retrieval, generation or verification found insufficient support. Inspect `abstention_reason` and the retrieved passages. Provider and validation failures carry error responses. The `request_id` connects a request to its service logs. Responses also include application latency, token usage and estimated inference cost.

If the query returns HTTP 503, run `docker compose logs --since 5m gateway retrieval generation`. An `upstream_failure` with status 429 in the generation logs means the model provider rate-limited the request. Wait for quota to reset or configure a provider with available quota in `.env` and run `docker compose up -d generation`. Retry the example before starting the full evaluation.

## Inside the two pipelines

```mermaid
flowchart LR
  PDF[Policy documents] --> I[Ingestion and OCR]
  I --> OE[Offline embedding replicas]
  OE --> I
  I --> V[(Qdrant cluster)]
  I --> C[(Published revisions)]
  U[Client] --> LB[HAProxy]
  LB --> G[Gateway replicas]
  G --> R[Retrieval replicas]
  R --> QE[Online embedding replicas]
  R --> V
  R --> C
  G --> A[Generation and evidence verification]
  A --> L[LLM provider]
  D[Grafana] --> P[Prometheus]
  D --> K[Loki]
  T[Alloy collects Docker logs] --> K
```

The ingestion workers scan subdirectories, OCR scanned pages, split text using tokenizer offsets and write versioned BGE vectors to Qdrant. Copy new files with a temporary extension and rename them when complete. Workers publish a replacement revision after all of its chunks are acknowledged. Removal withdraws the file on the next scan. Named volumes hold the shared revision catalog, model cache and each of the three Qdrant peers. The single-host catalog and worker locks would need a shared transactional equivalent for multi-host deployment.

HAProxy balances healthy replicas. Retrieval combines dense similarity with a BM25 term score and uses distinctive words from document filenames to prioritize explicitly named sources. The same claim-generation and span-verification instructions apply to every question. The online request accepts a question and retrieval settings. The evaluator separately holds question IDs, reference answers and expected source pages. [Ranking](rag/ranking.py) · [Claim generation and verification](rag/answer.py) · [Evaluator](eval/run.py)

## Evaluate a corpus

Use Python 3.12. The examples below use PowerShell. On Unix, substitute `python3` and `.venv/bin/python`. The local evaluator sends answers, questions and policy excerpts to the configured judge.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m eval.run --questions eval/questions.jsonl --workers 1 --top-k 3 --out .local/candidate-run.json
```

The 50 public development questions cover 15 factual, 10 conditional, 10 cross-document, five exclusion, five unanswerable and five irrelevant cases. Ten further questions were authored separately by AI on the same corpus after the serving code was frozen and were withheld from implementation. They provide a small diagnostic. Instructor evaluation and independent human reference sign-off remain open. [Development references](eval/questions.jsonl) · [Frozen-code diagnostic references](eval/holdout-v1.jsonl) · [Reference audit](results/reference-review.json)

**To evaluate an instructor dataset**

1. Freeze the code revision, corpus hashes, model IDs, token settings and scoring criteria before opening the questions. Set `DATA_DIR` to the approved document folder. Run `docker compose up -d ingestion` and verify that the catalog contains exactly the expected sources and revisions.
2. Keep the instructor's reference file outside the ingestion folder. Supply one JSON object per line with a unique `id`, `category`, `question`, `reference_answer` and `sources`. Each source has `source` and a one-based `page`. Use `unanswerable` or `irrelevant` for the respective negative controls.
3. Run the command below with the actual private path and a fresh output filename. One worker and `EVAL_INTERVAL` pacing reduce rate-limit pressure. A nonzero exit code identifies a run containing errors. Preserve the initial output and label any subsequent retry.

```powershell
.\.venv\Scripts\python.exe -m eval.run --questions D:\exam\questions.jsonl --workers 1 --top-k 3 --out .local/teacher-run.json
```

Use `summary.strict_accuracy` for full-credit answers and correct abstentions divided by **all attempted cases**. A partial answer or provider error earns zero. Semantic means use only successfully graded answerable cases. An abstention on an answerable case earns zero correctness, relevancy and faithfulness. Negative cases have separate abstention rates. Inspect `rows` for each case, then verify cited pages and qualifications against the documents. The report explains the metrics and denominators. [Metric definitions and results](REPORT.md)

**To evaluate without a paid-provider quota**, open the repository’s Actions tab, select **Hosted open-model quality evaluation**, select **Run workflow**, and choose the branch containing the workflow. It starts the real HTTP gateway and runs the public candidate and diagnostic sets against quantized Qwen2.5 3B for generation and verification and Llama 3.2 3B for judging, using one hosted CPU runner and top-k 3. Download the `hosted-open-model-evaluation` artifact for case rows, model digests, corpus hashes and run metadata. Zero external token charges exclude runner compute. The alternative model pair defines a separate experiment. [Hosted quality workflow](.github/workflows/hosted-quality.yml)

## Recorded evaluation results

| Experiment | Recorded result | Evidence |
|---|---|---|
| Assignment questions, Groq | Four of 50 questions received grades. Three earned full credit (6% across all attempts). API requests for the other 46 ended before grading. | [Case results](results/quality-generalized.json) |
| Separate ten-question diagnostic, Groq | All 10 received grades and nine earned full credit (90%). These AI-authored cases used the same corpus. | [Diagnostic results](results/quality-holdout.json) |
| Retrieval configuration study | Seven configurations were tested. With 512-token chunks, 10% overlap and top-k 5, mean reference-page recall was 90.42%, precision was 30%, and mean search time was 24.10 ms across 40 labeled cases. | [Retrieval measurements](results/generalized-parameter-retrieval.json) |
| End-to-end configuration study, Groq | The first request failed and 20 of the 21 planned question/configuration pairs were unattempted. This run yielded no graded answers for comparing configurations. | [Study coverage](results/generalized-parameter-study.json) |
| Concurrency and scaling | The hosted run measured 15 combinations using simulated generation and real embedding and retrieval. At two replicas per online service and 100 concurrent users, it recorded 53.08 successful requests/s, 2.38 s P95 latency and zero request errors. | [All load measurements](results/load-simulated-max4/summary.csv) |

## Monitor and benchmark

Open the provisioned Insurance Policy QA dashboard in local Grafana on port 3000 using `admin` and the configured password. Use the time picker to include a test run. Inspect P95 and per-stage latency, request rates, error rates, CPU, memory, provider tokens and costs. In Explore select Loki and query `{service="gateway"} | json`, then filter by the API request ID. Prometheus exposes target health and the high-latency, high-error-rate and unavailable-service alert rules. [Prometheus targets](http://localhost:9090/targets) · [Alert rules](http://localhost:9090/alerts)

Use the candidate collection for these demonstrations. Each load test changes the running deployment. Keep the local host at one or two replicas per role. Offline embedding and ingestion can be scaled separately with `docker compose up -d --scale ingestion=2 --scale offline_embedding=2 ingestion offline_embedding`.

| Measurement | Command from the project root |
|---|---|
| Deployment, external Grafana panels, cluster placement, logs and load balancing | `python -m scripts.verify_deployment --public-url "$env:GRAFANA_PUBLIC_URL" --out .local/deployment-check.json` |
| Embedding and Qdrant replica interruption | `python -m scripts.faults` |
| Ingestion during queries, duplicate and malformed files | `python -m scripts.ingestion_demo` |
| Retrieval on the 40 answerable development cases | `python -m eval.live_retrieval` |
| Seven retrieval configurations, all candidate questions and reference-page coverage | `python -m scripts.parameter_study --retrieval-only --data data/candidate --questions eval/questions.jsonl --out .local/retrieval-study.json` |
| Isolated exact cosine, production reranker, generator, verifier and judge across seven settings | `python -m scripts.parameter_study --data data/candidate --questions eval/questions.jsonl --categories simple cross irrelevant --interval 30 --out .local/parameter-run.json` |
| Seven end-to-end configurations through the gateway, with live reindexing | `python -m scripts.experiments --data data/candidate --questions eval/questions.jsonl --workers 1` |
| k6 with simulated inference, 1 and 2 replicas, 1/10/25/50/100 users | `python -m scripts.benchmark --mode simulated --max-replicas 2 --seconds 60` |
| k6 with only the gateway scaled | `python -m scripts.benchmark --mode simulated --scale-service gateway --max-replicas 2 --seconds 60` |

The examples in the table assume an activated virtual environment. For the external Grafana check, set GRAFANA_PUBLIC_URL to the current public dashboard address. For local Python OCR, install English Tesseract data and set `TESSDATA_PREFIX` to the folder containing `eng.traineddata`. The Docker image supplies English OCR. Use `--resume` on the isolated parameter study to retry unsuccessful rows with the same configuration. Its first case per requested category is selected by file order. The gateway experiment indexes the chosen corpus and consumes provider quota for each configuration. Load tests produce raw k6 output, CSV files and charts. Select `--mode real` only for an explicitly budgeted live-provider load study.

After a simulated benchmark, restore normal provider configuration and the local replica cap.

```sh
docker compose up -d --wait --scale gateway=2 --scale embedding=2 --scale retrieval=2 --scale generation=2 generation gateway embedding retrieval
```

## Branches and releases

Use `feature/generalized-rag`, `feature/dashboard`, `feature/ci-cd`, `feature/evaluation` and `feature/release` for their respective changes. Promote tested features through `dev` and `staging` to `main`. The verification workflow validates both Compose configurations, builds the runtime image and runs offline regression checks. The separate hosted benchmark runs the full 1/2/4-replica matrix without imposing that load on the local machine. [Verification workflow](.github/workflows/verify.yml) · [Hosted benchmark workflow](.github/workflows/scale.yml) · [Measured hosted matrix](results/load-simulated-max4/summary.csv)
