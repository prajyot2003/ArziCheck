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

The expected answer for each bundle is in `evals/cases.json`: the verdict, the issue codes, a note, and `operator_checked`.

## Photos (`photos/`)

Pictures of some bundles, made by `tools/make_photos.py` to look like phone photos of printed pages, plus one that is too blurred to read. Real photos of printed specimens are still to be taken. The privacy scan reads these pictures too.

## Privacy rules

- Specimens only. Fictional names, `[SPECIMEN - NOT A REAL DOCUMENT]` on every document, and "Specimen ..." for every company, school and utility.
- Aadhaar, PAN and account numbers are masked (`XXXX XXXX 4821`). `tests/test_no_pii.py` fails if a 12-digit number, mobile number or PAN appears here.
- From the operator, collect text only: deficiency reasons, their checklist, timings. Never photos of a citizen's documents.

## Adding a case

1. Copy a bundle folder and change the names, dates and fields. Plant one or two errors from the operator's real deficiency reasons, or none for a clean case.
2. Add its line to `evals/cases.json`.
3. Ask the operator to check the label, then set `operator_checked` to `true`.

There are 20 bundles so far. The target is 50 or more.
