import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { api, type ApiError, type Me, type Message, type Row, type Session } from "./api";
import Application from "./Application";
import Desk from "./Desk";
import Guide from "./Guide";
import Landing from "./Landing";
import New from "./New";
import { Wordmark } from "./parts";
import Usage from "./Usage";

const POLL_MS = 2000;

// The address bar holds the open page: #new, #usage or an application (#ses_...). A refresh or a bookmark comes back to it.
const address = () => window.location.hash.slice(1);

/** Changes the page. The applicant's name travels between the list and the application, where the browser can do that. */
function turnPage(from: string, to: string, change: () => void) {
  if (!document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches) return change();
  const carry = (id: string) => document.querySelector<HTMLElement>(`[data-id="${id}"]`)?.style.setProperty("view-transition-name", "applicant");
  carry(to);
  const turn = document.startViewTransition(() => { flushSync(change); carry(from); });
  turn.ready.catch(() => {}); // a newer page change took over
  turn.finished.finally(() => document.querySelectorAll<HTMLElement>("[data-id]").forEach((e) => e.style.removeProperty("view-transition-name")));
}

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [id, setId] = useState(address);
  const [session, setSession] = useState<Session | null>(null);
  const [rows, setRows] = useState<Row[] | null>(null);
  const [talk, setTalk] = useState<Message[]>([]); // the chat about certificates
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const user = me?.user;
  const demo = user?.role === "demo";
  const shown = useRef({ id, session }); // what is on screen now, for the handlers below
  shown.current = { id, session };

  function failed(e: ApiError) {
    if (e.code === "SIGNED_OUT") loadMe(api("GET", "/auth/me")); // the sign-in ran out: ask again
    setError(e);
  }

  /** Every button goes through here: send the request, show the new session or the error. Says whether it worked. */
  async function run(request: Promise<Session | null>) {
    setBusy(true);
    try {
      setSession(await request);
      setError(null);
      return true;
    } catch (e) {
      failed(e as ApiError);
      return false;
    } finally {
      setBusy(false);
    }
  }

  /** Creates an application and opens it. */
  const open = (created: Promise<Session>) => run(created.then((s) => {
    window.location.hash = s.sessionId;
    return s;
  }));

  const remove = (id: string) => run(api("DELETE", `/applications/${id}`).then(() => {
    window.location.hash = "";
    return null;
  }));

  /** Signing in or out, and finding out at the start who is signed in. */
  function loadMe(request: Promise<Me>) {
    request.then((m) => turnPage("", "", () => {
      setMe(m);
      setError(null);
      if (!m.user) { setSession(null); setRows(null); setTalk([]); }
      else if (window.location.search.includes("signin=")) window.history.replaceState(null, "", "/" + window.location.hash); // that problem is over
    }), setError);
  }

  useEffect(() => loadMe(api("GET", "/auth/me")), []);

  // Follow the address bar. An application is fetched first and shown when it is here, so no empty page flashes by.
  useEffect(() => {
    if (!user) return;
    async function follow() {
      const to = address();
      let next = to.startsWith("ses_") ? shown.current.session : null;
      let problem: ApiError | null = null;
      if (to.startsWith("ses_") && next?.sessionId !== to) {
        setBusy(true);
        next = await api<Session>("GET", `/applications/${to}`).catch((e) => { problem = e; return null; });
        setBusy(false);
        if (address() !== to) return; // they have moved on meanwhile
      }
      turnPage(shown.current.id, to, () => { setId(to); setSession(next); setError(problem); window.scrollTo(0, 0); });
      if (problem) failed(problem);
      if (!to.startsWith("ses_")) api<Row[]>("GET", "/applications").then(setRows, failed); // the list from last time shows until this arrives
    }
    follow();
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, [user?.id]);

  const working = session?.state === "CHECKING" || session?.thinking || session?.entry?.sheet === "saving";
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(() => api<Session>("GET", `/applications/${id}`).then(setSession, failed), POLL_MS);
    return () => clearInterval(timer);
  }, [working, id]);

  // Keys: N starts an application, / searches, Esc goes back to the list.
  useEffect(() => {
    if (!user) return;
    function onKey(e: KeyboardEvent) {
      const typing = (e.target as HTMLElement).matches("input:not([type=radio]), textarea");
      if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector(":popover-open")) return;
      if (e.key === "Escape" && !typing && address()) window.location.hash = "";
      if (typing || address()) return;
      if (e.key === "n" && !demo) window.location.hash = "new";
      if (e.key === "/") { e.preventDefault(); document.getElementById("who")?.focus(); }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [user?.id]);

  const alert = error && (
    <p className="error" role="alert">
      {error.message}
      {error.requestId && <small> Reference: {error.requestId}</small>}
    </p>
  );

  if (!me) return alert || <p className="loading">Loading...</p>;
  if (!user) return <>{alert}<Landing me={me} busy={busy} signIn={loadMe} /></>;
  if (id === "new" && !demo) return <>{alert}<New busy={busy} open={open} /></>;
  return (
    <>
      <header>
        <a href="#" className="brand" aria-label="ArziCheck, all applications"><Wordmark /> <span>ArziCheck</span></a>
        {demo && <span className="notice">Demo with made-up people and papers.</span>}
        <nav>
          {user.role === "admin" && <a href="#usage">Usage</a>}
          <span>{user.name}</span>
          <button className="link" onClick={() => { window.location.hash = ""; loadMe(api("POST", "/auth/logout")); }}>Sign out</button>
          {!demo && <a className="button" href="#new">New application <kbd>N</kbd></a>}
        </nav>
        {busy && <i className="busy" />}
      </header>
      <main>
        {alert}
        {id === "usage" ? (
          <Usage />
        ) : session && session.sessionId === id ? (
          <Application key={session.sessionId} session={session} demo={demo} busy={busy || session.thinking} run={run} remove={remove} />
        ) : id.startsWith("ses_") ? (
          <p>{error ? <a href="#">Back to applications</a> : "Loading..."}</p>
        ) : (
          <><Desk demo={demo} busy={busy} rows={rows} open={open} /><Guide messages={talk} setMessages={setTalk} /></>
        )}
      </main>
    </>
  );
}
