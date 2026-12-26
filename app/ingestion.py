import hashlib
import io
import re
from threading import RLock
from pathlib import Path
from pypdf import PdfReader
from . import config as cfg
from .db import Registry, now
from .retrieval import Index

SEED = {
    "leave_policy_public.md": ("public", "People"),
    "remote_work_employee.md": ("employee", "Operations"),
    "engineering_security_manager.md": ("manager", "Engineering"),
    "executive_comp_hr_admin.md": ("hr_admin", "People"),
}


def chunks(name, raw):
    suffix = Path(name).suffix.lower()
    if suffix == ".pdf":
        pages = [p.extract_text() or "" for p in PdfReader(io.BytesIO(raw)).pages]
    elif suffix in (".md", ".txt"):
        pages = raw.decode("utf-8-sig").split("\f")
    else:
        raise ValueError("Use PDF, Markdown or UTF-8 text.")
    title = Path(name).stem.replace("_", " ")
    for page, body in enumerate(pages, 1):
        section = ""
        for block in re.split(r"(?m)(?=^#{1,6}\s)", body):
            if block.startswith("#"):
                heading, _, block = block.partition("\n")
                if heading.startswith("# "):
                    title = heading[2:].strip() or title
                else:
                    section = heading.lstrip("# ").strip()
            words = block.split()
            for i in range(0, len(words), 135):
                text = " ".join(words[i:i+160])
                yield f"{title} — {section}\n{text}", dict(
                    page=page, section=section, title=re.sub(r"[\[\]|]", "", title)[:100])
                if i+160 >= len(words):
                    break


class Store:
    def __init__(self, path=cfg.DATA, seed=True):
        self.lock = RLock()
        path.mkdir(parents=True, exist_ok=True)
        self.db = Registry(path / "registry.sqlite")
        self.index = Index(path / "chroma")
        self.index.sync(self.db.documents())
        if seed and not self.db.documents():
            for name, tags in SEED.items():
                self.put(name, (cfg.ROOT / "sample_docs" / name).read_bytes(), *tags)

    def replace(self, key, record=None, batch=None):
        col = self.index.collection
        old = col.get(where={"doc_id": key}, include=["documents", "metadatas", "embeddings"])
        try:
            if old["ids"]:
                col.delete(where={"doc_id": key})
            if batch:
                col.upsert(**batch)
            self.db.save(key, record)
        except Exception:
            col.delete(where={"doc_id": key})
            if old["ids"]:
                col.upsert(**{k: old[k] for k in ("ids","documents","metadatas","embeddings")})
            raise
        finally:
            self.index.sync(self.db.documents())

    def delete(self, key):
        with self.lock:
            if not self.db.rows("SELECT 1 FROM documents WHERE doc_id=?", (key,)):
                return False
            self.replace(key)
            return True

    def put(self, name, raw, level, department, version="1.0"):
        name = Path(name).name
        version = version.removeprefix("v")
        if level not in cfg.LEVELS or not re.fullmatch(r"\d{1,6}\.\d{1,6}", version):
            raise ValueError("Invalid access level or version. Use X.Y.")
        key = hashlib.sha256(name.casefold().encode()).hexdigest()[:24]
        digest = hashlib.sha256(raw).hexdigest()
        with self.lock:
            old = self.db.rows("SELECT * FROM documents WHERE doc_id=?", (key,))
            if old:
                prev = old[0]
                if digest == prev["sha256"]:
                    return dict(status="skipped (unchanged)", document=prev)
                major, minor = map(int, prev["version"].split("."))
                if tuple(map(int, version.split("."))) <= (major, minor):
                    version = f"{major}.{minor+1}"
            try:
                parts = list(chunks(name, raw))
            except Exception as exc:
                raise ValueError("Cannot read file. Use text PDF, UTF-8 MD or TXT.") from exc
            if not parts or len(parts) > 2000:
                raise ValueError("Expected 1–2000 readable chunks.")
            record = dict(doc_id=key, filename=name, sha256=digest, access_level=level,
                          department=department, version=version, updated_at=now())
            texts = [t for t, m in parts]
            batch = dict(ids=[f"{key}:{i}" for i in range(len(parts))],
                         documents=texts, embeddings=self.index.embed(texts),
                         metadatas=[dict(record, **m) for t, m in parts])
            self.replace(key, record, batch)
            return dict(status="updated" if old else "created", document=record)
