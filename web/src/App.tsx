import { useEffect, useState } from "react";
import { api, type ApiError, type Me, type Session } from "./api";
import Application from "./Application";
import SignIn from "./SignIn";
import Start from "./Start";
import Usage from "./Usage";

const POLL_MS = 2000;

// The address bar holds the open application (#ses_...), so a refresh or a bookmark comes back to it.
const openId = () => window.location.hash.slice(1);

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [id, setId] = useState(openId);
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  /** Every button goes through here: send the request, show the new session or the error. Says whether it worked. */
  async function run(request: Promise<Session>) {
    setBusy(true);
    try {
      setSession(await request);
      setError(null);
      return true;
    } catch (e) {
      if ((e as ApiError).code === "SIGNED_OUT") loadMe(api("GET", "/auth/me")); // the sign-in ran out: ask again
      setError(e as ApiError);
      return false;
    } finally {
      setBusy(false);
    }
  }

  /** Signing in or out, and finding out at the start who is signed in. */
  function loadMe(request: Promise<Me>) {
    request.then((m) => { setMe(m); setError(null); }, setError);
  }

  useEffect(() => loadMe(api("GET", "/auth/me")), []);

  useEffect(() => {
    const onHashChange = () => setId(openId());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  useEffect(() => {
    setError(null);
    if (!me?.user || !id || id === "usage") setSession(null);
    else if (id !== session?.sessionId) run(api("GET", `/applications/${id}`));
  }, [id, me?.user?.id]);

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
        {me?.user && (
          <nav>
            {me.user.role === "admin" && <a href="#usage">Usage</a>}
            <span>{me.user.name}</span>
            <button className="link" onClick={() => { window.location.hash = ""; loadMe(api("POST", "/auth/logout")); }}>Sign out</button>
          </nav>
        )}
      </header>
      <main>
        {error && (
          <p className="error" role="alert">
            {error.message}
            {error.requestId && <small> Reference: {error.requestId}</small>}
          </p>
        )}
        {!me ? (
          !error && <p>Loading...</p>
        ) : !me.user ? (
          <SignIn me={me} busy={busy} signIn={loadMe} />
        ) : id === "usage" ? (
          <Usage />
        ) : session && session.sessionId === id ? (
          <Application key={session.sessionId} session={session} demo={me.user.role === "demo"} busy={busy} run={run} />
        ) : id ? (
          <p>{error ? <a href="#">Back to start</a> : "Loading..."}</p>
        ) : (
          <Start demo={me.user.role === "demo"} busy={busy} run={run} />
        )}
      </main>
    </>
  );
}
