# Control notes of the business reviews

One file per review: `wbr-<YYYY-MM-DD>.md` for a weekly review, `mbr-<YYYY-MM>.md` for a monthly one, named after `reports/<id>.md` on `main` (docs/CONTRACTS.md section 27.3).

The `report-note` job of the `control-check` workflow writes each note from the verdict of measurement_integrity_auditor: which number lines of the review were verified against the file they name, which could not be, and where the file holds another number. A note for a later head of the same pull request replaces the earlier one.

No session writes here. Doer sessions cannot write this branch, and the model of a control job never writes it either: a job with no model does.
