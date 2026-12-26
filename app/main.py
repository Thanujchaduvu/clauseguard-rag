from contextlib import asynccontextmanager
from time import perf_counter
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ConfigDict

from . import config as cfg
from .generator import generate
from .ingestion import Store
from .retrieval import elapsed

Role = Literal["employee", "manager", "hr_admin"]


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=1500)
    role: Role


def admin(role):
    if role != "hr_admin":
        raise HTTPException(403, "HR admin required")


@asynccontextmanager
async def lifespan(app):
    app.state.store = Store()
    yield
    app.state.store.db.conn.close()


app = FastAPI(title="ClauseGuard", lifespan=lifespan)


@app.get("/")
def home():
    return FileResponse(cfg.ROOT / "static/index.html")


@app.get("/api/documents")
def documents(role: Role):
    store = app.state.store
    with store.lock:
        return [d for d in store.db.documents() if d["access_level"] in cfg.ROLES[role]]


@app.post("/api/documents")
def upload(file: UploadFile = File(), role: Role = Form(), access_level: str = Form(),
           department: str = Form(min_length=1, max_length=80), version: str = Form("1.0")):
    admin(role)
    raw = file.file.read(10_485_761)
    if len(raw) > 10_485_760:
        raise HTTPException(413, "10 MiB limit")
    try:
        return app.state.store.put(file.filename or "", raw, access_level, department, version)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/documents/{doc_id}")
def remove(doc_id: str, role: Role):
    admin(role)
    if not app.state.store.delete(doc_id):
        raise HTTPException(404, "Document not found")
    return {"status": "deleted"}


@app.get("/api/audit-logs")
def audit(role: Role):
    admin(role)
    store = app.state.store
    with store.lock:
        return store.db.logs()


@app.post("/api/query")
def ask(body: Question):
    start = perf_counter()
    store = app.state.store
    hits, mode, counts = [], "refused", (0, 0)
    with store.lock:
        try:
            hits, timing = store.index.search(body.query, body.role)
            t = perf_counter()
            answer, mode, counts = generate(body.query, hits)
            timing["generation"] = elapsed(t)
        finally:
            latency = elapsed(start)
            store.db.audit(body.role, body.query, hits, mode == "refused", latency, counts)
        return dict(answer=answer, refused=mode == "refused", mode=mode,
                    confidence=hits[0]["score"] if hits else 0,
                    latency_ms=latency, breakdown_ms=timing,
                    retrieved_doc_ids=list(dict.fromkeys(h["doc_id"] for h in hits)))
