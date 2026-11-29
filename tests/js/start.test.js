import QUnit from "qunit";
import "#js/amount.js";

QUnit.module("#js/start.js");

QUnit.test("updates the volume and price", async (assert) => {
  document.getElementById("qunit-fixture").innerHTML = `
    <input
      id="price-slider"
      type="range"
      min="1000"
      max="5000"
      value="3000"
      data-free="1000"
      data-per-thousand="100"
    >
    <span id="price-volume"></span>
    <relay-amount id="price-amount" currency="USD"></relay-amount>
  `;
  await import("#js/start.js");

  const slider = document.getElementById("price-slider");
  const volume = document.getElementById("price-volume");
  const amount = document.getElementById("price-amount");

  assert.strictEqual(volume.textContent, "3,000");
  assert.strictEqual(amount.getAttribute("amount"), "200");

  slider.value = "5000";
  slider.dispatchEvent(new Event("input"));

  assert.strictEqual(volume.textContent, "5,000");
  assert.strictEqual(amount.getAttribute("amount"), "400");
});
