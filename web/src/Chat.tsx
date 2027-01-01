// The chat bar at the foot of a page: it opens into a conversation. Ask.tsx and Guide.tsx say what is in it.
import { useEffect, useRef, useState, type ReactNode, type SubmitEvent } from "react";

type Props = {
  title: string; placeholder: string; className?: string;
  open: boolean; setOpen: (open: boolean) => void;
  busy: boolean;
  send: (question: string) => Promise<boolean>; // says whether the question was taken
  tries: [label: string, question: string][];   // questions to press instead of typing
  note: string;
  children: ReactNode; // the conversation, as list items
};

export default function Chat({ title, placeholder, className = "", open, setOpen, busy, send, tries, note, children }: Props) {
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);

  async function ask(question: string) {
    if (busy || !question.trim()) return; // Enter gets here even when the button is off
    setOpen(true);
    box.current!.focus(); // a suggestion disappears once it is chosen
    if (await send(question)) setText("");
  }

  // The key A starts a question.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key !== "a" || e.ctrlKey || e.metaKey || e.altKey || (e.target as HTMLElement).matches("input, textarea")) return;
      e.preventDefault();
      box.current!.focus();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <section className={`chat ${className} ${open ? "open" : ""}`} aria-label={title}
      onKeyDown={(e) => { if (e.key === "Escape" && open) { e.stopPropagation(); setOpen(false); box.current!.blur(); } }}>
      <div className="talk" inert={!open}>
        <div>
          <div className="talk-top">
            <h2>{title}</h2>
            <button className="x" aria-label="Close" onClick={() => setOpen(false)}>
              <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 4 8 8M12 4l-8 8" /></svg>
            </button>
          </div>
          <div className="log" tabIndex={0} role="group" aria-label="Conversation">
            <ol aria-live="polite">{children}</ol>
          </div>
          {tries.length > 0 && (
            <div className="tries">
              {tries.map(([label, question]) => <button key={question} className="secondary" disabled={busy} onClick={() => ask(question)}>{label}</button>)}
            </div>
          )}
        </div>
      </div>
      <form onSubmit={(e: SubmitEvent<HTMLFormElement>) => { e.preventDefault(); ask(text); }}>
        <textarea ref={box} rows={1} maxLength={1000} value={text} placeholder={placeholder} aria-label="Your question"
          onFocus={() => setOpen(true)} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); ask(text); } }} />
        {!open && <kbd>A</kbd>}
        <button className="go" aria-label="Ask" disabled={busy || !text.trim()}>
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" /></svg>
        </button>
      </form>
      {open && <p className="quiet">{note}</p>}
    </section>
  );
}
