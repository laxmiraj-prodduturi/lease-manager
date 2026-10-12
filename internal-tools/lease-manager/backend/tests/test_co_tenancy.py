"""Several tenants and several owners on one lease: everyone signs, and the
home's rent and deposit are counted once, not once per co-tenant.
"""
import re

import pytest

from app.services import db, lease_pdf, lease_workflow, signwell
from app.services.lease_pipeline import build_pipeline_answers
from app.services.lease_validation import validate_answers

IDENTITY = {
    "landlord_name": "Laxmi Raj",
    "landlord_name_2": "Priya Raj",
    "landlord_short_name": "L. Raj",
    "landlord_address": "1 Owner Way, Lathrop, CA 95330",
    "landlord_phone": "555-000-1111",
    "landlord_trustee_1": "Laxmi Raj",
    "landlord_signing_email": "laxmi@example.com",
    "landlord_trustee_2": "Priya Raj",
    "landlord_signing_email_2": "priya@example.com",
    "landlord_trustee_3": "Arjun Raj",
    "landlord_signing_email_3": "arjun@example.com",
}


async def add(owner, property_id, name, email="", **overrides):
    fields = {
        "name": name,
        "email": email,
        "property_id": property_id,
        "rent": 2660,
        "security_deposit": 2660,
        "lease_start": "2026-11-01",
        "lease_end": "2027-10-31",
    }
    return await db.add_tenant(owner, {**fields, **overrides})


@pytest.fixture
async def household(owner, property_id):
    """Three co-tenants renting one home, each recording the home's rent."""
    return [
        await add(owner, property_id, "Jaswinder Singh", "jaswinder@example.com"),
        await add(owner, property_id, "Rasulbaksh Singh", "rasulbaksh@example.com"),
        await add(owner, property_id, "Sukhwinder Singh", "sukhwinder@example.com"),
    ]


async def test_co_tenants_rent_and_deposit_count_once(owner, property_id, household):
    prop = await db.get_property_detail(owner, property_id)
    assert prop["rent"] == 2660 and prop["deposits_held"] == 2660
    assert len(prop["current_tenants"]) == 3

    ids = [t["tenant_id"] for t in household]
    lease = await db.create_lease(owner, property_id, ids, "t", 2700, "2026-11-01", "2027-10-31")
    assert lease["security_deposit"] == 2660  # the home's, taken from the tenants
    prop = await db.get_property_detail(owner, property_id)
    assert prop["rent"] == 2700  # the lease's figure wins once there is one


async def test_a_tenants_furthest_along_lease_is_the_current_one(owner, property_id, household):
    ids = [t["tenant_id"] for t in household]
    signed = await db.create_lease(owner, property_id, ids, "t", 2660, "2026-11-01", "2027-10-31")
    await db.update_lease_status(owner, signed["lease_id"], "signed")
    await db.create_lease(owner, property_id, ids, "t", 9999, "2027-11-01", "2028-10-31")  # unsent draft
    assert (await db.get_property_detail(owner, property_id))["rent"] == 2660


async def test_every_tenant_and_owner_signer_gets_a_slot(owner, property_id, household):
    await db.upsert_standard_template(owner, IDENTITY)
    slots = await lease_workflow.signing_slots(owner, household)
    assert [s["slot"] for s in slots] == ["tenant1", "tenant2", "tenant3", "hp1", "hp2", "hp3"]
    assert slots[2]["email"] == "sukhwinder@example.com"
    assert slots[4] == {"slot": "hp2", "name": "Priya Raj", "email": "priya@example.com"}

    recipients, tags = signwell.plan_signing(slots)
    assert len(recipients) == 6
    assert {"tenant3_sig", "hp3_sig", "hp2_initial"} <= tags.keys()


LEASE = {"rent": 2660, "lease_start": "2026-11-01", "lease_end": "2027-10-31"}
DISCLOSURES = ("bedbug.tpl.txt", "flood.tpl.txt", "moldvent.tpl.txt", "rentcap.tpl.txt")


async def test_up_to_four_tenants_sign_on_the_lease_itself(owner, property_id, household):
    await db.upsert_standard_template(owner, IDENTITY)
    prop = await db.get_property(owner, property_id)
    household.append(await add(owner, property_id, "Gurpreet Kaur", "gurpreet@example.com"))
    answers = build_pipeline_answers(IDENTITY, prop, household, LEASE)

    assert answers["tenant_names"] == "Jaswinder Singh, Rasulbaksh Singh, Sukhwinder Singh and Gurpreet Kaur"
    assert answers["housing_provider_name"] == "Laxmi Raj and Priya Raj"
    assert answers["deposit_amount"] == "2,660.00"  # one deposit, not four
    assert answers["tenant3_name"] == "Sukhwinder Singh" and answers["tenant4_name"] == "Gurpreet Kaur"
    # Only the third owner signer is beyond the form's blocks.
    assert answers["additional_signers"] == [{"slot": "hp3", "role": "Housing Provider", "printed": "Arjun Raj"}]
    assert answers["tenant_signature_addendum"] == "no" and answers["hp_signature_addendum"] == "yes"

    _, tags = signwell.plan_signing(await lease_workflow.signing_slots(owner, household))
    filled = lease_pdf.fill_all_templates(answers, tags)
    assert "Printed name of Tenant: \x03Gurpreet Kaur\x04" in filled["main.tpl.txt"]  # bold, like tenants 1-2
    for name in ("main.tpl.txt", *DISCLOSURES):
        assert tags["tenant3_sig"] in filled[name] and tags["tenant4_sig"] in filled[name], name
    assert filled["rentalreporting.tpl.txt"].count(tags["tenant4_sig_opt"]) == 3
    assert "@@IF" not in "".join(filled.values())

    pdf = lease_pdf.build_pdf(answers, prop["address"], "", answers["agreement_date"], signing_tags=tags)
    assert pdf[:4] == b"%PDF"


# Civil Code §§ 1946.2(e)(8)(B)(i) and 1947.12(d)(5)(B)(i): the exemption
# only holds if the lease carries this notice word for word.
STATUTORY_EXEMPTION_NOTICE = (
    "This property is not subject to the rent limits imposed by Section 1947.12 of the Civil Code and is not "
    "subject to the just cause requirements of Section 1946.2 of the Civil Code. This property meets the "
    "requirements of Sections 1947.12 (d)(5) and 1946.2 (e)(8) of the Civil Code and the owner is not any of "
    "the following: (1) a real estate investment trust, as defined by Section 856 of the Internal Revenue Code; "
    "(2) a corporation; or (3) a limited liability company in which at least one member is a corporation."
)


async def test_the_rent_cap_exemption_uses_the_statutory_notice(owner, property_id, household):
    prop = await db.get_property(owner, property_id)
    answers = {**build_pipeline_answers(IDENTITY, prop, household, LEASE), "rentcap_exempt": "yes"}
    _, tags = signwell.plan_signing(await lease_workflow.signing_slots(owner, household))
    filled = lease_pdf.fill_all_templates(answers, tags)["rentcap.tpl.txt"]
    assert STATUTORY_EXEMPTION_NOTICE in filled
    assert "☑ Notice of Exemption:" in filled


async def test_every_signers_contact_details_print_on_the_lease(owner, property_id, household):
    prop = await db.get_property(owner, property_id)
    household.append(await add(owner, property_id, "Gurpreet Kaur", "gurpreet@example.com", phone="559-555-0104"))
    answers = build_pipeline_answers(IDENTITY, prop, household, LEASE)
    _, tags = signwell.plan_signing(await lease_workflow.signing_slots(owner, household))
    main = lease_pdf.fill_all_templates(answers, tags)["main.tpl.txt"]
    for address in ("jaswinder@", "rasulbaksh@", "sukhwinder@", "gurpreet@", "laxmi@", "priya@"):
        assert f"{address}example.com" in main, address
    assert "559-555-0104" in main


async def test_a_fifth_tenant_signs_the_addendum(owner, property_id, household):
    prop = await db.get_property(owner, property_id)
    for name in ("Gurpreet Kaur", "Harjit Singh"):
        household.append(await add(owner, property_id, name))
    one_owner = {k: v for k, v in IDENTITY.items() if not k.endswith(("_2", "_3"))}
    answers = build_pipeline_answers(one_owner, prop, household, LEASE)
    assert answers["additional_signers"] == [{"slot": "tenant5", "role": "Tenant", "printed": "Harjit Singh"}]

    tenant_block, hp_block = lease_pdf.fill_all_templates(answers)["main.tpl.txt"].split("52. Housing Provider")
    assert "☑ IF MORE THAN FOUR TENANTS" in tenant_block
    assert "☐ IF MORE THAN TWO SIGNERS" in hp_block
    assert "Printed name of Tenant: Harjit Singh" in lease_pdf._signature_addendum(answers)


async def test_tenant_blocks_three_and_four_only_print_when_used(owner, property_id, household):
    prop = await db.get_property(owner, property_id)
    answers = build_pipeline_answers(IDENTITY, prop, household[:1], LEASE)
    filled = lease_pdf.fill_all_templates(answers)
    for name, text in filled.items():
        assert "tenant3" not in text and "@@IF" not in text, name
    assert filled["main.tpl.txt"].count("(Signature) By") == 4  # tenants 1-2, owners 1-2, as before
    assert answers["additional_signers"] == [{"slot": "hp3", "role": "Housing Provider", "printed": "Arjun Raj"}]


def test_initials_take_two_rows_only_beyond_two_tenants():
    assert len(lease_pdf._initials_rows([], [], 2)) == 1
    tenants, owners = lease_pdf._initials_rows([], [], 4)
    assert tenants[0][0] == "Tenant's Initials" and tenants[1][0].count("____") == 4
    assert owners[0][0] == "Housing Provider's Initials"


async def test_a_signer_without_email_is_warned_and_cannot_be_sent(owner, property_id, monkeypatch):
    await db.upsert_standard_template(owner, {**IDENTITY, "landlord_signing_email_2": ""})
    jane = await add(owner, property_id, "Jane Doe", "jane@example.com")
    lease = await db.create_lease(owner, property_id, [jane["tenant_id"]], "t", 2660, "2026-11-01", "2027-10-31")

    slots = await lease_workflow.signing_slots(owner, [jane])
    warnings = [i["message"] for i in validate_answers({}, signers=slots) if i["level"] == "warning"]
    assert any(w.startswith("Priya Raj has no email address") for w in warnings)

    monkeypatch.setattr(signwell, "is_configured", lambda: True)

    async def never(**_):
        raise AssertionError("nothing may be sent")

    monkeypatch.setattr(signwell, "send_for_signature", never)
    with pytest.raises(lease_workflow.LeaseNotReady) as refused:
        await lease_workflow.send_for_signature(owner, lease["lease_id"])
    assert refused.value.blocking == ["Priya Raj has no email address on file."]


@pytest.mark.parametrize(
    "address, expected",
    [
        ("16921 van gogh dr, lathrop ca", ("16921 van gogh dr", "lathrop", "CA", "")),
        ("16921 Van Gogh Dr, Lathrop, CA 95330", ("16921 Van Gogh Dr", "Lathrop", "CA", "95330")),
        ("1 Main St, Apt 4, Fresno, CA 93701-1234", ("1 Main St, Apt 4", "Fresno", "CA", "93701-1234")),
    ],
)
def test_a_one_line_owner_address_fills_the_signature_block(address, expected):
    from app.services.lease_pipeline import housing_provider_address_parts

    parts = housing_provider_address_parts({"landlord_address": address})
    assert (parts["street"], parts["city"], parts["state"], parts["postal_code"]) == expected


def test_an_unsplittable_address_still_prints_in_the_street_box():
    from app.services.lease_pipeline import housing_provider_address_parts

    parts = housing_provider_address_parts({"landlord_address": "PO Box 12"})
    assert parts == {"street": "PO Box 12", "city": "", "state": "", "postal_code": ""}


async def test_owner_email_box_falls_back_to_the_login_email(owner, property_id, household):
    prop = await db.get_property(owner, property_id)
    lease = {"rent": 2660, "lease_start": "2026-11-01", "lease_end": "2027-10-31"}
    identity = {**IDENTITY, "landlord_signing_email": ""}
    assert build_pipeline_answers(identity, prop, household, lease, owner_email="me@example.com")["hp1_email"] == "me@example.com"
    assert build_pipeline_answers(IDENTITY, prop, household, lease, owner_email="me@example.com")["hp1_email"] == "laxmi@example.com"


@pytest.mark.parametrize(
    "line, bold",
    [
        ("☐ personal check, ☑ money order, ☑ cashier's check, made payable", ["money order", "cashier's check"]),
        ("Payment via apps will ☑ not ☐ be accepted.", ["not"]),
        ("☑ 1. The Property is not located in a flood area.", ["The Property is not located in a flood area"]),
        ("☑ Notice of Exemption: This property is exempt", ["Notice of Exemption"]),
    ],
)
def test_ticked_options_print_solid_and_bold(line, bold):
    markup = lease_pdf._line_to_markup(line)
    assert markup.count(lease_pdf.CHECKED_MARKUP) == line.count("☑")
    assert "☑" not in markup
    assert re.findall(r"<b>(.*?)</b>", markup) == bold


async def test_the_mold_booklet_is_appended_to_the_lease(owner, property_id, household, monkeypatch):
    import pymupdf

    from app.services import attachments, storage

    monkeypatch.setattr(storage, "is_configured", lambda: False)  # no S3 in tests: bundled copy
    attachments._cache.clear()
    booklet = await attachments.lease_attachments()
    prop = await db.get_property(owner, property_id)
    answers = build_pipeline_answers(IDENTITY, prop, household[:1], LEASE)

    alone = pymupdf.open(stream=lease_pdf.build_pdf(answers, prop["address"], "", answers["agreement_date"]))
    package = pymupdf.open(
        stream=lease_pdf.build_pdf(answers, prop["address"], "", answers["agreement_date"], appendix=booklet)
    )
    assert package.page_count == alone.page_count + 4
    assert "Information on Dampness and" in package[alone.page_count].get_text()
    lease_text = " ".join(page.get_text() for page in alone).replace("\n", " ")
    assert "attached as the final pages of this package" in lease_text


async def test_the_booklet_comes_from_s3_when_configured(monkeypatch):
    from app.services import attachments, storage

    async def from_s3(key):
        assert key == attachments.MOLD_BOOKLET_KEY
        return b"%PDF-s3"

    monkeypatch.setattr(storage, "is_configured", lambda: True)
    monkeypatch.setattr(storage, "get_shared", from_s3)
    attachments._cache.clear()
    assert await attachments.lease_attachments() == [b"%PDF-s3"]

    async def broken(key):
        raise RuntimeError("S3 down")

    monkeypatch.setattr(storage, "get_shared", broken)
    attachments._cache.clear()
    assert (await attachments.lease_attachments())[0][:4] == b"%PDF"  # the bundled copy
    attachments._cache.clear()


async def test_move_in_balances_follow_payments_received(owner, property_id, household):
    from app.services.lease_pipeline import apply_move_in_balances

    await db.upsert_standard_template(owner, IDENTITY)
    ids = [t["tenant_id"] for t in household]
    lease = await db.create_lease(owner, property_id, ids, "t", 2660, "2026-11-01", "2027-10-31")

    # A $1,000 advance on rent, and the deposit paid in full; the saved
    # (stale) balances are ignored and not stored.
    await lease_workflow.save_answers(
        owner,
        lease["lease_id"],
        {"rent_payment_received": "1,000", "deposit_payment_received": "2660", "rent_balance_due": "2,660.00"},
    )
    stored = (await db.get_lease(owner, lease["lease_id"]))["extra_answers"]
    assert "rent_balance_due" not in stored

    review = await lease_workflow.review(owner, lease["lease_id"])
    assert review["answers"]["rent_balance_due"] == "1,660.00"
    assert review["answers"]["deposit_balance_due"] == "0.00"

    # Overpaid: zero balance, not negative.
    assert apply_move_in_balances({"rent_amount": "2,660.00", "rent_payment_received": "3000"})["rent_balance_due"] == "0.00"


@pytest.mark.parametrize(
    "choice, timing, ticked",
    [
        ("deliver", "before_commencement", ["B. (i)", "prior to the Commencement Date"]),
        ("tenant_list", "", ["C. Tenant will provide"]),
        ("attached", "", ["A. Tenant's acknowledgment"]),
    ],
)
async def test_paragraph_10_ticks_the_chosen_condition_record(owner, property_id, household, choice, timing, ticked):
    prop = await db.get_property(owner, property_id)
    answers = {
        **build_pipeline_answers(IDENTITY, prop, household, LEASE),
        "condition_statement": choice,
        "condition_statement_timing": timing,
    }
    main = lease_pdf.fill_all_templates(answers)["main.tpl.txt"]
    section = main[main.index("10. CONDITION OF PREMISES") : main.index("11. STOVE")]
    assert section.count("☑") == len(ticked)
    for text in ticked:
        assert f"☑ {text}" in section, text
