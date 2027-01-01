import { useEffect, useState } from "react";
import { api, type Sample, type Session } from "./api";

type Props = { busy: boolean; open: (request: Promise<Session>) => void };

export default function Samples({ busy, open }: Props) {
  const [samples, setSamples] = useState<Sample[]>([]);
  const [opening, setOpening] = useState("");

  useEffect(() => {
    api<Sample[]>("GET", "/samples").then(setSamples, () => {}); // the rest of the page still works without the list
  }, []);

  if (samples.length === 0) return null;
  return (
    <section className="samples">
      <h2>Practise on a specimen</h2>
      <p className="quiet">Made-up people and papers.</p>
      <ul>
        {samples.map((s) => {
          const waiting = busy && opening === s.id;
          return (
            <li key={s.id}>
              <button disabled={busy} aria-busy={waiting}
                onClick={() => { setOpening(s.id); open(api("POST", `/samples/${s.id}`)); }}>
                <b>{s.title}</b> <span aria-live="polite">{waiting ? "Opening. The first time, its photos are being read. Please wait." : s.about}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
