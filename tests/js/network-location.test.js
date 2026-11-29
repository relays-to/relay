import QUnit from "qunit";
import { NetworkLocation } from "#js/network-location.js";

QUnit.module("#js/network-location.js");

QUnit.test("joins the location parts", (assert) => {
  const element = new NetworkLocation();
  element.details = { city: "Berlin", region: "Berlin", country: "Germany" };

  assert.strictEqual(element.location, "Berlin, Berlin, Germany");
});

QUnit.test("uses the organization for the network", (assert) => {
  const element = new NetworkLocation();
  element.details = { connection: { org: "Example Networks" } };

  assert.strictEqual(element.network, "Example Networks");
});

QUnit.test("falls back to the provider", (assert) => {
  const element = new NetworkLocation();
  element.details = { connection: { isp: "Example ISP" } };

  assert.strictEqual(element.network, "Example ISP");
});
