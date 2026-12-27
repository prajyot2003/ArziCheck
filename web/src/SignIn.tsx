import { api, type Me } from "./api";

type Props = { me: Me; busy: boolean; signIn: (request: Promise<Me>) => void };

const PROBLEMS: Record<string, string> = {
  denied: "That Google account is not on the list for this shop. Ask the person who runs ArziCheck to add it.",
  failed: "Google sign-in did not finish. Try again.",
};

export default function SignIn({ me, busy, signIn }: Props) {
  const problem = PROBLEMS[new URLSearchParams(window.location.search).get("signin") ?? ""]; // set by web/auth.js
  return (
    <section className="sheet">
      <h1>Check an application before you file it</h1>
      <p>ArziCheck reads the documents for a Delhi income certificate and shows what to fix first.</p>
      {problem && <p className="error" role="alert">{problem}</p>}
      <div className="buttons">
        {me.signIn.google && <a className="button" href="/api/auth/google">Sign in with Google</a>}
        {me.signIn.local && <button disabled={busy} onClick={() => signIn(api("POST", "/auth/local"))}>Use on this computer</button>}
        <button className="secondary" disabled={busy} onClick={() => signIn(api("POST", "/auth/demo"))}>Try the demo</button>
      </div>
      <p className="quiet">The demo needs no account. It works with made-up specimen documents only.</p>
    </section>
  );
}
