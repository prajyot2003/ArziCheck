// Starts an application, one question at a time.
import { useState, type SubmitEvent } from "react";
import { api, when, type Session } from "./api";
import { Cover } from "./parts";

type Props = { busy: boolean; open: (request: Promise<Session>) => void };

const STEPS = ["service", "consent", "name", "dob", "pin", "home"] as const;
const today = () => new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD, in local time

const age = (dob: string) => {
  const years = Number(today().slice(0, 4)) - Number(dob.slice(0, 4));
  return today().slice(5) < dob.slice(5) ? years - 1 : years;
};

/** What to say about a PIN code once all six digits are in. Every Delhi PIN code starts with 110, as in agent/rules.py. */
function aboutPin(pin: string): [string, string] | null {
  if (!/^[1-9]\d{5}$/.test(pin)) return null;
  return pin.startsWith("110") ? ["good", `${pin} is a Delhi PIN code.`]
    : ["warn", `${pin} is outside Delhi. This certificate is only for Delhi residents, so check it before you go on.`];
}

export default function New({ busy, open }: Props) {
  const [at, setAt] = useState(0);
  const [back, setBack] = useState(false);
  const [agreed, setAgreed] = useState(false);
  const [name, setName] = useState("");
  const [dob, setDob] = useState("");
  const [pin, setPin] = useState("");
  const [same, setSame] = useState(true);
  const [permanentPin, setPermanentPin] = useState("");
  const step = STEPS[at];

  function next(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setBack(false);
    if (at < STEPS.length - 1) return setAt(at + 1);
    const applicant = { name, dob, pin, permanentPin: same ? null : permanentPin };
    open(api("POST", "/applications", { serviceHint: "DL-INCOME", applicant, consent: agreed }));
  }

  const note: [string, string] | null =
    step === "pin" ? aboutPin(pin)
    : step === "home" && !same ? aboutPin(permanentPin)
    : step === "dob" && dob && dob < today() ? (age(dob) < 18 ? ["warn", `Applicant is ${age(dob)}. ArziCheck doesn't check the extra rules for minors yet.`] : ["good", `Applicant is ${age(dob)} years old.`])
    : null;

  const pinInput = { required: true, inputMode: "numeric", pattern: "[1-9][0-9]{5}", maxLength: 6, title: "6-digit PIN code", autoComplete: "off", autoFocus: true, placeholder: "110001" } as const;

  return (
    <form className="new" onSubmit={next}>
      <div className="top">
        <a href="#" className="x" aria-label="Close and go back to applications">
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m3 3 10 10M13 3 3 13" /></svg>
        </a>
        <progress value={at + 1} max={STEPS.length} aria-label={`Question ${at + 1} of ${STEPS.length}`} />
      </div>

      <div className="ask">
        <div key={step} className={back ? "question back" : "question"}>
          {step === "service" && (
            <fieldset>
              <legend><h1>Which certificate?</h1></legend>
              <label className="choice"><input type="radio" name="service" defaultChecked autoFocus /><b>Income certificate</b> Delhi Revenue Department</label>
              <label className="choice"><input type="radio" name="service" disabled /><b>Domicile certificate</b> Not available yet</label>
            </fieldset>
          )}
          {step === "consent" && (
            <fieldset>
              <legend><h1>Read this to the customer</h1></legend>
              <blockquote lang="hi">
                आपके आवेदन की जाँच ArziCheck से होगी, ताकि ग़लती जमा करने से पहले पकड़ी जाए। इसके लिए आपका नाम, जन्मतिथि, PIN कोड और काग़ज़ों में लिखी बातें कुछ दिन रखी जाएँगी।
                फ़ोटो और PDF नहीं रखी जातीं और आधार नंबर छिपा दिया जाता है। बाकी लिखा हुआ भारत के बाहर की एक AI सेवा पढ़ती है।
                7 दिन तक कोई काम न हो, तो सब कुछ मिटा दिया जाता है। आवेदन जमा हो जाए, तो प्रमाणपत्र की तय तारीख़ के 7 दिन बाद मिटता है। आप कहें, तो तुरंत मिटा दिया जाएगा।
                सिर्फ़ आपका नाम और तारीख़ें दुकान के अपने रजिस्टर में रह सकती हैं। क्या आप सहमत हैं?
              </blockquote>
              <details>
                <summary>In English</summary>
                <p>Your application will be checked with ArziCheck, so that mistakes are found before it is filed. For this, your name, date of birth, PIN code and what your papers say are kept for a few days.
                  Photos and PDFs are not kept, and the Aadhaar number is hidden. The rest of the text is read by an AI service outside India.
                  If nothing happens for 7 days, everything is deleted. Once the application is filed, it is deleted 7 days after the certificate is due. If you ask, it is deleted at once.
                  Only your name and the dates may stay in the shop's own register. Do you agree?</p>
              </details>
              <label className="choice"><input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} required autoFocus /><b>The customer agrees</b> Without this, no papers can be added.</label>
            </fieldset>
          )}
          {step === "name" && (
            <label><h1>What is the applicant's full name?</h1>
              <span className="hint">Type it as it is on the form. Each paper's name is compared with it, letter by letter.</span>
              <input value={name} onChange={(e) => setName(e.target.value)} required pattern=".*\S.*" title="Full name" maxLength={100} autoComplete="off" autoFocus />
            </label>
          )}
          {step === "dob" && (
            <label><h1>When were they born?</h1>
              <span className="hint">The date of birth on the form.</span>
              <input type="date" value={dob} onChange={(e) => setDob(e.target.value)} required max={today()} autoFocus />
            </label>
          )}
          {step === "pin" && (
            <label><h1>What is the PIN code where they live now?</h1>
              <span className="hint">From the present address on the form.</span>
              <input {...pinInput} value={pin} onChange={(e) => setPin(e.target.value)} />
            </label>
          )}
          {step === "home" && (
            <fieldset>
              <legend><h1>Is the permanent address the same?</h1></legend>
              <label className="choice"><input type="radio" name="home" checked={same} onChange={() => setSame(true)} autoFocus /><b>Yes, the same address</b></label>
              <label className="choice"><input type="radio" name="home" checked={!same} onChange={() => setSame(false)} /><b>No, it is different</b></label>
              {!same && <label className="more">PIN code of the permanent address
                <input {...pinInput} value={permanentPin} onChange={(e) => setPermanentPin(e.target.value)} /></label>}
            </fieldset>
          )}
        </div>
        <Cover fields={[["Applicant", name], ["Certificate", at > 0 ? "Income" : ""], ["Born", dob && at > 2 ? when(dob, false) : ""],
          ["PIN code", permanentPin && !same ? `${pin}, ${permanentPin}` : pin]]} />
      </div>

      <div className={`foot ${note?.[0] ?? ""}`}>
        <p aria-live="polite">{note?.[1]}</p>
        <div className="buttons">
          {at > 0 && <button type="button" className="secondary" onClick={() => { setBack(true); setAt(at - 1); }}>Back</button>}
          <button disabled={busy}>{at < STEPS.length - 1 ? "Continue" : "Start application"}</button>
        </div>
      </div>
    </form>
  );
}
