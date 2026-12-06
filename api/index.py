"""Vercel entry: the real SnapPrice WSGI app.

Vercel sets VERCEL=1, so create_app() runs in serverless mode: SQLite under /tmp and research inside the POST.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import app  # noqa: E402
