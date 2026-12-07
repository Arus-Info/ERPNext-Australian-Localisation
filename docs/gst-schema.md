# GST schema review

This change extends the existing Australian localisation app. ERPNext continues to own invoices, payments and accounting ledgers. `gst-schema.dbml` shows the added fields; `gst-schema.json` is the exact allowlist checked against the upstream schema.

- **AU GST Basis Period** records a company’s Cash or Non-cash basis and its effective date. The existing reporting-period table still owns Monthly/Quarterly and Full/Simpler choices. Used history is protected by submitted report snapshots.
- **AU GST Reporting Evidence** is a submittable supporting document for opening tax positions, import GST and adjustments. A source classification replaces automatic reporting for its linked source; an additional adjustment adds a separately dated reporting event. Opening evidence always supplies a baseline. Accounts Manager controls submission and cancellation. Native attachments preserve the supporting document.
- **AU GST Reporting Evidence Line** holds signed AUD amounts by BAS label, plus opening amounts already attributed. G1 and 1A overlap intentionally. Opening sales reconcile G1 to the fixed imported invoice balance; opening purchases reconcile G10 plus G11. The report never sums all labels to measure an invoice’s gross balance.
- **AU BAS Report** snapshots the basis, its effective date, calculation version and source fingerprint. Calculation issues stop silent finalisation. Added 7A tracks deferred import GST. G15 and missing G7/G15/G18 detail tables complete existing Full BAS calculations. G7 and G18 become generated, read-only totals.
- **AU BAS Report Entry** links each result to its settlement and reviewed evidence, records the attribution reason and event identity, and preserves relevant allocation and currency conversion details.

The journal repair adds two fields to existing ERPNext tables: `Account.au_tax_code`
is an optional default and `Journal Entry Account.au_tax_code` is the saved row
classification. See [the reviewed workflow and DBML difference](gst-workflow-assurance.md).
No new fields are added to Sales Invoice, Purchase Invoice, Payment Entry, the
Journal Entry header or GL Entry. The earlier Company opt-in remains unchanged.
Existing generated AU BAS Entry records remain read-only tax classification.
Evidence submission creates no ledger postings. Submitted reports are immutable;
changed evidence invalidates affected drafts, and evidence supporting submitted
reports requires a later adjustment rather than silent cancellation.

All evidence amounts are AUD. Foreign-currency evidence states its source currency and positive AUD conversion rate. Imported GST uses a unique declaration reference. A missing original tax breakdown, conversion decision or prior-attribution baseline remains a visible validation issue; the app does not infer it from a bank description.

## Automatic calculation and reviewed inputs

Native tax-classified Sales/Purchase Invoices, linked Payment Entries, linked bank/cash journals, linked returns, POS payments and paid Purchase Invoices supply the ordinary automatic calculation. Payment references supply allocation; the actual payment document supplies payment timing. The calculation does not treat a reduction in invoice outstanding balance as proof of cash.

Opening tax positions, direct journal sales/expenses, unallocated advances and advance-tax classifications, cross-invoice credit offsets, imports and specialised adjustments use submitted reporting evidence where native accounting does not contain the required tax facts. The source-classification treatment applies to payments and journals; invoice tax composition comes from invoice rows or opening evidence. Reviewed evidence can also preserve a separately established conversion or attribution decision. Missing or contradictory facts stop validation rather than silently contributing zero.

The opening `prior_gst_basis` records the reviewed historical method. Its numeric `previously_attributed_amount` values are what the calculation uses to prevent a second attribution. Neither the current company setting nor the fact that an amount is an opening debtor establishes its historical GST treatment.

The opening evidence date is the verified tax position at cutover and may follow the opening invoice posting date. The opening breakdown must include explicit 1A or 1B, even when zero; the absence of a GST amount is not evidence of exemption.

`source_gross_amount` is server-derived for opening invoices. For a Payment Entry with deductions, the same field holds reviewed AUD consideration and is editable. It is allocated proportionally across positive native invoice references and cannot exceed their total. A bank fee withheld from a receipt may leave consideration higher than the net bank receipt; a debt write-off may reduce consideration. The reviewed amount and signed BAS labels must agree. This input does not change the Payment Entry or its ledger postings.

When native allocation cannot establish the tax treatment, an Accounts Manager can submit a **Period override**. It contains the complete reviewed BAS totals for one original invoice and its linked credit notes in one configured reporting period. Sales require explicit G1 and 1A; purchases require G10 and/or G11 plus 1B, including zero values. The explanation and supporting document establish the facts. Only one active override is allowed for that source and reporting period. This replaces that group's automatic period result; it does not change invoices, prior submitted reports or later-period calculations.

Report detail **Allocated Amount** uses its recorded `source_currency`, preserving the native payment allocation. Tax and BAS-label amounts remain AUD; `conversion_rate` records the relevant conversion. An allocation in USD must not be displayed as an AUD amount.
