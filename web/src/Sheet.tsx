// The operator's register in Google Sheets: connect it, open it, and try again when something could not be written.
import { useEffect, useState } from "react";
import { api, type ApiError, type SheetStatus } from "./api";
import { Mark } from "./parts";

export default function Sheet() {
  const [sheet, setSheet] = useState<SheetStatus | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  function load(request: Promise<SheetStatus>) {
    setBusy(true);
    setError("");
    request.then(setSheet, (e: ApiError) => setError(e.message)).finally(() => setBusy(false));
  }
  useEffect(() => {
    load(api("GET", "/sheet"));
    const back = new URLSearchParams(window.location.search).get("sheet"); // set by web/auth.js on the way back from Google
    if (back) window.history.replaceState(null, "", window.location.pathname + window.location.hash);
    if (back === "failed") setError("Google Sheets was not connected. Try again, and allow ArziCheck to use its own file.");
  }, []);

  if (!sheet?.available) return null; // this server has no Google keys
  return (
    <section className="sheet-link">
      <h2>{sheet.connected ? "Your Google Sheet" : "Keep a register in Google Sheets"}</h2>
      {!sheet.connected ? (
        <>
          <p>ArziCheck adds each application you approve, with its filing and due dates. It can't see your other files.</p>
          <a href="/api/auth/sheet">Connect Google Sheets</a>
        </>
      ) : (
        <>
          {sheet.expired ? <p className="stage"><Mark kind="fix" />Google no longer lets ArziCheck write to it</p>
            : sheet.waiting > 0 ? <p className="stage"><Mark kind="hand" />{sheet.waiting === 1 ? "1 application isn't" : `${sheet.waiting} applications aren't`} in it yet</p>
            : <p className="stage"><Mark kind="done" />Up to date</p>}
          <p className="buttons">
            {sheet.expired && <a href="/api/auth/sheet">Connect it again</a>}
            {!sheet.expired && sheet.waiting > 0 && <button className="link" disabled={busy} onClick={() => load(api("POST", "/sheet/sync"))}>{busy ? "Trying..." : "Try again"}</button>}
            {sheet.url && <a href={sheet.url} target="_blank" rel="noreferrer">Open the sheet</a>}
            <button className="link" popoverTarget="disconnect">Disconnect</button>
          </p>
          <div id="disconnect" className="picker" popover="auto">
            <p>ArziCheck will stop adding to this sheet. The sheet stays in your Google Drive.</p>
            <button disabled={busy} popoverTarget="disconnect" onClick={() => load(api("DELETE", "/sheet"))}>Disconnect</button>
          </div>
        </>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
