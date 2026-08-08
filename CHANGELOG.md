# Changelog

All notable changes to H.Y.G.E.I.A. are documented here.

## [0.1.0] — 2026-08-02

Initial release. A personal health agent that ingests wearable, phone, lab and
image data into a local vault, explains what changed, and turns that into
concrete actions — including what to buy.

### Added

- **Vault** — SQLite store for canonical `Observation` rows plus meals, sleep,
  workouts, lab panels, medications and symptoms; a unified `Timeline` view.
- **Ingest** — Apple Health `export.xml`, Google Fit / Health Connect JSON,
  FHIR R4 bundles, CGM exports (Dexcom / Libre / Nightscout) and a generic CSV
  importer, all normalising to canonical metric names and SI-ish units.
- **Analysis** — rolling baselines, trend detection with Theil–Sen slopes,
  robust anomaly flagging (MAD z-scores), lagged correlation between metrics,
  and population reference ranges for vitals and common lab analytes.
- **Vision** — lab-report photo/PDF → structured `LabPanel`, meal photo →
  estimated nutrition, supplement/nutrition label → product facts.
- **Coach** — goals, an evidence-tagged action plan, daily and weekly
  briefings, and nudges derived from the user's own trend data.
- **Meds** — dose schedules, adherence tracking, refill forecasting, and
  interaction *flagging* (never dosing advice).
- **Shopping** — derives real needs from the data (refills due, nutrient gaps,
  worn-out gear), builds a budgeted basket, and stops at an approval gate.
- **Safety** — a constitution that keeps the agent non-diagnostic, plus a
  red-flag triage screen that escalates emergencies ahead of any other output.
- **Privacy** — PHI redaction before any prompt leaves the machine, and a
  `local_only` mode that refuses hosted models entirely.
- **Experts** — Mixture-of-Experts routing across vitals, sleep, nutrition,
  fitness, labs, meds and general.
- **MCP** — JSON-RPC 2.0 stdio server so Claude can co-work with the vault.
- **CLI** — `hygeia import | ask | chat | today | week | trend | labs | meals |
  meds | shop | goals | mcp-serve | info`, plus `--version`.
- **Packaging** — sdist and wheel build with hatchling; a CI job installs the
  built wheel into a clean environment and runs the console entry point, and
  `.github/workflows/release.yml` publishes on a `v*` tag using PyPI Trusted
  Publishing (OIDC) rather than a stored token.
- **Examples** — `examples/generate_sample_data.py` produces a seeded, wholly
  synthetic 90-day export, and `examples/record_demo.py` records the README
  demo by actually running the commands against it.

### Known limitations

Named here rather than left implied. The red-flag screen is 11 hand-written
rules whose sensitivity and specificity are **unmeasured**; 47 of the 48
reference ranges carry no citation; the nutrition table holds 45 foods; the
`MetaLearner` is written to but never read; and **no test exercises a live
model** — the suite forces the null provider throughout, so the offline path
is well covered and the hosted path is not covered end-to-end.
[`docs/ROADMAP-1.0.md`](docs/ROADMAP-1.0.md) states which measurement unlocks
each claim.
