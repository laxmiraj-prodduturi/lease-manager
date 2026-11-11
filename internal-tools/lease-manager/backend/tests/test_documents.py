"""Uploading files in the chat and filing them: staged first, filed only on
approval, under {property_id}_{document_type}_{timestamp}, with the record
the type calls for.
"""
import re

import pytest

from app.agents import runtime, store
from app.models import DocumentAnalysisResult
from app.services import audit, db, document_filing, documents, storage
from tests.test_agent_core import call, launched, run  # noqa: F401 - fixtures

PDF = b"%PDF-1.7\n fake policy"
SESSION = "session-test-1"  # the session the `run` fixture binds
NAME_RE = re.compile(
    r"^(?P<prop>[\w-]+?)_(?P<type>" + "|".join(document_filing.DOCUMENT_TYPES) + r")_\d{8}T\d{6}Z(-\d+)?\.pdf$"
)


@pytest.fixture(autouse=True)
def bucket(monkeypatch):
    """An in-memory stand-in for the S3 bucket."""
    objects: dict[str, bytes] = {}

    async def put_object(key, content, content_type, metadata=None):
        objects[key] = content
        return storage.uri_for(key)

    async def get_object(key):
        return objects[key]

    async def move_object(src, dest):
        objects[dest] = objects.pop(src)
        return storage.uri_for(dest)

    monkeypatch.setattr(storage, "is_configured", lambda: True)
    monkeypatch.setattr(storage, "put_object", put_object)
    monkeypatch.setattr(storage, "get_object", get_object)
    monkeypatch.setattr(storage, "move_object", move_object)
    return objects


@pytest.fixture
def analysis(monkeypatch):
    """What the (model-backed) analyzer will say about the next file."""
    found = {"result": None, "lease_id": None}

    async def analyze_document(owner_id, filename, content):
        return found["result"], found["lease_id"]

    monkeypatch.setattr(documents, "analyze_document", analyze_document)
    return found


async def stage(owner, content=PDF, name="StateFarm_renewal.pdf", session=SESSION):
    return await document_filing.stage_upload(owner, session, name, content)


# --- uploading ----------------------------------------------------------------


@pytest.mark.parametrize(
    "content, message",
    [
        (b"", "empty"),
        (b"MZ\x90\x00 an executable", "Only PDF, JPG and PNG"),
        (b"%PDF-" + b"x" * document_filing.MAX_UPLOAD_BYTES, "up to 15 MB"),
    ],
)
async def test_uploads_are_checked_by_content_and_size(owner, content, message):
    with pytest.raises(document_filing.UploadRejected, match=message):
        await stage(owner, content)


async def test_an_upload_is_staged_not_filed(owner, bucket):
    doc = await stage(owner)
    assert doc["status"] == "staged" and doc["ext"] == "pdf" and doc["size"] == len(PDF)
    assert doc["staged_key"] == f"staging/{owner}/{doc['document_id']}.pdf"
    assert bucket[doc["staged_key"]] == PDF
    raw = await db._db().documents.find_one({"document_id": doc["document_id"]})
    assert raw["expires_at"] is not None  # an unfiled upload expires
    assert await db.list_documents(owner) == []


async def test_attachments_travel_with_the_message_to_the_model(owner):
    doc = await stage(owner, session="session-attach")
    # start_run would launch the model; build the run the same way without it.
    files = await runtime._attachments(owner, "session-attach", [doc["document_id"]])
    created = await store.create_run(owner, "session-attach", "renewal for Fresno", files=files)
    assert created["files"][0]["filename"] == "StateFarm_renewal.pdf"
    message = runtime.model_message(created)
    assert message.startswith("renewal for Fresno")
    assert f"StateFarm_renewal.pdf (document_id: {doc['document_id']})" in message


async def test_an_attachment_from_another_conversation_or_owner_is_refused(owner):
    doc = await stage(owner, session="session-one")
    with pytest.raises(runtime.AttachmentInvalid):
        await runtime._attachments(owner, "session-two", [doc["document_id"]])
    other = await db.create_owner("other-docs@example.com", "x", "Other")
    with pytest.raises(runtime.AttachmentInvalid):
        await runtime._attachments(other["owner_id"], "session-one", [doc["document_id"]])


# --- filing ------------------------------------------------------------------


def insurance_args(document_id, property_id, **overrides):
    return {
        "document_id": document_id,
        "document_type": "insurance",
        "property_id": property_id,
        "provider": "State Farm",
        "policy_number": "12-AB-3456",
        "coverage_amount": 500000,
        "effective_date": "2026-03-01",
        "expiration_date": "2027-03-01",
        "summary": "Landlord dwelling policy renewal.",
        **overrides,
    }


async def test_filing_an_insurance_policy_needs_approval_and_names_the_file(owner, property_id, run, launched, bucket):
    doc = await stage(owner)
    proposed = await call(owner, "file_document", insurance_args(doc["document_id"], property_id))
    assert proposed["status"] == "awaiting_approval"
    assert await db.list_documents(owner) == [] and await db.list_insurance_records(owner) == []

    card = (await store.get_pending_action(owner, proposed["action_id"]))["summary"]
    assert card["Type"] == "Insurance" and card["Insurer"] == "State Farm"
    planned = card["Saved as"]
    assert NAME_RE.match(planned).group("prop") == property_id

    outcome = await runtime.resolve_action(owner, proposed["action_id"], approved=True)
    assert outcome["status"] == "executed"

    filed = (await db.list_documents(owner, property_id))[0]
    assert filed["file_name"] == planned  # exactly what the card promised
    assert filed["storage_key"] == f"{owner}/{property_id}/insurance/{planned}"
    assert bucket[filed["storage_key"]] == PDF and doc["staged_key"] not in bucket

    [policy] = await db.list_insurance_records(owner, property_id)
    assert policy["storage_uri"] == filed["storage_uri"] and policy["policy_number"] == "12-AB-3456"
    assert filed["insurance_id"] == policy["insurance_id"]

    actions = [e["action"] for e in await audit.list_entries(owner, property_id=property_id)]
    assert "document.filed" in actions and "insurance.added" in actions


async def test_a_signed_lease_is_filed_against_its_lease_and_marks_it_signed(owner, property_id, run, launched):
    tenant = await db.add_tenant(
        owner, {"name": "Jaswinder Singh", "property_id": property_id, "rent": 2660, "lease_start": "2026-11-01", "lease_end": "2027-10-31"}
    )
    lease = await db.create_lease(owner, property_id, [tenant["tenant_id"]], "t", 2660, "2026-11-01", "2027-10-31")
    doc = await stage(owner, name="signed.pdf")

    proposed = await call(
        owner,
        "file_document",
        {"document_id": doc["document_id"], "document_type": "signed_lease", "property_id": property_id, "lease_id": lease["lease_id"]},
    )
    assert (await store.get_pending_action(owner, proposed["action_id"]))["summary"]["Effect"] == "Marks this lease signed"
    await runtime.resolve_action(owner, proposed["action_id"], approved=True)

    signed = await db.get_lease(owner, lease["lease_id"])
    filed = (await db.list_documents(owner))[0]
    assert signed["status"] == "signed" and signed["signed_doc_link"] == filed["storage_uri"]
    assert filed["document_type"] == "signed_lease" and filed["tenant_ids"] == [tenant["tenant_id"]]


async def test_a_file_can_only_be_filed_once(owner, property_id):
    doc = await stage(owner)
    await document_filing.file_staged(owner, doc["document_id"], document_type="receipt", property_id=property_id)
    with pytest.raises(document_filing.FilingError, match="already filed, as"):
        await document_filing.file_staged(owner, doc["document_id"], document_type="receipt", property_id=property_id)


async def test_same_second_uploads_get_distinct_names(owner, property_id):
    first = await stage(owner)
    second = await stage(owner, content=PDF + b" second")
    await db._db().documents.update_one({"document_id": second["document_id"]}, {"$set": {"uploaded_at": first["uploaded_at"]}})
    a = await document_filing.file_staged(owner, first["document_id"], document_type="receipt", property_id=property_id)
    b = await document_filing.file_staged(owner, second["document_id"], document_type="receipt", property_id=property_id)
    assert a["file_name"] != b["file_name"] and b["file_name"].endswith("-2.pdf")


async def test_analysis_flags_a_file_already_on_record(owner, property_id, analysis):
    analysis["result"] = DocumentAnalysisResult(document_type="receipt", matched_property_id=property_id, summary="Rent receipt.")
    first = await stage(owner)
    await document_filing.file_staged(owner, first["document_id"], document_type="receipt", property_id=property_id)

    again = await stage(owner)  # the very same bytes
    result = await document_filing.analyze(owner, again["document_id"])
    assert result["document_type"] == "receipt" and result["matched_property_id"] == property_id
    assert result["already_filed_as"][0]["property_id"] == property_id


async def test_upload_button_and_signwell_copies_use_the_same_naming(owner, property_id, bucket):
    filed = await document_filing.store_and_file(
        owner, property_id=property_id, document_type="signed_lease", content=PDF, original_filename="scan.pdf", source="upload"
    )
    assert NAME_RE.match(filed["file_name"]).group("type") == "signed_lease"
    assert filed["storage_key"].startswith(f"{owner}/{property_id}/signed_lease/")
    assert bucket[filed["storage_key"]] == PDF


async def test_a_made_up_document_id_gets_the_real_ones_back(owner, run):
    real = await stage(owner)
    with pytest.raises(document_filing.FilingError) as wrong:
        await document_filing.analyze(owner, "lease_4053penny_fremont", run.session_id)
    message = str(wrong.value)
    assert "not a document_id" in message and real["document_id"] in message and "StateFarm_renewal.pdf" in message
    assert "attach it again" not in message


async def test_list_attachments_finds_this_conversations_files(owner, run):
    from app.agents.registry import ToolCtx
    from app.agents.tools.documents import NoArgs, list_attachments

    mine = await stage(owner)
    await stage(owner, session="another-session")
    result = await list_attachments(ToolCtx(owner_id=owner, run=run), NoArgs())
    assert [a["document_id"] for a in result["attachments"]] == [mine["document_id"]]


async def test_a_filed_or_foreign_upload_is_explained_precisely(owner, property_id, run):
    filed = await stage(owner)
    await document_filing.file_staged(owner, filed["document_id"], document_type="receipt", property_id=property_id)
    # Not an error: what's on record about it, without reading it again.
    again = await document_filing.analyze(owner, filed["document_id"], run.session_id)
    assert again["filed_as"]["document_type"] == "receipt" and again["filed_as"]["property_id"] == property_id
    with pytest.raises(document_filing.FilingError, match="already filed, as"):
        await document_filing.file_staged(owner, filed["document_id"], document_type="receipt", property_id=property_id)

    elsewhere = await stage(owner, session="another-session")
    with pytest.raises(document_filing.FilingError, match="No attached file"):
        await document_filing.analyze(owner, elsewhere["document_id"], run.session_id)



async def test_any_file_can_be_filed_as_is(owner, property_id, run, launched):
    """No type, no property, no lease: it's still filed - as other, unassigned."""
    doc = await stage(owner, name="mystery.pdf")
    proposed = await call(owner, "file_document", {"document_id": doc["document_id"]})
    card = (await store.get_pending_action(owner, proposed["action_id"]))["summary"]
    assert card["Property"] == "Not assigned to a property"
    assert card["Saved as"].startswith("unassigned_other_")

    outcome = await runtime.resolve_action(owner, proposed["action_id"], approved=True)
    assert outcome["status"] == "executed"
    filed = (await db.list_documents(owner, document_filing.UNASSIGNED))[0]
    assert filed["file_name"] == card["Saved as"]
    assert filed["storage_key"].startswith(f"{owner}/unassigned/other/")


async def test_a_signed_lease_with_no_matching_lease_is_stored_without_touching_leases(owner, property_id, run, launched):
    tenant = await db.add_tenant(
        owner, {"name": "Jane Doe", "property_id": property_id, "rent": 2000, "lease_start": "2026-11-01", "lease_end": "2027-10-31"}
    )
    lease = await db.create_lease(owner, property_id, [tenant["tenant_id"]], "t", 2000, "2026-11-01", "2027-10-31")
    doc = await stage(owner, name="signed.pdf")
    proposed = await call(owner, "file_document", {"document_id": doc["document_id"], "document_type": "signed_lease", "property_id": property_id})
    assert "Effect" not in (await store.get_pending_action(owner, proposed["action_id"]))["summary"]
    outcome = await runtime.resolve_action(owner, proposed["action_id"], approved=True)

    assert outcome["status"] == "executed"
    assert (await db.get_lease(owner, lease["lease_id"]))["status"] == "draft"  # untouched
    assert (await db.list_documents(owner, property_id))[0]["document_type"] == "signed_lease"


async def test_bad_references_are_dropped_not_fatal(owner, property_id):
    doc = await stage(owner)
    filed = await document_filing.file_staged(
        owner, doc["document_id"], document_type="tax_bill", property_id="prop-nope", lease_id="lease-nope"
    )
    assert filed["document_type"] == "other" and filed["property_id"] == document_filing.UNASSIGNED
    assert filed["lease_id"] is None and len(filed["notes"]) == 3


async def test_insurance_with_no_property_is_stored_without_a_policy_record(owner):
    doc = await stage(owner)
    await document_filing.file_staged(owner, doc["document_id"], document_type="insurance", details={"provider": "X"})
    assert await db.list_insurance_records(owner) == []
    assert (await db.list_documents(owner))[0]["file_name"].startswith("unassigned_insurance_")


async def test_a_failed_read_still_lets_the_file_be_filed(owner, run, monkeypatch):
    from app.agents.registry import ToolCtx
    from app.agents.tools.documents import DocumentRef, analyze_document

    async def broken(*_):
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(documents, "analyze_document", broken)
    doc = await stage(owner)
    result = await analyze_document(ToolCtx(owner_id=owner, run=run), DocumentRef(document_id=doc["document_id"]))
    assert "model unavailable" in result["error"] and "File it anyway" in result["note"]


# --- documents API -------------------------------------------------------------


@pytest.fixture
def api(owner, monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from app.dependencies import get_current_owner_id
    from app.main import app

    links = []

    async def download_url(owner_id, uri, **kwargs):
        storage.key_for_owner(owner_id, uri)  # the real ownership check
        links.append(kwargs)
        return f"https://s3.example/{uri.split('/', 3)[-1]}?signed"

    monkeypatch.setattr(storage, "download_url", download_url)
    app.dependency_overrides[get_current_owner_id] = lambda: owner
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    client.links = links
    yield client
    app.dependency_overrides.clear()


async def test_documents_api_lists_and_opens_filed_documents(owner, property_id, api, monkeypatch):
    monkeypatch.setattr(storage.settings, "s3_bucket_name", "test-bucket")
    doc = await stage(owner, name="Policy 2026.pdf")
    await document_filing.file_staged(owner, doc["document_id"], document_type="insurance", property_id=property_id)
    unfiled = await stage(owner, name="not-yet.pdf")

    listed = (await api.get("/api/documents", params={"property_id": property_id})).json()
    assert [d["document_id"] for d in listed] == [doc["document_id"]]  # staged uploads aren't listed
    assert listed[0]["original_filename"] == "Policy 2026.pdf" and listed[0]["document_type"] == "insurance"

    opened = await api.get(f"/api/documents/{doc['document_id']}/file", params={"download": "true"})
    assert opened.status_code == 307 and opened.headers["location"].startswith("https://s3.example/")
    assert api.links[-1]["file_name"] == listed[0]["file_name"] and api.links[-1]["inline"] is False

    assert (await api.get(f"/api/documents/{unfiled['document_id']}/file")).status_code == 404
    assert (await api.get("/api/documents/doc-nope/file")).status_code == 404
