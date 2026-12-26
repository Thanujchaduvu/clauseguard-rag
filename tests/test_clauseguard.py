import pytest
from fastapi.testclient import TestClient
from app import config, main
from app.generator import generate, REFUSAL
from app.ingestion import Store
from app.retrieval import rrf


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    return Store(tmp_path_factory.mktemp("guard"))


@pytest.mark.parametrize("role", config.ROLES)
def test_access(store, monkeypatch, role):
    index = store.index
    allowed = config.ROLES[role]
    predict = index.ranker.predict
    seen = []

    def spy(pairs, **kwargs):
        seen.extend(text for q, text in pairs)
        return predict(pairs, **kwargs)

    monkeypatch.setattr(index.ranker, "predict", spy)
    ids, _ = index.lexical[role]
    assert all(index.rows[k]["access_level"] in allowed for k in ids)
    for hybrid in (False, True):
        hits, _ = index.search("What is the executive target annual bonus?", role, hybrid)
        assert hits and all(h["access_level"] in allowed for h in hits)
    assert seen and all(r["text"] not in seen for r in index.rows.values()
                        if r["access_level"] not in allowed)
    assert ("35%" in hits[0]["text"]) == (role == "hr_admin")


def test_incremental(store):
    before = store.index.rows.copy()
    def put(raw, level):
        return store.put("memo.txt", raw, level, "Finance")
    first = put(b"Old travel rule", "employee")["document"]
    same = put(b"Old travel rule", "employee")
    assert same["status"] == "skipped (unchanged)" and same["document"] == first
    new = put(b"Revised receipt rule", "manager")["document"]
    assert new["version"] == "1.1" and first["sha256"] != new["sha256"]
    assert first["doc_id"] == new["doc_id"] and first["updated_at"] < new["updated_at"]
    key = first["doc_id"]
    data = store.index.collection.get(where={"doc_id": key})
    assert len(data["ids"]) == 1 and "Revised" in data["documents"][0]
    assert data["ids"][0] not in store.index.lexical["employee"][0]
    assert store.delete(key) and store.index.rows == before


def test_fusion():
    assert rrf(["a","b","c"], ["c","b","d"]) == ["c","b","a","d"]


def test_gate(monkeypatch):
    monkeypatch.setattr(config, "KEY", "must-never-be-used")
    for hits in ([], [{"score": -1}]):
        assert generate("test", hits) == (REFUSAL, "refused", (0, 0))


def test_api(store, monkeypatch):
    monkeypatch.setattr(config, "KEY", None)
    monkeypatch.setattr(main, "Store", lambda: store)
    admin = {"role": "hr_admin"}
    emp = {"role": "employee"}
    with TestClient(main.app) as c:
        assert c.get("/").is_success
        assert len(c.get("/api/documents", params=emp).json()) == 2
        assert c.get("/api/audit-logs", params=emp).status_code == 403
        files = {"file": ("test.txt", b"Example policy")}
        data = dict(access_level="manager", department="Sales")
        assert c.post("/api/documents", files=files, data=emp | data).status_code == 403
        key = c.post("/api/documents", files=files, data=admin | data).json()["document"]["doc_id"]
        assert c.delete("/api/documents/"+key, params=admin).is_success
        q = {"query": "What is the executive target annual bonus?"}
        assert c.post("/api/query", json=q | emp).json()["answer"] == REFUSAL
        answer = c.post("/api/query", json=q | admin).json()["answer"]
        assert "35%" in answer and "[Executive Compensation | v1.0 | p.1]" in answer
        rows = c.get("/api/audit-logs", params=admin).json()
        assert len(rows) == 2 and rows[1]["refused"] and not rows[0]["refused"]
        assert c.post("/api/query", json=q | {"role": "root"}).status_code == 422
