# Lease field classification

How a single lease field — say `late_charge_amount` or `tenant1_name` — gets
its value, and where that logic actually lives. This is reference material
only: it doesn't change behavior, and it doesn't touch the `Properties` /
`Tenants` / `Leases` Google Sheets, which stay the system of record for
per-tenant facts.

Four classification layers exist today, scattered across three files with
no single doc tying them together until now:

```
Sheets (Properties/Tenants/Leases)  →  lease_pipeline.py                →  field_schema.json         →  lease_validation.py
  per-tenant facts                     merges Sheets + standing defaults    the 16-section field           the "sign-ready" gate
                                        onto schema token IDs               universe (form + PDF)          (required subset)
```

## 1. `field_schema.json` — the field universe, by section

`backend/lease_pipeline/field_schema.json` defines every field the lease
document *can* express, grouped into 16 sections, each field carrying a
`type` (`text` / `date` / `number` / `currency` / `choice` / `checkbox`) and
sometimes a `dependsOn` condition on another field's answer. This schema
drives both the chat assistant's intake questions and the
`/leases/{id}/review` web form — see `load_field_schema()` in
`app/services/lease_pipeline.py`.

| Section | What it covers |
|---|---|
| `parties_property` | Agreement date, tenant/housing-provider names, premises address, occupants, guest-day limit |
| `term` | Month-to-month vs. fixed term, commencement/end dates |
| `rent` | Amount, due day, payment method, late charge/grace period |
| `security_deposit` | Amount, held by owner vs. broker trust |
| `move_in_costs` | Payment method for first month + deposit |
| `parking_storage` | Whether provided, description, included-in-rent vs. fee |
| `utilities` | Who pays what, submeter/no-separate-meter flags |
| `pets_smoking` | Pet policy, smoking policy |
| `keys_entry` | Key/remote counts, re-keyed status, keysafe |
| `condition_maintenance` | Landscaping/pest-control responsibility, fridge |
| `insurance_misc` | Tenant liability insurance requirement, short-term-sublet prohibition |
| `hoa` | HOA membership + name |
| `notices` | Legal notice addresses for both parties |
| `agency_broker` | Broker involvement + names, if any |
| `management` | Who manages day-to-day |
| `signatures` | Printed names/contact info for signature blocks |
| `addenda_common` | Shared fields across the 5 always-included addenda (flood, mold, rent cap, rent reporting) |

Per the schema's own `notes`: fields that are edge cases most leases don't
need (trust/probate entity details, DRE license numbers, guarantor info,
exact broker-compensation splits) are **deliberately excluded** from the
interview and left as blank fillable text in the generated PDF instead.

## 2. `lease_pipeline.py` — Sheets data + standing defaults → schema answers

`build_pipeline_answers()` in `app/services/lease_pipeline.py` is the bridge
layer: it takes a `property`, `tenant`, and `lease` record from Sheets and
produces the full answers dict keyed by `field_schema.json` token IDs. Every
value it sets falls into one of three buckets:

- **Sourced live from Sheets** — `tenant_names`, `premises_address`,
  `commencement_date`, `rent_amount`, `deposit_amount`, etc. Changes the
  moment the Sheets row changes.
- **Hardcoded landlord standing-policy defaults** — values true across the
  whole portfolio today, e.g. `late_charge_amount: "100"`,
  `parking_allowed: "yes"` / included in rent, `smoking_allowed: "no"`,
  `rentcap_exempt: "yes"`, `flood_zone_status: "not_in_zone"`. These exist
  because a compliance review flagged silently guessing fact-dependent legal
  determinations (AB 1482 exemption, flood zone, rent-reporting exemption)
  as unsafe — so they're now explicit, portfolio-wide defaults set **at the
  landlord's direction**, not system guesses, and each is still overridable
  per lease via the review form.
- **Left unset on purpose** — anything not assigned here renders as a plain
  blank in the final PDF rather than being guessed (e.g. broker names when
  `has_brokers` is "no").

`merge_answers()` then overlays a lease's explicitly-saved review-form
answers on top of these defaults — an empty string or `None` in the saved
answers is treated as "not answered" and falls back to the default.

## 3. `lease_validation.py` — the sign-ready subset

Only 6 of the ~70 schema fields are hard-required before a lease is treated
as ready to sign (`REQUIRED_FIELDS` in `app/services/lease_validation.py`):

- Tenant name, property address, lease start date, lease end date, rent
  amount, security deposit amount.

Everything else is optional in the sense that `build_pdf()` will still
render a draft — unresolved required items show as a visible warning banner
on the PDF's first page rather than blocking generation. This is
intentionally a soft, warning-only gate, not a hard block: an incomplete
draft is still useful for review/iteration.

## 4. `docs/lease-guidelines.md` — narrative check on the standing defaults

[lease-guidelines.md](lease-guidelines.md) is the human-readable cross-check
for bucket 2 above: it was extracted from one real signed lease (4008
Gunnar Dr, Roseville) and documents, in prose, which terms are genuinely
portfolio-wide policy vs. specific to that one lease. Use it to sanity-check
or update the hardcoded defaults in `lease_pipeline.py` when a new signed
lease reveals the portfolio's actual standing terms have changed — it is
**not** wired into the app, so a change there requires a matching manual
edit to `lease_pipeline.py`.

## Quick lookup: "why does field X have value Y?"

1. Is it in `REQUIRED_FIELDS` (`lease_validation.py`)? → it's a hard
   sign-ready gate, always sourced from Sheets.
2. Otherwise, check `build_pipeline_answers()` in `lease_pipeline.py`: is it
   assigned from `property`/`tenant`/`lease` dict lookups, or hardcoded?
3. If hardcoded, cross-check the comment there and
   [lease-guidelines.md](lease-guidelines.md) for the policy reasoning
   before changing it — several of these encode a compliance decision, not
   an arbitrary default.
4. If it's not assigned at all in `lease_pipeline.py`, it renders blank in
   the PDF and is filled in per-lease via the `/leases/{id}/review` form.
