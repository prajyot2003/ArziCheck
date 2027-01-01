// Questions about the open application, answered by the assistant (agent/loop.py). A bar at the foot of the page that opens into the conversation.
import { useState } from "react";
import { api, when, type Session, type Verdict } from "./api";
import Chat from "./Chat";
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
  const card = s.approvals.find((a) => a.kind === "mark_filed" && a.status === "pending"); // the assistant proposes a filing date, the operator decides
  const [open, setOpen] = useState(s.thinking || Boolean(card));
  const path = `/applications/${s.sessionId}`;

  async function approve() {
    if (await record(api("POST", `${path}/approvals/${card!.approvalId}`, { decision: "approve" }))) setOpen(false); // the stamp comes down behind it
  }

  return (
    <Chat title="Ask about this application" placeholder="Ask a question" open={open} setOpen={setOpen} busy={busy}
      send={(question) => run(api("POST", `${path}/messages`, { text: question }))}
      tries={s.thinking || card ? [] : suggestions(s).map((q) => [s.messages.at(-1)?.failed ? "Ask again" : q, q])}
      note="An AI model writes these answers and can be wrong. It can't approve or file anything.">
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
    </Chat>
  );
}
