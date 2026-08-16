"""Lightweight TenderDesk server.

Run with: uvicorn tender_app:app --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from routes import tenders


app = FastAPI(
    title="TenderDesk - Guided Tender Drafting",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(tenders.router)


@app.get("/health", tags=["System"])
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "TenderDesk"}


@app.get("/{full_path:path}", include_in_schema=False)
async def spa_fallback(request: Request, full_path: str):
    asset_path = os.path.join("./static", full_path)
    if full_path and os.path.isfile(asset_path):
        return FileResponse(asset_path)
    response = FileResponse("./static/index.html", media_type="text/html")
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response
