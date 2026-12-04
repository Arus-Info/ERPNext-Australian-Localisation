const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

async function main() {
  let events, dialog, request, route;
  const buttons = {};
  const escape = (value) =>
    String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;");
  const frappe = {
    ui: {
      form: {
        on: (type, handlers) => {
          events = handlers;
        }
      },
      Dialog: class {
        constructor(options) {
          Object.assign(this, options);
          dialog = this;
        }
        show() {
          this.visible = true;
        }
        hide() {
          this.visible = false;
        }
      }
    },
    utils: {
      escape_html: escape,
      get_form_link: (type, name) => `${type}/${escape(name)}`
    },
    call: async (args) => {
      request = args;
      return {
        message: {
          explanation: "<unsafe>",
          issues: ["Missing opening GST"],
          opening_balance: 0,
          closing_balance: 1550,
          bas_gst: 775,
          openings: [
            {
              account: "<GST>",
              unreported_gst: 1550,
              opening_gl: 1550,
              difference: 0
            }
          ],
          movements: [
            {
              posting_date: "2026-07-01",
              account: "<GST>",
              voucher_type: "Sales Invoice",
              voucher_no: "OPEN-001",
              is_opening: "Yes",
              amount: 1550
            }
          ]
        }
      };
    },
    set_route: (...args) => {
      route = args;
    }
  };
  vm.runInNewContext(
    fs.readFileSync(
      path.join(
        __dirname,
        "../erpnext_australian_localisation/doctype/au_bas_report/au_bas_report.js"
      ),
      "utf8"
    ),
    { frappe, __: (value) => value, format_currency: (value) => `AUD ${value}` }
  );
  const frm = {
    doc: {
      name: "BAS-TEST",
      company: "Test",
      docstatus: 0,
      gst_basis: "Cash",
      start_date: "2026-07-01",
      end_date: "2026-09-30"
    },
    is_new: () => false,
    is_dirty: () => false,
    set_query() {},
    set_df_property() {},
    set_intro() {},
    add_custom_button: (label, action) => {
      buttons[label] = action;
    }
  };
  events.refresh(frm);
  await buttons["Review GST Ledger"]();
  assert.equal(request.args.name, "BAS-TEST");
  assert.equal(dialog.visible, true);
  const html = dialog.fields[0].options;
  assert.ok(html.includes("AUD 1550"));
  assert.ok(html.includes("AUD 775"));
  assert.ok(html.includes("Sales Invoice/OPEN-001"));
  assert.ok(html.includes("Missing opening GST"));
  assert.ok(html.includes("&lt;GST>"));
  assert.ok(!html.includes("<unsafe>"));
  dialog.primary_action();
  assert.equal(route[1], "General Ledger");
  assert.equal(route[2].company, "Test");
  console.log(
    "GST ledger UI checks passed: button, report request, balances, voucher links, escaping and General Ledger route."
  );
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
