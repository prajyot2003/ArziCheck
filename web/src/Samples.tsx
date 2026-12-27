import { useEffect, useState } from "react";
import { api, type Sample, type Session } from "./api";

type Props = { busy: boolean; open: (request: Promise<Session>) => void };

export default function Samples({ busy, open }: Props) {
  const [samples, setSamples] = useState<Sample[]>([]);

  useEffect(() => {
    api<Sample[]>("GET", "/samples").then(setSamples, () => {}); // the rest of the page still works without the list
  }, []);

  return (
    <section className="sheet samples">
      <h2>Try a specimen application</h2>
      <p className="quiet">Made-up people and documents. Opening one takes a few seconds while its photos are read.</p>
      <ul className="documents">
        {samples.map((s) => (
          <li key={s.id}>
            <span><b>{s.title}</b> {s.about}</span>
            <button className="secondary" disabled={busy} aria-label={`Open: ${s.title}`} onClick={() => open(api("POST", `/samples/${s.id}`))}>Open</button>
          </li>
        ))}
      </ul>
    </section>
  );
}
