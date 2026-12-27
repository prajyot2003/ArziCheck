// The one way to reach the Python agent. It adds the service token and says which signed-in user is asking.
const { SERVICE_TOKEN, AGENT_URL = "http://127.0.0.1:8000" } = process.env;
if (!SERVICE_TOKEN) throw new Error("SERVICE_TOKEN is not set. Start the app with ./run.sh");

export function askAgent(method, path, { user = "nobody", requestId, body, contentType = "application/json" } = {}) {
  return fetch(AGENT_URL + path, {
    method,
    body,
    duplex: "half", // lets an upload stream through without being held here
    headers: {
      authorization: `Bearer ${SERVICE_TOKEN}`,
      "x-user": user,
      ...(requestId && { "x-request-id": requestId }),
      ...(body && { "content-type": contentType }),
    },
  });
}
