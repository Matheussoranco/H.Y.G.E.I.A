# H.Y.G.E.I.A.

[![CI](https://github.com/Matheussoranco/H.Y.G.E.I.A/actions/workflows/ci.yml/badge.svg)](https://github.com/Matheussoranco/H.Y.G.E.I.A/actions/workflows/ci.yml)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue.svg)](pyproject.toml)
[![License: CC BY-NC-SA 4.0](https://img.shields.io/badge/License-CC_BY--NC--SA_4.0-lightgrey.svg)](LICENSE)

>H.Y.G.E.I.A. was a short lived experiment to try create a 24h nurse accompanying AI. Due to the high cost of maintaining it, running it and using it, both in >computational costs for cloud and local and the absolutely enormous data quantities that it produced and required, it never left the benchmarking phases of >initial development. Feel to use it further and explore.

**Health Yields Guided by Evidence, Insight & Action** — a personal health
agent that ingests what your sensors, phone, gadgets, labs, chats and photos
already record, keeps it in a local vault, explains what actually changed, and
turns that into concrete action — including what to buy.

> HYGEIA does not diagnose, prescribe, or replace a clinician. It observes,
> contextualises against published reference ranges, and escalates. That
> boundary is enforced in code (`hygeia.safety`), not just documented.

## Demo

`hygeia import` → `hygeia today` → `hygeia ask`, on the synthetic dataset in
[`examples/`](examples/). Real output from a real run — nothing here is mocked
up, and no real health record was involved.

![HYGEIA: import, today, ask](docs/demo.svg)

Reproduce it yourself:

```bash
python examples/generate_sample_data.py     # 90 seeded days, ending today
hygeia import examples/sample_health_data.csv
hygeia today
hygeia ask "why is my resting heart rate up?"
```

The generator writes dates relative to the day you run it, so `hygeia today`
has something to say. `examples/record_demo.py` regenerates the asset above.

## Lineage

| Inspiration | What HYGEIA takes from it |
|---|---|
| **I.S.A.A.C.** | Cognitive graph cycle, Mixture-of-Experts routing, meta-learning from outcomes, MCP co-working with Claude, capability gating for anything with side-effects |
| **O.L.I.V.I.A.** | Offline-first graceful degradation, symbolic-before-LLM analysis, evidence-tagged conclusions, tolerant structured extraction |

## Design principles

1. **Your data stays yours.** The vault is a local SQLite file. Nothing in this
   package uploads it. Prompts are redacted before egress, images need a
   separate opt-in, and `local_only` refuses hosted models entirely.
2. **Symbolic before statistical before generative.** A reference range beats a
   regression beats a language model. The LLM rewrites conclusions; it never
   invents them.
3. **Robust by default.** Median, MAD and Theil–Sen rather than mean, σ and
   least-squares — personal health data is full of legitimate outliers.
4. **Refuse to over-read.** Below a minimum sample count the answer is
   "insufficient data", not a slope through three points.
5. **Escalate first.** The red-flag screen runs before any other reasoning, in
   every mode.
6. **Graceful degradation.** The whole system imports, runs, and tests
   **offline**: no API keys, no network.

## Install

```bash
pip install -e .            # lean core (httpx, pydantic, typer, rich)
pip install -e ".[all]"     # + anthropic, langgraph, numpy/scipy, OCR/PDF
```

Not on PyPI yet. The name `hygeia` was unclaimed as of 2026-08-08, and
`.github/workflows/release.yml` publishes on a `v*` tag via Trusted
Publishing — so `pip install hygeia` starts working with the first release
that goes out, and not before.

Configure via environment (`HYGEIA_` prefix, `__` for nesting) — see `.env.example`:

```bash
HYGEIA_LLM__PROVIDER=anthropic     # or: ollama | none | auto (default)
HYGEIA_PRIVACY__LOCAL_ONLY=true    # never send health data to a hosted model
HYGEIA_PROFILE__AGE=30             # drives reference ranges and targets
ANTHROPIC_API_KEY=sk-ant-...
```

## CLI

```bash
hygeia import ~/Downloads/export.zip     # Apple Health, Google Fit, FHIR, CGM, CSV
hygeia log weight 72.5                   # single measurement
hygeia meals add "2 eggs, 80g oatmeal and a banana"
hygeia labs read ~/Downloads/bloods.pdf  # lab report -> structured panel
hygeia today                             # daily briefing
hygeia week                              # weekly review
hygeia ask "why is my resting heart rate up?"
hygeia chat                              # conversation grounded in your vault
hygeia trend resting_heart_rate --days 60
hygeia correlate hrv --max-lag 2         # what moves with what
hygeia meds review                       # adherence, refills, interaction flags
hygeia goals add sleep_duration 7.5
hygeia shop                              # basket derived from your data
hygeia privacy                           # what leaves this machine
hygeia scope                             # the rules it operates under
hygeia mcp-serve                         # MCP stdio server for Claude
hygeia info                              # backend/vault status
```

## Where the data comes from

| Source | Format | Notes |
|---|---|---|
| Apple Watch / iPhone | `export.xml` / `export.zip` | Streamed with `iterparse`; sleep stage fragments are reassembled into nights |
| Android / Wear OS | Google Fit REST JSON, Health Connect export | Nanosecond epochs and quantity wrappers both handled |
| Patient portal | FHIR R4 `Bundle` | LOINC-coded vitals become metrics; everything else becomes lab results |
| CGM | Dexcom Clarity, FreeStyle Libre, Nightscout | Unit read from the header — mg/dL vs mmol/L is an 18x error |
| Anything else | CSV (long or wide) | Column names matched through the same alias table |

Re-importing the same export is safe: a unique index over
`(metric, ts, value, source)` makes imports idempotent.

## Architecture

```
src/hygeia/
├── core/        metrics.py (canonical names, units, aggregation)
│                records.py (Observation, LabPanel, Meal, Medication, …)
│                state.py (HygeiaState) · graph.py (cognitive cycle)
├── ingest/      apple_health · google_fit · fhir · cgm · csv_import
│                normalize.py — one name, one unit, one direction of "better"
├── vault/       store.py (SQLite: observations table + JSON documents)
│                timeline.py — every record type on one chronological axis
├── analysis/    stats.py (median, MAD, Theil–Sen, Spearman) · trends.py
│                anomaly.py (personal baseline + reference range, kept separate)
│                correlate.py (lagged, with multiple-comparison honesty)
│                reference.py (vitals + lab ranges, sex-aware)
├── vision/      ocr.py (PDF text → local OCR → hosted vision, in that order)
│                lab_report.py (regex-first) · meal.py (food table first)
├── nutrition/   targets.py (Mifflin–St Jeor, macros) · food_db.py
├── coach/       insights · goals · plan (evidence-tagged rules) · briefing
├── meds/        schedule.py (adherence, refills) · interactions.py (flagging)
├── shopping/    needs.py (derived from data) · catalog · cart (approval gate)
├── safety/      constitution.py (scope, enforced) · triage.py (red flags)
├── privacy/     redact.py — PHI stripped before any prompt leaves
├── experts/     MoE: vitals, labs, sleep, activity, nutrition, medication, general
├── tools/       registry + health and procurement tools
├── memory/      journal.py — append-only log, including the egress log
├── meta/        MetaLearner (SQLite) — strategy win-rates
└── mcp/         JSON-RPC 2.0 stdio server (Claude co-working)
```

### The cognitive cycle

```
question ─► triage (text + last 48h of measurements)
        ─► load window ─► insights (trends, anomalies, ranges, meds, nutrition)
        ─► recommendations (evidence-tagged rules)
        ─► briefing / answer / basket
        ─► escalation block prepended if triage fired
```

### Safety, concretely

- **Triage is the entry node for every mode.** Free text is screened for
  cardiac, stroke, breathing, anaphylaxis, haemorrhage, neurological and
  self-harm red flags; measurements are screened against emergency thresholds
  (SpO2 < 88%, glucose < 54 or > 400 mg/dL, …). High sensitivity by design.
- **Scope is enforced after generation.** `safety.constitution` inspects output
  for prescriptive dosing and asserted diagnoses, and appends a visible
  correction rather than silently rewriting — hiding the failure would be worse.
- **Dosing questions are declined and redirected**, which is the correct answer.
- **Lab-driven purchases are `clinician_first`.** Correcting an abnormal value
  by buying a supplement can mask its cause; iron is the textbook case.
- **There is no `place_order` tool at any risk level.** The capability does not
  exist, which is a stronger guarantee than a permission check on one that does.

### Privacy, concretely

| Setting | Default | Effect |
|---|---|---|
| `redact_before_egress` | `true` | Names, DOBs, MRNs, emails, phones, addresses stripped from prompts |
| `allow_image_egress` | `false` | Photos are never sent to a hosted model — a lab photo carries identifiers in pixels, where no text redactor reaches |
| `local_only` | `false` | Set it to refuse hosted providers outright |
| `log_egress` | `true` | Journal records prompt size and purpose, never content |

Redaction is not de-identification: health measurements are re-identifiable in
themselves. That is exactly why `local_only` exists.

### MCP co-working

`hygeia mcp-serve` exposes the agent to Claude Code / Claude Desktop over stdio
(`hygeia_ask`, `hygeia_briefing`, `hygeia_triage`, `hygeia_scope`, plus the full
tool registry: `log_metric`, `metric_trend`, `find_correlations`,
`medication_review`, `propose_basket`, …). Register with the provided
`.mcp.json` or:

```json
{"mcpServers": {"hygeia": {"command": "hygeia", "args": ["mcp-serve"]}}}
```

## Tests

```bash
pytest tests/ -q
```

The suite is offline by contract: `conftest` forces the null LLM provider,
isolates the vault into `tmp_path`, and hard-fails any attempted network call.
No fixture contains real health data.

MCP exposes read and analysis tools, but vault-writing tools are blocked there
unless invoked through a locally confirmed interface. Use the CLI for imports
and manual logging. The vault and journal are local SQLite/JSON files, not
encrypted storage; protect the user account and backup files accordingly.

## What 0.1.0 is, and is not

317 tests pass on Python 3.10–3.12 and the architecture is complete, but a
health tool earns its adjectives with numbers. Today the red-flag screen is
11 hand-written rules with **unmeasured** sensitivity, 47 of the 48 reference
ranges carry no citation, and no test exercises a live model.

[`docs/ROADMAP-1.0.md`](docs/ROADMAP-1.0.md) lists exactly which measurement
unlocks each of the words "safe", "accurate", "private", "reliable" and
"learns" — and, until those exist, the honest description is: a private,
offline-first personal health agent with a deliberately narrow,
non-diagnostic scope.

## Licence

CC BY-NC-SA 4.0 — noncommercial use, share alike. See [LICENSE](LICENSE).
