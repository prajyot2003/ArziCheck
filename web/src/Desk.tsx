// The applications of the person signed in: search, a table and a board.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, daysTo, when, type Row, type Session } from "./api";
import { COLUMNS, Mark, stageOf, type Column } from "./parts";
import Samples from "./Samples";
import Sheet from "./Sheet";

type Props = { demo: boolean; busy: boolean; rows: Row[] | null; open: (request: Promise<Session>) => void };

const AGES: Record<string, number> = { "Any time": Infinity, Today: 0, "Last 7 days": 7, "Last 30 days": 30 };
const startOfToday = () => new Date().setHours(0, 0, 0, 0);

export default function Desk({ demo, busy, rows, open }: Props) {
  const [who, setWho] = useState("");
  const [column, setColumn] = useState<Column | "">("");
  const [age, setAge] = useState("Any time");
  const [view, setView] = useState(localStorage.getItem("view") ?? "Table");
  useEffect(() => localStorage.setItem("view", view), [view]);

  if (!rows) return null;
  if (rows.length === 0) {
    return (
      <>
        <div className="title">
          <h1>{demo ? "Welcome to the demo" : "No applications yet"}</h1>
          <p className="lead">{demo ? "Open a specimen to see what ArziCheck finds in it." : "Start one when a customer brings their papers, or practise on a specimen first."}</p>
          {!demo && <p className="buttons"><a className="button" href="#new">New application</a></p>}
          {!demo && <Sheet />}
        </div>
        <Samples busy={busy} open={open} />
      </>
    );
  }

  const staged = rows.map((r) => ({ ...r, stage: stageOf(r) }));
  const count = (c: Column) => staged.filter((r) => r.stage.column === c).length;
  const wanted = who.trim().toLowerCase();
  const found = staged.filter((r) =>
    (r.applicant.toLowerCase().includes(wanted) || r.pin.startsWith(wanted))
    && (!column || r.stage.column === column)
    && new Date(r.updatedAt).getTime() >= startOfToday() - AGES[age] * 86_400_000);
  const filtered = Boolean(wanted || column || age !== "Any time");
  const notes = found.some((r) => r.note);
  const clear = () => { setWho(""); setColumn(""); setAge("Any time"); };
  const late = rows.filter((r) => r.entry?.dueOn && daysTo(r.entry.dueOn) < 0).length;
  const todo = [count("fix") && `${count("fix")} with papers to fix`, count("decide") && `${count("decide")} waiting for your decision`, late && `${late} past the due date`].filter(Boolean);

  return (
    <>
      <div className="title">
        <h1>Applications</h1>
        <p className="lead">{todo.length ? `${todo.join(", ")}.` : "Nothing is waiting for you."}</p>
        {!demo && <Sheet />}
      </div>

      <search className="finder">
        <label className="part">Who
          <input id="who" type="search" value={who} onChange={(e) => setWho(e.target.value)} placeholder="Name or PIN code" autoComplete="off" />
        </label>
        <Picker title="Stage" value={column ? COLUMNS[column] : "Any stage"}
          options={[["Any stage", "", rows.length], ...(Object.keys(COLUMNS) as Column[]).map((c) => [COLUMNS[c], c, count(c)] as const)]}
          pick={(c) => setColumn(c as Column | "")} />
        <Picker title="Updated" value={age} options={Object.keys(AGES).map((a) => [a, a])} pick={setAge} />
        <button className="go" aria-label={filtered ? "Clear the search" : "Search"} onClick={() => { clear(); document.getElementById("who")?.focus(); }}>
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d={filtered ? "m4 4 8 8M12 4l-8 8" : "M11.5 7a4.5 4.5 0 1 1-9 0 4.5 4.5 0 0 1 9 0ZM10.3 10.3 14 14"} /></svg>
        </button>
      </search>

      <div className="views" role="group" aria-label="View">
        {["Table", "Board"].map((v) => <button key={v} className="tab" aria-pressed={view === v} onClick={() => setView(v)}>{v}</button>)}
        <span className="quiet" aria-live="polite">{filtered ? `${found.length} of ${rows.length}` : rows.length}</span>
      </div>

      {found.length === 0 ? (
        <p className="nothing">No application matches this search. <button className="link" onClick={clear}>Clear the search</button></p>
      ) : view === "Table" ? (
        <table className="rows">
          <thead><tr><th>Applicant</th><th>Stage</th><th>PIN code</th><th>Papers</th><th>Updated</th>{notes && <th>Note</th>}</tr></thead>
          <tbody>
            {found.map((r) => (
              <tr key={r.sessionId}>
                <td><Open row={r} /></td>
                <td><span className="stage"><Mark kind={r.stage.mark} />{r.stage.text}</span></td>
                <td>{r.pin}</td><td>{r.documents}</td><td>{when(r.updatedAt)}</td>{notes && <td className="note">{r.note}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="board">
          {(Object.keys(COLUMNS) as Column[]).filter((c) => !column || c === column).map((c) => {
            const cards = found.filter((r) => r.stage.column === c);
            return (
              <section key={c} className={`to-${c}`}>
                <h2>{COLUMNS[c]} <span className="quiet">{cards.length}</span></h2>
                {cards.map((r) => (
                  <article key={r.sessionId}>
                    <Open row={r} />
                    <span className="stage"><Mark kind={r.stage.mark} />{r.stage.text}</span>
                    <span className="quiet">{when(r.updatedAt)}</span>
                  </article>
                ))}
              </section>
            );
          })}
        </div>
      )}
      <Samples busy={busy} open={open} />
    </>
  );
}

/** The applicant's name, linked. App.tsx finds it by data-id to move the name into the page that opens. */
const Open = ({ row }: { row: Row }): ReactNode => <a className="goto" href={`#${row.sessionId}`} data-id={row.sessionId}>{row.applicant}</a>;

type PickerProps = { title: string; value: string; options: (readonly [text: string, value: string, count?: number])[]; pick: (value: string) => void };

function Picker({ title, value, options, pick }: PickerProps) {
  const list = useRef<HTMLDivElement>(null);
  const id = `pick-${title}`;
  return (
    <>
      <button className="part" popoverTarget={id}>{title}<span>{value}</span></button>
      <div id={id} ref={list} popover="auto" className="picker">
        {options.map(([text, key, count]) => (
          <button key={text} aria-pressed={text === value} onClick={() => { pick(key); list.current?.hidePopover(); }}>
            {text}{count !== undefined && <span>{count}</span>}
          </button>
        ))}
      </div>
    </>
  );
}
