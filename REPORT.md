# Engineering and evaluation report

Deployment checks establish whether the services operate together, k6 measures throughput and latency under load, and the quality runs evaluate answers against a specific corpus. The five published policy wordings have development references and a separately authored frozen-code diagnostic. Accuracy on an instructor dataset remains unmeasured. [Operating and evaluation guide](README.md)

## Generalized serving path and evaluation design

Every query uses the same retrieval, generation and evidence checks. Retrieval searches embeddings from the active document revisions, supplements candidates for explicitly named sources and reranks by dense similarity and corpus-local lexical evidence. When names are opaque, retrieval relies on the passages and their scores. The generator proposes cited claims. A second call checks every claim against numbered spans cut from the cited passages. The service verifies span identifiers and attaches the original source text. A failed evidence check produces an abstention with a reason. Model verification can still accept an incomplete interpretation or reject a valid answer. [Serving implementation](rag/service.py) · [Ranking](rag/ranking.py) · [Evidence checks](rag/answer.py)

The development set contains 40 answerable cases, five unanswerable cases and five irrelevant cases. Its errors informed earlier implementation changes, so improvements on it measure development performance. Ten additional diagnostic questions were separately authored by AI on the same corpus after the serving rules were frozen at `d505caf` and were withheld from implementation. Once their outcomes are used for changes, future generalization tests require fresh questions. Human reference sign-off and an instructor evaluation remain pending. [Development set](eval/questions.jsonl) · [Frozen-code diagnostic](eval/holdout-v1.jsonl)

Section names in new citations are inferred from line formatting. After removing legacy wording exceptions, a replay on all five PDFs and five distinct index configurations produced the same 522 ordered excerpts. A display label changed once in each index. The ranker, generator, verifier and judge use the passage text and source identities.

### Completed frozen-code diagnostic

The Groq gateway earned full credit on **9 of 10 diagnostic questions (90%)**, with zero service errors after two retries. Seven of eight answerable cases earned full credit, and the system correctly abstained on both negative controls. The first pass had earned 7/10 with eight completed cases and two upstream errors. Only those two errors, H07 and H10, were retried using a separately authorized test credential with the same serving rules, models and corpus snapshot. H07 received full credit and H10 correctly abstained. The result file preserves the first-pass summary and retry history. [Diagnostic grades, citations and retry history](results/quality-holdout.json)

| Measure | First pass | After retry |
|---|---:|---:|
| Strict accuracy, all 10 attempted | 7/10 (70%) | 9/10 (90%) |
| Correctness, relevancy, faithfulness | 85.71% each | 87.50% each |
| Context precision | 80.95% | 83.33% |
| Context recall | 92.86% | 93.75% |
| Correct abstention, unanswerable | 1/1 | 1/1 |
| Correct abstention, irrelevant | 0/1 | 1/1 |
| Mean application latency | 3.67 s | 3.43 s |
| Estimated generation and verification cost per completed query | $0.000386 | $0.000366 |

Semantic means cover seven graded answerable cases on the first pass and all eight after retry. Latency and cost cover eight completed queries on the first pass and all ten after retry. On H08, the remaining miss, retrieval supplied the domestic arbitration clause on page 11 and excerpts from two unrelated policies. The required international disability appraisal clause on page 11 was missing. The generator abstained before verification, and the judge scored context recall at 0.50. Each diagnostic case represents ten percentage points of strict accuracy.

The recorded gateway configuration used 512-token chunks, 10% overlap, top-k 3, one evaluation worker, GPT-OSS 20B for answering and verifying, and GPT-OSS 120B for grading. Upstream errors during provider-limited runs prevent some questions from reaching the judge. A retry with different models, endpoint or topology belongs in a separate result. The hosted alternative uses quantized Qwen2.5 3B and Llama 3.2 3B on a CPU runner at top-k 3, with separate result files. Rate limiting, retrieval, the generator, the verifier and the judge affect different fields. Check the individual row and request logs before assigning a cause. A 94–96% target remains unverified. [Hosted evaluation workflow](.github/workflows/hosted-quality.yml)

### Provider-limited development first pass

The same gateway attempted all 50 public development cases at top-k 3 on its first pass. One unanswerable case correctly abstained. The other 49 API requests ended before grading. The operational full-credit count was 1/50 (2%). All 40 answerable questions lacked grades, so the first pass yielded no mean correctness, faithfulness, relevancy, context precision or context recall. Logs recorded HTTP 429 at generation, and the separate parameter experiment captured a daily token limit. [Gateway results and retry history](results/quality-generalized.json) · [Provider limit observation](results/generalized-parameter-study.json)

A one-time retry on the same models and published revisions graded Q01 at 0.95 correctness and Q02 at 1.0. The next two API calls ended before grading. An isolated replay of Q03 confirmed a daily token-limit HTTP 429 at generation. Together with the existing negative-control result, three of 50 requests now have grades, two earned full credit and 47 remain ungraded. Mean correctness was 97.5% and mean faithfulness 100% across only two answerable questions. Those two means cannot establish performance on the full set. The full-run strict count was 2/50 (4%). [Attempt history and updated development results](results/quality-generalized.json)

A subsequent sequential retry graded Q03 at full credit. The API calls for Q04 and Q05 ended before grading. Across all 50 attempts, four questions received grades and three earned full credit (6%). The remaining 46 had no grade because their API requests did not complete successfully. The three graded answerable questions averaged 98.33% correctness and 100.00% faithfulness. [Sequential attempt log](results/quality-generalized.json)

### Reading the metrics

| Metric | Computation |
|---|---|
| Strict accuracy | Count answers with correctness exactly 1 plus correctly abstained negative cases, divided by all attempted cases. Partial credit, errors and answerable abstentions earn zero. |
| Correctness | Judge score against the reference for facts, values, conditions and omissions. |
| Relevancy | Judge score for how directly the response answers the question. |
| Faithfulness | Fraction of answer claims the judge considers supported by the retrieved excerpts. A relevant, supported answer can still omit a condition required by the reference. |
| Context precision | Average precision of the ranked list using the judge's relevant-excerpt labels. Relevant excerpts near the top get more credit. |
| Context recall | Fraction of reference propositions supported by the retrieved excerpts. |
| Negative controls | Correct abstentions divided by every case in the respective unanswerable or irrelevant category. |
| Latency and cost | Mean recorded application latency and estimated generation plus verification cost for completed rows. Judge calls and unrecorded failed attempts fall outside these cost estimates. |

The five semantic metrics average successfully graded answerable cases. An answerable abstention receives zero correctness, relevancy and faithfulness. A judge failure removes that row from semantic means and earns zero strict credit. When every call fails the semantic means are undefined. Per-question rows retain citations, retrieved page identifiers, abstention reasons and error classes when available. [Scoring implementation](eval/run.py)

### Reference quality and privacy

The public candidate snapshot comprises 62 PDF pages across five files. The audit checked hashes, page bounds and reference support using extracted text and OCR, with selected scans inspected visually. Of the 40 answerable references, 33 were supported as written, five needed a scope or qualification note and two benefited from supplemental citations. Ten rows were negative controls. The audit was AI-assisted. A qualified human still needs to check annotations and confirm the corpus matches the instructor's edition. Private teacher inputs and results can remain in the local ignored folder. [Source manifest](data/candidate/manifest.json) · [Audit by question](results/reference-review.json)

## Retrieval and parameter experiments

The isolated retrieval experiment uses production BGE embeddings, exact cosine search and the deployed reranker. It selects all 50 public questions in file order. Forty have labeled source/page pairs. Page recall measures the fraction of distinct reference pages recovered per question. Page precision measures the share of retrieved chunks on a reference page. Both differ from the semantic context metrics above. The result file records the selected questions, corpus hashes, token settings, build seconds, vector bytes, retrieval time and per-question outcomes. [Generalized retrieval experiment](results/generalized-parameter-retrieval.json)

At 10% overlap and top-k 5, the 512-token index recovered 90.4% of reference pages with 30.0% page precision across the 40 labeled questions. Reducing chunk size to 256 tokens recovered 91.7% with 36.5% page precision. The index grew from 98 to 163 vectors. At the 512/10%/5 baseline, mean page recall was 93.3% on 15 factual questions, 90.0% on ten conditional questions, 81.7% on ten cross-document questions and 100% on five exclusions. Finding a reference page does not establish that the returned passage contains the required conditions.

The completed seven-configuration comparison covered all 50 development queries at each setting. The means below use the 40 questions with reference pages. With 512-token chunks, increasing top-k from 3 to 10 recovered more reference pages while lowering the share of returned chunks on those pages. The 256-token setting improved both measured page metrics over the 512-token baseline at top-k 5, while increasing the number of stored vectors. These are page-location measures. [All 350 retrieval rows and resource measurements](results/generalized-parameter-retrieval.json)

| Chunk tokens | Overlap | Top-k | Reference-page recall | Reference-page precision | Indexed chunks |
|---:|---:|---:|---:|---:|---:|
| 512 | 10% | 5 | 90.42% | 30.00% | 98 |
| 256 | 10% | 5 | 91.67% | 36.50% | 163 |
| 1024 | 10% | 5 | 90.42% | 25.00% | 65 |
| 512 | 0% | 5 | 90.42% | 28.00% | 97 |
| 512 | 20% | 5 | 87.92% | 31.50% | 99 |
| 512 | 10% | 3 | 87.08% | 42.50% | 98 |
| 512 | 10% | 10 | 95.00% | 18.25% | 98 |

The separate real-provider parameter experiment selects the first factual, first cross-document and first irrelevant question in file order. It compares chunk sizes 256/512/1024, overlap 0/10/20% and top-k 3/5/10 by changing one factor from 512/10%/5. The index is isolated from the published catalog. The Docker embedding pools, production reranker and external generation, verification and judge models participate. The initial measurement stopped at a generator daily quota response before producing a graded comparison. Raw rows preserve incomplete provider calls and quota metadata. Interpret a setting only when its compared cases completed. The guide includes a full live-gateway runner for all questions. [Provider parameter experiment](results/generalized-parameter-study.json) · [Reproduction commands](README.md#monitor-and-benchmark)

An earlier exact-cosine study without the online reranker compared seven settings across 40 answerable questions. At 512 tokens and 10% overlap, raising top-k from 3 to 10 increased mean reference-page recall from 60.8% to 82.9%, while precision fell from 29.2% to 14.7%. The 256/10%/5 setting achieved 81.7% recall and 29.0% precision with 163 vectors. A 1,024-token index required 65 vectors. These measurements isolate retrieval and omit network and provider times. [Historical dense-only study](results/retrieval-study.json)

## Deployment and operational verification

The 10 December 2026 deployment check queried the running stack at 16:51 UTC. The active catalog contained all five candidate documents and 98 active chunks. Twelve requests were distributed evenly across two gateway replicas. Three persistent Qdrant peers held two shards with two active copies per shard. All 15 active Prometheus targets reported up. Loki contained logs for the six application roles. Two externally shared Grafana panel queries completed, including a log panel. These observations describe availability at the recorded time. The original check reached local Grafana through a temporary tunnel. [Deployment verification](results/deployment-verification.json) · [Dashboard panels](ops/dashboards)

### Public Grafana Cloud dashboard

Grafana Cloud hosts the Insurance Policy QA dashboard. At 18:47 UTC on 10 December 2026, anonymous requests to its public panel endpoints returned numeric samples for all 12 metric panels and eight service log entries. The check included a question sent through the gateway. Alloy forwards the project’s Prometheus series and selected operational log fields to the cloud. The public address remains stable across host restarts. When the project or forwarder stops, new samples stop arriving. [Open the public Grafana dashboard](https://clevermeadow2695.grafana.net/public-dashboards/0a3b7a0be69d47ebbba245c7df828547)

### Local Policy Assistant chatbot

The chatbot runs on the Docker host at `http://localhost:8083`. The chatbot container binds to the loopback interface, so a reviewer can open it on their own machine after starting the project. With the main stack running, start the interface from the repository root with `docker compose -f compose.yaml -f compose.chat.yaml up -d chatbot`.

Questions about the five assignment policies go through the gateway. Each numbered citation identifies a source file and PDF page. Uploaded PDFs form a temporary collection for the current browser tab. Relevant excerpts are sent to the configured generation service, and access to uploads expires after one hour. In the local checks, a flood-coverage question cited page 1 of the motor policy, and a question about an uploaded test PDF returned its stated baggage limit of 750 dollars with a page 1 citation. These two checks verified the chat and upload paths.

Prometheus tracks request volume, errors, latency histograms, stage times, process CPU and memory, token counts and modeled inference spend. The alert rules watch five-minute gateway P95 above 10 seconds, gateway error fraction above 5%, and loss of all targets for a required role. The first two conditions must persist for two minutes and the availability condition for one. Structured Docker logs are collected by Alloy and sent to Loki. A request ID lets reviewers follow a failing request through services. [Prometheus configuration](ops/prometheus.yml) · [Alert rules](ops/alerts.yml) · [Log configuration](ops/config.alloy)

### Failure demonstrations

| Scenario | Recorded observation |
|---|---|
| One embedding replica paused | The gateway returned a cited answer in 1.89 s. |
| One Qdrant peer paused | The gateway returned a cited answer in 1.64 s. |
| Ingestion under query load | During ingestion of a 12-page scanned fixture a query returned a cited answer in 0.97 s. |
| Duplicate plus malformed input | Two identical files yielded 12 physical points. The malformed PDF produced a failure log. The fixture files were removed after the demonstration. |

These earlier service demonstrations establish recovery for the exercised fault and query. The current deployment check separately records replica health, routing and shard placement. [Replica interruption tests](results/faults.json) · [Ingestion tests](results/ingestion-demo.json)

The deployment uses separate online and offline embedding pools so an indexing burst can be scaled independently. Tokenizer-aligned chunks retain page and revision metadata. Content-derived point IDs permit retryable upserts. The revision catalog publishes a completed version atomically. Physical old vectors can remain until maintenance. English OCR, large tables, clauses spanning pages and single-host coordination constrain this deployment. [Ingestion](rag/documents.py) · [Index management](rag/index.py) · [Compose topology](compose.yaml)

## Performance benchmarking

The hosted k6 study exercised all fifteen combinations of 1, 2 and 4 replicas per online role with 1, 10, 25, 50 and 100 concurrent users. Each cell ran 20 seconds with real embedding and Qdrant and a simulated LLM. Replica counts refer to the gateway, query embedding, retrieval and generation processes on one hosted runner. [Complete hosted matrix](results/load-simulated-max4/summary.csv) · [Hosted benchmark workflow](.github/workflows/scale.yml)

| At 100 users | Successful requests/s | P95, all requests | Error rate | Online CPU cores | Online RSS |
|---|---:|---:|---:|---:|---:|
| 1 replica per role | 36.34 | 1.78 s | 82.10% | 1.83 | 609 MiB |
| 2 replicas per role | 53.08 | 2.38 s | 0.00% | 2.94 | 1,185 MiB |
| 4 replicas per role | 54.90 | 2.53 s | 0.09% | 2.84 | 2,244 MiB |

At 100 users the one-replica run returned many fast failures. Counting all responses would report 203.01 requests/s despite only 36.34 successful requests/s. Two replicas improved successful throughput by 46% and eliminated observed failures in that cell. Moving from two to four added 1.82 successful requests/s, increased P95 by 0.15 s and added about 1 GiB of process memory. At 25 users, a single replica had the highest successful throughput of the three. The short single-run cells cannot establish a durable capacity ceiling. The local deployment stays capped at two replicas per online service. [Hosted measurements and raw k6 artifacts](results/load-simulated-max4)

Earlier local runs also isolated the gateway. At 25 users the successful rates were 3.96, 4.93 and 8.24 requests/s for 1, 2 and 4 gateways, with the other application roles held at one each. In the local whole-path test, increasing each online role from one to two replicas raised successful throughput from 11.44 to 14.58 requests/s and lowered P95 from 4.37 s to 2.75 s. Four local copies of all online roles exceeded development-machine capacity. The published four-replica whole-path figures come from the hosted runner. [Historical gateway-only matrix](results/load-simulated-gateway/summary.csv) · [Historical local whole-path matrix](results/load-simulated/summary.csv)

## Historical development tuning

An earlier policy-specific implementation earned **33/50 strict (66%)** after targeted development-set tuning. All ten negative controls correctly abstained. Of the 40 answerable cases, 23 earned full credit, ten partial credit and seven triggered abstentions. Mean correctness was 79.35%, relevancy 81.53%, faithfulness 82.50%, context precision 91.88% and recall 97.43%. The first pass graded 47 cases. Six cases were subsequently rechecked after an extractor change and the other 44 results were retained. This is historical development evidence from a different serving path. [Historical scores](results/quality-claims.json) · [Initial pass](results/quality-claims-first-pass.json) · [Six rechecks](results/quality-claims-recheck-1.json)

| Historical case | Earlier → updated correctness | What the reference required |
|---|---:|---|
| Q18, motor claim | 0 → 0.95 | Notice, supporting information, legal papers and police notice under specified conditions. |
| Q33, departure delay | 0.40 → 1 | Domestic receipts and international invoices and carrier confirmation. |
| Q06, immediate family | 0 → 1 | The international definition including the age limit for dependent children. |
| Q26, territorial coverage | 0.50 → 0.95 | Separate domestic and international territory rules. |

Earlier snapshots earned 31/50 (62%) and 30/50 (60%) on the same development set. A targeted fixed-context replay exposed verifier citation issues, a nearby but different family definition and an answer that cited a schedule without supplying the requested amount. Those investigations informed development. The rerun on independently administered questions is the relevant test of generalization. [62% gateway run](results/quality-revised.json) · [60% gateway run](results/quality-paced.json) · [Selected replay](results/abstention-replay.json)

## Release and remaining evidence

The CI workflow builds the container image, validates the Compose configurations, tests the runtime offline and verifies available public evaluation summaries and citation IDs against their case rows. Changes progress from named feature branches to `dev`, `staging` and `main`. Branch test results demonstrate reproducibility of these checks. Quality on teacher questions requires the actual teacher run. [CI workflow](.github/workflows/verify.yml) · [Evaluation guide](README.md#evaluate-a-corpus)

For instructor verification, record the approved corpus and evaluation revisions, obtain human review of the references, then run the evaluator on the private questions before inspecting their outcomes. Report numerator, denominator, service errors, category-specific abstention and semantic means together. The provider-dependent studies require available generation, verification and judge capacity. The saved operational tests and simulated-inference benchmark remain inspectable independently of that capacity.
