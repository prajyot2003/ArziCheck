// The gateway: signs people in, serves the React app and passes /api calls to the Python agent.
// It adds the service token, the user and a request id. It never changes the agent's JSON.
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";
import express from "express";
import { rateLimit } from "express-rate-limit";
import { askAgent } from "./agent.js";
import { auth, cookies, userOf } from "./auth.js";

const { LOCAL_LOGIN, PORT = "3000" } = process.env;

const MAX_UPLOAD = 32_000_000; // bytes in one request, which is also the most Cloud Run lets through. The agent checks each file

const app = express();
app.disable("x-powered-by");
app.set("trust proxy", 1); // the host's https proxy says who the visitor is and that they came over https

async function toAgent(req, res, method, path, body, contentType) {
  const requestId = `req_${randomUUID()}`;
  const start = performance.now();
  try {
    const reply = await askAgent(method, path, { user: req.user?.id, requestId, body, contentType });
    res.status(reply.status).type("json").send(await reply.text());
  } catch (e) {
    console.error(requestId, e.message);
    sendError(res, 502, "INTERNAL", "The checking service is not running. Start it, then try again.", requestId);
  }
  console.log(JSON.stringify({ requestId, method, path, status: res.statusCode, ms: Math.round(performance.now() - start) }));
}

function sendError(res, status, code, message, requestId = null) {
  res.status(status).json({ error: { code, message, retryable: status === 502, requestId } });
}

const session = (req) => `/v1/sessions/${encodeURIComponent(req.params.sessionId)}`;
const turn = (req, res, input) =>
  toAgent(req, res, "POST", "/v1/turn", JSON.stringify({ sessionId: req.params.sessionId, input }));

const json = express.json({ limit: "10kb" });
const limit = (minutes, max, message = "Too many requests. Wait a few minutes, then try again.", more = {}) => rateLimit({
  windowMs: minutes * 60_000,
  limit: max,
  handler: (req, res) => sendError(res, 429, "TOO_MANY_REQUESTS", message),
  ...more,
});
const slowWork = limit(60, 30); // checks and specimens read documents, so each visitor gets 30 an hour
const questions = limit(60, 20);
// A question takes 1 to 3 calls to the model and the free plan has 100 a day, so all demo visitors together get 10 questions.
const demoQuestions = limit(24 * 60, 10, "The demo has used up its questions for today. Everything else on this page still works.",
  { keyGenerator: () => "demo", skip: (req) => req.user.role !== "demo" });

app.use((req, res, next) => {
  res.set({ "content-security-policy": "default-src 'self'; frame-ancestors 'none'", "x-content-type-options": "nosniff" });
  next();
});
app.get("/health", (req, res) => toAgent(req, res, "GET", "/v1/health"));

app.use("/api", limit(1, 120), cookies);
app.use("/api/auth", auth);

// Everything below needs a signed-in user.
app.use("/api", (req, res, next) => {
  req.user = userOf(req);
  if (!req.user) return sendError(res, 401, "SIGNED_OUT", "Sign in to continue.");
  next();
});
const notInDemo = (req, res, next) =>
  req.user.role === "demo" ? sendError(res, 403, "DEMO_ONLY", "The demo works with specimens only. Sign in to add your own documents.") : next();
const adminOnly = (req, res, next) =>
  req.user.role === "admin" ? next() : sendError(res, 403, "ADMIN_ONLY", "Only an admin can see this.");

app.get("/api/samples", (req, res) => toAgent(req, res, "GET", "/v1/samples"));
app.post("/api/samples/:sampleId", slowWork, (req, res) => toAgent(req, res, "POST", `/v1/samples/${encodeURIComponent(req.params.sampleId)}`));
app.post("/api/applications", notInDemo, json, (req, res) => toAgent(req, res, "POST", "/v1/sessions", JSON.stringify(req.body ?? {})));
app.get("/api/applications", (req, res) => toAgent(req, res, "GET", "/v1/sessions"));
app.get("/api/applications/:sessionId", (req, res) => toAgent(req, res, "GET", session(req)));
app.delete("/api/applications/:sessionId", (req, res) => toAgent(req, res, "DELETE", session(req)));
app.post("/api/applications/:sessionId/check", slowWork, (req, res) => turn(req, res, { type: "check" }));
app.post("/api/applications/:sessionId/approvals/:approvalId", json, (req, res) =>
  turn(req, res, { type: "approval", approvalId: req.params.approvalId, decision: req.body?.decision, note: req.body?.note ?? "" }));
app.post("/api/applications/:sessionId/filed", json, (req, res) => turn(req, res, { type: "filed", filedOn: req.body?.filedOn }));
app.post("/api/applications/:sessionId/messages", questions, demoQuestions, json, (req, res) =>
  turn(req, res, { type: "message", text: req.body?.text }));
app.post("/api/applications/:sessionId/documents", notInDemo, (req, res) => {
  if (!(Number(req.headers["content-length"]) <= MAX_UPLOAD)) return sendError(res, 413, "FILE_TOO_LARGE", "These files are too large.");
  return toAgent(req, res, "POST", `${session(req)}/documents`, req, req.headers["content-type"]);
});
app.delete("/api/applications/:sessionId/documents/:documentId", (req, res) =>
  toAgent(req, res, "DELETE", `${session(req)}/documents/${encodeURIComponent(req.params.documentId)}`));
// A question about certificates in general. It comes with the last few messages, because nothing of it is saved.
app.post("/api/ask", questions, demoQuestions, express.json({ limit: "60kb" }), (req, res) =>
  toAgent(req, res, "POST", "/v1/ask", JSON.stringify({ text: req.body?.text, earlier: req.body?.earlier ?? [] })));
app.get("/api/sheet", notInDemo, (req, res) => toAgent(req, res, "GET", "/v1/sheet"));
app.post("/api/sheet/sync", notInDemo, (req, res) => toAgent(req, res, "POST", "/v1/sheet/sync"));
app.delete("/api/sheet", notInDemo, (req, res) => toAgent(req, res, "DELETE", "/v1/sheet"));
app.get("/api/usage", adminOnly, (req, res) => toAgent(req, res, "GET", "/v1/usage"));
app.use("/api", (req, res) => sendError(res, 404, "NOT_FOUND", "No such API path."));

// A request that can't be read, such as broken JSON. Express would answer with a page that shows where the code is.
app.use("/api", (e, req, res, next) => {
  if (res.headersSent) return next(e);
  if (!e.status) console.error(e);
  sendError(res, e.status ?? 500, e.status ? "VALIDATION_ERROR" : "INTERNAL", e.status === 413 ? "This text is too long." : "This request could not be read. Reload the page, then try again.");
});

app.use(express.static(fileURLToPath(new URL("dist", import.meta.url))));

// Open the door only once the agent is ready, so the first visitor doesn't meet an error.
while (!(await askAgent("GET", "/v1/health").catch(() => null))?.ok) {
  await new Promise((done) => setTimeout(done, 300));
}
export const server = app.listen(Number(PORT), LOCAL_LOGIN ? "127.0.0.1" : "0.0.0.0", () =>
  console.log(`ArziCheck is running at http://localhost:${server.address().port}`));
