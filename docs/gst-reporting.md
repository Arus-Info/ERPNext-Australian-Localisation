# Cash and non-cash GST reporting

Australian Localisation calculates GST for each company from its accounting
documents and reviewed tax evidence. The same calculation supplies Full BAS
and Simpler BAS. It does not create General Ledger or Payment Ledger entries.

## Set up a company

1. Enable Australian Localisation on the Australian Company.
2. Open **AU Localisation Settings**. Keep the company's reporting frequency and
   Full/Simpler selection in **BAS Reporting Period**.
3. Add the company, effective date and **Cash** or **Non-cash** to **GST Basis
   Periods**. Use the company's actual GST election. A change starts a tax period;
   add a dated row rather than replacing history.
4. Open or create an **AU BAS Report**, select the company and period, and choose
   **Update BAS Data**.
5. Review the amounts, transaction details and any evidence issues. Mark the
   report **Validated**, then submit it to preserve the calculation. This does
   not lodge anything with the ATO.

Cash basis attributes ordinary GST to consideration received or paid. Non-cash
basis generally attributes it at the earlier of invoice or consideration. A
partial receipt does not necessarily settle an invoice: credit notes, write-offs
and exchange differences can change the outstanding amount without being cash.

## What is automatic

### Import opening invoices with their GST breakdown

In ERPNext's **Opening Invoice Creation Tool**, enter the existing invoice rows
and choose **Create Invoices with GST** for an enabled Australian company.
The review dialog copies each opening amount and asks for the original invoice
date, private PDF, historical GST basis and BAS breakdown. The breakdown describes
the balance being imported, including any part already reported; it is not a
second entry of the original sale. Review explicit zero GST where appropriate.

Choose **Create and Submit** after reviewing every row. One transaction creates
the native invoices and submitted opening GST evidence together. A failure rolls
back the whole batch. The invoice uses the native original invoice number, its
opening posting date and midnight posting time; the original date is preserved
in its description and remarks (and supplier bill date for purchases). PDFs are
attached to invoices; evidence references the same files. Migration notifications
are muted only during this action. Existing attachments on other documents are
retained. Duplicate invoice numbers or evidence references are rejected.

The combined action requires the native tool's write permission, invoice and
evidence creation/submission rights, and Accounts Manager approval. It supports
AUD sales and purchase openings. Review foreign-currency openings separately with
their conversion evidence. The original native importer remains available.

These review inputs are transient dialog fields. **No stored fields, Custom Field
records, DocTypes or schema migration are added by this import extension.** The
result is held in the existing invoice, File and AU GST Reporting Evidence records.

### Ordinary transactions

The calculation reads submitted Sales and Purchase Invoices, their AU tax
classifications, Payment Entry allocations, identifiable invoice settlements in
Journal Entries, and payments embedded in invoices. It retains the actual
payment date even if reconciliation occurs later. It keeps tax amounts in AUD
and uses the corresponding source-currency amount for allocation ratios.

Both report formats use the same G1, 1A and 1B results. Full BAS also presents the
additional sales and purchase classifications. Details retain cents; BAS totals
omit cents. The net GST amount includes 7A and preserves payable/refund direction.

## When reviewed evidence is needed

**AU GST Reporting Evidence** supplies facts that an accounting entry cannot
establish. It is a supporting tax document, not another ledger. An Accounts
Manager submits it with source evidence and an explanation.

| Situation | Evidence workflow |
| --- | --- |
| Outstanding invoice imported without tax rows | Opening tax position: classify the imported balance, state prior attribution and link the original evidence. Explicit zero GST is required for a tax-free balance. |
| Direct expense or income journal without AU tax classifications | Source classification linked to the journal, with the complete applicable BAS-label amounts. |
| Advance or deposit whose tax character is not established by invoice allocations | Reviewed source classification identifying its treatment and attribution date; allocation to a later invoice is checked to prevent duplication. |
| Payment deductions such as write-offs or withheld fees | Reviewed gross consideration. Allocate proportionally to the native invoice shares; use separate native payments where different allocations are required. |
| Import GST | Declaration reference, attributable AUD amounts, eligible credit and supporting evidence. Deferred GST includes 7A and requires monthly BAS. |
| Bad debts, historical adjustments, credit eligibility or a later-period claim | Reviewed tax adjustment with the correct attribution date, source and signed label amounts. |
| Special foreign-currency conversion | Reviewed AUD amounts, original currency, conversion rate and supporting source. Do not use exchange gains or losses as GST. |
| Complex invoice/credit allocation requiring a reviewed result | Period override for the original invoice group. It replaces only that group's result in the selected period and does not suppress later transactions. |

Evidence lines are BAS-label amounts. G1 and 1A intentionally overlap; do not add
every label together to reconcile an invoice. For adjustments, provide both the
applicable sales/purchase label and the actual 1A/1B tax effect. A GST-free
adjustment must explicitly show its zero tax treatment where required.

Opening evidence records the composition of the fixed balance imported, not its
later changing outstanding amount. It does not rebook old income or tax. Its
cutover date may follow the original invoice date. Previously attributed amounts
allow basis transitions and later receipts to avoid duplicate GST.

A reviewed opening purchase may retain previously unclaimed input GST. Record
its later claim with dated tax-adjustment evidence; payment alone does not claim
it. If a linked credit changes that special balance, review the invoice group
using a Period override.

Evidence is not a substitute for factual documents. A payment description cannot
establish that a deposit is a security deposit, an expense is creditable, or a
historical amount has already been reported. Missing information is surfaced for
review instead of being treated as zero.

## History and corrections

Draft calculations can be refreshed. Validation and submission check the source
fingerprint and calculated details again. Submitted figures are immutable. Use
**Check Source Changes** to compare a submitted report with current sources.

Frappe's links protect documents referenced by submitted reports. Review the
required BAS correction/amendment before cancelling linked accounting documents
or tax evidence. An accounting reallocation does not silently rewrite a submitted
BAS or automatically decide the period in which a correction must be lodged.

Existing reports from before this feature keep their figures and unknown basis.
Upgrading does not infer a legal tax election. Companies must explicitly configure
their basis before new calculations. Submitted history prevents retrospective
configuration changes.

## Tax references and implementation boundary

- [ATO accounting methods](https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/accounting-for-gst-in-your-business/choosing-an-accounting-method): cash, partial payments and non-cash attribution.
- [GST Act Division 159](https://www.legislation.gov.au/C2004A00446/2026-01-01/2026-01-01/text/original/epub/OEBPS/document_2/document_2.html): basis transitions.
- [GST Act Division 29](https://www.legislation.gov.au/C2004A00446/2026-01-01/2026-01-01/text/original/epub/OEBPS/document_1/document_1.html): attribution, invoice eligibility and claim timing.
- [ATO adjustment timing](https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/completing-your-bas-for-gst/making-adjustments-on-your-activity-statements/when-to-make-adjustments): prior-period changes and refunds.
- [GSTR 2001/2](https://www.ato.gov.au/law/view/document?docid=GST%2FGSTR20012%2FNAT%2FATO): foreign-currency tax conversion.
- [ATO deferred GST](https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/in-detail/rules-for-specific-transactions/international-transactions/deferred-gst): import reporting and 7A.

The app prepares GST reports. It does not lodge returns, elect an accounting
method with the ATO, or determine undocumented tax facts. Reviewed adjustments
remain explicit and inspectable rather than being hidden inside payment logic.

## Developer verification

Use a separate synthetic site. Run the app suite with
`bench --site gst-test.localhost run-tests --app erpnext_australian_localisation`.
Run `python erpnext_australian_localisation/tests/check_schema.py` to compare the
declared schema with the reviewed upstream baseline and fork additions.

The tests cover payment timing, partial receipts, credits, refunds, opening tax
positions, basis changes, evidence permissions, duplicate prevention and report
history. See [the schema review](gst-schema.md) for every stored addition.
