// What a visitor sees before signing in.
import { useState } from "react";
import tied from "./img/file-tied.webp";
import untied from "./img/file-stamped.webp";
import { Cover, Mark, Wordmark } from "./parts";
import SignIn, { type SignInProps } from "./SignIn";

const DEPARTMENT = "https://revenue.delhi.gov.in/revenue/income-certificate";
const DISTRICT = "https://dmnorthwest.delhi.gov.in/service/income-certificate/";

const REQUIREMENTS = [
  ["Identity proof", "Aadhaar, PAN, voter ID, passport, driving licence or ration card"],
  ["Present address proof", "A household bill, bank passbook, registered rent agreement or government ID"],
  ["Permanent address proof", "The same kinds of paper as the present address"],
  ["Income proof", "A salary slip, or another paper that shows the family's income"],
  ["Expenditure proof", "An electricity bill, children's school fees or rent receipts"],
  ["Self-declaration", "The prescribed form, signed by the applicant"],
];

export default function Landing(props: SignInProps) {
  return (
    <div className="landing">
      <section className="hero">
        <div>
          <p className="brand"><Wordmark /> ArziCheck</p>
          <h1>File it once.</h1>
          <p className="lead">ArziCheck reads the papers for a Delhi income certificate and shows what to fix before you file them on e-District.</p>
          <SignIn {...props} />
        </div>
        <img src={tied} width="1440" height="1440" fetchPriority="high" alt="A buff file cover marked अर्ज़ी, tied shut with red tape, beside a wooden rubber stamp." />
      </section>
      <TryIt />
      <Story />
      <section className="rules">
        <h2>Six requirements, from two official pages</h2>
        <div>
          <dl>
            {REQUIREMENTS.map(([name, papers]) => <div key={name}><dt>{name}</dt><dd>{papers}</dd></div>)}
          </dl>
          <p className="quiet">
            Written from the pages of the <a href={DEPARTMENT} target="_blank" rel="noreferrer">Revenue Department</a> and
            the <a href={DISTRICT} target="_blank" rel="noreferrer">North West district</a>. Domicile certificates are not available yet.
          </p>
        </div>
      </section>
      <section className="close">
        <img src={untied} width="1440" height="1440" loading="lazy" alt="The same file with the tape untied and a green stamp that says Ready to file." />
        <div>
          <h2>You approve it. You file it.</h2>
          <p className="lead">ArziCheck finds the problems. A person decides when the file is ready, and files it on e-District.</p>
          <SignIn {...props} />
        </div>
      </section>
      <footer>
        <p>ArziCheck is not a government service. <a href="/privacy.html">Privacy</a></p>
        <p>An application is deleted 7 days after its last change or, once it is filed, 7 days after the certificate is due.</p>
      </footer>
    </div>
  );
}

const PROBLEMS = [
  { found: "The self-declaration is not signed.", fix: "Get it signed", fixed: "Signed by the applicant." },
  { found: "It declares Rs 2,40,000 a year. The salary slip comes to Rs 2,64,000.", fix: "Correct the amount", fixed: "Declares Rs 2,64,000 a year, the same as the salary slip." },
];
const LEFT = ["Nothing left to fix.", "One thing left to fix.", "Two things are wrong with this file."];

/** A specimen file to put right by hand. It runs in the page and calls nothing. */
function TryIt() {
  const [fixed, setFixed] = useState([false, false]);
  const [approved, setApproved] = useState(false);
  const left = fixed.filter((f) => !f).length;
  return (
    <section className="tryit">
      <div>
        <h2 aria-live="polite">{approved ? "Ready to file." : LEFT[left]}</h2>
        <ul className="findings">
          {PROBLEMS.map((p, n) => (
            <li key={p.fix} className={fixed[n] ? "ok" : "issue"}>
              <Mark kind={fixed[n] ? "done" : "fix"} />
              <p key={String(fixed[n])}>{fixed[n] ? p.fixed : p.found}</p>
              {!fixed[n] && <button className="secondary" onClick={() => setFixed(fixed.map((f, i) => f || i === n))}>{p.fix}</button>}
            </li>
          ))}
        </ul>
        <div className="buttons">
          {!approved && <button disabled={left > 0} onClick={() => setApproved(true)}>Approve</button>}
          {left < 2 && <button className="link" onClick={() => { setFixed([false, false]); setApproved(false); }}>Start over</button>}
        </div>
        <p className="quiet">A made-up person and made-up papers.</p>
      </div>
      <Cover tied={!approved} stamp={approved ? "lands" : undefined}
        fields={[["Applicant", "Deepak Chauhan"], ["Certificate", "Income"], ["PIN code", "110059"]]} />
    </section>
  );
}

/** How a photo is handled. The scroll position plays it (style.css); where a browser can't do that, the last frame shows. */
function Story() {
  return (
    <section className="story">
      <div className="pin">
        <div className="scene" aria-hidden="true">
          <div className="sheet-photo">
            <i className="shot" /><i className="scan" />
            <b>Specimen ID</b>
            <p>Name <span>Deepak Chauhan</span></p>
            <p>Date of birth <span>30/07/1990</span></p>
            <p>Address <span>Uttam Nagar, Delhi - 110059</span></p>
            <p>Number <span className="number"><i>0000</i> <i>0000</i> 5093</span></p>
          </div>
          <ul>
            {[["Name", "Deepak Chauhan"], ["Date of birth", "30 Jul 1990"], ["PIN code", "110059"]].map(([name, value]) => (
              <li key={name}><Mark kind="done" /><span>{name}</span><b>{value}</b></li>
            ))}
          </ul>
        </div>
        <ol>
          <li><h2>The text is read. The photo is dropped.</h2><p>ArziCheck keeps no copy of a photo and never sends one to the AI model.</p></li>
          <li><h2>Long numbers are covered.</h2><p>Aadhaar and other long numbers are hidden before the text is saved or sent.</p></li>
          <li><h2>Plain rules decide, not the AI.</h2><p>The model only picks out names, dates and amounts. Fixed checks compare them with the form, and what can't be read goes to a person.</p></li>
        </ol>
      </div>
    </section>
  );
}
