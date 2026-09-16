# Standard lease guidelines

Landlord-wide lease policies, extracted from the signed CAR-style lease for
4008 Gunnar Dr, Roseville (Aug 17, 2026 - Anush Pogosian / Karen Airapetian).
These are the "fixed text" clauses per `backend/templates/README.md` -
terms that don't vary per tenant and aren't tracked as data in Sheets or
passed to the chat assistant's tools today.

This file is a reference for future review only - nothing here is wired
into the app or the `lease_template.docx` yet. Figures below reflect one
specific signed lease; confirm each is actually meant to apply
portfolio-wide (vs. being specific to that property/tenant) before using it
as a default anywhere.

## Payment & fees

- Rent due the 1st of the month, delinquent the next day.
- Late charge: $100 (or a %-of-rent alternative the form also allows) if
  rent isn't received within 5 calendar days of the due date.
- NSF fee: $25 for the first returned check, $35 for each additional one.
- After one NSF/stopped payment: landlord may require cash for 3 months,
  then money order or cashier's check only going forward.
- Accepted payment methods: money order, cashier's check, wire/electronic
  transfer. Personal checks are NOT accepted. PayPal/Venmo are NOT accepted.
- Attorney fees in a dispute are capped at $1,000.

## Security deposit

- Standard amount: one month's rent (matches this lease: $2,900 deposit on
  $2,900 rent).
- Deposit held by the owner (not a broker trust account).
- If tapped during the tenancy, tenant must reinstate the full deposit
  within 5 days of written notice.
- Itemized statement + any refund due within 21 days of move-out.
- Refund checks are made out to all tenants named on the lease.

## Guests & occupancy

- Guests may stay up to 14 days without the landlord's written consent.

## Pets

- No animals without the landlord's prior written consent, handled via a
  separate Animals Terms and Conditions addendum (not a blanket ban, but
  opt-in per tenant).

## Smoking

- No smoking of any substance anywhere on the premises or common areas -
  this lease left no exceptions checked.

## Entry & notice

- Standard entry notice: 24 hours written.
- Pre-move-out inspection: 48 hours written notice (waivable by tenant).
- If the property is listed for sale, oral notice is sufficient for the
  following 120 days.

## Assignment / subletting / short-term rentals

- No subletting or assignment without prior written consent.
- The prohibition explicitly extends to short-term/vacation/transient
  rentals (Airbnb, VRBO, HomeAway) - tenants can't sublet on those platforms
  either.
- Violation is treated as a non-curable material breach.

## Insurance

- Tenant must carry liability insurance of at least $100,000, naming the
  landlord (and property manager, if any) as additional insured, with proof
  provided before the lease commences.

## Maintenance & upkeep

- Landlord provides a working stove and refrigerator by default (tenant can
  elect to bring their own fridge instead, with 30 days notice to switch
  back).
- Periodic pest control: paid by the landlord in this lease (tenant-pays
  variant also exists on the form, so confirm per property).
- Tenant must report problems/damage in writing immediately; tenant is on
  the hook for repairs caused by tenant/pets/guests, and for damage that
  resulted from a delayed report.

## Legal disclosures / default elections

- Rent Cap & Just Cause (Civil Code §1947.12/§1946.2) exemption: this lease
  checked the "Notice of Exemption" box, asserting the property is a
  single-family home alienable separately and the owner isn't a REIT/corp/
  LLC with a corporate member - so neither the rent cap nor just-cause
  eviction rules apply. Likely the default stance for the trust's
  single-family properties, but must be re-verified per property (it
  doesn't apply to multi-unit or corporately-held properties).
- Positive Rental Payment Reporting (Civil Code §1954.07): exemption box
  checked - landlord isn't required to report rent payments to a credit
  bureau, and by default doesn't.
- No known mold, no known bed bug infestation, not in a flood hazard area -
  standard boilerplate disclosures to re-confirm (truthfully) on every new
  lease rather than copy blindly.

## Lease term pattern

- This lease was signed ~2 weeks before the commencement date (signed
  Aug 17, commenced Sept 1) and ran a 12-month fixed term. Useful as a
  sanity check for the chat assistant when a landlord gives a vague lease
  length ("a year," "the usual term") - but the actual dates must still be
  resolved against the real calendar date, not guessed.

## Explicitly NOT standard (varies per lease, stays as Sheets/tenant data)

- Property address, tenant names/contact info, rent amount, security
  deposit dollar amount (though the *one-month's-rent rule* above is
  standard), lease start/end dates, HOA name/dues, landscaping
  responsibility (this lease had both tenant and HOA boxes checked, which
  looks property-specific rather than a portfolio rule), occupants, and any
  addendum specific to this property (e.g. its condo/PUD status).
