import QUnit from "qunit"
import "#js/amount.js"

QUnit.module("#js/start.js")

QUnit.test("update the volume and price", async (assert) => {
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
  `
  await import("#js/start.js")

  const priceSlider = document.getElementById("price-slider")
  const priceVolume = document.getElementById("price-volume")
  const priceAmount = document.getElementById("price-amount")

  assert.strictEqual(priceVolume.textContent, "3,000")
  assert.strictEqual(priceAmount.getAttribute("amount"), "200")

  priceSlider.value = "5000"
  priceSlider.dispatchEvent(new Event("input"))

  assert.strictEqual(priceVolume.textContent, "5,000")
  assert.strictEqual(priceAmount.getAttribute("amount"), "400")
})
