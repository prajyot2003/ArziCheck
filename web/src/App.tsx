import { useEffect, useState } from "react";
import { api, type ApiError, type Session } from "./api";
import Application from "./Application";
import Start from "./Start";

const POLL_MS = 2000;

// The address bar holds the open application (#ses_...), so a refresh or a bookmark comes back to it.
const openId = () => window.location.hash.slice(1);

export default function App() {
  const [id, setId] = useState(openId);
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  /** Every button goes through here: send the request, show the new session or the error. */
  async function run(request: Promise<Session>) {
    setBusy(true);
    try {
      setSession(await request);
      setError(null);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    const onHashChange = () => setId(openId());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  useEffect(() => {
    setError(null);
    if (!id) setSession(null);
    else if (id !== session?.sessionId) run(api("GET", `/applications/${id}`));
  }, [id]);

  const checking = session?.state === "CHECKING";
  useEffect(() => {
    if (!checking) return;
    const timer = setInterval(() => run(api("GET", `/applications/${id}`)), POLL_MS);
    return () => clearInterval(timer);
  }, [checking, id]);

  return (
    <>
      <header>
        <a href="#">ArziCheck</a>
        <span>Specimens only. Don't add a real person's documents yet.</span>
      </header>
      <main>
        {error && (
          <p className="error" role="alert">
            {error.message}
            {error.requestId && <small> Reference: {error.requestId}</small>}
          </p>
        )}
        {session && session.sessionId === id ? (
          <Application key={session.sessionId} session={session} busy={busy} run={run} />
        ) : id ? (
          <p>{error ? <a href="#">Back to start</a> : "Loading..."}</p>
        ) : (
          <Start busy={busy} run={run} />
        )}
      </main>
    </>
  );
}
