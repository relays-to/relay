import QUnit from "qunit";
import { fetchUserProfile } from "#js/user-profile.js";

QUnit.module("#js/user-profile.js", {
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

QUnit.test("cache the first profile request", async (assert) => {
  let calls = 0;
  globalThis.fetch = async () => {
    calls += 1;
    return new Response(JSON.stringify({ email: "ada@example.com" }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  };

  const profile = await fetchUserProfile();
  const cachedProfile = await fetchUserProfile();

  assert.deepEqual(profile, { email: "ada@example.com" });
  assert.strictEqual(cachedProfile, profile);
  assert.strictEqual(calls, 1, "fetch the profile once");
});
