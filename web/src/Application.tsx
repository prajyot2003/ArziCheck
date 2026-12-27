import { useState, type ChangeEvent } from "react";
import { api, label, when, type Approval, type CheckResult, type Session, type Status } from "./api";

type Props = { session: Session; demo: boolean; busy: boolean; run: (request: Promise<Session>) => Promise<boolean> };

const VERDICTS = {
  READY: ["Ready to file", "Every requirement is met."],
  FIX_NEEDED: ["Fix before filing", "Sort out the points below, then check again."],
  BLOCKED: ["Can't apply in Delhi", "No address proof shows a Delhi address."],
  NEEDS_HUMAN: ["Check by hand", "Some details could not be confirmed. Compare them with the original papers, and fix anything marked Fix or Missing."],
};
const STATUS: Record<Status, string> = { ok: "OK", issue: "Fix", missing: "Missing", unsure: "Unsure" };

export default function Application({ session: s, demo, busy, run }: Props) {
  const path = `/applications/${s.sessionId}`;
  const [uploading, setUploading] = useState(false);
  const checking = s.state === "CHECKING";
  const approval = s.approvals[0];
  const locked = checking || approval?.status === "approved"; // the server refuses changes too

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const files = [...(event.target.files ?? [])];
    event.target.value = ""; // so choosing the same file again still counts as a change
    setUploading(true);
    for (const file of files) { // one at a time, because the host accepts at most 32 MB in one request
      const body = new FormData();
      body.append("files", file);
      if (!(await run(api("POST", `${path}/documents`, body)))) break; // keep the error on screen
    }
    setUploading(false);
  }

  return (
    <>
      <h1>{s.applicant.name}</h1>
      <p className="quiet">
        {s.service.name}, born {when(s.applicant.dob, false)}, PIN {s.applicant.pin}
        {s.applicant.permanentPin && ` (permanent ${s.applicant.permanentPin})`}
      </p>

      <section className="sheet">
        <h2>Documents</h2>
        {!s.result && (
          <details open={s.documents.length === 0}>
            <summary>What this certificate needs</summary>
            <dl>
              {s.service.requirements.map((r) => (
                <div key={r.id}><dt>{label(r.id)}</dt><dd>{r.anyOf.map(label).join(", ")}</dd></div>
              ))}
            </dl>
          </details>
        )}
        <ul className="documents">
          {s.documents.map((d) => (
            <li key={d.documentId}>
              <span>
                <b>{d.file}</b>{" "}
                {d.status === "read" ? label(d.kind!) : d.status === "uploaded" ? "Ready to check" : <em>Can't use this: {d.problem}</em>}
                {d.numberHidden && ", long numbers hidden"}
              </span>
              {!locked && (
                <button className="link" disabled={busy} aria-label={`Remove ${d.file}`}
                  onClick={() => run(api("DELETE", `${path}/documents/${d.documentId}`))}>Remove</button>
              )}
            </li>
          ))}
        </ul>
        {!locked && (
          <>
            {!demo && <label className="upload">
              <b>Add documents</b> Photos (JPG, PNG) or text specimens (.txt). A file with the same name replaces the earlier copy.
              <input type="file" multiple accept=".jpg,.jpeg,.png,.txt" disabled={busy} onChange={upload} />
            </label>}
            {s.state !== "AWAITING_APPROVAL" && s.documents.length > 0 && (
              <button disabled={busy} onClick={() => run(api("POST", `${path}/check`))}>
                {s.state === "FAILED" ? "Try again" : s.result ? "Check again" : "Check documents"}
              </button>
            )}
          </>
        )}
        <div aria-live="polite">
          {uploading && <p className="progress">Reading the text in the photos. The photos are not saved, and only the text goes to the AI model, with long numbers hidden.</p>}
          {checking && s.progress && (
            <label className="progress">
              {s.progress.done < s.progress.total ? `Reading document ${s.progress.done + 1} of ${s.progress.total}` : "Checking the rules"}
              <progress value={s.progress.done} max={s.progress.total} />
            </label>
          )}
          {s.error && <p className="error">{s.error.message}</p>}
        </div>
      </section>

      {s.result && <Checklist result={s.result} order={s.service.requirements.map((r) => r.id)} />}
      {approval && (
        <ApprovalCard key={approval.approvalId} approval={approval} office={s.result!.office} busy={busy}
          decide={(decision, note) => run(api("POST", `${path}/approvals/${approval.approvalId}`, { decision, note }))} />
      )}
    </>
  );
}

function Checklist({ result, order }: { result: CheckResult; order: string[] }) {
  const [title, detail] = VERDICTS[result.verdict];
  return (
    <section className="sheet">
      <div className={`verdict ${result.verdict}`}>
        <h2>{title}</h2>
        <p>{detail}</p>
      </div>
      <ol className="checklist">
        {[...order, "all_documents"].map((id) => (
          <li key={id}>
            <h3>{label(id)}</h3>
            <div>
              {result.items.filter((i) => i.requirementId === id).map((i, n) => (
                <div className="finding" key={n}>
                  <span className={`tag ${i.status}`}>{STATUS[i.status]}</span>
                  <div>
                    <p>{i.evidence}</p>
                    {i.fix && <p className="fix"><b>What to do:</b> {i.fix}</p>}
                  </div>
                </div>
              ))}
            </div>
          </li>
        ))}
      </ol>
      <p className="quiet">
        Checked on {when(result.asOf, false)} against the official pages:{" "}
        {result.sources.map((url, n) => (
          <span key={url}>{n > 0 && ", "}<a href={url} target="_blank" rel="noreferrer">{new URL(url).hostname}</a></span>
        ))}
      </p>
    </section>
  );
}

type ApprovalProps = {
  approval: Approval; office: CheckResult["office"]; busy: boolean;
  decide: (decision: "approve" | "reject", note: string) => void;
};

function ApprovalCard({ approval: a, office, busy, decide }: ApprovalProps) {
  const [note, setNote] = useState("");
  if (a.status !== "pending") {
    return (
      <section className="sheet approval">
        <h2>{a.status === "approved" ? "Approved, ready to file" : "Not approved"}</h2>
        <p>{when(a.decidedAt!)}{a.note && `. Note: ${a.note}`}</p>
        {a.status === "approved" && (
          <p>
            Now file it on <a href={office.applyAt} target="_blank" rel="noreferrer">e-District Delhi</a>. ArziCheck never files
            anything itself. The <a href={office.timeLimitSource} target="_blank" rel="noreferrer">department page</a> says
            it takes {office.timeLimitDays} days.
          </p>
        )}
      </section>
    );
  }
  return (
    <section className="sheet approval">
      <h2>Your decision</h2>
      <p>Approving marks this application as ready to file. After that its documents can't be changed.</p>
      <label>
        {a.noteRequired ? "What did you check by hand? (required)" : "Note (optional)"}
        <textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <div className="buttons">
        <button disabled={busy || (a.noteRequired && !note.trim())} onClick={() => decide("approve", note)}>Approve</button>
        <button className="secondary" disabled={busy} onClick={() => decide("reject", note)}>Don't approve</button>
      </div>
    </section>
  );
}
