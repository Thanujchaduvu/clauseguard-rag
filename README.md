# ClauseGuard

Local policy and contract search with a role-aware evidence pipeline. Runs as one FastAPI process with embedded Chroma and SQLite. Four synthetic Northstar policies are included. No Docker or Gemini account is required.

## Windows PowerShell

Start in the clauseguard-rag folder. For a fresh checkout with 64-bit Python (tested on 3.14.5), first run

~~~powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
~~~

For the exact tested package versions use requirements.lock in place of requirements.txt. The prepared workspace already has the environment and model files. Run

~~~powershell
.\.venv\Scripts\Activate.ps1
pytest -q
python eval/evaluate.py
uvicorn app.main:app --reload
~~~

Open http://127.0.0.1:8000 or /docs for interactive API documentation. If activation is disabled, invoke .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload directly. Stop with Ctrl+C.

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
