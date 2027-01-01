// Who may do what, checked against a stand-in agent and a stand-in Google. Run with: npm test
import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { after, before, beforeEach, test } from "node:test";

let base, agent, gateway;
let asked = []; // what reached the agent
let sent; // the last body that reached the agent
let googleSays; // the claims in the next Google token
const realFetch = globalThis.fetch;

before(async () => {
  agent = createServer((req, res) => {
    asked.push(`${req.headers["x-user"]} ${req.method} ${req.url}`);
    req.setEncoding("utf8").on("data", (chunk) => { sent = chunk; });
    req.on("end", () => res.setHeader("content-type", "application/json").end("{}"));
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
  for (const [method, path] of [["GET", "/api/sheet"], ["GET", "/api/applications/ses_1"], ["DELETE", "/api/applications/ses_1"], ["POST", "/api/applications/ses_1/messages"], ["POST", "/api/samples/in-order"], ["POST", "/api/ask"], ["GET", "/api/usage"]]) {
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
  assert.equal((await two("GET", "/api/applications")).status, 200);
  const [first, second] = asked.map((line) => line.split(" ")[0]);
  assert.match(first, /^demo-/);
  assert.notEqual(first, second); // each visitor has a workspace of their own
  assert.equal((await one("DELETE", "/api/applications/ses_1")).status, 200);
  assert.equal(asked.at(-1), `${first} DELETE /v1/sessions/ses_1`);
  asked = [];
  assert.equal((await one("POST", "/api/applications")).status, 403);
  assert.equal((await one("POST", "/api/applications/ses_1/documents", { body: "x" })).status, 403);
  assert.equal((await one("GET", "/api/usage")).status, 403);
  for (const method of ["GET", "DELETE"]) assert.equal((await one(method, "/api/sheet")).status, 403);
  assert.equal((await one("GET", "/api/auth/sheet")).headers.get("location"), "/"); // and not to Google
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

test("an operator connects a sheet and stays signed in", async () => {
  const go = browser();
  await google(go, { email: "op@example.com" });
  asked = [];
  const ask = new URL((await go("GET", "/api/auth/sheet")).headers.get("location")).searchParams;
  assert.equal(ask.get("scope"), "https://www.googleapis.com/auth/drive.file"); // only files the app makes
  assert.deepEqual([ask.get("access_type"), ask.get("prompt"), ask.get("login_hint")], ["offline", "consent", "op@example.com"]);

  const back = async (query) => (await go("GET", `/api/auth/google/callback?${query}`)).headers.get("location");
  assert.equal(await back("code=c&state=wrong"), "/?sheet=failed");
  assert.equal(await back(`code=c&state=${ask.get("state")}`), "/?sheet=failed"); // a wrong try uses up the state
  assert.deepEqual(asked, []);

  const state = async () => new URL((await go("GET", "/api/auth/sheet")).headers.get("location")).searchParams.get("state");
  assert.equal(await back(`error=access_denied&state=${await state()}`), "/?sheet=failed");
  assert.equal(await back(`code=c&state=${await state()}`), "/?sheet=connected");
  assert.deepEqual(asked, ["op@example.com POST /v1/sheet"]);
  assert.deepEqual(JSON.parse(sent), { code: "c", redirectUri: `https://${new URL(base).host}/api/auth/google/callback` });
  assert.equal((await me(go)).id, "op@example.com");
});

test("questions reach the agent, and the demo has 10 a day for everyone together", async () => {
  const operator = browser(), json = { "content-type": "application/json" };
  await google(operator, { email: "op@example.com" });
  const ask = (go, from) => go("POST", "/api/applications/ses_1/messages", { body: '{"text":"sab theek hai?"}', headers: { ...json, "x-forwarded-for": from } });
  assert.equal((await ask(operator, "203.0.113.1")).status, 200);
  assert.deepEqual(JSON.parse(sent), { sessionId: "ses_1", input: { type: "message", text: "sab theek hai?" } });

  const statuses = [];
  for (let n = 0; n < 11; n++) {
    const visitor = browser();
    await visitor("POST", "/api/auth/demo");
    statuses.push((await ask(visitor, `203.0.113.${n + 10}`)).status);
  }
  assert.deepEqual(statuses.slice(-2), [200, 429]);
  assert.equal((await ask(operator, "203.0.113.1")).status, 200); // operators are not held back by the demo
});

test("each visitor gets 30 checks an hour", async () => {
  const go = browser();
  await go("POST", "/api/auth/demo");
  const from = { headers: { "x-forwarded-for": "203.0.113.9" } };
  const statuses = [];
  for (let n = 0; n < 31; n++) statuses.push((await go("POST", "/api/applications/ses_1/check", from)).status);
  assert.deepEqual(statuses.slice(-2), [200, 429]);
});

test("a request that can't be read gets a plain answer, not a page about the code", async () => {
  const go = browser();
  await google(go, { email: "op@example.com" });
  asked = [];
  for (const [body, status] of [["{bad", 400], [JSON.stringify({ note: "a".repeat(20_000) }), 413]]) {
    const res = await go("POST", "/api/applications", { body, headers: { "content-type": "application/json" } });
    assert.equal(res.status, status);
    assert.equal((await res.json()).error.code, "VALIDATION_ERROR");
  }
  assert.deepEqual(asked, []);
});
