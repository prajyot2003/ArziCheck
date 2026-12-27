// Sign-in. The browser keeps who you are in a signed, httpOnly cookie, so a page script can't read it and nobody can edit it.
import { randomUUID } from "node:crypto";
import cookieSession from "cookie-session";
import { Router } from "express";
import { askAgent } from "./agent.js";

const HOURS_SIGNED_IN = 12;
const { SESSION_SECRET, LOCAL_LOGIN, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, OPERATOR_EMAILS = "", ADMIN_EMAILS = "" } = process.env;
if (!SESSION_SECRET) throw new Error("SESSION_SECRET is not set. Start the app with ./run.sh");

const emails = (list) => list.toLowerCase().split(/[\s,]+/).filter(Boolean);
const OPERATORS = emails(OPERATOR_EMAILS);
const ADMINS = emails(ADMIN_EMAILS);

export const cookies = cookieSession({
  name: "arzicheck",
  keys: [SESSION_SECRET],
  maxAge: HOURS_SIGNED_IN * 3600_000,
  httpOnly: true,
  sameSite: "lax", // the browser won't send it with a POST from another site
  secure: !LOCAL_LOGIN, // https only, except on this computer
});

/** The signed-in user {id, name, role}, or null. The role is "demo", "operator" or "admin". */
export function userOf(req) {
  const { user, until } = req.session ?? {};
  return user && until > Date.now() ? user : null;
}

function signIn(req, user) {
  req.session = { user, until: Date.now() + HOURS_SIGNED_IN * 3600_000 };
}

const signInOptions = { google: Boolean(GOOGLE_CLIENT_ID && GOOGLE_CLIENT_SECRET), local: Boolean(LOCAL_LOGIN) };
const sendMe = (req, res) => res.json({ user: userOf(req), signIn: signInOptions });

export const auth = Router();

auth.get("/me", sendMe);

// Every demo visitor gets a workspace of their own, so they never see each other's applications.
auth.post("/demo", (req, res) => {
  signIn(req, { id: `demo-${randomUUID()}`, name: "Demo", role: "demo" });
  sendMe(req, res);
});

// Only ./run.sh sets LOCAL_LOGIN, and then the server accepts connections from this computer alone.
if (LOCAL_LOGIN) {
  auth.post("/local", (req, res) => {
    signIn(req, { id: "local", name: "This computer", role: "admin" });
    sendMe(req, res);
  });
}

auth.post("/logout", (req, res) => {
  req.session = null;
  sendMe(req, res);
});

if (signInOptions.google) {
  const callback = (req) => `${req.protocol}://${req.get("host")}/api/auth/google/callback`;

  const toGoogle = (req, res, state, options) => res.redirect("https://accounts.google.com/o/oauth2/v2/auth?" + new URLSearchParams({
    client_id: GOOGLE_CLIENT_ID, redirect_uri: callback(req), response_type: "code", state, ...options,
  }));

  // Step 1: send the operator to Google with a random state, which has to come back unchanged.
  auth.get("/google", (req, res) => {
    const state = randomUUID();
    req.session = { state };
    toGoogle(req, res, state, { scope: "openid email", prompt: "select_account" });
  });

  // The same trip for someone already signed in, to let ArziCheck make and fill one Google Sheet.
  // "offline" and "consent" make Google give a lasting permission, so rows can be written later without asking again.
  auth.get("/sheet", (req, res) => {
    const user = userOf(req);
    if (!user || user.role === "demo") return res.redirect("/");
    req.session.sheetState = randomUUID();
    toGoogle(req, res, req.session.sheetState, {
      scope: "https://www.googleapis.com/auth/drive.file", access_type: "offline", prompt: "consent",
      ...(user.id.includes("@") && { login_hint: user.id }),
    });
  });

  async function connectSheet(req, res) {
    const expected = req.session.sheetState;
    req.session.sheetState = undefined;
    try {
      if (!expected || req.query.state !== expected || !req.query.code) throw new Error("no permission given");
      const body = JSON.stringify({ code: String(req.query.code), redirectUri: callback(req) });
      const reply = await askAgent("POST", "/v1/sheet", { user: userOf(req).id, body });
      if (!reply.ok) throw new Error(`the agent answered ${reply.status}`);
      res.redirect("/?sheet=connected");
    } catch (e) {
      console.error("connecting a sheet failed:", e.message);
      res.redirect("/?sheet=failed");
    }
  }

  // Step 2: Google sends them back with a one-time code. Trade it for their email address, then look that up in the list.
  auth.get("/google/callback", async (req, res) => {
    if (userOf(req)) return connectSheet(req, res); // only someone signed in can have asked for a sheet
    const expected = req.session?.state;
    req.session = null;
    if (!expected || req.query.state !== expected || !req.query.code) return res.redirect("/?signin=failed");
    try {
      const reply = await fetch("https://oauth2.googleapis.com/token", {
        method: "POST",
        signal: AbortSignal.timeout(10_000),
        body: new URLSearchParams({
          client_id: GOOGLE_CLIENT_ID, client_secret: GOOGLE_CLIENT_SECRET, code: String(req.query.code),
          grant_type: "authorization_code", redirect_uri: callback(req),
        }),
      });
      if (!reply.ok) throw new Error(`Google answered ${reply.status}`);
      // The token came straight from Google over https, so its signature needs no second check. It must still be for this app.
      const claims = JSON.parse(Buffer.from((await reply.json()).id_token.split(".")[1], "base64url"));
      if (claims.aud !== GOOGLE_CLIENT_ID || String(claims.email_verified) !== "true") throw new Error("token not for this app");
      const email = claims.email.toLowerCase();
      const role = ADMINS.includes(email) ? "admin" : OPERATORS.includes(email) ? "operator" : null;
      if (!role) return res.redirect("/?signin=denied");
      signIn(req, { id: email, name: email, role });
      res.redirect("/");
    } catch (e) {
      console.error("google sign-in failed:", e.message);
      res.redirect("/?signin=failed");
    }
  });
}
