# GST workflow assurance

Status: tested on an isolated site and deployed to the approved local site on 5 December 2026.

The acceptance standard is a complete bookkeeping journey, including the entry
screen, native ledger, reconciliation, BAS attribution, corrections and audit.
Unit-test counts alone do not establish readiness. Existing posted records and
submitted BAS snapshots must survive the upgrade unchanged.

## Reference behaviours

| Responsibility | Reference | Adopted behaviour |
| --- | --- | --- |
| Bank receipts and spending | [MYOB Receive money](https://www.myob.com/au/support/myob-business/banking/spending-and-receiving-money/receive-money) | Select the account and tax treatment together; allow split lines and account defaults. |
| Journal tax entry | [Xero manual journals](https://central.xero.com/s/article/Add-import-and-post-manual-journals-AU) | Tax treatment belongs on transaction lines; amounts and GST postings must agree. |
| Cash attribution and reversal | [Odoo partial reconciliation source](https://github.com/odoo/odoo/blob/18.0/addons/account/models/account_partial_reconcile.py) | Trace paid proportions to source transactions and reverse consistently when the underlying settlement is undone. |
| Australian treatment | [ATO accounting basis](https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/completing-your-bas-for-gst/identify-your-accounting-basis) and [financial supplies](https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/in-detail/your-industry/financial-services-and-insurance/gst-and-financial-supplies/reporting-financial-supplies-on-your-bas) | Company-specific cash/non-cash timing; bank interest at G1 with no GST at 1A. |

ERPNext owns documents, ledger entries, accounts, tax accounts and reconciliation.
The localisation owns Australian classification and BAS attribution. The repair
adapts donor behaviour; it does not copy Odoo's ORM or introduce a second ledger.

## Stored-field difference for review

Both additions extend native ERPNext child/master records from this app. Neither
field exists in the upstream AU localisation. No new DocType is proposed.

```dbml
// Added to existing ERPNext tables by the AU localisation.
Table Account {
  name varchar [pk]
  au_tax_code varchar [note: 'Optional default AU tax treatment for new journal rows']
}
Table "Journal Entry Account" {
  name varchar [pk]
  au_tax_code varchar [note: 'AU tax treatment explicitly saved with this posting row']
}
Table "AU Tax Code" {
  name varchar [pk]
}
Ref: Account.au_tax_code > "AU Tax Code".name
Ref: "Journal Entry Account".au_tax_code > "AU Tax Code".name
```

Account defaults are suggestions copied into a new draft. Reports read the saved
row, never today's account default. Changing a default must not rewrite history.
AU Tax Code and AU BAS Label Setup remain the existing classification catalogue
and report mapping. Tax accounts and their native rates remain accounting setup.
Mixed transactions require separate lines. No code is inferred from a bank
description or a spreadsheet category.

Accounts User and Accounts Manager gain read/select access to the existing AU Tax
Code catalogue. They do not gain permission to change tax-code definitions. The
existing AUNOSCOPE description becomes "Outside BAS scope" so it also accurately
describes journal transfers and principal; invoice charge restrictions remain.

## Acceptance journeys

Each item requires source-adapter tests and, where a user writes data, an isolated
native workflow test. Screen checks must exercise the same server validation.

- Company opt-in: personal/unregistered books remain unaffected.
- Direct interest, GST-free receipts and taxable receipts; no separate routine
  evidence form; correct native GST postings and BAS detail.
- Ordinary purchases, capital purchases, mixed treatment and refunds; missing
  or contradictory treatment cannot silently disappear from BAS.
- Invoice GST inclusive/exclusive, partial payments across periods, credit
  notes, agency disbursements, cancellation and reallocation.
- Both GST bases, Full and Simpler BAS; source and payment dates remain distinct.
- Opening tax positions and previously attributed GST; no duplicate income or
  tax. Existing interest classifications continue to count exactly once.
- Transfers, capital contributions, loan principal and ATO settlements must
  not become sales or purchase GST merely because cash moved.
- Advanced deductions, offsets, imports and adjustments remain explicit and
  understandable; unresolved cases identify the source and required action.
- Submitted report history, evidence dependencies, source-change detection,
  permissions, idempotence and migration metadata.
- Report relevance and query cost: retain required historical settlements and
  openings; unrelated old records must not create new-period errors.

## Results and limitations — 5 December 2026

- After merging upstream version-16 (`cf80e6d`), the full isolated suite and upstream invoice regressions passed **174 tests**. Three separate migration tests also passed. Logs are retained in the private local review bundle.
- Native purchase tests cover full/private/mixed costs, partial payment,
  input-taxed costs, partial returns, cancellation, manual tax rows, zero-net tax
  splits, company opt-out and contradictory flags. Return eligibility cannot
  silently change. Old inconsistent ledgers and unreviewed reposts are stopped.
- Native journal tests cover interest, expenses, inclusive rounding, refunds,
  cancellation, bulk reconciliation, duplicate attempts, permission boundaries,
  stale approvals and posting a review exception followed by classification.
- Browser checks exercised Desk calculation/application, Banking preview,
  submission and reconciliation, changing taxable to GST-free treatment and
  the bulk selector. A posted A$110 synthetic expense produced cost A$100 and
  GST A$10, with no AU GST Reporting Evidence record.
- TypeScript checking, the Banking build, JavaScript syntax and the reviewed
  19-DocType schema check passed. The test web server has no Socket.IO service;
  its expected connection warnings do not indicate a failed accounting request.
- An independent read-only source review found and prompted repairs to the
  exception-submission guard, stale approval check, inclusive rounding,
  non-creditable purchase ledger, legacy returns/reposts, foreign-currency
  rounding boundary and conflicting flags. Tests reproduce those failures.

This is evidence for the listed workflows, not certification of MYOB, Xero or
Odoo product parity. The GST reporter supports reviewed imports, advances,
write-offs and tax adjustments; these remain explicit evidence workflows.
HRMS Expense Claims are not installed on the user's site and have not been
verified through this engine. Do not assume the legacy Expense Claim hook makes
them supported. An HRMS adapter and native end-to-end tests are required before
using that workflow. Non-creditable inventory/asset valuations and foreign
currency cost allocations remain guarded, as described in the reporting guide.

## Upgrade boundary

The approved local deployment added the two optional Custom Fields and updated
the tax-code catalogue metadata. A separately reviewed six-row classification
migration updated five existing journals, with five native Version audit records.
All 39 checked accounting/master tables retained their financial values and row
counts; both comparison quarters retained their G1, G4 and 1A totals and passed
validation. The project keeps the exact record identifiers and hashes privately.

The general app patch does not reclassify historical journals. Site-specific
backfills must check expected values, retain audit history and verify that ledger
and reconciliation data are unchanged. Submitted BAS snapshots and existing
evidence stay intact. Normal installed-app migration hooks also refreshed two
non-accounting setup records; these are listed in the private deployment audit.

The Banking interface requires the companion ERPNext source change and a frontend
build. Desk uses this app's native form extension. Review both branches and the
schema before deployment, then verify controls and report comparisons on the
target site. Cloud release remains subject to a clean-host image rehearsal.
