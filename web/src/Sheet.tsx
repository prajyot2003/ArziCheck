// The operator's register in Google Sheets: connect it, open it, and try again when something could not be written.
import { useEffect, useState } from "react";
import { api, type ApiError, type SheetStatus } from "./api";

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
      <h2>Your register in Google Sheets</h2>
      {!sheet.connected ? (
        <>
          <p>ArziCheck can make a sheet in your Google Drive and add each application you approve, with its filing and due dates. It can't see your other files.</p>
          <a className="button" href="/api/auth/sheet">Connect Google Sheets</a>
        </>
      ) : (
        <>
          {sheet.expired ? (
            <p className="error">Google no longer lets ArziCheck write to your sheet. <a href="/api/auth/sheet">Connect it again</a></p>
          ) : sheet.waiting > 0 && (
            <p>{sheet.waiting} not in the sheet yet. <button className="link" disabled={busy} onClick={() => load(api("POST", "/sheet/sync"))}>Try again</button></p>
          )}
          <p className="buttons">
            {sheet.url && <a className="button secondary" href={sheet.url} target="_blank" rel="noreferrer">Open the sheet</a>}
            <button className="link" disabled={busy} onClick={() => load(api("DELETE", "/sheet"))}>Disconnect</button>
          </p>
        </>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
