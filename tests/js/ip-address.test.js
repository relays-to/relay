import QUnit from "qunit";
import { IpAddress } from "#js/ip-address.js";

QUnit.module("#js/ip-address.js");

QUnit.test("open the dialog", async (assert) => {
  const element = new IpAddress();
  element.address = "203.0.113.7";
  document.getElementById("qunit-fixture").append(element);
  await element.updateComplete;
  const dialog = element.querySelector("dialog");
  let opened = false;
  dialog.showModal = () => {
    opened = true;
  };

  element.open();

  assert.true(opened);
});

QUnit.test("close only on a backdrop click", async (assert) => {
  const element = new IpAddress();
  element.address = "203.0.113.7";
  document.getElementById("qunit-fixture").append(element);
  await element.updateComplete;
  const dialog = element.querySelector("dialog");
  const card = document.createElement("div");
  dialog.append(card);
  let closed = false;
  dialog.close = () => {
    closed = true;
  };

  element.closeOnBackdrop({ target: card, currentTarget: dialog });
  assert.false(closed, "click inside the card");

  element.closeOnBackdrop({ target: dialog, currentTarget: dialog });
  assert.true(closed, "click the backdrop");
});
