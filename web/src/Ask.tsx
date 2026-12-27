// Questions about the open application, answered by the assistant (agent/loop.py). A bar at the foot of the page that opens into the conversation.
import { useEffect, useRef, useState, type SubmitEvent } from "react";
import { api, when, type Session, type Verdict } from "./api";
import { Mark } from "./parts";

type Send = (request: Promise<Session>) => Promise<boolean>;
type Props = { session: Session; busy: boolean; run: Send; record: Send };

// The verdict beside an answer comes from the rules, so it is right even if the answer words it badly.
const VERDICTS: Record<Verdict, [mark: string, text: string]> = {
  READY: ["done", "The rules found no problems."],
  FIX_NEEDED: ["fix", "The rules found something to fix."],
  BLOCKED: ["closed", "The rules say this can't be filed in Delhi."],
  NEEDS_HUMAN: ["hand", "The rules need you to check something by hand."],
};

function suggestions(s: Session) {
  const asked = s.messages.filter((m) => m.role === "operator").map((m) => m.text);
  if (s.messages.at(-1)?.failed) return asked.slice(-1); // ask the same again
  if (s.entry?.status === "filed") return ["When is the certificate due?"];
  if (s.entry) return ["I filed it on the portal today."];
  return [s.documents.length ? "Is anything wrong with this application?" : "", "What does this certificate need?"].filter((q) => q && !asked.includes(q));
}

export default function Ask({ session: s, busy, run, record }: Props) {
  const [text, setText] = useState("");
  const card = s.approvals.find((a) => a.kind === "mark_filed" && a.status === "pending"); // the assistant proposes a filing date, the operator decides
  const [open, setOpen] = useState(s.thinking || Boolean(card));
  const tries = suggestions(s);
  const box = useRef<HTMLTextAreaElement>(null);
  const path = `/applications/${s.sessionId}`;

  async function send(question: string) {
    if (busy || !question.trim()) return; // Enter gets here even when the button is off
    setOpen(true);
    box.current!.focus(); // a suggestion disappears once it is chosen
    if (await run(api("POST", `${path}/messages`, { text: question }))) setText("");
  }
  async function approve() {
    if (await record(api("POST", `${path}/approvals/${card!.approvalId}`, { decision: "approve" }))) setOpen(false); // the stamp comes down behind it
  }

  // The key A starts a question.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key !== "a" || e.ctrlKey || e.metaKey || e.altKey || (e.target as HTMLElement).matches("input, textarea")) return;
      e.preventDefault();
      box.current!.focus();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <section className={open ? "chat open" : "chat"} aria-label="Ask about this application"
      onKeyDown={(e) => { if (e.key === "Escape" && open) { e.stopPropagation(); setOpen(false); box.current!.blur(); } }}>
      <div className="talk" inert={!open}>
        <div>
          <div className="talk-top">
            <h2>Ask about this application</h2>
            <button className="x" aria-label="Close" onClick={() => setOpen(false)}>
              <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 4 8 8M12 4l-8 8" /></svg>
            </button>
          </div>
          <div className="log" tabIndex={0} role="group" aria-label="Conversation">
            <ol aria-live="polite">
              {s.messages.length === 0 && <li className="quiet">In English, Hindi or Hinglish.</li>}
              {s.messages.map((m, n) => (
                <li key={n} className={m.failed ? "failed" : m.role}>
                  <p>{m.text}</p>
                  {m.verdict && <p className={`rules-say ${m.verdict}`}><Mark kind={VERDICTS[m.verdict][0]} />{VERDICTS[m.verdict][1]}</p>}
                </li>
              ))}
              {s.thinking && <li className="stage"><Mark kind="busy" />{s.state === "CHECKING" ? "Checking the papers..." : "Looking it up..."}</li>}
              {card && !s.thinking && (
                <li className="slip">
                  <h3>Record it as filed?</h3>
                  <p>Filed on {when(card.payload.filedOn!, false)}. The certificate is then due by {when(card.payload.dueOn!, false)}.</p>
                  <div className="buttons">
                    <button disabled={busy} onClick={approve}>Approve</button>
                    <button className="secondary" disabled={busy} onClick={() => run(api("POST", `${path}/approvals/${card.approvalId}`, { decision: "reject" }))}>Don't record it</button>
                  </div>
                </li>
              )}
            </ol>
          </div>
          {!s.thinking && !card && tries.length > 0 && (
            <div className="tries">
              {tries.map((q) => <button key={q} className="secondary" disabled={busy} onClick={() => send(q)}>{s.messages.at(-1)?.failed ? "Ask again" : q}</button>)}
            </div>
          )}
        </div>
      </div>
      <form onSubmit={(e: SubmitEvent<HTMLFormElement>) => { e.preventDefault(); send(text); }}>
        <textarea ref={box} rows={1} maxLength={1000} value={text} placeholder="Ask a question" aria-label="Your question"
          onFocus={() => setOpen(true)} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(text); } }} />
        {!open && <kbd>A</kbd>}
        <button className="go" aria-label="Ask" disabled={busy || !text.trim()}>
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" /></svg>
        </button>
      </form>
      {open && <p className="quiet">An AI model writes these answers and can be wrong. It can't approve or file anything.</p>}
    </section>
  );
}
