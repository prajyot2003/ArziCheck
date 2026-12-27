// Small pieces that more than one screen draws.
import type { ReactNode } from "react";
import { daysTo, when, type Row } from "./api";

/** The word "arzi" (application) in Devanagari, drawn as an outline so that no Hindi font has to load. */
export function Wordmark() {
  return (
    <svg className="wordmark" viewBox="50 -1801 3746 2173" role="img" aria-label="Arzi">
      <path d="M1671 -1033 1653 -1287H1009L1027 -1033ZM1161 0H1506V-1124H1161ZM50 -363 67 -79Q150 -41 253 -23Q356 -5 468 -5Q711 -5 824 -84Q938 -164 938 -298V-306Q938 -370 912 -420Q887 -470 820 -510Q752 -550 626 -585L621 -712Q732 -717 798 -750Q864 -782 892 -836Q921 -890 921 -963V-978Q921 -1079 874 -1152Q827 -1225 727 -1265Q627 -1305 468 -1305Q359 -1305 268 -1289Q178 -1273 106 -1243L87 -962Q159 -993 239 -1011Q319 -1029 406 -1029Q505 -1029 544 -1002Q584 -974 584 -918V-912Q584 -875 566 -851Q547 -827 499 -814Q451 -801 362 -796L215 -790V-529L378 -523Q460 -519 508 -506Q557 -492 578 -466Q600 -441 600 -404V-397Q600 -357 581 -332Q562 -306 518 -294Q473 -281 396 -281Q303 -281 214 -304Q124 -326 50 -363ZM608 -735V-560L756 -528L765 -551Q806 -532 844 -518Q883 -505 928 -498Q972 -490 1030 -490H1280V-760H1027Q976 -760 932 -756Q889 -752 850 -745Q811 -738 773 -729L770 -744ZM2965 -1119H2621V0H2965ZM2573 -1033H3130L3113 -1287H2556ZM3030 -1033 3013 -1287H1571L1589 -1033ZM2731 -870H1799V-610L2173 -609L2471 -600H2731ZM2288 -680H1799V-610L1947 -602Q2007 -599 2041 -584Q2075 -568 2088 -538Q2102 -509 2102 -464V-453Q2102 -385 2066 -352Q2031 -318 1955 -318Q1884 -318 1814 -340Q1745 -363 1680 -403L1693 -119Q1759 -80 1846 -58Q1934 -37 2042 -37Q2252 -37 2354 -118Q2456 -198 2456 -350V-365Q2456 -454 2416 -512Q2375 -569 2288 -596ZM2035 372Q2123 372 2168 327Q2213 282 2213 204Q2213 203 2213 201Q2213 199 2213 197Q2213 120 2168 74Q2124 28 2035 28Q1947 28 1902 74Q1857 119 1857 197Q1857 198 1857 200Q1857 203 1857 204Q1857 282 1902 327Q1947 372 2035 372ZM3540 0V-1119H3196V0ZM3705 -1033 3687 -1287H3031L3048 -1033ZM3531 -1386Q3531 -1466 3562 -1500Q3594 -1533 3679 -1533Q3704 -1533 3734 -1530Q3764 -1526 3796 -1520Q3794 -1528 3790 -1566Q3785 -1603 3779 -1649Q3773 -1695 3768 -1732Q3764 -1769 3763 -1777Q3730 -1789 3693 -1795Q3656 -1801 3615 -1801Q3509 -1801 3458 -1756Q3408 -1712 3408 -1628Q3408 -1618 3408 -1608Q3408 -1597 3410 -1581Q3406 -1581 3398 -1580Q3390 -1579 3386 -1578Q3386 -1574 3388 -1542Q3390 -1509 3393 -1464Q3396 -1418 3399 -1372Q3402 -1325 3404 -1292Q3407 -1259 3407 -1253Q3407 -1253 3426 -1253Q3445 -1253 3469 -1253Q3493 -1253 3512 -1253Q3530 -1253 3531 -1253Q3531 -1256 3531 -1276Q3531 -1295 3531 -1320Q3531 -1345 3531 -1364Q3531 -1383 3531 -1386ZM3037 -1799Q2828 -1799 2726 -1712Q2625 -1624 2625 -1482Q2625 -1452 2628 -1427Q2632 -1402 2641 -1370L2956 -1337Q2956 -1343 2956 -1354Q2956 -1366 2956 -1377Q2956 -1388 2956 -1393Q2956 -1465 2985 -1496Q3014 -1526 3077 -1526Q3136 -1526 3166 -1494Q3196 -1461 3196 -1375V-1253H3479V-1373L3406 -1538Q3385 -1663 3300 -1731Q3214 -1799 3037 -1799Z" />
    </svg>
  );
}

type CoverProps = { fields: [string, string][]; tied?: boolean; stamp?: "still" | "lands"; words?: string; children?: ReactNode };

/** The file cover. Red tape holds it shut until a person approves the application and stamps it. */
export function Cover({ fields, tied = false, stamp, words = "Ready to file", children }: CoverProps) {
  return (
    <div className="cover">
      <div className="card">
        <Wordmark />
        <dl>
          {fields.map(([name, value]) => (
            <div key={name}><dt>{name}</dt><dd key={value}>{value}</dd></div>
          ))}
        </dl>
        {stamp && <span key={words} className={`stamp ${stamp}`}>{words}</span>}
        <div className={tied ? "tape" : "tape off"} aria-hidden="true">
          <i /><i />
          <svg viewBox="-60 -30 120 120">
            <path d="M-2 4 L-22 78 L-10 82 L6 8 Z M2 4 L16 66 L28 61 L10 4 Z" className="tail" />
            <path d="M0 0 C-14 -26 -52 -24 -54 -4 C-55 14 -18 14 0 4 Z M0 0 C14 -26 50 -24 52 -4 C53 14 18 14 0 4 Z" />
            <path d="M-8 -3 C-20 -14 -42 -14 -44 -4 C-44 4 -20 6 -8 3 Z M8 -3 C20 -14 40 -14 42 -4 C42 4 20 6 8 3 Z" className="inside" />
            <rect x="-9" y="-9" width="18" height="17" rx="5" />
          </svg>
        </div>
        {children}
      </div>
    </div>
  );
}

export type Column = "papers" | "fix" | "decide" | "ready" | "filed" | "closed";
export const COLUMNS: Record<Column, string> = {
  papers: "Collecting papers", fix: "Fix papers", decide: "Your decision", ready: "Ready to file", filed: "Filed", closed: "Not going ahead",
};

/** Where an application stands: its column on the board, and the words for exactly this one. */
export function stageOf(r: Row): { column: Column; text: string; mark: string } {
  if (r.entry?.status === "filed") {
    const due = when(r.entry.dueOn!, false);
    return daysTo(r.entry.dueOn!) < 0 ? { column: "filed", text: `Was due ${due}`, mark: "hand" } : { column: "filed", text: `Due ${due}`, mark: "done" };
  }
  if (r.approval === "approved") return { column: "ready", text: "Ready to file", mark: "done" };
  if (r.approval === "rejected") return { column: "closed", text: "Not approved", mark: "closed" };
  if (r.approval === "pending") {
    return r.verdict === "NEEDS_HUMAN" ? { column: "decide", text: "Check by hand", mark: "hand" } : { column: "decide", text: "Your decision", mark: "decide" };
  }
  if (r.verdict === "BLOCKED") return { column: "closed", text: "Can't apply in Delhi", mark: "closed" };
  if (r.verdict) {
    const n = (r.summary?.issue ?? 0) + (r.summary?.missing ?? 0);
    return { column: "fix", text: `${n} to fix`, mark: "fix" };
  }
  if (r.state === "CHECKING") return { column: "papers", text: "Checking", mark: "busy" };
  if (r.state === "FAILED") return { column: "papers", text: "Check stopped", mark: "fix" };
  return { column: "papers", text: r.documents ? "Ready to check" : "Needs papers", mark: "open" };
}

/** A small round mark, one shape per stage, so the stage doesn't depend on colour alone. */
export function Mark({ kind }: { kind: string }) {
  return (
    <svg className={`mark ${kind}`} viewBox="0 0 16 16" aria-hidden="true">
      <circle cx="8" cy="8" r="6.5" />
      {kind === "done" && <path d="M5 8.2 7.2 10.4 11 6" />}
      {kind === "fix" && <path d="M8 4.6v4M8 11v.3" />}
      {kind === "hand" && <path className="fill" d="M8 4.2a3.8 3.8 0 0 1 0 7.6Z" />}
      {kind === "decide" && <circle className="fill" cx="8" cy="8" r="3" />}
      {kind === "closed" && <path d="m5.8 5.8 4.4 4.4m0-4.4-4.4 4.4" />}
    </svg>
  );
}
