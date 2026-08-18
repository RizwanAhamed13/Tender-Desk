"""Fixed bidder-response tables transcribed from Bid_Document.pdf."""
from __future__ import annotations

from typing import Any


BIDDER_RESPONSE_SCHEDULES: list[dict[str, Any]] = [
    {
        "title": "SECTION 1: BIDDER INFORMATION",
        "columns": ["Field", "Details"],
        "rows": [
            ["Company Name*", "[Enter your company name]"],
            ["Registration Number*", "[Enter company registration number]"],
            ["Business Type*", "[Proprietor / Partnership / Company / LLP / Other]"],
            ["Contact Person*", "[Enter full name]"],
            ["Email Address*", "[Enter email]"],
            ["Phone Number*", "[Enter phone number]"],
            ["Fax Number", "[Enter fax (if applicable)]"],
            ["Website", "[Enter website URL]"],
        ],
    },
    {
        "title": "SECTION 2: BIDDER ADDRESS",
        "columns": ["Address Component", "Details"],
        "rows": [
            ["Street Address*", "[Enter street address]"],
            ["City/Town*", "[Enter city/town]"],
            ["State/Province*", "[Enter state/province]"],
            ["Postal Code*", "[Enter postal code]"],
            ["Country*", "[Enter country]"],
            ["Branch/Office (if different)", "[Enter if applicable]"],
        ],
    },
    {
        "title": "SECTION 3: FINANCIAL INFORMATION",
        "columns": ["Field", "Details"],
        "rows": [
            ["Bank Name*", "[Enter bank name]"],
            ["Account Holder Name*", "[Enter account holder name]"],
            ["Account Number*", "[Enter account number]"],
            ["IFSC/Swift Code*", "[Enter IFSC or Swift code]"],
            ["Branch Name", "[Enter branch name]"],
        ],
    },
    {
        "title": "SECTION 4: PRICING DETAILS",
        "note": "Provide detailed pricing for all items/services as per tender requirements. Use additional rows as needed.",
        "columns": [
            "Item/Service Description*", "Unit", "Quantity*", "Unit Price (INR)*",
            "Total (INR)*", "GST %", "Total with GST (INR)",
        ],
        "rows": [
            ["[Item 1]", "", "", "", "", "", ""],
            ["[Item 2]", "", "", "", "", "", ""],
            ["[Item 3]", "", "", "", "", "", ""],
            ["[Item 4]", "", "", "", "", "", ""],
            ["[Item 5]", "", "", "", "", "", ""],
            ["", "", "", "", "", "", ""],
        ],
        "summary_rows": ["SUBTOTAL", "Total GST Amount", "GRAND TOTAL (INR)*"],
    },
    {
        "title": "SECTION 5: DELIVERY & PAYMENT TERMS",
        "columns": ["Field", "Details"],
        "rows": [
            ["Delivery Location*", "[Enter delivery address]"],
            ["Delivery Timeline*", "[Enter expected delivery time]"],
            ["Payment Terms*", "[Net 30 / Net 60 / Advance / Other]"],
            ["Warranty Period (months)", "[Enter warranty period if applicable]"],
            ["After-Sales Support", "[Yes / No / Details]"],
        ],
    },
    {
        "title": "SECTION 7: AUTHORIZED SIGNATURE",
        "columns": ["Field", "Details"],
        "rows": [
            ["Name & Designation*", "[Print name and designation]"],
            ["Signature*", "[Authorized signatory]"],
            ["Date*", "[DD/MM/YYYY]"],
            ["Company Seal/Stamp", "[Affix company seal]"],
        ],
        "official_use": "Bid Received Date: ________________ | Bid ID: ________________ | Tender Reference: ________________",
    },
]


def bidder_response_schedules() -> list[dict[str, Any]]:
    """Return a JSON-safe copy so generated tenders cannot mutate the template."""
    return [
        {
            key: [list(row) if isinstance(row, list) else row for row in value]
            if key in {"rows"} else list(value) if isinstance(value, list) else value
            for key, value in schedule.items()
        }
        for schedule in BIDDER_RESPONSE_SCHEDULES
    ]
