import QUnit from "qunit";
import { fetchUserProfile } from "#js/user-profile.js";

QUnit.module("user-profile", {
  beforeEach() {
    this.meta = document.createElement("meta");
    this.meta.name = "user-profile-url";
    this.meta.content = "/profile";
    document.head.append(this.meta);
    this.fetch = globalThis.fetch;
  },
  afterEach() {
    this.meta.remove();
    globalThis.fetch = this.fetch;
  },
});

QUnit.test("caches the first profile request", async (assert) => {
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    return new Response(JSON.stringify({ email: "ada@example.com" }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  };

  const first = await fetchUserProfile();
  const second = await fetchUserProfile();

  assert.deepEqual(first, { email: "ada@example.com" });
  assert.strictEqual(second, first);
  assert.strictEqual(calls, 1);
});
