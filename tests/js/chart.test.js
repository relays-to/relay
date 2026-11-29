import QUnit from "qunit";
import { toRgba } from "#abstract/chart.js";

QUnit.module("#abstract/chart.js", {
  afterEach() {
    document.documentElement.style.removeProperty("--qunit-color");
  },
});

QUnit.test("converts a hex color and alpha", (assert) => {
  assert.strictEqual(toRgba("#ff0000", 0.5), "rgba(255, 0, 0, 0.5)");
});

QUnit.test("resolves a CSS custom property", (assert) => {
  document.documentElement.style.setProperty("--qunit-color", "#00ff00");

  assert.strictEqual(toRgba("var(--qunit-color)"), "rgba(0, 255, 0, 1)");
});
