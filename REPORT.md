# Engineering and evaluation report

The historical candidate results below were used for development and tuning. They do not measure this branch on unseen questions. Freeze the code, corpus revision and scoring criteria before opening a separately authored holdout. Keep every evaluated set as development data if its errors inform further changes.

## Claim documents and territorial coverage, 10 December 2026

The live gateway earned **33/50 full-credit cases (66%)**, compared with **31/50 (62%)** on the same five-policy candidate snapshot. Mean judge correctness on all 40 answerable questions rose from **0.617 to 0.7935**. Of those 40, 23 earned full credit, 10 partial credit and seven abstained. The gateway correctly abstained on all five unanswerable and all five irrelevant questions. All 50 cases received final grades. These results measure the candidate set used for development. [Final answers, citations and scores](results/quality-claims.json)

| Target | Previous correctness | Updated correctness | Evidence in the updated answer |
|---|---:|---:|---|
| Q18, motor claim documents | 0 | 0.95 | Motor p. 2 covers written notice, information and assistance, forwarding legal papers, and police notice for theft or other criminal acts. |
| Q33, departure-delay evidence | 0.40 | 1 | Domestic p. 7 requires receipts. International p. 4 requires invoices and carrier or agent confirmation of departure time and reason. |
| Q06, immediate family | 0 | 1 | International p. 1 defines spouse, parents and dependent children up to 18. |
| Q26, territorial coverage | 0.50 | 0.95 | Domestic p. 2 and international p. 1 distinguish Pakistan outside the city of residence from travel outside Pakistan. |

We used top-k 3, one evaluation worker, GPT-OSS 20B for generation and GPT-OSS 120B for judging. The first pass graded 47 cases. After refining the document extractor to preserve linked duties, we regraded all three questions that use the claim-document path plus the three service failures, replacing every score in that batch. The other 44 successful first-pass scores were retained. No grade was selected by taking the higher of two attempts. Twenty regression tests passed. [First pass](results/quality-claims-first-pass.json) · [Six final gateway rechecks](results/quality-claims-recheck-1.json)

All seven remaining answerable abstentions followed verifier rejection. Four had quote mismatches (Q12, Q16, Q22, Q35), two had invalid verifier citations (Q25, Q38), and one had a proof-count mismatch (Q36). Q25 previously earned 0.98, so the improvement includes a regression on that question.

## Earlier fixed-context answer-check study

The answer-check update added a reason code to abstaining API responses, evaluation rows and service logs. Separate codes identify empty retrieval, generator abstention, missing subject overlap, missing schedule values, and verifier failures involving support, proof count, citation or quotation. Limits and definitions can pass verification with direct supporting text. The evaluator still penalizes abstentions on answerable cases.

The first [fixed-context replay](results/abstention-replay.json) used the exact three chunks from each of the deployed baseline's 14 answerable abstentions and 10 negative controls. The seven full-credit recoveries were Q03, Q12, Q21, Q22, Q31, Q38 and Q39. Two answers received partial credit, two remained abstentions, and three answerable cases failed upstream. Five negative controls abstained correctly, one returned an unsupported response and four failed upstream. These are selected regression cases. The live baseline for that study was 31/50.

Manual review found two problems in that first pass. Q06 used a close-relative list to answer an immediate-family definition. Q44 repeated that an individual value appeared in a schedule without providing the requested value. The branch now requires verification of definition and membership claims and rejects a schedule reference alone as an answer to a personal amount question. With the captured claims, Q06 was rejected for an invalid verifier citation and Q44 for a missing schedule amount. Those checks reused prior generator output. At that stage, daily provider quota blocked a complete live rerun of the follow-up changes.

To repeat the comparison with the current code and the original Qdrant snapshot, run the following from the repository root. It reads the source chunks by their recorded IDs and makes real generation and judging calls. Use a new output file to retain earlier measurements.

```powershell
.\.venv\Scripts\python.exe -m eval.replay_abstentions --out results/abstention-replay-next.json
```

## Revised deployed gateway, 10 December 2026

The revised system received full credit on **31/50 (62%)** candidate questions, up from **30/50 (60%)**. All 50 received final grades. Across the 40 answerable cases, 21 received full credit, five received partial credit and 14 triggered an abstention. All five unanswerable and five irrelevant questions triggered appropriate abstentions. Mean answer correctness was **0.617** across all 40 answerable questions. The earlier 0.630 mean covered 38 graded answerable cases. Teacher-dataset accuracy remains unmeasured. [Baseline results and citations](results/quality-revised.json)

| Judge or service measurement | Latest mean |
|---|---:|
| Relevancy on 40 answerable questions | 0.626 |
| Faithfulness on 40 answerable questions | 0.650 |
| Context precision on 40 answerable questions | 0.879 |
| Context recall on 40 answerable questions | 0.952 |
| Application latency on 50 final responses | 3.53 s |

The serial run used top-k 3, the five-policy snapshot, GPT-OSS 20B for generation and GPT-OSS 120B for grading. The first pass graded 47 cases. We retained those grades and rechecked only the three service failures on the same corpus. Generation now makes one strict-schema attempt when Groq rejects its JSON output. Q16 and Q36 ultimately returned abstentions and earned zero. Q26 earned half credit. Q28 improved from abstention to a fully correct comparison with both age limits cited. [First pass](results/quality-revised-first-pass.json) · [Three rechecks](results/quality-revised-rechecks.json) · [Final Q36 recheck](results/quality-revised-final-recheck.json)

In a separate replay on all 40 answerable cases, mean top-three reference-page recall rose from 89.6% to 92.1% and precision from 45.0% to 46.7%. Fourteen regression tests passed after the provider fix. [Retrieval replay](results/comparison-ranking-replay.json)

## Earlier deployed gateway baseline

All 50 candidate questions were submitted to the final HTTP gateway with top-k 3, 512-token chunks and 10% overlap. **48 requests completed and were graded.** The two failures, Q16 and Q36, also failed on a separate recheck. During diagnosis Groq returned HTTP 429 and identified the configured generation model's daily token allowance as exhausted. The application surfaced an upstream error. A provider error counts as a failure, separate from an abstention. [Full gateway run](results/quality-paced.json) · [Separate rechecks](results/quality-gateway-retries.json)

| Metric | Measured value | Denominator |
|---|---:|---|
| Answer correctness | 0.630 | 38 graded answerable questions |
| Answer relevancy | 0.641 | 38 graded answerable questions |
| Faithfulness | 0.658 | 38 graded answerable questions |
| Context precision | 0.866 | 38 graded answerable questions |
| Context recall | 0.947 | 38 graded answerable questions |
| Application latency | 0.99 s | 48 completed requests |
| Correct abstention | 5/5 unanswerable, 5/5 irrelevant | All 10 negative cases |

The main quality limitation was excessive abstention. The gateway abstained on **13 of the 38 graded answerable questions**. The judge scored all 25 substantive responses as faithful to their excerpts. Estimated generation cost for the 48 completed requests was approximately $0.011 at the configured rates, excluding judging and failed attempts. These figures describe the public candidate snapshot. Instructor approval and human reference sign-off are pending.

## Corpus and publication

The assignment's candidate UBL snapshot has 62 PDF pages across five files. Motor, home and personal accident require OCR. Ingestion records page, source, document hash, section label and chunk ID. Most clauses are page-local. Tables, OCR errors, Urdu text and clauses that span pages can weaken retrieval. A heading inferred from OCR can be noisy, so the primary citation locator is the PDF page.

Both embedding services use the same BGE-small English model, 384-dimensional normalized vectors and tokenizer offsets. Longer chunks are encoded in subwindows of 480 tokens and pooled. Separate embedding pools isolate ingestion from interactive queries. Content-derived point IDs make upserts retryable. Atomic catalog publication keeps partial versions out of search. Retired vectors persist until maintenance, so physical point count can exceed the active chunk count.

## Candidate retrieval experiment

The controlled experiment measured exact cosine search over real BGE embeddings for all 40 answerable reference questions. A retrieved chunk counted as a page match when its source and page were in the question's references. Recall measures the fraction of distinct expected pages recovered per question. Precision measures the fraction of returned chunks on those pages. The experiment excludes the live service's document-diversity heuristic. These measurements describe page retrieval only. The raw [study output](results/retrieval-study.json) includes build time, vector memory and search timing.

| Tokens | Overlap | Top-k | Mean page recall | Mean chunk page precision |
|---:|---:|---:|---:|---:|
| 256 | 10% | 5 | .817 | .290 |
| 512 | 10% | 3 | .608 | .292 |
| 512 | 10% | 5 | .692 | .220 |
| 512 | 10% | 10 | .829 | .147 |
| 1024 | 10% | 5 | .683 | .180 |
| 512 | 0% | 5 | .679 | .205 |
| 512 | 20% | 5 | .617 | .220 |

At fixed top-k and overlap, 256-token chunks recovered more reference pages than 512 or 1,024. They produced 163 vectors, compared with 98 and 65 respectively. Raising top-k from 5 to 10 at 512 tokens recovered more evidence but lowered page precision and increased the amount of text available to send to the model. More overlap did not consistently improve recall. Small differences in in-memory search timing are sensitive to warm-up and host load. Network, Qdrant and LLM latency must be measured through the live gateway.

## Reliability and scale

### Generated answers on all 50 cases

The resource-limited run used local Qdrant, 256-token chunks, 10% overlap, five retrieved passages, Groq GPT-OSS 20B for answers and GPT-OSS 120B for judging. All 50 cases completed. Across the 40 answerable cases, mean correctness was **0.743**, relevancy **0.813**, faithfulness **0.788**, context precision **0.679** and context recall **0.783**. Across all 50 requests, mean query time was **1.04 seconds**, and estimated generation cost was **$0.01065** in total, excluding judge calls. The latency covers local retrieval and the external generation call. The separately deployed gateway also incurs inter-service overhead. [Scores and case-level evidence](results/quality-local.json)

The system abstained on 5/5 irrelevant cases and 4/5 unanswerable cases. For Q41 it described missing evidence about spacecraft damage, but emitted that observation as a cited claim with the abstention flag set to false. The serving code now recognizes this response form. The recorded score preserves the observed failure. Other misses included the domestic age limit, trip duration and motor claim documentation. The online retrieval path adds lexical ranking and product-aware candidate selection. The local quality run used dense retrieval alone, so these scores should not be attributed to that later ranking change.

A subsequent live probe showed that the model could also make a categorical denial from insufficient evidence. The final generator conservatively abstains when a denial repeats a question subject absent from its cited passages. Other negative coverage decisions must pass a second evidence check with a verbatim quote from a cited passage. This can cost an extra model call or abstain on a valid paraphrase. In the targeted live recheck, it abstained on spacecraft damage and cited the explicit motor wear-and-tear exclusion. [Final negative-coverage checks](results/negative-coverage.json)

Six selected questions also ran through the real HTTP gateway with the online ranking path and Groq. All six requests completed, averaging 1.47 seconds. Both negative cases abstained correctly. Among the four answerable cases, the judge gave full correctness to the domestic-age answer, half credit for the home exclusions answer and zero to the two abstentions on motor claim documents and the travel age comparison. Mean correctness was 0.375 on this small diagnostic subset. The selection deliberately includes difficult cases and cannot estimate teacher-dataset accuracy. [Live question results](results/live-six.json)

A live motor-flood query returned a cited answer with one embedding replica paused (1.89 s). It also returned a cited answer with one Qdrant peer paused (1.64 s). Both containers were restored. [Failover observations](results/faults.json)

During ingestion of a 12-page scanned fixture, a live query returned a cited answer in 0.97 seconds. Two identical input files produced 12 physical points, and the worker logged a separate malformed PDF. Removing the fixtures restored the five-policy catalog. [Concurrent ingestion observations](results/ingestion-demo.json)

On all 40 answerable cases the deployed retriever recovered **90.8% of reference pages on average** in its first five results; 29.5% of returned chunks were on a reference page. Mean retrieval-stage time was 83 ms in the sequential audit. These results include BGE, the Qdrant cluster and lexical reranking. Page-level matches can still miss the specific clause or exception a question needs. [Per-question retrieval audit](results/live-retrieval.json)

Thirteen regression tests passed, including explicit evidence-gap handling and multi-policy citation selection. They cover token overlap, duplicate upserts, failed replacement publication, malformed PDFs, bounded provider retries, invalid citations, empty-context abstention, gateway validation and reference integrity. In the live cluster both shards had two active copies and all three peers were present. Prometheus scraped every application role and Qdrant peer. Loki listed logs for all six application services. A live question about flood damage returned a citation to the private car wording on page 1. [Saved response](results/live-example.json)

The first unpaced live evaluation attempted all 50 questions at top-k 5. Only one completed both required stages or its abstention check. Forty requests returned an HTTP error, eight failed during provider judging and one judge result failed validation. The provider reported a token limit of 8,000 and returned HTTP 429 under repeated calls. Aggregate semantic scores from this run would be misleading. The raw errors are retained to demonstrate this operational limit. [Unpaced run](results/evaluation.json)

For a live fault demonstration, scale embedding to two, issue repeated queries, pause one embedding instance and observe HAProxy health and request IDs. Resume it before the next scenario. Inspect Qdrant's collection cluster state to verify shard replicas are active before stopping one peer. Query the surviving peers and restore the stopped node. For ingestion failure, add a disposable malformed PDF to the watched directory, check the failure log, then remove the fixture. Add an identical copy of a valid policy and compare active revisions and physical vector counts. Select an unrelated question from the evaluation set for the abstention demonstration.

## Reproducibility and limits

### Measured load and bottlenecks

Two k6 studies used a simulated generator with a fixed 150 ms delay, while real embedding and Qdrant remained on the request path. The [whole-path study](results/load-simulated/summary.csv) ran 20-second stages. Scaling all four online services from one to two replicas raised throughput at 25 users from 11.44 to 14.58 requests/s and lowered P95 from 4.37 to 2.75 seconds, with zero observed failures in both cells. Starting four copies of all four services on the 8 GB development machine caused Docker control-plane errors and gateway timeouts. That tier has no valid measurement.

The [independent gateway study](results/load-simulated-gateway/summary.csv) completed all fifteen combinations in 15-second stages. Other services stayed at one replica. At 25 users, successful requests/s rose from 3.96 to 4.93 to 8.24 with 1, 2 and 4 gateways. At 100 users the corresponding rates were 1.47, 5.66 and 7.36. Error rates at peak were 94.3%, 58.0% and 85.6%. Four gateways admitted more work, while sharing the same downstream capacity. Error rate and P95 did not improve consistently across the matrix. Capacity claims require longer repeated stages, successful-response latency distributions and enough memory to sustain all replicas. CPU is the sum of online Python process CPU rates; memory is summed process RSS. Host and collector activity can affect these short samples. [Successful throughput chart](results/load-simulated-gateway/successful_rps.svg) · [P95 chart](results/load-simulated-gateway/p95_ms.svg) · [Error chart](results/load-simulated-gateway/error_rate.svg)

Prometheus histograms separate end-to-end and stage latency. Provider token prices come from environment configuration, and estimates assume uncached input pricing. Account quotas constrain live experiments. A 429, timeout or unavailable model is a service failure and is counted separately from a correct abstention. The evaluator reports macro averages on successfully graded cases alongside error counts. Compare results only after checking the denominator. For public submission the deployment owner must provide the approved dataset identity, human reference review and a hosted URL accessible to the examiner.

