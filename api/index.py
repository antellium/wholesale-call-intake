"""Vercel Python entrypoint.

Vercel's FastAPI preset loads `app` from the repo-root `app.py` and serves every
route, including `/callrail` and `/health`. This module re-exports the same
application so deploys that look for `api/index.py` still find it.

PROCESS_INLINE is set here because this file is only used on serverless, where
returning HTTP 200 before `process_call` finishes can drop the work.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("PROCESS_INLINE", "1")

from app import app  # noqa: E402

__all__ = ["app"]
