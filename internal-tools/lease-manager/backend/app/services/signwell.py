"""SignWell e-signature client - sends a generated lease out for signature
by email and reports back on progress.

Only the handful of calls this app actually needs are wrapped:
create-and-send, poll one document, and fetch the completed PDF. Everything
else (templates, bulk send, embedded signing) is deliberately absent rather
than speculatively wrapped.

Field placement uses SignWell's *text tags*: literal `{{signature:1:y}}`
markers inside the document's text layer, which SignWell finds and turns
into real fields. SignWell does not strip these tags from the document, so
app/services/lease_pdf.py renders them in white - present for SignWell,
invisible to a human reading the lease. The alternative (absolute x/y
coordinates) would silently drift every time the lease text reflows, which
this document does constantly: a longer address or a second co-tenant moves
every signature line down the page.

Signing order is tenants first, then the Housing Provider, so the lease is
countersigned only once every tenant has actually signed it.

API docs: https://developers.signwell.com/reference/getting-started-with-your-api-1
"""
import base64
from typing import Any

import httpx

from app.config import settings

BASE_URL = "https://www.signwell.com/api/v1"

# SignWell's documented limit is 100 requests / 60s (30/min for document
# creation). Nothing here loops over documents without the caller batching,
# but a slow network shouldn't hang a request thread either.
TIMEOUT = httpx.Timeout(30.0, connect=10.0)

class SignWellError(Exception):
    """Any failure talking to SignWell - missing key, rejected request, or
    an unexpected response shape. Routers turn this into a 502 with the
    message intact, since it is nearly always actionable (bad key, unpaid
    account, a recipient with no email address).
    """


def is_configured() -> bool:
    return bool(settings.signwell_api_key)


def _client() -> httpx.AsyncClient:
    if not is_configured():
        raise SignWellError(
            "SignWell is not configured. Set SIGNWELL_API_KEY in the backend's .env "
            "to send leases for signature."
        )
    return httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=TIMEOUT,
        headers={
            "X-Api-Key": settings.signwell_api_key,
            "Accept": "application/json",
        },
    )


async def _raise_for_status(response: httpx.Response) -> None:
    if response.is_success:
        return
    # SignWell returns a JSON body with per-field errors on a 422; surfacing
    # it verbatim is far more useful than "422 Unprocessable Entity".
    try:
        detail = response.json()
    except ValueError:
        detail = response.text
    raise SignWellError(f"SignWell {response.status_code}: {detail}")


# Tag options are positional, colon-separated, in this documented order:
# type : signer : required : label : prefill : api_id : width : height
# ...so the three empty slots below skip label/prefill/api_id to reach the
# size. Padding the tag with spaces (SignWell's other documented way to size
# a field) is not an option here: reportlab collapses runs of spaces inside
# a paragraph, so the padding silently disappears and the field comes out
# too narrow to sign in.
SIGNATURE_WIDTH_PX = 150
SIGNATURE_HEIGHT_PX = 30
# Initials sit in the page footer, where there is far less room.
INITIAL_WIDTH_PX = 45
INITIAL_HEIGHT_PX = 18


def signature_tag(signer_number: int, *, required: bool = True) -> str:
    """A SignWell signature text tag for one signer, sized explicitly."""
    flag = "y" if required else "n"
    return (
        "{{" + f"s:{signer_number}:{flag}:::"
        f":{SIGNATURE_WIDTH_PX}:{SIGNATURE_HEIGHT_PX}" + "}}"
    )


def initial_tag(signer_number: int, *, required: bool = True) -> str:
    """An initials tag, for the per-page initials line in the footer.

    Per-page initials are how each party evidences they reviewed every page,
    not just the one they signed - without them a signer can later claim they
    never saw a given page - so these are real fields, not decoration.
    """
    flag = "y" if required else "n"
    return (
        "{{" + f"i:{signer_number}:{flag}:::"
        f":{INITIAL_WIDTH_PX}:{INITIAL_HEIGHT_PX}" + "}}"
    )


def date_tag(signer_number: int) -> str:
    """A date-signed tag, auto-filled by SignWell when that signer signs, so
    the lease's Date box always matches the actual signature rather than
    whatever day the draft happened to be generated.

    Left unsized: the field takes the width of the tag text, which is already
    wider than any date it has to hold.
    """
    return "{{" + f"autofill_date_signed:{signer_number}" + "}}"


def plan_signing(slots: list[dict]) -> tuple[list[dict], dict[str, str]]:
    """Turns the lease's signature slots into (recipients, signing_tags).

    `slots` is [{"slot": "tenant1", "name": ..., "email": ...}, ...] in
    signing order, one per place on the lease that someone signs.

    SignWell rejects a document whose recipients share an email address, and
    offers no override - the same person must be one recipient holding
    several fields. That isn't only a testing quirk: a couple renting
    together frequently share one mailbox, and an owner who also lives in
    the property is both Tenant and Housing Provider. So slots are merged by
    email here, and every slot that person holds points at their one signer
    number - they get a single invite and sign in each place.

    Signer numbers are positions in the returned recipients array, which is
    why the tags can only be built together with it.
    """
    signer_by_email: dict[str, int] = {}
    recipients: list[dict] = []
    tags: dict[str, str] = {}

    for slot in slots:
        name = slot["name"]
        email = str(slot.get("email") or "").strip()
        # A slot with no email must not merge with any other blank one -
        # send_for_signature reports each missing address by name, and
        # collapsing them would hide all but the first.
        key = email.lower() or f"\x00missing:{slot['slot']}"

        signer = signer_by_email.get(key)
        if signer is None:
            signer = len(recipients) + 1
            signer_by_email[key] = signer
            recipients.append(
                {
                    "id": str(signer),
                    "name": name,
                    "email": email,
                    "delivery_method": "email",
                    "signing_order": signer,
                }
            )
        name_ = slot["slot"]
        tags[f"{name_}_sig"] = signature_tag(signer)
        tags[f"{name_}_date"] = date_tag(signer)
        tags[f"{name_}_initial"] = initial_tag(signer)
        # Optional twins, for places the document itself says may be skipped:
        # the rent-reporting addendum's opt-in and opt-out blocks are mutually
        # exclusive, so a required field in both could never be satisfied.
        tags[f"{name_}_sig_opt"] = signature_tag(signer, required=False)
        tags[f"{name_}_date_opt"] = date_tag(signer)

    return recipients, tags


async def send_for_signature(
    *,
    pdf_bytes: bytes,
    file_name: str,
    document_name: str,
    subject: str,
    message: str,
    recipients: list[dict[str, Any]],
) -> dict:
    """Uploads the lease and sends signing invites by email, in signing
    order. `recipients` is [{id, name, email, signing_order}, ...] already
    ordered tenants-then-landlord.

    Returns SignWell's document record (id, status, per-recipient state).
    """
    if not recipients:
        raise SignWellError("A lease needs at least one recipient to be sent for signature.")
    missing = [r["name"] for r in recipients if not r.get("email")]
    if missing:
        raise SignWellError(
            "These signers have no email address on file, so SignWell can't invite them: "
            + ", ".join(missing)
        )

    payload = {
        "test_mode": settings.signwell_test_mode,
        "name": document_name,
        "subject": subject,
        "message": message,
        # draft=false is what actually sends the invites; with draft=true the
        # document would sit unsent in the SignWell account.
        "draft": False,
        "text_tags": True,
        "apply_signing_order": True,
        "reminders": True,
        "allow_decline": True,
        "files": [{"name": file_name, "file_base64": base64.b64encode(pdf_bytes).decode()}],
        "recipients": recipients,
    }
    async with _client() as client:
        response = await client.post("/documents", json=payload)
        await _raise_for_status(response)
        return response.json()


async def get_document(document_id: str) -> dict:
    async with _client() as client:
        response = await client.get(f"/documents/{document_id}")
        await _raise_for_status(response)
        return response.json()


async def completed_pdf(document_id: str) -> bytes:
    """The fully executed PDF, including SignWell's audit page - the page
    that evidences who signed, when, and from where, which is the part that
    makes the signature defensible later.
    """
    async with _client() as client:
        response = await client.get(
            f"/documents/{document_id}/completed_pdf",
            params={"url_only": "false", "audit_page": "true"},
        )
        await _raise_for_status(response)
        return response.content


def recipient_progress(document: dict) -> list[dict]:
    """Flattens SignWell's recipient records down to what the UI shows.

    Every value is coerced rather than passed through: SignWell sends
    `"status": null` for a recipient it hasn't acted on yet, and `.get(k, "")`
    returns None for a key that is present and null - which is how a null
    ended up stored on a lease and broke serialising it back out.
    """
    return [
        {
            "name": str(r.get("name") or ""),
            "email": str(r.get("email") or ""),
            "status": str(r.get("status") or ""),
            "signing_order": int(r.get("signing_order") or 0),
        }
        for r in document.get("recipients", [])
    ]


def document_status(document: dict) -> str:
    return str(document.get("status") or "")


def is_completed(document: dict) -> bool:
    return document_status(document).lower() == "completed"


def is_dead(document: dict) -> bool:
    """Declined, expired or voided - out for signature, but never coming
    back. The lease drops to `final` so it can be fixed and re-sent.
    """
    return document_status(document).lower() in {"declined", "expired", "voided"}
