import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import config as cfg
from app.generator import refused
from app.ingestion import Store
from app.retrieval import elapsed


def run(index, cases, hybrid):
    hits = leaks = correct = positives = 0
    latency = 0
    threshold = cfg.RERANK_THRESHOLD if hybrid else cfg.VECTOR_THRESHOLD
    for case in cases:
        expected = case["expected_doc"]
        role = case["role"]
        start = perf_counter()
        results, _ = index.search(case["query"], role, hybrid)
        reject = refused(results, threshold)
        latency += elapsed(start)
        if expected:
            positives += 1
            hits += any(r["filename"] == expected and case["answer"].lower() in r["text"].lower()
                        for r in results)
        leaks += any(r["access_level"] not in cfg.ROLES[role] for r in results)
        correct += reject == (expected is None)
    n = len(cases)
    name = "Hybrid+Rerank" if hybrid else "Vector-Only"
    print(f"| {name} | {hits/positives:.1%} | {leaks/n:.1%} | {correct/n:.1%} | {latency/n:.1f} ms |")
    return leaks


if __name__ == "__main__":
    cases = json.loads(Path(__file__).with_name("test_qa.json").read_text())
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        store = Store(Path(tmp))
        for hybrid in (False, True):
            store.index.search("vacation", "employee", hybrid)
        print("| Method | Hit@5 | RBAC Leak Rate | Refusal Accuracy | Avg latency |")
        print("|:---|---:|---:|---:|---:|")
        failures = sum(run(store.index, cases, h) for h in (False, True))
        store.db.conn.close()
        if failures:
            raise SystemExit("RBAC failure")
