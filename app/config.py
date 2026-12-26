import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
DATA = ROOT / "data"
LEVELS = ("public", "employee", "manager", "hr_admin")
ROLES = {r: LEVELS[:i+1] for i, r in enumerate(LEVELS) if i}
DENSE = "sentence-transformers/all-MiniLM-L6-v2"
RANKER = "cross-encoder/ms-marco-MiniLM-L-6-v2"
RERANK_THRESHOLD = float(os.getenv("RERANK_THRESHOLD", "0.5"))
VECTOR_THRESHOLD = float(os.getenv("VECTOR_THRESHOLD", "0.4"))
KEY = os.getenv("GEMINI_API_KEY")
MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
