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
5. Choose **Review GST Ledger**. Review opening differences, ledger movements and BAS attribution.
6. Review the amounts, transaction details and any evidence issues. Mark the
   report **Validated**, then submit it to preserve the calculation. This does
   not lodge anything with the ATO.

Cash basis attributes ordinary GST to consideration received or paid. Non-cash
basis generally attributes it at the earlier of invoice or consideration. A
partial receipt does not necessarily settle an invoice: credit notes, write-offs
and exchange differences can change the outstanding amount without being cash.

## What is automatic

### Agency disbursements on a service invoice

For a confirmed paying-agent arrangement, use a native **Sales Taxes and Charges**
row: Type **Actual**, the reimbursement amount, a balance-sheet clearing account,
and **AU Tax Code = AUNOSCOPE**. Keep the service item and its GST row separate.
The code means outside BAS scope, not a GST-free sale. Confirm the arrangement
from evidence; a reimbursement label alone does not establish agency.

The invoice debits customer receivables for the complete total and credits the
clearing account for the disbursement. The original payment or approved opening
position must supply the matching clearing debit. Do not retain a second customer
receivable for the same disbursement.

The classification is preserved on submission and creates no BAS component or
legacy BAS tracking row for that charge. It does not change invoice gross,
native payments, or the General Ledger. It is restricted to fixed charges on
non-tax asset/liability clearing accounts; income, expense, bank, cash and party
control accounts cannot use it. Other charge codes still follow template determination.
The patch installs one tax-code record and makes the existing sales charge tax-code
field selectable. It adds no transaction fields or DocTypes.

For a mixed invoice of 15,500 services + 1,550 GST + 2,359.20 agency disbursement,
the receivable is 19,409.20. Fully paid BAS totals are G1 17,050 and 1A 1,550.
Cash-basis part-payments are proportionally attributed across the complete invoice;
receipts of 5,000 and 5,000 in one quarter produce G1 8,784.49 and 1A 798.59.
The final 9,409.20 produces G1 8,265.51 and 1A 751.41. This proportional method
assumes the remittance does not direct payment to particular components. Review
specific remittance allocations separately. Non-cash BAS recognises only the
reportable components at the normal attribution date.

References: [ATO agency ruling, paragraphs 48–49](https://www.ato.gov.au/law/view/document?DocID=%22GST%2FGSTR200037%2FNAT%2FATO%2F00001%22&PiT=20260820000001),
[cash-basis attribution](https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/completing-your-bas-for-gst/identify-your-accounting-basis),
and [native fixed-charge calculation](https://docs.frappe.io/erpnext/types-in-tax-template).

### Import opening invoices with their GST breakdown

In ERPNext's **Opening Invoice Creation Tool**, enter the existing invoice rows
and choose **Create Invoices with GST** for an enabled Australian company.
The review dialog copies each opening amount and asks for the original invoice
date, private PDF, historical GST basis and BAS breakdown. The breakdown describes
the balance being imported. Review explicit zero GST where appropriate.
Select the GST ledger account on each nonzero 1A or 1B line.

This combined action posts **unreported GST** through native invoice tax rows.
For an outstanding A$17,050 sales invoice containing A$1,550 GST, it posts:

| Account | Debit | Credit |
| --- | ---: | ---: |
| Trade Debtors | 17,050 | |
| Opening Balance Temporary | | 15,500 |
| GST Collected | | 1,550 |

No current-year income is recorded. A purchase opening reverses the directions:
debit GST Paid and Opening Balance Temporary, credit Trade Creditors.
The importer verifies the gross invoice total and GST ledger after submission.
Any mismatch rolls back the whole batch, including evidence and attachment links.

Do not include that GST again in an opening trial-balance journal.
An existing opening GST journal must reconcile with existing opening evidence before this action can post more GST.
Otherwise the importer rejects the batch to prevent a duplicate import.
Previously reported GST also requires the native opening importer and reconciled opening trial balance.
That GST may already have been paid to the ATO. The combined action does not guess its balance.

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

### Opening balances and the GST ledger

GST evidence and BAS calculations do not post accounting entries.
ERPNext owns those entries through invoices, payments and journals.
The ledger uses accrual entries. Cash or non-cash selection controls BAS attribution.
A payment settles the debtor or creditor. It does not post the invoice GST again.

Existing gross-only opening invoices remain unchanged by this upgrade.
First reconcile their GST with the source opening trial balance.
If GST is missing, submit an approved native opening journal against Opening Balance Temporary.
For the sales example, debit Temporary A$1,550 and credit GST Collected A$1,550.
Do not post that journal if the opening trial balance already contains the GST.

The report checks submitted opening evidence against active opening GL entries.
It uses each tax line's Account, or the company's existing AU Simpler BAS Report Setup mapping.
This mapping also supports the Full reporting method. Missing mappings or absent opening GST entries block BAS validation.
Other differences produce review warnings. They can represent earlier BAS liabilities, adjustments, incomplete imports or duplicates.
Ledger changes also change the report fingerprint. Recalculate a draft before validating it.

**Review GST Ledger** shows opening evidence, selected GST account balances and period movements beside the BAS amount.
It includes links to native vouchers and the General Ledger.
The view requires unrestricted GL access. Users with ledger restrictions can use the native General Ledger for their permitted entries.
Amounts use credit less debit, so purchase GST credits have a negative sign.
This view does not certify the complete GST reconciliation or classify ATO remittances automatically.
Reconcile earlier lodged BAS, ATO payments, accounts outside the selected GST accounts and other adjustments against their source records.
Differences between cash BAS and accrual ledger balances are expected while invoices remain unpaid.

### Ordinary transactions

The calculation reads submitted Sales and Purchase Invoices, their AU tax
classifications, Payment Entry allocations, identifiable invoice settlements in
Journal Entries, and payments embedded in invoices. It retains the actual
payment date even if reconciliation occurs later. It keeps tax amounts in AUD
and uses the corresponding source-currency amount for allocation ratios.

Both report formats use the same G1, 1A and 1B results. Full BAS also presents the
additional sales and purchase classifications. Details retain cents; BAS totals
omit cents. The net GST amount includes 7A and preserves payable/refund direction.

### Bank entries and direct journals

For an enabled Australian company, choose **GST treatment** on each non-bank
line in Banking's **Bank Entry** dialog. **Preview GST** shows the native ledger
postings before submission. The bank amount stays fixed; a tax-inclusive A$110
purchase produces expense A$100, input GST A$10 and bank credit A$110.
Submission calculates again from the current inputs, posts the native Journal
Entry and performs native bank reconciliation. A preview cannot authorise stale
amounts. Bulk entry uses one explicit treatment for all selected transactions;
use separate batches for different treatments.

Account's **Default AU Tax Treatment** is optional. It supplies a draft suggestion,
which the user can change for the actual transaction. Reports read the saved
journal-row treatment, never a changed account default. Bank interest uses
input-taxed sales treatment: G1/G4, with no GST at 1A. Loan principal and confirmed
agency reimbursements use **Outside BAS scope**.

On a native Journal Entry, **Calculate GST** previews the tax-inclusive or
exclusive calculation before applying it to the draft. It does not submit the
journal. Correctly classified routine journals need no AU GST Reporting Evidence
record. Existing reviewed evidence keeps precedence so older entries are not
counted twice. The calculator supports AUD bank/cash entries; foreign-currency
and partially funded journals require the invoice or reviewed-adjustment path.

An incomplete journal cannot silently pass BAS. An Accounts Manager can use
**Submit for GST review** on an unchanged saved draft, provide a reason and post
a native journal while retaining a blocking BAS diagnostic. The action does not
bypass a wrong GST rate or amount which would otherwise look reportable.

### Private and input-taxed expense purchases

On ordinary non-stock Purchase Invoice lines, **Private Use** and **Input Taxed**
mean the supplier's GST is not claimable. They do not change the supplier's tax
rate or total. A company-scoped Purchase Invoice extension uses native item-wise
tax allocations to move this GST from input GST to the selected cost account.
The item and tax-row accounting dimensions are retained. For private spending,
select the appropriate owner-drawings account where required; a BAS exclusion
does not make private spending deductible for income tax.

A mixed A$220 bill can therefore post A$100 business cost, A$110 private cost,
A$10 input GST and A$220 payable. Only the A$10 is eligible for 1B, with timing
controlled by the selected GST basis. Returns preserve the original item's
eligibility and reverse the native ledger treatment. Existing posted invoices
are not rewritten.

The automatic cost allocation is limited to ordinary purchases in company
currency using the configured input-GST account. Non-creditable stock, fixed
assets, deferred expenses, receipt-linked valuations and foreign-currency costs
require reviewed native valuation/currency treatment before submission. Reposting
a non-creditable invoice is also blocked pending an explicit correction review;
a return against an older inconsistent GST ledger is stopped. These are explicit
unsupported cases, not claims of full investment, inventory or payroll coverage.

References: [ATO credit eligibility](https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/claiming-gst-credits/when-you-can-claim-a-gst-credit)
and [GST in cost deductions](https://www.ato.gov.au/businesses-and-organisations/gst-excise-and-indirect-taxes/gst/claiming-gst-credits/effect-of-gst-credits-on-income-tax-deductions).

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
