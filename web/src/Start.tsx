import { useEffect, useState, type SubmitEvent } from "react";
import { api, label, when, type RegisterRow, type Session } from "./api";
import Samples from "./Samples";

type Props = { demo: boolean; busy: boolean; run: (request: Promise<Session>) => void };

export default function Start({ demo, busy, run }: Props) {
  const [register, setRegister] = useState<RegisterRow[]>([]);
  const [twoAddresses, setTwoAddresses] = useState(false);

  useEffect(() => {
    api<RegisterRow[]>("GET", "/register").then(setRegister, () => {}); // the form still works without the list
  }, []);

  function start(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const f = Object.fromEntries(new FormData(event.currentTarget));
    const applicant = { name: f.name, dob: f.dob, pin: f.pin, permanentPin: f.permanentPin ?? null };
    open(api("POST", "/applications", { serviceHint: f.service, applicant }));
  }

  function open(created: Promise<Session>) {
    run(created.then((s) => {
      window.location.hash = s.sessionId; // opens it
      return s;
    }));
  }

  const pinInput = { required: true, inputMode: "numeric", pattern: "[1-9][0-9]{5}", maxLength: 6, title: "6-digit PIN code" } as const;

  return (
    <>
      <h1>Check an application before you file it</h1>
      <Samples busy={busy} open={open} />
      {!demo && <form className="sheet" onSubmit={start}>
        <fieldset>
          <legend>Certificate</legend>
          <label className="choice">
            <input type="radio" name="service" value="DL-INCOME" defaultChecked />
            <span><b>Income Certificate</b> Delhi Revenue Department</span>
          </label>
          <label className="choice">
            <input type="radio" name="service" value="DL-DOMICILE" disabled />
            <span><b>Domicile Certificate</b> Not available yet</span>
          </label>
        </fieldset>

        <fieldset className="fields">
          <legend>Applicant, as typed on the form</legend>
          <label className="wide">Full name <input name="name" required maxLength={100} autoComplete="off" /></label>
          <label>Date of birth <input name="dob" type="date" required max={new Date().toISOString().slice(0, 10)} /></label>
          <label>PIN code of present address <input name="pin" {...pinInput} /></label>
          <label className="tick wide">
            <input type="checkbox" checked={twoAddresses} onChange={(e) => setTwoAddresses(e.target.checked)} />
            Permanent address is different
          </label>
          {twoAddresses && <label>PIN code of permanent address <input name="permanentPin" {...pinInput} /></label>}
        </fieldset>
        <button disabled={busy}>Start application</button>
      </form>}

      <h2>Ready to file</h2>
      {register.length === 0 ? (
        <p className="quiet">Applications you approve appear here.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead><tr><th>Applicant</th><th>Certificate</th><th>Approved</th><th>Note</th></tr></thead>
            <tbody>
              {register.map((r) => (
                <tr key={r.sessionId}>
                  <td><a href={`#${r.sessionId}`}>{r.applicant}</a></td>
                  <td>{r.service === "DL-INCOME" ? "Income" : label(r.service)}</td>
                  <td>{when(r.approvedAt)}</td>
                  <td>{r.note ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
