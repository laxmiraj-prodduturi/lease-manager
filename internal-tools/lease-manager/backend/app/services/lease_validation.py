"""Pre-sign validation for a lease's answers.

Two severities, because they mean different things to whoever is about to
put a signature on the document:

- **blocking**: the lease says something wrong, contradictory, or unlawful
  on its face (a term that ends before it starts, a deposit above the legal
  ceiling, no landlord signer). A lease is not marked ready to sign while
  any of these stand.
- **warning**: something a human should look at but which may be correct
  for this deal (a deposit above one month's rent, which is lawful only for
  landlords who qualify for the small-landlord exception; a third co-tenant
  who needs the Additional Signature Addendum).

Both are printed in a banner on page 1 of any draft that still has them, so
an incomplete draft can't be mistaken for a signature-ready document. The
draft PDF always renders - it is useful for review with open items - but
`POST /leases/{id}/ready` refuses while anything blocking remains.

The deposit ceilings encode California Civil Code 1950.5 as amended by
AB 12 (in force since 1 July 2024): one month's rent for most landlords,
two months for a qualifying small landlord (a natural person owning no
more than two residential properties totalling no more than four units).
The app can't know which an owner is, so one month is a warning and two
months is the hard stop. Confirm against current law for your situation -
this is a guard rail, not legal advice.
"""
import datetime

REQUIRED_FIELDS = [
    ("tenant1_name", "Tenant name"),
    ("premises_address", "Property address"),
    ("commencement_date", "Lease start date"),
    ("lease_end_date", "Lease end date"),
    ("rent_amount", "Rent amount"),
    ("deposit_amount", "Security deposit amount"),
    ("hp1_name", "Landlord signer's printed name"),
]

DEPOSIT_WARN_MULTIPLE = 1
DEPOSIT_BLOCK_MULTIPLE = 2

def _money(value) -> float | None:
    """'2,500.00' -> 2500.0; None when it isn't a number at all."""
    try:
        return float(str(value).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None


def _date(value) -> datetime.date | None:
    """Parses the display format build_pipeline_answers writes
    ('September 6, 2026'), and plain ISO, so a hand-edited answer still
    gets checked rather than silently skipped.
    """
    text = str(value or "").strip()
    for fmt in ("%B %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def validate_answers(answers: dict, signers: list[dict] | None = None) -> list[dict]:
    """Every issue on this lease, each as {"level": ..., "message": ...}.

    `signers` is everyone who signs ({name, email}), which the answers
    alone don't carry: anyone without an email can't be invited to sign
    electronically. That's a warning, not blocking - a lease can still be
    signed on paper and uploaded - and sending refuses outright.
    """
    issues: list[dict] = []

    def blocking(message: str) -> None:
        issues.append({"level": "blocking", "message": message})

    def warning(message: str) -> None:
        issues.append({"level": "warning", "message": message})

    for field_id, label in REQUIRED_FIELDS:
        if not str(answers.get(field_id) or "").strip():
            blocking(f"{label} is not set.")

    start = _date(answers.get("commencement_date"))
    end = _date(answers.get("lease_end_date"))
    term_type = str(answers.get("term_type") or "").strip()
    if start and end and term_type != "mtm":
        if end <= start:
            blocking(
                f"The lease ends on or before it starts "
                f"({end.isoformat()} is not after {start.isoformat()})."
            )
        elif (end - start).days < 28:
            warning(
                f"The term is only {(end - start).days} days. "
                "Check the dates, or use a month-to-month agreement."
            )

    rent = _money(answers.get("rent_amount"))
    if rent is not None and rent <= 0:
        blocking("Rent is zero. A lease with no rent isn't an enforceable tenancy.")

    deposit = _money(answers.get("deposit_amount"))
    if deposit is not None and deposit < 0:
        blocking("The security deposit is negative.")
    elif deposit is not None and rent and rent > 0:
        if deposit > rent * DEPOSIT_BLOCK_MULTIPLE:
            blocking(
                f"The security deposit (${deposit:,.2f}) is more than "
                f"{DEPOSIT_BLOCK_MULTIPLE} months' rent, which California caps "
                "even for a qualifying small landlord (Civ. Code 1950.5 / AB 12)."
            )
        elif deposit > rent * DEPOSIT_WARN_MULTIPLE:
            warning(
                f"The security deposit (${deposit:,.2f}) is above one month's rent. "
                "That's lawful only if you qualify as a small landlord - a natural "
                "person owning no more than two residential properties totalling "
                "four units or fewer."
            )

    # Money actually collected shouldn't exceed what's owed.
    for received_id, total_id, label in (
        ("rent_payment_received", "rent_amount", "Rent received"),
        ("deposit_payment_received", "deposit_amount", "Deposit received"),
    ):
        received = _money(answers.get(received_id))
        total = _money(answers.get(total_id))
        if received is not None and total is not None and received > total:
            warning(f"{label} (${received:,.2f}) is more than the amount due (${total:,.2f}).")

    for signer in signers or []:
        if not signer.get("email"):
            warning(
                f"{signer['name']} has no email address on file, so they can't be sent this "
                "lease to sign electronically. Add it before sending for signature."
            )

    return issues


def blocking_issues(issues: list[dict]) -> list[str]:
    return [i["message"] for i in issues if i["level"] == "blocking"]


def issue_messages(issues: list[dict]) -> list[str]:
    return [i["message"] for i in issues]
