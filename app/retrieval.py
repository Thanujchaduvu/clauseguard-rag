import re
from collections import Counter
from time import perf_counter
from . import config as cfg
import torch
import chromadb
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer, CrossEncoder


def tokens(text):
    return re.findall(r"\w+", text.lower())


def rrf(*lists, k=60):
    scores = Counter()
    for ranking in lists:
        for rank, key in enumerate(ranking, 1):
            scores[key] += 1 / (k + rank)
    return [key for key, score in scores.most_common()]


def elapsed(start):
    return round((perf_counter() - start) * 1000, 2)


def load_model(cls, name, folder, **kwargs):
    local = cfg.ROOT / ".models" / folder
    if (local / "model.safetensors").exists():
        return cls(str(local), **kwargs)
    try:
        return cls(name, local_files_only=True, **kwargs)
    except OSError:
        return cls(name, **kwargs)


class Index:
    def __init__(self, path):
        torch.set_num_threads(min(4, torch.get_num_threads()))
        self.encoder = load_model(SentenceTransformer, cfg.DENSE, "encoder")
        self.ranker = load_model(CrossEncoder, cfg.RANKER, "ranker",
                                 activation_fn=torch.nn.Sigmoid())
        self.client = chromadb.PersistentClient(path=str(path))
        self.collection = self.client.get_or_create_collection(
            "policies", metadata={"hnsw:space": "cosine"}, embedding_function=None)

    def embed(self, texts):
        return self.encoder.encode(texts, normalize_embeddings=True,
                                   show_progress_bar=False).tolist()

    def sync(self, documents):
        valid = {d["doc_id"]: d for d in documents}
        data = self.collection.get()
        self.rows = {}
        for key, text, meta in zip(data["ids"], data["documents"], data["metadatas"]):
            doc = valid.get(meta["doc_id"])
            if doc and all(meta[k] == v for k, v in doc.items()):
                self.rows[key] = dict(meta, text=text, chunk_id=key)
        self.lexical = {}
        for role, levels in cfg.ROLES.items():
            ids = [k for k, r in self.rows.items() if r["access_level"] in levels]
            self.lexical[role] = ids, BM25Okapi([tokens(self.rows[k]["text"]) for k in ids]) if ids else None

    def search(self, query, role, hybrid=True):
        start = perf_counter()
        ids, bm = self.lexical[role]
        if not ids:
            return [], {"retrieval": 0, "rerank": 0}
        result = self.collection.query(query_embeddings=self.embed([query]),
            where={"access_level": {"$in": list(cfg.ROLES[role])}},
            n_results=min(20, len(ids)), include=["distances"])
        allowed = set(ids)
        dense = {k: 1-float(d) for k, d in zip(result["ids"][0], result["distances"][0])
                 if k in allowed}
        if not hybrid:
            return [dict(self.rows[k], score=dense[k]) for k in list(dense)[:5]], {
                "retrieval": elapsed(start), "rerank": 0}
        scores = bm.get_scores(tokens(query))
        lexical = [ids[i] for i in scores.argsort()[::-1][:20] if scores[i] > 0]
        pool = rrf(dense, lexical)[:20]
        timing = {"retrieval": elapsed(start)}
        start = perf_counter()
        if pool:
            values = self.ranker.predict([(query, self.rows[k]["text"]) for k in pool],
                                         show_progress_bar=False)
            hits = [dict(self.rows[k], score=float(v)) for k, v in zip(pool, values)]
        else:
            hits = []
        timing["rerank"] = elapsed(start)
        return sorted(hits, key=lambda h: -h["score"])[:5], timing
