from __future__ import annotations

import asyncio
import unittest

from pypdf import PdfReader

from services.tender_generator import (
    _guard_unconfirmed_process_clauses,
    clean_details,
    completion_percent,
    generate_tender,
    missing_fields,
    render_tender_pdf,
)
from services.tender_rag import format_reference_context, reference_stats, retrieve_references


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


class TenderWorkflowTests(unittest.TestCase):
    def test_goods_brief_requires_quantity_and_delivery(self) -> None:
        incomplete = {**COMPLETE_GOODS_BRIEF, "quantity": "", "delivery_period": ""}
        self.assertEqual(missing_fields(incomplete)[-2:], ["quantity", "delivery_period"])

    def test_complete_brief_passes_gate(self) -> None:
        self.assertEqual(missing_fields(COMPLETE_GOODS_BRIEF), [])
        self.assertEqual(completion_percent(COMPLETE_GOODS_BRIEF), 100)

    def test_clean_details_drops_unknown_fields(self) -> None:
        cleaned = clean_details({**COMPLETE_GOODS_BRIEF, "unsafe": "ignore me"})
        self.assertNotIn("unsafe", cleaned)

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
        pdf = render_tender_pdf(tender)
        self.assertTrue(pdf.startswith(b"%PDF"))
        reader = PdfReader(__import__("io").BytesIO(pdf))
        self.assertGreaterEqual(len(reader.pages), 2)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        self.assertIn("Supply and Installation of Desktop Computers", text)
        self.assertIn("Authorised Review Checklist", text)


if __name__ == "__main__":
    unittest.main()
