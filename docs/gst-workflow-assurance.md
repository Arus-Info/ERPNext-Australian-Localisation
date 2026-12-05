# GST workflow assurance

Status: implementation in an isolated repair branch; not deployed.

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

- The complete isolated suite passed 164 tests. The final 29-test journal run also passed, including the added inherited-AUD
  regression. This covers 165 distinct passing tests across the full and
  targeted runs. Logs are retained in the private local review bundle.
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

Only the synthetic site has received schema migration. No live financial record
was created, changed, cancelled, submitted or reconciled during this repair.
The user approved two live read-only comparisons; detailed results stay in the
private project review bundle, not in this public fork.

Both comparison quarters retain their original G1, G4 and 1A values. The stronger
coverage check identifies five older confirmed agency-reimbursement journals.
A simulated six-row AUNOSCOPE classification clears all five diagnostics without
changing any totals. Applying those saved row tags requires a separately approved,
project-specific migration with expected-value checks and native audit history.
Personal journal names and backfill instructions do not belong in this app's
installation patch. Submitted BAS snapshots and existing evidence stay intact.

For local deployment, review both source branches, the two Custom Fields, tax
catalogue metadata and the six-row migration manifest. Migrate and build only
after approval. Re-run the comparison and verify Banking and Desk on the target.
Cloud release remains subject to the project's clean-host image rehearsal.

