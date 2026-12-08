import frappe


def create_simpler_bas_report_setup(company, chart_of_accounts):
	if not frappe.db.get_value("AU Simpler BAS Report Setup", {"company": company}):
		doc = frappe.new_doc("AU Simpler BAS Report Setup")
		doc.company = company
		if chart_of_accounts == "Australia - Chart of Accounts with Account Numbers":
			accounts = frappe.get_list(
				"Account",
				filters=[
					[
						"account_name",
						"in",
						["Sales Income", "Freight Income", "Other Income", "Service Income"],
					],
					["account_number", "in", ["41010", "41020", "41030", "41040"]],
					["account_type", "=", "Income Account"],
					["company", "=", company],
				],
				pluck="name",
			)
			for account in accounts:
				doc.append("accounts_g1", {"doctype": "Income Account for Simpler BAS", "account": account})

			account_1a = frappe.db.get_value(
				"Account",
				{
					"account_name": "GST Collected (Payable)",
					"account_number": "22010",
					"account_type": "Tax",
					"company": company,
				},
				"name",
			)
			account_1b = frappe.db.get_value(
				"Account",
				{
					"account_name": "GST Paid (Receivable)",
					"account_number": "22020",
					"account_type": "Tax",
					"company": company,
				},
				"name",
			)

			doc.update(
				{
					"account_1a": account_1a,
					"account_1b": account_1b,
					**get_default_settlement_accounts(company),
				}
			)

		doc.flags.ignore_mandatory = True
		doc.save()


def get_default_settlement_accounts(company):
	"""
	Return the BAS settlement accounts of the 'Australia - Chart of Accounts with Account Numbers'
	"""
	return {
		"ato_payment_clearing_account": frappe.db.get_value(
			"Account",
			{"account_name": "GST Payments to ATO", "account_number": "22030", "company": company},
			"name",
		),
		"rounding_off_account": frappe.db.get_value(
			"Account",
			{"account_name": "Rounding off", "account_number": "67055", "company": company},
			"name",
		),
	}


def initial_company_setup():
	company_list = frappe.get_list("Company", filters={"country": "Australia"}, pluck="name")

	for c in company_list:
		update_aulocalisation_settings(c)
		create_simpler_bas_report_setup(c, frappe.db.get_value("Company", c, "chart_of_accounts"))


def after_insert(doc, event):
	if doc.country == "Australia":
		update_aulocalisation_settings(doc.name)


def on_update(doc, event):
	"""
	Create Simpler BAS Report Setup for the company on update
	Because accounts for company will be created only after insertion of company
	"""
	if doc.country == "Australia":
		create_simpler_bas_report_setup(doc.name, doc.chart_of_accounts)


def update_aulocalisation_settings(company):
	au_localisation_settings = frappe.get_cached_doc("AU Localisation Settings")
	row = frappe.new_doc("AU BAS Reporting Period")
	row.update(
		{
			"company": company,
			"reporting_period": "Monthly",
			"reporting_method": "Simpler BAS reporting method",
		}
	)
	au_localisation_settings.append("bas_reporting_period", row)
	au_localisation_settings.save()


def on_trash(doc, event):
	delete_tax_rules(doc.name)
	remove_bas_reporting_period(doc.name)


def delete_tax_rules(company):
	for tax_rule in frappe.get_all("Tax Rule", filters={"company": company}, pluck="name"):
		frappe.delete_doc("Tax Rule", tax_rule, ignore_permissions=True)


def remove_bas_reporting_period(company):
	au_localisation_settings = frappe.get_doc("AU Localisation Settings")
	rows = [row for row in au_localisation_settings.bas_reporting_period if row.company != company]

	au_localisation_settings.set("bas_reporting_period", rows)
	au_localisation_settings.save(ignore_permissions=True)
