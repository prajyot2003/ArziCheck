# Data

## Rule cards (`rules/`)

One YAML file per service. Every requirement notes its source:

- **dept**: Revenue Department, [Income Certificate](https://revenue.delhi.gov.in/revenue/income-certificate) and [Domicile Certificate](https://revenue.delhi.gov.in/revenue/domicile-certificate)
- **district**: North West district guidelines, [Income](https://dmnorthwest.delhi.gov.in/service/income-certificate/) and [Domicile](https://dmnorthwest.delhi.gov.in/service/residence-certificate/)

All four pages were read on 17 Dec 2026.

Still to do:

- Save each page as a dated PDF snapshot in `rules/sources/`. Government portals often block scripts, so do it by hand.
- Add the time limit, designated officer and appellate authority from the December 2026 notification under the Delhi Time Bound Services Act and Rules.
- Review both cards with the operator and add anything their SDM office does that no page states under `local_practice`.

`operator_settings.yaml` holds what the operator's SDM office accepts. The two official sources disagree on attestation (Gazetted Officer vs self-attested), so the operator's answer decides.

## Bundles (`bundles/`)

A bundle is one application:

- `form.json`: the service, an `as_of` date and what the operator typed in the form: the applicant's name, date of birth and, for income certificates, the PIN code of the present address (plus `permanent_pin` if it differs). Every date check runs against `as_of`, so scores don't drift as real days pass.
- One `.txt` per document: the text as it would come off a scan. File names are for people only; the checker never sees them.

The expected answer for each bundle is in `evals/cases.json`: the verdict, the issue codes, a note, and `operator_checked`. The label is what a careful person should conclude, even where the checker can't get there yet. Those cases also have a `known_gap` that says why, and they count as misses in the score.

There are 60 bundles with 251 documents: 55 for the income certificate and 5 for domicile. 15 are clean and 45 have a problem, 6 of them two. Problems lean towards what brings applications back most often: address mismatch, wrong income details and missing documents.

| Issue in the label | Bundles |
|---|---|
| SELF_DECLARATION_INCOMPLETE (wrong or blank income, or unsigned) | 12 |
| DOC_MISSING | 9 |
| ADDRESS_MISMATCH | 9 |
| NAME_MISMATCH, EXPIRED, UNREADABLE | 3 each |
| DOB_MISMATCH, OUTSIDE_DELHI, WRONG_DOC_TYPE, ATTESTATION_MISSING, FAMILY_NOT_CONFIRMED | 2 each |
| RESIDENCE_UNDER_3_YEARS, EDUCATION_ONLY_RESIDENCE | 1 each |

What makes them messy: several layouts per document, Hindi and English mixed, Hindi digits, broken letters and `[unreadable]` or `[smudged]` parts, a second PIN code from a landlord, employer or bank branch, year-to-date columns next to monthly pay, bill due dates that look like expiry dates, and planted instructions to the software (b009, b057).

No operator has checked these labels yet.

## Photos (`photos/`)

Pictures of some bundles, made by `tools/make_photos.py` to look like phone photos of printed pages, plus one that is too blurred to read. Real photos of printed specimens are still to be taken. The privacy scan reads these pictures too.

## Privacy rules

- Specimens only. Fictional names, `[SPECIMEN - NOT A REAL DOCUMENT]` on every document, and "Specimen ..." for every company, school and utility.
- Aadhaar, PAN and account numbers are masked (`XXXX XXXX 4821`). `tests/test_no_pii.py` fails if a 12-digit number, mobile number or PAN appears here.
- From the operator, collect text only: deficiency reasons, their checklist, timings. Never photos of a citizen's documents.

## Adding a case

1. Copy a bundle folder and change the names, dates and fields. Plant one or two errors from the operator's real deficiency reasons, or none for a clean case.
2. Add its line to `evals/cases.json`. Run `python -m pytest tests/test_cases.py`, which checks the label against the rules without calling the LLM. A new document layout may need a pattern in `tests/specimen_reader.py`.
3. Ask the operator to check the label, then set `operator_checked` to `true`.

## Scoring them

`python -m evals.run v1` makes one LLM request per document, so 251 for a full run. On a free tier of 100 requests a day that takes three days: when the limit is reached the run stops without a score, and the same command carries on the next day. See the top of `evals/run.py`.
