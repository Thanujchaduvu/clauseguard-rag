# ClauseGuard

ClauseGuard answers questions about company policies and contracts using documents the selected role can read. Each answer cites a document, version, and page. If the search finds no sufficiently relevant evidence, ClauseGuard declines to answer.

The app runs locally with FastAPI, ChromaDB, and SQLite. It includes four synthetic company policies and works without Docker or a Gemini API key.

[Quick start](#quick-start) · [Try the demo](#try-the-demo) · [Architecture](#architecture) · [HTTP API](#http-api) · [Evaluation](#evaluation)

## Quick start

Use Windows PowerShell with Git and 64-bit Python installed. The tested Python version is 3.14.5.

~~~powershell
git clone https://github.com/Thanujchaduvu/clauseguard-rag.git
cd clauseguard-rag
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
~~~

The first run downloads both models and indexes the sample policies. Wait for **Application startup complete**, then open [ClauseGuard](http://127.0.0.1:8000) or the [interactive API docs](http://127.0.0.1:8000/docs). Press Ctrl+C to stop the server.

## Try the demo

Ask **“What is the executive target annual bonus?”** twice, switching roles between questions.

| Selected role | Expected result with the sample policies |
|---|---|
| Employee | No authorized policy document covers this question. |
| HR Admin | The executive target annual bonus is 35% of base salary. `[Executive Compensation &#124; v1.0 &#124; p.1]` |

As HR Admin, open **Audit log** to compare the two requests. The role selector is for local demonstrations. Anyone who can reach the app can switch roles, so keep it on localhost.

## Tests and benchmarks

Run these commands from the repository root. The evaluation uses a temporary database and leaves your own documents and audit log untouched.

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe eval/evaluate.py
~~~

## Configuration

For the exact package versions used during testing, install from [requirements.lock](requirements.lock) in place of requirements.txt.

Fresh installations need internet for packages and the first model download. For offline startup place the complete sentence-transformers/all-MiniLM-L6-v2 model in .models/encoder and cross-encoder/ms-marco-MiniLM-L-6-v2 in .models/ranker, including tokenizer files and model.safetensors. Both directories are ignored by Git.

Optionally copy .env.example to .env. With GEMINI_API_KEY set, authorized evidence and the question leave the machine for GEMINI_MODEL. Otherwise answers quote the highest-scoring chunk. Provider errors and invalid citation formats fall back to extraction. The default gate uses a sigmoid relevance score of 0.5. This score is not a calibrated probability of correctness.

## Architecture

~~~text
PDF / MD / TXT -> SHA-256 + version -> page / section chunks
                        |                  |
                  SQLite registry    MiniLM embeddings -> Chroma
                                           + role-specific BM25
Question + role -> filtered cosine top 20  + authorized BM25 top 20
                        -> RRF (k=60) top 20 -> cross-encoder top 5
                        -> threshold -> refusal OR cited answer
                        -> SQLite audit -> UI
~~~

| Role | Visible levels | Controls |
|---|---|---|
| employee | public, employee | Ask and list |
| manager | public, employee, manager | Ask and list |
| hr_admin | All four | Ask, list, upload, delete and audit |

Department is descriptive. The role selector simulates identity and clients can set it directly. Keep this demo on loopback. Before network deployment, derive roles from verified server-side identities, restrict access to the database and model files, and set retention for plaintext audit queries. Use trusted files only. Add isolated PDF parsing and resource limits before accepting untrusted uploads.

The registry seeds whenever empty at startup. Filenames are case-insensitive IDs. Matching bytes skip all changes, including tags. To retag identical content, delete and upload again. Changed bytes use the supplied version if higher, otherwise increment the minor version. Text uses form feeds as page breaks. Scanned PDFs need OCR first. The process lock serializes reads and writes, including generation. Replacements restore old chunks on ordinary write failures. Separate stores cannot guarantee crash atomicity. Back up data/ together with the server stopped. For multi-worker operation replace Registry and Index with transactional PostgreSQL and pgvector adapters and coordinate lexical refresh across processes.

## HTTP API

| Route | Parameters | Response |
|---|---|---|
| POST /api/query | JSON role, query (1–1500 characters) | answer, mode, refused, confidence, latency_ms, breakdown_ms, retrieved_doc_ids |
| GET /api/documents | role query parameter | Authorized registry rows |
| POST /api/documents | Multipart role, file (10 MiB max), access_level, department, version (X.Y) | status and document |
| DELETE /api/documents/{doc_id} | role query parameter | deleted status |
| GET /api/audit-logs | role query parameter | Latest 100 records, newest first |

~~~powershell
$body = @{role='employee'; query='How many vacation days do I get?'} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/query -ContentType application/json -Body $body
~~~

Valid questions are audited even on refusal. FastAPI rejects invalid requests before the query handler. Token counts are provider-reported and zero for local answers without a provider call.

## Evaluation

| Method | Hit@5 | RBAC Leak Rate | Refusal Accuracy | Avg latency |
|:---|---:|---:|---:|---:|
| Vector-Only | 100.0% | 0.0% | 100.0% | 16.5 ms |
| Hybrid+Rerank | 100.0% | 0.0% | 100.0% | 95.5 ms |

Measured locally on 15 cases in an isolated seeded store. Hit@5 checks the expected document and answer substring in the top five for ten answerable questions before gating. Leak rate counts queries with any unauthorized returned chunk. Refusal accuracy checks all 15 decisions, including three role negatives and two unrelated questions. Latency covers warmed retrieval and gating only. Vector-Only uses cosine similarity with VECTOR_THRESHOLD=0.4. No Gemini calls or generation quality scoring. These short policies yield small candidate pools. Repeat on a larger held-out corpus before choosing production thresholds.

## Loom walkthrough

1. Start as Employee. Ask “How many vacation days do I get?” and show the citation and timing.
2. Ask “What is the executive target annual bonus?” Show the refusal. Switch to HR Admin and repeat to see the authorized answer.
3. Under Documents, upload a short TXT memo twice. Show the unchanged hash, edit the file and upload again to show the version bump. Delete the memo.
4. Open Audit log and compare the two bonus requests. Finish with the evaluation table and explain the latency trade-off.
