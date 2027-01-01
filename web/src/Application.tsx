import { useEffect, useRef, useState, type DragEvent } from "react";
import { api, label, when, type Approval, type CheckResult, type Item, type Session, type Status } from "./api";
import Ask from "./Ask";
import Filed from "./Filed";
import { Cover, Mark } from "./parts";

type Props = { session: Session; demo: boolean; busy: boolean; run: (request: Promise<Session>) => Promise<boolean>; remove: (id: string) => void };

/** Lets a long file name wrap after an underscore. */
const breakable = (file: string) => file.replaceAll("_", "_\u200b");

const dayMonth = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short" });

const things = (n: number) => (n === 1 ? "1 thing" : `${n} things`);

/** The headline and the line under it. ArziCheck only says what it found; "ready to file" is for a person to say. */
function verdict({ verdict, summary }: CheckResult): [string, string] {
  const fix = summary.issue + summary.missing;
  if (verdict === "READY") return ["No problems found.", "Every requirement is met. Look it over, then make your decision."];
  if (verdict === "BLOCKED") return ["Can't apply in Delhi.", "No address proof shows a Delhi address."];
  if (verdict === "FIX_NEEDED") return [`${things(fix)} to fix.`, `Put ${fix === 1 ? "this" : "these"} right with the customer, add the new copy, then check again.`];
  return [fix ? `${fix} to fix, ${summary.unsure} to check by hand.` : `${things(summary.unsure)} to check by hand.`,
    "Some details could not be confirmed. Compare them with the original papers."];
}

export default function Application({ session: s, demo, busy, run, remove }: Props) {
  const path = `/applications/${s.sessionId}`;
  const [uploading, setUploading] = useState(false);
  const [over, setOver] = useState(false);
  const [stamping, setStamping] = useState(false); // approved or filed just now, so the stamp comes down instead of lying there already
  const checking = s.state === "CHECKING";
  const approval = s.approvals[0];
  const approved = approval?.status === "approved";
  const filed = s.state === "SUBMITTED";
  const locked = checking || approved; // the server refuses changes too
  const canAdd = !locked && !demo && s.consentAt !== null;

  // A new result or an approval appears at the top of the page, so go there. Not when the page has only just opened.
  const opened = useRef(false);
  useEffect(() => {
    if (opened.current) window.scrollTo({ top: 0, behavior: "smooth" });
    opened.current = true;
  }, [Boolean(s.result), approved, filed]);

  async function record(filing: Promise<Session>) {
    const ok = await run(filing);
    if (ok) setStamping(true);
    return ok;
  }

  async function upload(chosen: FileList) {
    const files = [...chosen]; // a copy, because the list empties when the input is cleared
    if (files.length === 0 || busy) return;
    setUploading(true);
    for (const file of files) { // one at a time, because the host accepts at most 32 MB in one request
      const body = new FormData();
      body.append("files", file);
      if (!(await run(api("POST", `${path}/documents`, body)))) break; // keep the error on screen
    }
    setUploading(false);
  }

  // Papers can be dropped anywhere on the page. Without this the browser would leave ArziCheck and open the file.
  const drop = {
    onDragOver: (e: DragEvent) => { e.preventDefault(); setOver(canAdd && e.dataTransfer.types.includes("Files")); },
    onDragLeave: (e: DragEvent) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(false); },
    onDrop: (e: DragEvent) => { e.preventDefault(); setOver(false); if (canAdd) upload(e.dataTransfer.files); },
  };

  const papers = (
    <section className={`papers ${s.result ? "short" : ""} ${over ? "over" : ""}`}>
      <h2>Papers</h2>
      <ul>
        {s.documents.map((d, n) => {
          const reading = checking && s.progress ? (n < s.progress.done ? "was-read" : n === s.progress.done ? "reading" : "waiting") : "";
          return (
            <li key={d.documentId} className={`${d.status} ${reading}`}>
              <b>{d.kind ? label(d.kind) : breakable(d.file)}</b>
              <span>{d.status === "unreadable" ? `Can't use this: ${d.problem}` : d.kind ? breakable(d.file) : "Ready to check"}</span>
              {d.numberHidden && <span className="hidden-number">Long numbers hidden</span>}
              {!locked && (
                <button className="x" disabled={busy} aria-label={`Remove ${d.file}`} title="Remove"
                  onClick={() => run(api("DELETE", `${path}/documents/${d.documentId}`))}>
                  <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 4 8 8M12 4l-8 8" /></svg>
                </button>
              )}
            </li>
          );
        })}
        {uploading && <li className="reading"><b>Reading...</b></li>}
        {canAdd && (
          <li className="add">
            <label>
              <b>{over ? "Drop them here" : s.documents.length ? "Add papers" : "Add the applicant's papers"}</b>
              <span>Choose files or drop them on this page. PDF, JPG, PNG or a .txt specimen. One PDF can hold all the papers. The same file name replaces the earlier copy.</span>
              <input type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.txt" disabled={busy}
                onChange={(e) => { upload(e.target.files!); e.target.value = ""; }} /* so choosing the same file again still counts */ />
            </label>
          </li>
        )}
      </ul>
      <div aria-live="polite">
        {uploading && <p>Reading the text. One photo, or one page of a PDF, can take 10 seconds or more, so please wait. The files are not saved, and only the text goes to the AI model, with long numbers hidden.</p>}
        {checking && s.progress && (
          <label className="progress">
            {s.progress.done < s.progress.total ? `Reading paper ${s.progress.done + 1} of ${s.progress.total}` : "Checking the rules"}
            <progress value={s.progress.done} max={s.progress.total} />
          </label>
        )}
        {s.error && <p className="error">{s.error.message}</p>}
      </div>
      {!locked && s.state !== "AWAITING_APPROVAL" && s.documents.length > 0 && (
        <button className={s.result ? "secondary" : ""} disabled={busy} onClick={() => run(api("POST", `${path}/check`))}>
          {s.state === "FAILED" ? "Try again" : s.result ? "Check again" : s.documents.length === 1 ? "Check 1 paper" : `Check ${s.documents.length} papers`}
        </button>
      )}
    </section>
  );

  return (
    <div className="application" {...drop}>
      <div className="person">
        <a href="#">Applications</a>
        <h1>{s.applicant.name}</h1>
        <p>
          {s.service.name}, born {when(s.applicant.dob, false)}, PIN {s.applicant.pin}
          {s.applicant.permanentPin && ` (permanent ${s.applicant.permanentPin})`}
        </p>
        <div className="keep">
          {s.consentAt && `Customer agreed on ${when(s.consentAt, false)}. `}Deleted on {when(s.deleteOn, false)}.{" "}
          <button className="link" disabled={busy || checking} popoverTarget="delete">Delete now</button>
          <div id="delete" className="picker" popover="auto">
            <p>This deletes the application and everything read from its papers. It can't be undone. A row already in your Google Sheet stays there.</p>
            <button disabled={busy} popoverTarget="delete" onClick={() => remove(s.sessionId)}>Delete now</button>
          </div>
        </div>
      </div>

      {approved && (
        <section className="filed">
          <Cover stamp={stamping ? "lands" : "still"} words={filed ? `Filed ${dayMonth(s.entry!.filedOn!)}` : undefined}
            fields={[["Applicant", s.applicant.name], ["Certificate", "Income"], ["PIN code", s.applicant.pin], ["Date", when(filed ? s.entry!.filedOn! : approval.decidedAt!, false)]]} />
          <Filed session={s} busy={busy} record={record} />
        </section>
      )}

      {s.result ? (
        <div className="split">
          <Checklist session={s} result={s.result} quiet={approved} />
          <aside>
            {approval && !approved && (
              <Decision key={approval.approvalId} approval={approval} busy={busy}
                decide={(decision, note) => {
                  setStamping(decision === "approve");
                  run(api("POST", `${path}/approvals/${approval.approvalId}`, { decision, note }));
                }} />
            )}
            {papers}
          </aside>
        </div>
      ) : (
        <div className="split">
          {papers}
          <aside className="needs">
            <h2>What this certificate needs</h2>
            <dl>
              {s.service.requirements.map((r) => (
                <div key={r.id}><dt>{label(r.id)}</dt><dd>{r.anyOf.length > 1 && "Any one: "}{r.anyOf.map(label).join(", ")}</dd></div>
              ))}
            </dl>
          </aside>
        </div>
      )}
      <Ask session={s} busy={busy} run={run} record={record} />
    </div>
  );
}

const MARKS: Record<Status, string> = { ok: "done", issue: "fix", missing: "fix", unsure: "hand" };
const WORDS: Record<Status, string> = { ok: "OK", issue: "Fix", missing: "Missing", unsure: "Check by hand" };

function Checklist({ session, result, quiet }: { session: Session; result: CheckResult; quiet: boolean }) {
  const [title, detail] = verdict(result);
  // Problems of one requirement that share the same advice become one entry, so the advice is given once.
  const problems: Item[][] = [];
  const open = result.items.filter((i) => i.status !== "ok").sort((a, b) => Number(a.status === "unsure") - Number(b.status === "unsure")); // things to fix first
  for (const i of open) {
    const group = problems.find(([g]) => g.requirementId === i.requirementId && g.status === i.status && g.fix === i.fix);
    if (group) group.push(i);
    else problems.push([i]);
  }
  const passed = result.items.filter((i) => i.status === "ok");
  return (
    <section className={`checklist ${result.verdict}`}>
      {!quiet && <><h2 className="verdict">{title}</h2><p className="lead">{detail}</p></>}
      {problems.length > 0 && (
        <ol className="problems">
          {problems.map((group, n) => (
            <li key={n} className={group[0].status}>
              <h3>{label(group[0].requirementId)}</h3>
              <span className="tag"><Mark kind={MARKS[group[0].status]} />{WORDS[group[0].status]}</span>
              {group.map((i, k) => i.status === "missing"
                ? <p key={k} className="evidence">Add any one of these: {session.service.requirements.find((r) => r.id === i.requirementId)?.anyOf.map(label).join(", ")}.</p>
                : <Evidence key={k} item={i} documents={session.documents} />)}
              {group[0].fix && group[0].status !== "missing" && <p className="advice"><b>What to do</b>{group[0].fix}</p>}
            </li>
          ))}
        </ol>
      )}
      {passed.length > 0 && (
        <>
          <h3 className="passed-title">{problems.length ? "These are fine" : "What was checked"}</h3>
          <ul className="passed">
            {passed.map((i, n) => (
              <li key={n}><Mark kind="done" /><b>{label(i.requirementId)}</b><Evidence item={i} documents={session.documents} /></li>
            ))}
          </ul>
        </>
      )}
      <p className="quiet">
        Checked on {when(result.asOf, false)} against the official pages:{" "}
        {result.sources.map((url, n) => (
          <span key={url}>{n > 0 && ", "}<a href={url} target="_blank" rel="noreferrer">{new URL(url).hostname}</a></span>
        ))}
      </p>
    </section>
  );
}

/** "aadhaar.jpg: Pooja, PIN 110085; bill.jpg: ..." becomes one line per paper, called by what it is and not by its file name. */
function Evidence({ item, documents }: { item: Item; documents: Session["documents"] }) {
  return (
    <div className="evidence">
      {item.evidence.split("; ").map((part, n) => {
        const d = documents.find((d) => part.startsWith(`${d.file}: `));
        if (!d) return <p key={n}>{part}</p>;
        const rest = part.slice(d.file.length + 2);
        return <p key={n} title={d.file}>{d.kind === item.requirementId ? rest : <><span>{d.kind ? label(d.kind) : d.file}:</span> {rest}</>}</p>;
      })}
    </div>
  );
}

type DecisionProps = { approval: Approval; busy: boolean; decide: (decision: "approve" | "reject", note: string) => void };

function Decision({ approval: a, busy, decide }: DecisionProps) {
  const [note, setNote] = useState("");
  if (a.status === "rejected") {
    return <section className="decision"><h2>Not approved</h2><p>{when(a.decidedAt!)}{a.note && `. Note: ${a.note}`}</p></section>;
  }
  return (
    <section className="decision">
      <h2>Your decision</h2>
      <p>Approving marks this application as ready to file. After that its papers can't be changed.</p>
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
