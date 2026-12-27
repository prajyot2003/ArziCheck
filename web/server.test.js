// Who may do what, checked against a stand-in agent and a stand-in Google. Run with: npm test
import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { after, before, beforeEach, test } from "node:test";

let base, agent, gateway;
let asked = []; // what reached the agent
let googleSays; // the claims in the next Google token
const realFetch = globalThis.fetch;

before(async () => {
  agent = createServer((req, res) => {
    asked.push(`${req.headers["x-user"]} ${req.method} ${req.url}`);
    res.setHeader("content-type", "application/json").end("{}");
  });
  agent.listen(0, "127.0.0.1");
  await once(agent, "listening");
  Object.assign(process.env, {
    AGENT_URL: `http://127.0.0.1:${agent.address().port}`, PORT: "0", SERVICE_TOKEN: "t", SESSION_SECRET: "s",
    GOOGLE_CLIENT_ID: "our-app", GOOGLE_CLIENT_SECRET: "x", OPERATOR_EMAILS: "op@example.com", ADMIN_EMAILS: "Boss@example.com",
  });
  globalThis.fetch = (url, options) =>
    String(url) === "https://oauth2.googleapis.com/token"
      ? Response.json({ id_token: `h.${Buffer.from(JSON.stringify(googleSays)).toString("base64url")}.s` })
      : realFetch(url, options);
  gateway = (await import("./server.js")).server;
  await once(gateway, "listening");
  base = `http://127.0.0.1:${gateway.address().port}`;
});
beforeEach(() => { asked = []; });
after(() => { gateway.close(); agent.close(); });

/** One browser: it keeps its cookies between requests. */
function browser() {
  const jar = new Map();
  return async (method, path, extra = {}) => {
    const res = await realFetch(base + path, {
      method, redirect: "manual", body: extra.body,
      headers: { "x-forwarded-proto": "https", cookie: [...jar].map((c) => c.join("=")).join("; "), ...extra.headers },
    });
    for (const line of res.headers.getSetCookie()) {
      const [, name, value] = line.match(/^([^=]+)=([^;]*)/);
      jar.set(name, value);
      assert.match(line, /httponly/i);
      assert.match(line, /secure/i);
    }
    return res;
  };
}

async function google(go, claims) {
  googleSays = { aud: "our-app", email_verified: true, ...claims };
  const state = new URL((await go("GET", "/api/auth/google")).headers.get("location")).searchParams.get("state");
  return (await go("GET", `/api/auth/google/callback?code=c&state=${state}`)).headers.get("location");
}
const me = async (go) => (await (await go("GET", "/api/auth/me")).json()).user;

test("without signing in, nothing reaches the agent", async () => {
  const go = browser();
  for (const [method, path] of [["GET", "/api/register"], ["GET", "/api/applications/ses_1"], ["POST", "/api/samples/in-order"], ["GET", "/api/usage"]]) {
    assert.equal((await go(method, path)).status, 401, path);
  }
  assert.equal((await go("POST", "/api/auth/local")).status, 401); // only on a person's own computer
  assert.deepEqual(asked, []);
});

test("the demo opens specimens, and can't add documents or see usage", async () => {
  const one = browser(), two = browser();
  await one("POST", "/api/auth/demo");
  await two("POST", "/api/auth/demo");
  assert.equal((await one("POST", "/api/samples/in-order")).status, 200);
  assert.equal((await two("GET", "/api/register")).status, 200);
  const [first, second] = asked.map((line) => line.split(" ")[0]);
  assert.match(first, /^demo-/);
  assert.notEqual(first, second); // each visitor has a workspace of their own
  asked = [];
  assert.equal((await one("POST", "/api/applications")).status, 403);
  assert.equal((await one("POST", "/api/applications/ses_1/documents", { body: "x" })).status, 403);
  assert.equal((await one("GET", "/api/usage")).status, 403);
  assert.deepEqual(asked, []);
  await one("POST", "/api/auth/logout");
  assert.equal(await me(one), null);
});

test("an edited cookie is refused", async () => {
  const go = browser();
  const res = await go("POST", "/api/auth/demo");
  const cookie = res.headers.getSetCookie().map((c) => c.split(";")[0]);
  const forged = Buffer.from(JSON.stringify({ user: { id: "boss@example.com", role: "admin" }, until: Date.now() + 1e6 })).toString("base64");
  const headers = { cookie: [`arzicheck=${forged}`, cookie.find((c) => c.startsWith("arzicheck.sig"))].join("; ") };
  assert.equal((await go("GET", "/api/usage", { headers })).status, 401);
});

test("Google sign-in lets in only people on the list", async () => {
  const operator = browser(), admin = browser(), stranger = browser();
  assert.equal(await google(operator, { email: "Op@example.com" }), "/");
  assert.equal((await me(operator)).role, "operator");
  assert.equal((await operator("GET", "/api/usage")).status, 403);
  assert.equal(await google(admin, { email: "boss@example.com" }), "/");
  assert.equal((await admin("GET", "/api/usage")).status, 200);
  assert.equal(await google(stranger, { email: "stranger@example.com" }), "/?signin=denied");
  assert.equal(await google(stranger, { email: "op@example.com", aud: "another-app" }), "/?signin=failed");
  assert.equal(await google(stranger, { email: "op@example.com", email_verified: false }), "/?signin=failed");
  assert.equal(await me(stranger), null);
});

test("a Google reply this browser didn't ask for is refused", async () => {
  const go = browser();
  googleSays = { aud: "our-app", email_verified: true, email: "op@example.com" };
  await go("GET", "/api/auth/google");
  assert.equal((await go("GET", "/api/auth/google/callback?code=c&state=wrong")).headers.get("location"), "/?signin=failed");
  assert.equal((await browser()("GET", "/api/auth/google/callback?code=c")).headers.get("location"), "/?signin=failed");
  assert.equal(await me(go), null);
});

test("each visitor gets 30 checks an hour", async () => {
  const go = browser();
  await go("POST", "/api/auth/demo");
  const from = { headers: { "x-forwarded-for": "203.0.113.9" } };
  const statuses = [];
  for (let n = 0; n < 31; n++) statuses.push((await go("POST", "/api/applications/ses_1/check", from)).status);
  assert.deepEqual(statuses.slice(-2), [200, 429]);
});
