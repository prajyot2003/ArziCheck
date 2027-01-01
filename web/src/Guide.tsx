// Questions about certificates in general, answered from the official pages (agent/official.py), with links to them.
import { useState } from "react";
import { api, when, type Message } from "./api";
import Chat from "./Chat";
import { Mark } from "./parts";

const TRIES = ["What does an income certificate need?", "Domicile certificate kitne din mein banta hai?", "फोटो का साइज़ क्या होना चाहिए?"];

/** The server saves none of this conversation. App.tsx holds it until the page is closed or the person signs out. */
type Props = { messages: Message[]; setMessages: (change: (messages: Message[]) => Message[]) => void };

export default function Guide({ messages, setMessages }: Props) {
  const [open, setOpen] = useState(false);
  const last = messages.at(-1);
  const waiting = last?.role === "operator";
  const asked = messages.filter((m) => m.role === "operator").map((m) => m.text);

  async function send(text: string) {
    const before = last?.failed && asked.at(-1) === text ? messages.slice(0, -2) : messages; // "Ask again" replaces what failed
    const earlier = before.filter((m) => !m.failed).slice(-4).map((m) => ({ role: m.role, text: m.text.slice(0, 4000) }));
    const at = new Date().toISOString();
    setMessages(() => [...before, { role: "operator", text, at }]);
    api<Message>("POST", "/ask", { text, earlier })
      .catch((e): Message => ({ role: "agent", text: e.message, at, failed: true }))
      .then((answer) => setMessages((now) => [...now, answer]));
    return true;
  }

  return (
    <Chat title="Ask about Delhi certificates" placeholder="Ask about certificates" className="guide" open={open} setOpen={setOpen} busy={waiting} send={send}
      tries={last?.failed ? [["Ask again", asked.at(-1)!]] : messages.length ? [] : TRIES.map((q) => [q, q])}
      note="An AI model writes these answers from notes on the official pages and can be wrong. Open the link to check.">
      {messages.length === 0 && <li className="quiet">What a certificate needs, its fee and its time limit, from e-District and the Revenue Department. In English, Hindi or Hinglish.</li>}
      {messages.map((m, n) => (
        <li key={n} className={m.failed ? "failed" : m.role}>
          <p>{m.text}</p>
          {Boolean(m.sources?.length) && (
            <ul className="from" aria-label="Where this comes from">
              {m.sources!.map((s) => (
                <li key={s.url + s.title}>
                  <a href={s.url} target="_blank" rel="noreferrer">{s.site}: {s.title}</a>
                  <span>Read on {when(s.read_on, false)}{s.updated && `. The page is from ${s.updated}`}</span>
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
      {waiting && <li className="stage"><Mark kind="busy" />Looking in the official pages...</li>}
    </Chat>
  );
}
