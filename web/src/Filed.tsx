// After approval: when the application was filed on the portal, when the certificate is due, and whether the sheet has it.
import { useState } from "react";
import { api, when, type Session } from "./api";

type Props = { session: Session; busy: boolean; run: (request: Promise<Session>) => Promise<boolean> };

const SHEET = { saved: "This is in your Google Sheet.", saving: "Saving to your Google Sheet...", waiting: "" };
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }); // YYYY-MM-DD, as the server counts days

export default function Filed({ session: s, busy, run }: Props) {
  const [day, setDay] = useState(today);
  const [changing, setChanging] = useState(false);
  const entry = s.entry!;
  const path = `/applications/${s.sessionId}`;
  const card = s.approvals.find((a) => a.kind === "mark_filed" && a.status === "pending");
  const decide = (decision: "approve" | "reject") => run(api("POST", `${path}/approvals/${card!.approvalId}`, { decision }));
  const record = async () => { if (await run(api("POST", `${path}/filed`, { filedOn: day }))) setChanging(false); };

  return (
    <section className="decision filing">
      {card ? (
        <>
          <h2>Record it as filed?</h2>
          <p>Filed on {when(card.payload.filedOn!, false)}. The certificate is then due by {when(card.payload.dueOn!, false)}.</p>
          <div className="buttons">
            <button disabled={busy} onClick={() => decide("approve")}>Approve</button>
            <button className="secondary" disabled={busy} onClick={() => decide("reject")}>Don't record it</button>
          </div>
        </>
      ) : entry.status === "filed" && !changing ? (
        <>
          <h2>Due by {when(entry.dueOn!, false)}</h2>
          <p>Filed on {when(entry.filedOn!, false)}. <button className="link" onClick={() => setChanging(true)}>Change the date</button></p>
        </>
      ) : (
        <>
          <h2>Filed it on the portal?</h2>
          <label>Filing date <input type="date" value={day} min={entry.approvedAt.slice(0, 10)} max={today()} onChange={(e) => setDay(e.target.value)} /></label>
          <button disabled={busy || !day} onClick={record}>Mark as filed</button>
        </>
      )}
      {SHEET[entry.sheet] && <p className="quiet" aria-live="polite">{SHEET[entry.sheet]}</p>}
    </section>
  );
}
