"""Tender intake, guarded LLM generation, and export helpers."""
from __future__ import annotations

import io
import json
import os
import re
from datetime import datetime
from typing import Any
from xml.sax.saxutils import escape

from services.bidder_schedules import bidder_response_schedules
from services.tender_rag import format_reference_context, retrieve_references


GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

FIELD_DEFINITIONS: dict[str, dict[str, str]] = {
    "buyer_organisation": {"label": "Buyer organisation", "question": "Which organisation is issuing this tender?"},
    "department": {"label": "Department", "question": "Which department or division is buying?"},
    "office": {"label": "Office", "question": "Which office or unit will own this procurement?"},
    "tender_title": {"label": "Tender title", "question": "What should this procurement be called?"},
    "procurement_type": {"label": "Procurement type", "question": "Is this for goods, services, or works?"},
    "category": {"label": "Category", "question": "What product or service category best describes the requirement?"},
    "scope": {"label": "Scope of work", "question": "Describe exactly what the supplier must provide or perform."},
    "quantity": {"label": "Quantity", "question": "What quantity and unit are required?"},
    "contract_period": {"label": "Contract period", "question": "How long should the service or works contract run?"},
    "delivery_period": {"label": "Delivery period", "question": "How soon must the goods be delivered?"},
    "delivery_location": {"label": "Delivery location", "question": "Where must delivery or service performance take place?"},
    "estimated_value": {"label": "Estimated value", "question": "What is the estimated tender value, including currency and taxes?"},
    "bid_end_datetime": {"label": "Bid deadline", "question": "What is the bid submission deadline, including time and timezone?"},
    "contact_email": {"label": "Buyer contact", "question": "What buyer or grievance contact email should appear?"},
    "technical_requirements": {"label": "Technical requirements", "question": "What mandatory specifications, standards, or service levels must be met?"},
    "eligibility_criteria": {"label": "Eligibility", "question": "What experience, turnover, licences, or certifications must bidders have?"},
    "required_documents": {"label": "Required documents", "question": "Which documents must bidders upload?"},
    "payment_terms": {"label": "Payment terms", "question": "What payment milestones or acceptance conditions should apply?"},
    "emd": {"label": "EMD", "question": "Is an EMD required? If yes, provide the amount or calculation rule."},
    "performance_security": {"label": "Performance security", "question": "Is performance security required? If yes, provide percentage and duration."},
    "evaluation_method": {"label": "Evaluation method", "question": "How should compliant bids be evaluated: total value, item-wise, QCBS, or another method?"},
    "special_terms": {"label": "Special terms", "question": "Are there penalties, warranty, SLA, inspection, or other special conditions?"},
}

COMMON_REQUIRED = [
    "buyer_organisation", "department", "tender_title", "procurement_type", "category",
    "scope", "delivery_location", "estimated_value", "bid_end_datetime", "contact_email",
    "technical_requirements", "eligibility_criteria",
]


def clean_details(details: dict[str, Any] | None) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    empty_markers = {"-", "--", "na", "n/a", "nil", "none", "null", "not available", "not provided", "not applicable"}
    for key, value in (details or {}).items():
        if key not in FIELD_DEFINITIONS or value is None:
            continue
        if isinstance(value, list):
            value = "; ".join(str(item).strip() for item in value if str(item).strip())
        text = re.sub(r"\s+", " ", str(value)).strip()
        if text and text.lower().rstrip(".") not in empty_markers:
            cleaned[key] = text[:6000]
    if "procurement_type" in cleaned:
        value = cleaned["procurement_type"].lower()
        if "service" in value:
            cleaned["procurement_type"] = "Services"
        elif "work" in value:
            cleaned["procurement_type"] = "Works"
        elif "good" in value or "product" in value or "supply" in value:
            cleaned["procurement_type"] = "Goods"
        else:
            del cleaned["procurement_type"]
    return cleaned


def missing_fields(details: dict[str, Any] | None) -> list[str]:
    details = clean_details(details)
    required = list(COMMON_REQUIRED)
    procurement_type = details.get("procurement_type", "").lower()
    if procurement_type == "goods":
        required.extend(["quantity", "delivery_period"])
    elif procurement_type in {"services", "works"}:
        required.append("contract_period")
    return [key for key in required if not details.get(key)]


def completion_percent(details: dict[str, Any] | None) -> int:
    cleaned = clean_details(details)
    required = list(dict.fromkeys(COMMON_REQUIRED + [
        "quantity" if cleaned.get("procurement_type", "").lower() == "goods" else "contract_period"
    ]))
    complete = sum(1 for key in required if cleaned.get(key))
    return round(100 * complete / len(required))


def questions_for(missing: list[str], limit: int = 4) -> list[dict[str, str]]:
    return [
        {"field": key, **FIELD_DEFINITIONS[key]}
        for key in missing[:limit]
        if key in FIELD_DEFINITIONS
    ]


def _schema_for_intake() -> dict[str, Any]:
    properties = {
        key: {"type": "string", "description": definition["label"]}
        for key, definition in FIELD_DEFINITIONS.items()
    }
    properties["procurement_type"]["enum"] = ["Goods", "Services", "Works"]
    return {
        "type": "object",
        "properties": {
            "extracted_details": {
                "type": "object",
                "properties": properties,
            },
            "acknowledgement": {"type": "string"},
        },
        "required": ["extracted_details", "acknowledgement"],
    }


def _schema_for_tender() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "document_title": {"type": "string"},
            "reference_number": {"type": "string"},
            "status_label": {"type": "string"},
            "executive_summary": {"type": "string"},
            "sections": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "heading": {"type": "string"},
                        "introduction": {"type": "string"},
                        "rows": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "label": {"type": "string"},
                                    "value": {"type": "string"},
                                },
                                "required": ["label", "value"],
                            },
                        },
                        "clauses": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["heading", "introduction", "rows", "clauses"],
                },
            },
            "review_notes": {"type": "array", "items": {"type": "string"}},
            "sources_used": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string"},
                        "section": {"type": "string"},
                    },
                    "required": ["category", "section"],
                },
            },
        },
        "required": [
            "document_title", "reference_number", "status_label", "executive_summary",
            "sections", "review_notes", "sources_used",
        ],
    }


async def call_gemini_json(
    prompt: str,
    schema: dict[str, Any],
    api_key: str,
    max_output_tokens: int = 8192,
) -> dict[str, Any]:
    import httpx

    if not api_key:
        raise ValueError("Gemini API key is not configured")
    model = GEMINI_MODEL
    url = GEMINI_ENDPOINT.format(model=model)
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "maxOutputTokens": max_output_tokens,
            "responseMimeType": "application/json",
            "responseSchema": schema,
        },
    }
    async with httpx.AsyncClient(timeout=90) as client:
        response = await client.post(
            url,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json=payload,
        )
    if response.status_code >= 400:
        try:
            reason = response.json().get("error", {}).get("message", response.text)
        except Exception:
            reason = response.text
        raise RuntimeError(f"Gemini request failed ({response.status_code}): {reason[:500]}")
    result = response.json()
    try:
        text = result["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    except (KeyError, IndexError, json.JSONDecodeError) as exc:
        raise RuntimeError("Gemini returned an unreadable structured response") from exc


async def analyse_intake(
    message: str,
    current_details: dict[str, Any] | None,
    api_key: str,
) -> tuple[dict[str, str], str, str | None]:
    current = clean_details(current_details)
    if not api_key:
        return current, "I can check the tender once a Gemini API key is connected.", None
    prompt = f"""
You are the intake clerk for an Indian public-procurement tender drafting tool.
Extract only facts explicitly stated in the latest user message. Never infer missing dates,
amounts, technical requirements, eligibility thresholds, security amounts, or contact details.
Use an empty string for every absent or not-applicable field; never write NA, N/A, nil, none,
not available, or another placeholder. procurement_type must be exactly Goods, Services, or
Works. A bid method such as one/two packet, single/two cover, or RA is not a procurement type.
A named product being supplied is Goods, a continuing operational activity is Services, and a
construction/civil/repair project is Works.
Preserve quantities together with their stated units, and preserve the complete scope statement;
do not shorten it to the tender title.
Current confirmed details (do not repeat these as newly extracted):
{json.dumps(current, ensure_ascii=False, indent=2)}

Latest user message:
{message.strip()}

Return the newly extracted fields and a short, natural acknowledgement of what was understood.
Do not ask questions; the application deterministically selects the next missing questions.
""".strip()
    try:
        result = await call_gemini_json(prompt, _schema_for_intake(), api_key, 6000)
        extracted = clean_details(result.get("extracted_details", {}))
        merged = {**current, **extracted}
        acknowledgement = str(result.get("acknowledgement", "Thanks, I captured those details.")).strip()

        # Gemini can occasionally under-extract a dense paragraph while still returning valid
        # JSON. Retry only for long messages with several mandatory gaps, then merge facts from
        # both passes. The deterministic completeness gate remains the final authority.
        remaining = missing_fields(merged)
        if len(message.strip()) >= 240 and len(remaining) >= 3:
            retry_prompt = f"""
You are performing a second, careful extraction pass for an Indian public-procurement intake.
The first pass captured these confirmed details:
{json.dumps(merged, ensure_ascii=False, indent=2)}

The mandatory fields still not captured are:
{json.dumps(remaining, ensure_ascii=False)}

Re-read the original user message below and extract every explicitly stated missing fact.
Do not infer or manufacture information. A named procured product or service can be captured as
the category. Preserve quantities with their units and preserve the complete scope statement.

ORIGINAL USER MESSAGE
{message.strip()}

Return only newly recovered fields plus a brief acknowledgement. Do not ask questions.
""".strip()
            retry_result = await call_gemini_json(retry_prompt, _schema_for_intake(), api_key, 6000)
            recovered = clean_details(retry_result.get("extracted_details", {}))
            merged = {**merged, **recovered}
        quantity = merged.get("quantity", "")
        category = merged.get("category", "")
        if quantity and category and re.fullmatch(r"[\d,.]+", quantity):
            explicit_quantity = re.search(
                rf"\b{re.escape(quantity)}\s+{re.escape(category)}\b",
                message,
                re.I,
            )
            if explicit_quantity:
                merged["quantity"] = explicit_quantity.group(0)
        return merged, acknowledgement, None
    except Exception as exc:
        return current, "I could not read that message, but your previously confirmed details are safe.", str(exc)


def _local_tender(details: dict[str, str], references: list[Any]) -> dict[str, Any]:
    procurement = details.get("procurement_type", "Procurement")
    rows = [
        {"label": FIELD_DEFINITIONS[key]["label"], "value": details[key]}
        for key in [
            "buyer_organisation", "department", "office", "category", "procurement_type",
            "estimated_value", "bid_end_datetime", "delivery_location",
        ]
        if details.get(key)
    ]
    technical_rows = [
        {"label": "Scope", "value": details.get("scope", "")},
        {"label": "Technical requirements", "value": details.get("technical_requirements", "")},
    ]
    for key in ("quantity", "delivery_period", "contract_period"):
        if details.get(key):
            technical_rows.append({"label": FIELD_DEFINITIONS[key]["label"], "value": details[key]})
    return {
        "document_title": details.get("tender_title", "Tender Document"),
        "reference_number": f"DRAFT-{datetime.now().strftime('%Y%m%d-%H%M')}",
        "status_label": "DRAFT - HUMAN REVIEW REQUIRED",
        "executive_summary": (
            f"{details.get('buyer_organisation')} invites eligible bidders for {details.get('tender_title')}. "
            "This draft must be reviewed and approved by the authorised procurement officer before publication."
        ),
        "sections": [
            {"heading": "1. Bid Details", "introduction": "Core procurement information.", "rows": rows, "clauses": []},
            {"heading": "2. Scope and Technical Requirements", "introduction": "The successful bidder shall meet the following requirement.", "rows": technical_rows, "clauses": []},
            {"heading": "3. Bidder Eligibility", "introduction": "Minimum qualifying requirements.", "rows": [{"label": "Eligibility criteria", "value": details.get("eligibility_criteria", "")}], "clauses": []},
            {"heading": "4. Commercial Conditions", "introduction": "Commercial and evaluation controls.", "rows": [
                {"label": FIELD_DEFINITIONS[key]["label"], "value": details[key]}
                for key in ["evaluation_method", "payment_terms", "emd", "performance_security"]
                if details.get(key)
            ], "clauses": [details["special_terms"]] if details.get("special_terms") else []},
            {"heading": "5. Documents to be Submitted", "introduction": "Bidders shall submit supporting evidence.", "rows": [], "clauses": [details.get("required_documents", "Registration, eligibility, technical compliance, and price documents as applicable.")]},
        ],
        "review_notes": [
            "Confirm dates, monetary thresholds, EMD/ePBG, taxes, and approval authority.",
            "Validate all eligibility and technical requirements against the applicable procurement rules.",
            "This document is a drafting aid and is not an official GeM-generated bid document.",
        ],
        "sources_used": [
            {"category": item.category, "section": item.section}
            for item in references[:5]
        ],
        "bidder_response_schedules": bidder_response_schedules(),
    }


def _guard_unconfirmed_process_clauses(
    tender: dict[str, Any], details: dict[str, str]
) -> dict[str, Any]:
    """Remove publication-sensitive process assumptions not present in buyer facts."""
    confirmed = " ".join(details.values()).lower()
    checks = [
        (re.compile(r"(?:late|received after).*(?:bid|bids|submission|submissions)?.*(?:reject|accept|consider)|(?:bid|bids|submission|submissions).*(?:late|received after|after the specified).*(?:reject|not be considered)", re.I),
         "Confirm how late bids or submissions must be handled."),
        (re.compile(r"(?:submit|submitted|submission).*(?:portal|electronically|online|offline|physical)", re.I),
         "Confirm the approved bid submission mode and destination."),
        (re.compile(r"emd.*(?:refund|return|release)", re.I),
         "Confirm the applicable EMD refund or release process."),
        (re.compile(r"(?:buyer|authority).*(?:verify|verification).*(?:original|document)", re.I),
         "Confirm the buyer's document-verification procedure."),
        (re.compile(r"(?:catalogue|data\s*sheets?|test report)", re.I),
         "Confirm whether a catalogue, datasheet, or test report is mandatory."),
        (re.compile(r"(?:failure|failing|lack|incomplete|non-compliance).*(?:reject|rejection|disqualif)", re.I),
         "Confirm the applicable document-deficiency rejection or disqualification rules."),
        (re.compile(r"buyer reserves the right", re.I),
         "Confirm any buyer reservation, cancellation, or quantity-variation powers."),
        (re.compile(r"(?:mse|micro and small enterprise|surety bond|exemption from emd)", re.I),
         "Confirm any EMD exemptions and permitted financial-instrument forms."),
        (re.compile(r"within\s+[\d,.]+\s+days?.*contract award", re.I),
         "Confirm the event that starts the delivery-period clock."),
        (re.compile(r"within\s+[\d,.]+\s+days?.*purchase order", re.I),
         "Confirm the event that starts the delivery-period clock."),
    ]
    review_notes = tender.get("review_notes")
    if not isinstance(review_notes, list):
        review_notes = []

    def unconfirmed_note(value: str) -> str | None:
        for pattern, note in checks:
            if pattern.search(value) and not pattern.search(confirmed):
                return note
        return None

    sections = tender.get("sections")
    if isinstance(sections, list):
        for section in sections:
            if not isinstance(section, dict):
                continue
            clauses = section.get("clauses")
            if isinstance(clauses, list):
                safe_clauses: list[str] = []
                for clause in clauses:
                    value = str(clause).strip()
                    note = unconfirmed_note(value)
                    if note:
                        if note not in review_notes:
                            review_notes.append(note)
                    elif value:
                        safe_clauses.append(value)
                section["clauses"] = safe_clauses
            rows = section.get("rows")
            if isinstance(rows, list):
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    value = str(row.get("value", "")).strip()
                    note = unconfirmed_note(value)
                    if note:
                        row["value"] = "To be confirmed by Buyer."
                        if note not in review_notes:
                            review_notes.append(note)
    tender["review_notes"] = review_notes
    return tender


async def generate_tender(details: dict[str, Any], api_key: str) -> tuple[dict[str, Any], str, list[Any], str | None]:
    cleaned = clean_details(details)
    query = " ".join(
        cleaned.get(key, "")
        for key in ["tender_title", "category", "procurement_type", "scope", "technical_requirements", "eligibility_criteria"]
    )
    references = retrieve_references(query, cleaned.get("category", ""), top_k=8)
    if not api_key:
        return _local_tender(cleaned, references), "template", references, None

    reference_context = format_reference_context(references)
    prompt = f"""
You are a senior Indian public-procurement specialist. Draft a complete, clear tender using the
confirmed buyer facts below and the retrieved GeM tender excerpts only as structural references.

CONFIRMED BUYER FACTS
{json.dumps(cleaned, ensure_ascii=False, indent=2)}

RETRIEVED STRUCTURAL SIGNALS
{reference_context or '[No structural signals were available. Use the required section structure only.]'}

RULES
1. Structural signals identify useful section types only. Never add a substantive rule, clause,
   exemption, instrument, threshold, or buyer power from a reference.
2. Never invent buyer-specific facts. If a non-critical clause needs confirmation, write "To be confirmed by Buyer"
   and add a precise review note.
3. Do not assume a submission portal, online/offline submission mode, bid-opening process, EMD refund process,
   L1/QCBS award method, verification power, rejection rule, or contract procedure unless it appears in the
   confirmed buyer facts. Put unresolved process decisions in review_notes instead.
4. Preserve the useful GeM-style organisation: Bid Details; Scope; Technical Specifications; Eligibility;
   Required Documents; EMD/ePBG; Evaluation and Commercial Terms; Delivery/Service Levels; Buyer Terms.
5. Use plain professional English. Avoid decorative prose and avoid claiming this is an official GeM document.
6. Make clauses testable and internally consistent with the confirmed facts.
7. Set reference_number to "DRAFT"; the application assigns a safe draft identifier.
8. Status must visibly say "DRAFT - HUMAN REVIEW REQUIRED".
9. sources_used may identify only the reference category and section, never the filename.
""".strip()
    try:
        tender = await call_gemini_json(prompt, _schema_for_tender(), api_key, 14000)
        tender["status_label"] = "DRAFT - HUMAN REVIEW REQUIRED"
        tender["reference_number"] = f"DRAFT-{datetime.now().strftime('%Y%m%d-%H%M')}"
        review_notes = tender.get("review_notes")
        if not isinstance(review_notes, list):
            review_notes = []
        assignment_note = "Assign the approved tender/reference number before publication."
        if assignment_note not in review_notes:
            review_notes.insert(0, assignment_note)
        tender["review_notes"] = review_notes
        tender = _guard_unconfirmed_process_clauses(tender, cleaned)
        tender["bidder_response_schedules"] = bidder_response_schedules()
        return tender, "gemini+rag", references, None
    except Exception as exc:
        return _local_tender(cleaned, references), "template", references, str(exc)


def render_tender_pdf(tender: dict[str, Any]) -> bytes:
    """Render a polished, paginated tender PDF from the structured document."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        BaseDocTemplate, Frame, KeepTogether, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle,
    )

    buffer = io.BytesIO()
    page_width, page_height = A4
    margin = 18 * mm
    doc = BaseDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=24 * mm,
        bottomMargin=20 * mm,
        title=str(tender.get("document_title", "Tender Document")),
        author="TenderDesk",
    )
    styles = getSampleStyleSheet()
    navy = colors.HexColor("#152C3B")
    green = colors.HexColor("#24745D")
    pale = colors.HexColor("#EEF4F1")
    line = colors.HexColor("#CCD7D2")
    muted = colors.HexColor("#5B6B66")
    title_style = ParagraphStyle("TenderTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=19, leading=24, textColor=navy, alignment=TA_CENTER, spaceAfter=8)
    status_style = ParagraphStyle("Status", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8, leading=11, textColor=green, alignment=TA_CENTER, spaceAfter=14)
    heading_style = ParagraphStyle("Section", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=navy, spaceBefore=13, spaceAfter=7)
    body_style = ParagraphStyle("Body", parent=styles["BodyText"], fontName="Helvetica", fontSize=9, leading=13, textColor=navy, spaceAfter=6)
    small_style = ParagraphStyle("Small", parent=body_style, fontSize=8, leading=11, textColor=muted)

    def header_footer(canvas: Any, document: Any) -> None:
        canvas.saveState()
        canvas.setStrokeColor(line)
        canvas.setLineWidth(0.5)
        canvas.line(margin, page_height - 15 * mm, page_width - margin, page_height - 15 * mm)
        canvas.setFont("Helvetica-Bold", 8)
        canvas.setFillColor(navy)
        canvas.drawString(margin, page_height - 11.5 * mm, "TENDERDESK")
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(muted)
        canvas.drawRightString(page_width - margin, page_height - 11.5 * mm, str(tender.get("reference_number", "DRAFT")))
        canvas.line(margin, 13 * mm, page_width - margin, 13 * mm)
        canvas.drawString(margin, 8.5 * mm, "Draft generated for authorised review")
        canvas.drawRightString(page_width - margin, 8.5 * mm, f"Page {document.page}")
        canvas.restoreState()

    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="normal")
    doc.addPageTemplates([PageTemplate(id="tender", frames=frame, onPage=header_footer)])

    story: list[Any] = [
        Spacer(1, 9 * mm),
        Paragraph("BID DOCUMENT", small_style),
        Paragraph(escape(str(tender.get("document_title", "Tender Document"))), title_style),
        Paragraph(escape(str(tender.get("status_label", "DRAFT - HUMAN REVIEW REQUIRED"))), status_style),
        Table(
            [[Paragraph("Reference", small_style), Paragraph(escape(str(tender.get("reference_number", "DRAFT"))), body_style)]],
            colWidths=[42 * mm, 122 * mm],
            style=TableStyle([
                ("BACKGROUND", (0, 0), (0, 0), pale),
                ("BOX", (0, 0), (-1, -1), 0.6, line),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, line),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]),
        ),
        Spacer(1, 8 * mm),
        Paragraph("Purpose", heading_style),
        Paragraph(escape(str(tender.get("executive_summary", ""))), body_style),
    ]

    for section in tender.get("sections", []):
        story.append(Paragraph(escape(str(section.get("heading", "Section"))), heading_style))
        if section.get("introduction"):
            story.append(Paragraph(escape(str(section["introduction"])), body_style))
        rows = section.get("rows") or []
        if rows:
            table_data = [
                [Paragraph("Requirement", small_style), Paragraph("Tender provision", small_style)]
            ]
            for row in rows:
                table_data.append([
                    Paragraph(escape(str(row.get("label", ""))), small_style),
                    Paragraph(escape(str(row.get("value", ""))), body_style),
                ])
            table = Table(table_data, colWidths=[55 * mm, 109 * mm], repeatRows=1)
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), navy),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("BACKGROUND", (0, 1), (0, -1), pale),
                ("BOX", (0, 0), (-1, -1), 0.6, line),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, line),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            story.extend([table, Spacer(1, 4 * mm)])
        for index, clause in enumerate(section.get("clauses") or [], start=1):
            story.append(Paragraph(f"{index}. {escape(str(clause))}", body_style))

    story.extend([Spacer(1, 8 * mm), Paragraph("Authorised Review Checklist", heading_style)])
    for note in tender.get("review_notes") or []:
        story.append(Paragraph(f"&#9633;&nbsp;&nbsp;{escape(str(note))}", body_style))
    approval_rows = [
        ["Prepared by", "", "Date", ""],
        ["Reviewed by", "", "Date", ""],
        ["Approved by", "", "Date", ""],
    ]
    approval_table = Table(approval_rows, colWidths=[28 * mm, 62 * mm, 18 * mm, 56 * mm], rowHeights=[14 * mm] * 3)
    approval_table.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, line),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, line),
        ("BACKGROUND", (0, 0), (0, -1), pale),
        ("BACKGROUND", (2, 0), (2, -1), pale),
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(KeepTogether([
        Spacer(1, 10 * mm),
        Paragraph("Approval", heading_style),
        approval_table,
    ]))

    schedules = tender.get("bidder_response_schedules") or bidder_response_schedules()
    story.extend([
        PageBreak(),
        Paragraph("Bidder Response Schedules", title_style),
        Paragraph(
            "Complete all mandatory fields marked with an asterisk (*) and submit these schedules with the tender response.",
            body_style,
        ),
        Spacer(1, 3 * mm),
    ])
    annexure_cell = ParagraphStyle(
        "AnnexureCell", parent=small_style, fontSize=7.2, leading=9.2, textColor=navy, spaceAfter=0,
    )
    annexure_head = ParagraphStyle(
        "AnnexureHead", parent=annexure_cell, fontName="Helvetica-Bold", textColor=colors.white,
    )
    pricing_cell = ParagraphStyle(
        "PricingCell", parent=annexure_cell, fontSize=6.2, leading=7.5,
    )
    pricing_head = ParagraphStyle(
        "PricingHead", parent=pricing_cell, fontName="Helvetica-Bold", textColor=colors.white,
    )

    for schedule in schedules:
        columns = schedule.get("columns") or []
        rows = schedule.get("rows") or []
        is_pricing = len(columns) == 7
        cell_style = pricing_cell if is_pricing else annexure_cell
        head_style = pricing_head if is_pricing else annexure_head
        story.append(Paragraph(escape(str(schedule.get("title", "Schedule"))), heading_style))
        if schedule.get("note"):
            story.append(Paragraph(escape(str(schedule["note"])), small_style))
        table_data = [[Paragraph(escape(str(value)), head_style) for value in columns]]
        table_data.extend([
            [Paragraph(escape(str(value)), cell_style) for value in row]
            for row in rows
        ])
        summary_start = len(table_data)
        for label in schedule.get("summary_rows") or []:
            table_data.append([Paragraph(escape(str(label)), cell_style)] + [""] * (len(columns) - 1))

        col_widths = (
            [38 * mm, 16 * mm, 18 * mm, 22 * mm, 22 * mm, 17 * mm, 31 * mm]
            if is_pricing else [55 * mm, 109 * mm]
        )
        schedule_table = Table(table_data, colWidths=col_widths, repeatRows=1, hAlign="LEFT")
        commands: list[tuple[Any, ...]] = [
            ("BACKGROUND", (0, 0), (-1, 0), navy),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("BOX", (0, 0), (-1, -1), 0.6, line),
            ("INNERGRID", (0, 0), (-1, -1), 0.35, line),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5 if not is_pricing else 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5 if not is_pricing else 3),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
        for row_index in range(2, summary_start, 2):
            commands.append(("BACKGROUND", (0, row_index), (-1, row_index), colors.HexColor("#F6F7F6")))
        for row_index in range(summary_start, len(table_data)):
            commands.extend([
                ("SPAN", (0, row_index), (-2, row_index)),
                ("ALIGN", (0, row_index), (-2, row_index), "RIGHT"),
                ("FONTNAME", (0, row_index), (-1, row_index), "Helvetica-Bold"),
                ("BACKGROUND", (0, row_index), (-1, row_index), pale),
            ])
        schedule_table.setStyle(TableStyle(commands))
        story.extend([schedule_table, Spacer(1, 4 * mm)])
        if schedule.get("official_use"):
            story.extend([
                Paragraph("For Official Use Only:", small_style),
                Paragraph(escape(str(schedule["official_use"])), small_style),
            ])
    doc.build(story)
    return buffer.getvalue()
