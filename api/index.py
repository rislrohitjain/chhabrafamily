"""Vercel serverless entrypoint exposing the FastAPI app."""

from api import app

__all__ = ["app"]
