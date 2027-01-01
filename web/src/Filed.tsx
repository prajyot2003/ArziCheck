// Beside the stamped cover: what is left to do after approval, and when the certificate is due once it is filed.
import { useState, type SubmitEvent } from "react";
import { api, daysTo, today, when, type Session } from "./api";
import { Mark } from "./parts";

type Props = { session: Session; busy: boolean; record: (request: Promise<Session>) => Promise<boolean> };

export default function Filed({ session: s, busy, record }: Props) {
  const [day, setDay] = useState(today);
  const [changing, setChanging] = useState(false);
  const [approval] = s.approvals;
  const { entry } = s; // null on an application approved before ArziCheck kept a register
  const { office } = s.result!;
  const page = <a href={office.timeLimitSource} target="_blank" rel="noreferrer">official page</a>;

  async function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (await record(api("POST", `/applications/${s.sessionId}/filed`, { filedOn: day }))) setChanging(false);
  }
  const form = entry && (
    <form className="filing" onSubmit={submit}>
      <label>Filing date<input type="date" required value={day} min={entry.approvedAt.slice(0, 10)} max={today()} onChange={(e) => setDay(e.target.value)} /></label>
      <button disabled={busy}>{changing ? "Change the date" : "Mark as filed"}</button>
      {changing && <button type="button" className="link" onClick={() => setChanging(false)}>Cancel</button>}
    </form>
  );

  if (entry?.status !== "filed") {
    return (
      <div>
        <h2>Ready to file.</h2>
        <p>Approved {when(approval.decidedAt!)}.{approval.note && ` Note: ${approval.note}`}</p>
        <ol className="steps">
          <li>
            <h3>File it on e-District</h3>
            <p>ArziCheck never files anything itself.</p>
            <a className="button" href={office.applyAt} target="_blank" rel="noreferrer">Open e-District Delhi</a>
          </li>
          {form && (
            <li>
              <h3>Then record the date</h3>
              <p>The {page} says a certificate takes {office.timeLimitDays} days. Time for field verification comes on top. ArziCheck works out when this one is due.</p>
              {form}
            </li>
          )}
        </ol>
        <InSheet state={entry?.sheet} />
      </div>
    );
  }

  const all = daysTo(entry.dueOn!, entry.filedOn!);
  const left = daysTo(entry.dueOn!);
  return (
    <div>
      <h2>Filed.</h2>
      <div className={left < 0 ? "due late" : "due"}>
        <h3>Certificate due by {when(entry.dueOn!, false)}</h3>
        <div className="days" aria-hidden="true">{Array.from({ length: all }, (_, n) => <i key={n} className={n < all - left ? "gone" : ""} />)}</div>
        <p>{left < 0 ? `${days(-left)} late` : left === 0 ? "Due today" : `${days(left)} left`}, going by the {page}. Field verification can add to it.</p>
      </div>
      {changing ? form : (
        <p>Filed on {when(entry.filedOn!, false)}. <button className="link" onClick={() => { setDay(entry.filedOn!); setChanging(true); }}>Change the date</button></p>
      )}
      <InSheet state={entry.sheet} />
    </div>
  );
}

const days = (n: number) => (n === 1 ? "1 day" : `${n} days`);

/** Whether the operator's Google Sheet has this application. Says nothing while it waits, because there may be no sheet; Sheet.tsx shows what is waiting. */
function InSheet({ state }: { state?: "waiting" | "saving" | "saved" }) {
  return (
    <p className="stage" aria-live="polite">
      {state === "saved" && <><Mark kind="done" />In your Google Sheet</>}
      {state === "saving" && <><Mark kind="busy" />Saving to your Google Sheet...</>}
    </p>
  );
}
