# Lease template

Place your lease `.docx` template here as `lease_template.docx` (or point
`LEASE_TEMPLATE_PATH` in `.env` elsewhere).

Author it in Word/Google Docs like normal lease boilerplate, then insert
Jinja2-style placeholders anywhere you want data merged in, matching the
context built in `app/routers/leases.py`:

```
{{ property_address }}
{{ tenant_name }}
{{ tenant_email }}
{{ rent }}
{{ lease_start }}
{{ lease_end }}
{{ generated_date }}

{{ county }}
{{ hoa_name }}
{{ parking_arrangement }}
{{ utilities_split }}
{{ keys_issued }}
{{ key_replacement_fee }}

{{ occupants }}
{{ pet_policy }}
{{ security_deposit }}
{{ move_in_charges_note }}
{{ additional_provisions }}
```

The first block comes from the Lease record itself (rent/dates are whatever
was entered when that specific draft was generated, not the tenant's
original lease terms). The second block is hand-maintained per property in
the `Properties` tab. The third block is entered per tenant via the Add
Tenant form.

Fields that don't vary across the portfolio — landlord name, payment
address/methods, late charge amount, grace period, NSF fee, smoking policy,
notice procedure — aren't tracked as data at all. Type those directly into
the template as fixed text rather than as placeholders.

Save as `.docx`. `docxtpl` (the Python equivalent of docxtemplater) renders
it on each draft download — nothing is cached, so editing the template or
the underlying Sheets data changes future downloads immediately.
