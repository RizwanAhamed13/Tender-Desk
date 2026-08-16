"""API endpoints for the guided tender drafting workflow."""
from __future__ import annotations

import os
import re
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from services.tender_generator import (
    FIELD_DEFINITIONS,
    GEMINI_MODEL,
    analyse_intake,
    clean_details,
    completion_percent,
    generate_tender,
    missing_fields,
    questions_for,
    render_tender_pdf,
)
from services.tender_rag import reference_stats


router = APIRouter(prefix="/tender", tags=["Tender Studio"])


class IntakeRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    details: dict[str, Any] = Field(default_factory=dict)


class GenerateRequest(BaseModel):
    details: dict[str, Any] = Field(default_factory=dict)


class ExportRequest(BaseModel):
    tender: dict[str, Any]


def _api_key(header_key: str | None) -> str:
    return (header_key or os.getenv("GEMINI_API_KEY", "")).strip()


@router.get("/config")
async def tender_config() -> dict[str, Any]:
    stats = reference_stats()
    return {
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
        "model": GEMINI_MODEL,
        "fields": FIELD_DEFINITIONS,
        "reference_library": stats,
        "disclaimer": "Generated tenders are drafts and require authorised human review before publication.",
    }


@router.post("/intake")
async def tender_intake(
    payload: IntakeRequest,
    x_gemini_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    details, acknowledgement, error = await analyse_intake(
        payload.message,
        payload.details,
        _api_key(x_gemini_api_key),
    )
    missing = missing_fields(details)
    questions = questions_for(missing)
    if missing:
        follow_up = "I still need a few details before I can prepare a reliable draft."
    else:
        follow_up = "The required information is complete. Review the captured details, then generate the draft."
    return {
        "details": details,
        "ready": not missing,
        "missing_fields": missing,
        "questions": questions,
        "completion_percent": completion_percent(details),
        "assistant_message": f"{acknowledgement} {follow_up}".strip(),
        "warning": error,
    }


@router.post("/validate")
async def validate_tender(payload: GenerateRequest) -> dict[str, Any]:
    details = clean_details(payload.details)
    missing = missing_fields(details)
    return {
        "details": details,
        "ready": not missing,
        "missing_fields": missing,
        "questions": questions_for(missing),
        "completion_percent": completion_percent(details),
    }


@router.post("/generate")
async def create_tender(
    payload: GenerateRequest,
    x_gemini_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    details = clean_details(payload.details)
    missing = missing_fields(details)
    if missing:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Required tender details are still missing.",
                "missing_fields": missing,
                "questions": questions_for(missing),
            },
        )
    tender, mode, references, warning = await generate_tender(
        details,
        _api_key(x_gemini_api_key),
    )
    return {
        "tender": tender,
        "mode": mode,
        "warning": warning,
        "retrieval": {
            "matches": len(references),
            "categories": sorted({item.category for item in references}),
            "sections": sorted({item.section for item in references}),
        },
    }


@router.post("/export/pdf")
async def export_tender_pdf(payload: ExportRequest) -> Response:
    title = str(payload.tender.get("document_title", "tender-draft"))
    safe_name = re.sub(r"[^a-zA-Z0-9]+", "-", title).strip("-").lower()[:70] or "tender-draft"
    try:
        pdf = render_tender_pdf(payload.tender)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not create PDF: {exc}") from exc
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.pdf"'},
    )
