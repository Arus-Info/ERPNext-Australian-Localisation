// Node smoke tests for the native dialog/API boundary; no browser dependencies.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

async function main() {
  let handlers,
    dialog,
    button,
    request,
    failure = false,
    cleared = false;
  let enabled = true;
  const frappe = {
    ui: {
      form: {
        on: (doctype, events) => {
          handlers = events;
        }
      },
      Dialog: class {
        constructor(options) {
          Object.assign(this, options);
          dialog = this;
        }
        show() {}
        hide() {
          this.hidden = true;
        }
        disable_primary_action() {
          this.disabled = true;
        }
        enable_primary_action() {
          this.disabled = false;
        }
      }
    },
    db: {
      get_value: async () => ({
        message: { enable_australian_localisation: enabled }
      })
    },
    msgprint: () => {},
    utils: { get_form_link: (type, name) => `${type}/${name}` },
    call: async (args) => {
      request = args;
      if (failure) throw Error("Rejected GST evidence");
      return {
        message: [
          {
            invoice: "TEST-OPEN",
            doctype: "Sales Invoice",
            evidence: "TEST-GST"
          }
        ]
      };
    }
  };
  const frm = {
    doc: {
      company: "Test",
      invoice_type: "Sales",
      invoices: [
        {
          invoice_number: "TEST-OPEN",
          party: "Test Customer",
          outstanding_amount: 17050
        }
      ]
    },
    remove_custom_button: () => {
      button = null;
    },
    add_custom_button: (label, handler) => {
      button = handler;
    },
    clear_table: () => {
      cleared = true;
    },
    refresh_field: () => {}
  };
  vm.runInNewContext(
    fs.readFileSync(
      path.join(__dirname, "../public/js/opening_invoice_creation_tool.js"),
      "utf8"
    ),
    { frappe, __: (text) => text }
  );
  await handlers.refresh(frm);
  assert.equal(typeof button, "function");
  await button();
  assert.equal(
    dialog.fields.find((f) => f.fieldname === "row_0_lines").data[0].amount,
    17050
  );
  assert.equal(
    dialog.fields.find((f) => f.fieldname === "row_0_attachment").options
      .make_attachments_public,
    false
  );
  assert.equal(dialog.primary_action_label, "Create and Submit");
  const values = {
    confirmed: 1,
    row_0_original_date: "2026-05-25",
    row_0_prior_gst_basis: "Cash",
    row_0_attachment: "/private/files/test.pdf",
    row_0_lines: [
      { bas_label: "G1", amount: 17050 },
      { bas_label: "1A", amount: 1550 }
    ]
  };
  await dialog.primary_action({ ...values, confirmed: 0 });
  assert.equal(request, undefined);
  failure = true;
  await assert.rejects(() => dialog.primary_action(values));
  assert.equal(cleared, false);
  assert.equal(dialog.disabled, false);
  failure = false;
  await dialog.primary_action(values);
  assert.equal(request.args.reviews[0].lines[1].amount, 1550);
  assert.equal(request.args.tool.invoices[0].outstanding_amount, 17050);
  assert.equal(cleared, true);
  assert.equal(dialog.hidden, true);
  enabled = false;
  await handlers.company(frm);
  assert.equal(button, null);
  console.log(
    "Opening GST dialog smoke checks passed: company scope, copied totals, approval, payload, failure retention and success."
  );
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
