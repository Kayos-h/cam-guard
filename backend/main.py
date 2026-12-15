"""Vercel Python entrypoint.

The application itself lives in :mod:`app.main`; Vercel auto-detects a root
``main.py`` with a top-level ``app`` object as the FastAPI handler.
"""

from app.main import app

__all__ = ["app"]
