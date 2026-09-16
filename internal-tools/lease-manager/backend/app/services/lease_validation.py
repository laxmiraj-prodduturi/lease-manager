"""Pre-sign validation for a lease's answers.

REQUIRED_FIELDS are basic deal terms that must simply be populated before a
lease is treated as ready to sign.

Fact-dependent legal determinations (AB 1482 exemption, flood zone,
positive-rent-reporting exemption, whether parking exists) used to be
checked here too, back when lease_pipeline.py left them genuinely unset.
They're now given explicit standing-policy defaults there instead (at the
landlord's direction, covering this portfolio's actual properties), so
they're populated by design rather than something this gate needs to
chase - if a specific property is an exception, override it per-lease via
the review form.

This is intentionally a warning mechanism, not a hard block on PDF
generation: the draft PDF is still useful for review/iteration even with
open items. build_pdf() renders a visible warning banner on the first
page listing any unresolved items, so an incomplete draft can't be
mistaken for a signature-ready document.
"""

REQUIRED_FIELDS = [
    ("tenant1_name", "Tenant name"),
    ("premises_address", "Property address"),
    ("commencement_date", "Lease start date"),
    ("lease_end_date", "Lease end date"),
    ("rent_amount", "Rent amount"),
    ("deposit_amount", "Security deposit amount"),
]


def validate_answers(answers: dict) -> list[str]:
    issues = []
    for field_id, label in REQUIRED_FIELDS:
        if not answers.get(field_id):
            issues.append(f"{label} is not set.")
    return issues
