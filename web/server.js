// The gateway: serves the React app and passes /api calls to the Python agent.
// It adds the service token and a request id. It never changes the agent's JSON.
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";
import express from "express";

const { SERVICE_TOKEN, AGENT_URL = "http://127.0.0.1:8000", PORT = "3000" } = process.env;
if (!SERVICE_TOKEN) throw new Error("SERVICE_TOKEN is not set. Start the app with ./run.sh");

const MAX_UPLOAD = 81_000_000; // bytes in one request: 8 photos of 10 MB. The agent checks each file

const app = express();
app.disable("x-powered-by");

async function toAgent(req, res, method, path, body, contentType = "application/json") {
  const requestId = `req_${randomUUID()}`;
  try {
    const reply = await fetch(AGENT_URL + path, {
      method,
      body,
      duplex: "half", // lets an upload stream through without being held here
      headers: {
        authorization: `Bearer ${SERVICE_TOKEN}`,
        "x-request-id": requestId,
        ...(body && { "content-type": contentType }),
      },
    });
    res.status(reply.status).type("json").send(await reply.text());
  } catch (e) {
    console.error(requestId, method, path, e.message);
    sendError(res, 502, "INTERNAL", "The checking service is not running. Start it, then try again.", requestId);
  }
}

function sendError(res, status, code, message, requestId = null) {
  res.status(status).json({ error: { code, message, retryable: status === 502, requestId } });
}

const session = (req) => `/v1/sessions/${encodeURIComponent(req.params.sessionId)}`;
const turn = (req, res, input) =>
  toAgent(req, res, "POST", "/v1/turn", JSON.stringify({ sessionId: req.params.sessionId, input }));

const json = express.json({ limit: "10kb" });

app.post("/api/applications", json, (req, res) => toAgent(req, res, "POST", "/v1/sessions", JSON.stringify(req.body ?? {})));
app.get("/api/applications/:sessionId", (req, res) => toAgent(req, res, "GET", session(req)));
app.post("/api/applications/:sessionId/check", (req, res) => turn(req, res, { type: "check" }));
app.post("/api/applications/:sessionId/approvals/:approvalId", json, (req, res) =>
  turn(req, res, { type: "approval", approvalId: req.params.approvalId, decision: req.body?.decision, note: req.body?.note ?? "" }));
app.post("/api/applications/:sessionId/documents", (req, res) => {
  if (!(Number(req.headers["content-length"]) <= MAX_UPLOAD)) return sendError(res, 413, "FILE_TOO_LARGE", "These files are too large.");
  return toAgent(req, res, "POST", `${session(req)}/documents`, req, req.headers["content-type"]);
});
app.delete("/api/applications/:sessionId/documents/:documentId", (req, res) =>
  toAgent(req, res, "DELETE", `${session(req)}/documents/${encodeURIComponent(req.params.documentId)}`));
app.get("/api/register", (req, res) => toAgent(req, res, "GET", "/v1/register"));
app.use("/api", (req, res) => sendError(res, 404, "NOT_FOUND", "No such API path."));

app.use(express.static(fileURLToPath(new URL("dist", import.meta.url))));

// No login yet, so only this computer may connect.
app.listen(Number(PORT), "127.0.0.1", () => console.log(`ArziCheck is running at http://localhost:${PORT}`));
