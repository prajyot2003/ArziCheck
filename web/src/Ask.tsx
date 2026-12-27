// Questions about the open application, answered by the assistant (agent/loop.py).
import { useState, type SubmitEvent } from "react";
import { api, type Session, type Verdict } from "./api";

type Props = { session: Session; busy: boolean; run: (request: Promise<Session>) => Promise<boolean> };

// The verdict beside an answer comes from the rules, so it is right even if the answer words it badly.
const VERDICTS: Record<Verdict, string> = {
  READY: "The rules found no problems.", FIX_NEEDED: "The rules found something to fix.",
  BLOCKED: "The rules say this can't be filed in Delhi.", NEEDS_HUMAN: "The rules need you to check something by hand.",
};

function suggestions(s: Session) {
  if (s.entry?.status === "filed") return ["When is the certificate due?"];
  if (s.approvals.some((a) => a.kind === "mark_filed" && a.status === "pending")) return []; // the card is already on screen
  if (s.entry) return ["I filed it on the portal today."];
  return [s.documents.length ? "Is anything wrong with this application?" : "", "What does this certificate need?"].filter(Boolean);
}

export default function Ask({ session: s, busy, run }: Props) {
  const [text, setText] = useState("");

  async function send(question: string) {
    if (await run(api("POST", `/applications/${s.sessionId}/messages`, { text: question }))) setText("");
  }
  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    send(text);
  }

  return (
    <section className="chat">
      <h2>Ask about this application</h2>
      <ol className="messages" aria-live="polite">
        {s.messages.map((m, n) => (
          <li key={n} className={m.failed ? "agent failed" : m.role}>
            <p>{m.text}</p>
            {m.verdict && <p className="quiet">{VERDICTS[m.verdict]}</p>}
          </li>
        ))}
        {s.thinking && <li className="agent thinking"><p>{s.state === "CHECKING" ? "Checking the papers..." : "Looking it up..."}</p></li>}
      </ol>
      {!s.thinking && (
        <div className="buttons">
          {suggestions(s).map((q) => <button key={q} className="secondary" disabled={busy} onClick={() => send(q)}>{q}</button>)}
        </div>
      )}
      <form onSubmit={submit}>
        <label>
          Your question, in English, Hindi or Hinglish
          <textarea rows={2} required maxLength={1000} value={text} onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); e.currentTarget.form!.requestSubmit(); } }} />
        </label>
        <button disabled={busy || !text.trim()}>Ask</button>
      </form>
      <p className="quiet">An AI model writes these answers and can be wrong. It can't approve or file anything.</p>
    </section>
  );
}
