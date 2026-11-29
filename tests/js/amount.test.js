import QUnit from "qunit";
import { RelayAmount } from "#js/amount.js";

QUnit.module("#js/amount.js", {
  beforeEach() {
    this.lang = document.documentElement.lang;
  },
  afterEach() {
    document.documentElement.lang = this.lang;
  },
});

QUnit.test("format the amount for the page language", async (assert) => {
  document.documentElement.lang = "de-DE";
  const element = new RelayAmount();
  element.amount = 0.69;
  element.currency = "EUR";
  document.getElementById("qunit-fixture").append(element);

  await element.updateComplete;

  // Chrome separates the symbol with a narrow no-break space.
  assert.strictEqual(element.shadowRoot.textContent.replace(/\s/g, " "), "0,69 €");
});
