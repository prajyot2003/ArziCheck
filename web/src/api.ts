// The JSON contract with the server, and the one function that calls it.

export type Status = "ok" | "issue" | "missing" | "unsure";
export type Verdict = "READY" | "FIX_NEEDED" | "BLOCKED" | "NEEDS_HUMAN";

export type Item = { requirementId: string; status: Status; evidence: string; issueCode?: string; fix?: string };

export type CheckResult = {
  asOf: string;
  verdict: Verdict;
  items: Item[];
  summary: Record<Status, number>;
  office: { applyAt: string; timeLimitDays: number; timeLimitSource: string };
  sources: string[];
};

export type Approval = {
  approvalId: string;
  kind: "register_entry" | "mark_filed"; // ready to file, or filed on the portal
  payload: { filedOn?: string; dueOn?: string };
  status: "pending" | "approved" | "rejected";
  noteRequired: boolean;
  note: string | null;
  decidedAt: string | null;
};

/** The approved application's line in the register. */
export type Entry = {
  status: "ready_to_file" | "filed"; approvedAt: string; note: string | null; filedOn: string | null; dueOn: string | null;
  sheet: "waiting" | "saving" | "saved"; // whether the operator's Google Sheet has it
};

export type Message = { role: "operator" | "agent"; text: string; at: string; verdict?: Verdict | null; failed?: boolean; sources?: Source[] };

/** An official page that an answer comes from. */
export type Source = { title: string; site: string; url: string; read_on: string; updated: string | null };

export type SheetStatus = { available: boolean; connected: boolean; expired: boolean; url: string | null; waiting: number };

export type ApiError = { code: string; message: string; retryable: boolean; requestId?: string | null };

export type Session = {
  sessionId: string;
  state: "AWAITING_DOCS" | "CHECKING" | "RESULT_READY" | "AWAITING_APPROVAL" | "SUBMITTED" | "FAILED";
  service: { id: string; name: string; requirements: { id: string; anyOf: string[] }[] };
  applicant: { name: string; dob: string; pin: string; permanentPin: string | null };
  documents: { documentId: string; file: string; kind: string | null; status: "uploaded" | "read" | "unreadable"; problem: string | null; numberHidden: boolean }[];
  progress: { step: string; done: number; total: number } | null;
  approvals: Approval[];
  result: CheckResult | null;
  error: ApiError | null;
  entry: Entry | null;
  messages: Message[];
  thinking: boolean; // the assistant is working on an answer
  consentAt: string | null; // when the customer agreed. Null on a specimen, which takes no other papers
  deleteOn: string; // the day the server deletes it
};

/** Who is signed in, and which ways to sign in this server offers. */
export type Me = {
  user: { id: string; name: string; role: "demo" | "operator" | "admin" } | null;
  signIn: { google: boolean; local: boolean };
};

export type Sample = { id: string; title: string; about: string };

export type Usage = {
  calls: number; checks: number; questions: number; errors: Record<string, number>;
  callMs: { p50: number | null; p95: number | null };
  checkMs: { p50: number | null; p95: number | null };
  totalCostUsd: number; costPerCheckUsd: number | null;
  tools: { tool: string; outcome: string; count: number }[];
  recent: { at: string; purpose: string; model: string; ms: number; input_tokens: number | null; output_tokens: number | null; cost_usd: number | null; error: string | null }[];
};

/** One line of the applications list. */
export type Row = {
  sessionId: string; applicant: string; pin: string; service: string; state: Session["state"]; documents: number;
  verdict: Verdict | null; summary: Record<Status, number> | null; approval: Approval["status"] | null; note: string | null; entry: Entry | null; updatedAt: string;
};

/** Calls the server. Throws an ApiError when it refuses or can't be reached. */
export async function api<T>(method: string, path: string, body?: object): Promise<T> {
  const form = body instanceof FormData;
  let data;
  let ok = false;
  try {
    const reply = await fetch(`/api${path}`, {
      method,
      headers: body && !form ? { "content-type": "application/json" } : undefined, // the browser sets it for files
      body: form ? body : body && JSON.stringify(body),
    });
    ok = reply.ok;
    data = await reply.json();
  } catch {
    throw { code: "OFFLINE", message: "Can't reach ArziCheck. Check that it is running.", retryable: true } satisfies ApiError;
  }
  if (!ok) throw data.error;
  return data;
}

/** "electricity_bill" -> "Electricity bill" */
export function label(id: string) {
  if (id === "pan") return "PAN";
  if (id === "voter_id") return "Voter ID";
  const words = id.replaceAll("_", " ");
  return words[0].toUpperCase() + words.slice(1);
}

export function when(iso: string, time = true) {
  return new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", ...(time && { timeStyle: "short" }) });
}

/** Dates without a time are YYYY-MM-DD, counted in India like the server does. */
export const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
export const daysTo = (day: string, from = today()) => (Date.parse(day) - Date.parse(from)) / 86_400_000;
