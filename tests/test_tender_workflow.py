from __future__ import annotations

import asyncio
import io
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from routes.tenders import extract_pdf_text
from services.bidder_schedules import bidder_response_schedules
from services.tender_generator import (
    _guard_unconfirmed_process_clauses,
    _schema_for_intake,
    clean_details,
    completion_percent,
    generate_tender,
    missing_fields,
    render_tender_pdf,
)
from services.tender_rag import format_reference_context, reference_stats, retrieve_references
from tender_app import app


COMPLETE_GOODS_BRIEF = {
    "buyer_organisation": "Government Engineering College",
    "department": "Information Technology Department",
    "office": "Procurement Cell",
    "tender_title": "Supply and Installation of Desktop Computers",
    "procurement_type": "Goods",
    "category": "Electronics and IT",
    "scope": "Supply, install, configure, and commission 50 desktop computers.",
    "quantity": "50 units",
    "delivery_period": "Within 30 days of purchase order",
    "delivery_location": "College campus, Bengaluru, Karnataka",
    "estimated_value": "INR 30,00,000 inclusive of taxes",
    "bid_end_datetime": "30 September 2026, 17:00 IST",
    "contact_email": "procurement@example.gov.in",
    "technical_requirements": "Intel Core i5 or equivalent, 16 GB RAM, 512 GB SSD, 23.8-inch monitor, five-year onsite warranty.",
    "eligibility_criteria": "Three years of similar supply experience and average annual turnover of INR 60 lakh.",
}


def make_text_pdf(text: str) -> bytes:
    output = io.BytesIO()
    document = canvas.Canvas(output)
    text_object = document.beginText(48, 790)
    for line in text.splitlines():
        text_object.textLine(line)
    document.drawText(text_object)
    document.save()
    return output.getvalue()


class TenderWorkflowTests(unittest.TestCase):
    def test_bidder_response_tables_match_source_schedule(self) -> None:
        schedules = bidder_response_schedules()
        self.assertEqual(len(schedules), 6)
        self.assertEqual(schedules[0]["rows"][0], ["Company Name*", "[Enter your company name]"])
        self.assertEqual(schedules[2]["rows"][3], ["IFSC/Swift Code*", "[Enter IFSC or Swift code]"])
        self.assertEqual(len(schedules[3]["columns"]), 7)
        self.assertEqual(schedules[3]["summary_rows"][-1], "GRAND TOTAL (INR)*")
        self.assertEqual(schedules[-1]["rows"][-1], ["Company Seal/Stamp", "[Affix company seal]"])

    def test_pdf_text_extraction_is_memory_only_and_searchable(self) -> None:
        pdf = make_text_pdf(
            "Government Engineering College\n"
            "Supply and installation of 50 desktop computers\n"
            "Delivery within 30 days in Bengaluru"
        )
        text, pages, truncated, total_characters = extract_pdf_text(pdf)
        self.assertEqual(pages, 1)
        self.assertFalse(truncated)
        self.assertEqual(total_characters, len(text))
        self.assertIn("50 desktop computers", text)

    def test_pdf_intake_returns_deterministic_missing_questions(self) -> None:
        pdf = make_text_pdf("Government Engineering College needs 50 desktop computers for its laboratories.")
        extracted = {
            "buyer_organisation": "Government Engineering College",
            "tender_title": "Supply of Desktop Computers",
            "procurement_type": "Goods",
            "category": "Electronics and IT",
            "scope": "Supply 50 desktop computers for college laboratories.",
            "quantity": "50 desktop computers",
        }
        with patch("routes.tenders.analyse_intake", new=AsyncMock(return_value=(extracted, "I read the PDF brief.", None))):
            response = TestClient(app).post(
                "/tender/intake/pdf",
                files={"file": ("college-brief.pdf", pdf, "application/pdf")},
                data={"details_json": "{}"},
            )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload["ready"])
        self.assertIn("delivery_period", payload["missing_fields"])
        self.assertGreater(len(payload["questions"]), 0)
        self.assertEqual(payload["source"]["filename"], "college-brief.pdf")
        self.assertEqual(payload["source"]["pages"], 1)

    def test_pdf_intake_can_unlock_generation_when_complete(self) -> None:
        pdf = make_text_pdf("Complete procurement brief for desktop computers with all confirmed fields.")
        with patch("routes.tenders.analyse_intake", new=AsyncMock(return_value=(COMPLETE_GOODS_BRIEF, "I captured the complete brief.", None))):
            response = TestClient(app).post(
                "/tender/intake/pdf",
                files={"file": ("complete-brief.pdf", pdf, "application/pdf")},
                data={"details_json": "{}"},
            )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ready"])
        self.assertEqual(payload["completion_percent"], 100)
        self.assertEqual(payload["missing_fields"], [])

    def test_pdf_intake_rejects_disguised_non_pdf(self) -> None:
        response = TestClient(app).post(
            "/tender/intake/pdf",
            files={"file": ("not-really.pdf", b"plain text", "application/pdf")},
            data={"details_json": "{}"},
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("not a valid PDF", response.json()["detail"])

    def test_goods_brief_requires_quantity_and_delivery(self) -> None:
        incomplete = {**COMPLETE_GOODS_BRIEF, "quantity": "", "delivery_period": ""}
        self.assertEqual(missing_fields(incomplete)[-2:], ["quantity", "delivery_period"])

    def test_complete_brief_passes_gate(self) -> None:
        self.assertEqual(missing_fields(COMPLETE_GOODS_BRIEF), [])
        self.assertEqual(completion_percent(COMPLETE_GOODS_BRIEF), 100)

    def test_clean_details_drops_unknown_fields(self) -> None:
        cleaned = clean_details({
            **COMPLETE_GOODS_BRIEF,
            "unsafe": "ignore me",
            "department": "NA",
            "contract_period": "Not applicable",
            "procurement_type": "Two Packet Bid",
        })
        self.assertNotIn("unsafe", cleaned)
        self.assertNotIn("department", cleaned)
        self.assertNotIn("contract_period", cleaned)
        self.assertNotIn("procurement_type", cleaned)

    def test_procurement_type_is_normalised_to_supported_values(self) -> None:
        self.assertEqual(clean_details({"procurement_type": "supply of products"})["procurement_type"], "Goods")
        self.assertEqual(clean_details({"procurement_type": "facility services"})["procurement_type"], "Services")
        self.assertEqual(clean_details({"procurement_type": "civil works"})["procurement_type"], "Works")

    def test_intake_schema_keeps_missing_fields_optional(self) -> None:
        extracted_schema = _schema_for_intake()["properties"]["extracted_details"]
        self.assertNotIn("required", extracted_schema)
        self.assertEqual(
            extracted_schema["properties"]["procurement_type"]["enum"],
            ["Goods", "Services", "Works"],
        )

    def test_reference_retrieval_is_category_relevant(self) -> None:
        stats = reference_stats()
        self.assertGreaterEqual(stats["documents"], 100)
        results = retrieve_references(
            "desktop computers RAM SSD monitor delivery college",
            "Electronics and IT",
            top_k=5,
        )
        self.assertEqual(len(results), 5)
        self.assertTrue(all(item.category == "Electronics and IT" for item in results))
        self.assertGreaterEqual(len({item.document for item in results}), 3)

    def test_plain_language_service_category_routes_to_facility_references(self) -> None:
        results = retrieve_references(
            "mechanised housekeeping sanitation biomedical waste support pest control",
            "hospital housekeeping",
            top_k=5,
        )
        self.assertEqual(len(results), 5)
        self.assertTrue(all(item.category == "Facility Maintenance Services" for item in results))
        context = format_reference_context(results)
        self.assertIn("Structural reference", context)
        self.assertNotIn(results[0].text[:80], context)

    def test_unconfirmed_process_clause_is_removed_for_review(self) -> None:
        tender = {
            "sections": [{
            "heading": "Buyer Terms",
            "rows": [],
            "clauses": [
                "Late submissions will be rejected without review.",
                "A catalogue and test report must be provided.",
                "Incomplete documentation may lead to rejection of the bid.",
                "The buyer reserves the right to vary quantity by 25 percent.",
                "MSE bidders are eligible for exemption from EMD through a surety bond.",
                "Delivery must be completed within 45 days from contract award.",
            ],
            }],
            "review_notes": [],
        }
        guarded = _guard_unconfirmed_process_clauses(tender, COMPLETE_GOODS_BRIEF)
        self.assertEqual(guarded["sections"][0]["clauses"], [])
        self.assertIn(
            "Confirm how late bids or submissions must be handled.",
            guarded["review_notes"],
        )
        self.assertIn(
            "Confirm whether a catalogue, datasheet, or test report is mandatory.",
            guarded["review_notes"],
        )
        self.assertIn(
            "Confirm the applicable document-deficiency rejection or disqualification rules.",
            guarded["review_notes"],
        )
        self.assertIn(
            "Confirm any buyer reservation, cancellation, or quantity-variation powers.",
            guarded["review_notes"],
        )
        self.assertIn(
            "Confirm any EMD exemptions and permitted financial-instrument forms.",
            guarded["review_notes"],
        )
        self.assertIn(
            "Confirm the event that starts the delivery-period clock.",
            guarded["review_notes"],
        )

    def test_template_generation_and_pdf_export(self) -> None:
        tender, mode, references, warning = asyncio.run(generate_tender(COMPLETE_GOODS_BRIEF, ""))
        self.assertEqual(mode, "template")
        self.assertIsNone(warning)
        self.assertGreater(len(references), 0)
        self.assertIn("HUMAN REVIEW REQUIRED", tender["status_label"])
        self.assertEqual(len(tender["bidder_response_schedules"]), 6)
        pdf = render_tender_pdf(tender)
        self.assertTrue(pdf.startswith(b"%PDF"))
        reader = PdfReader(__import__("io").BytesIO(pdf))
        self.assertGreaterEqual(len(reader.pages), 2)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        self.assertIn("Supply and Installation of Desktop Computers", text)
        self.assertIn("Authorised Review Checklist", text)
        self.assertIn("Bidder Response Schedules", text)
        self.assertIn("SECTION 1: BIDDER INFORMATION", text)
        self.assertIn("SECTION 4: PRICING DETAILS", text)
        self.assertIn("GRAND TOTAL (INR)*", text)
        self.assertIn("SECTION 7: AUTHORIZED SIGNATURE", text)


if __name__ == "__main__":
    unittest.main()
