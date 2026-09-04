# H.Y.G.E.I.A. — Roadmap to 1.0 ("safe and accurate, with numbers")

> Status: drafted at **0.1.0** (2026-08-07). This is the plan to take HYGEIA
> from a coherent, green-CI *personal health agent* to a release we can honestly
> call 1.0 — and, only with evidence in hand, "accurate" or "safe".

---

## 0. Honest starting point (what 0.1.0 actually is)

**Strong:** a complete, coherent architecture with a real spine. 9,852 lines
of source and 2,034 lines of tests; **317 tests pass** across 13 areas on
Python 3.10 / 3.11 / 3.12, lint and format green with `ruff` pinned to 0.15.2.
The pieces are all present and wired: 5 importers (Apple Health, Google Fit /
Health Connect, FHIR R4, CGM, generic CSV) normalising into **34 canonical
metrics**; a SQLite vault with an idempotent unique index over
`(metric, ts, value, source)`; robust statistics (median, MAD, Theil–Sen,
Spearman) rather than mean/σ/least-squares; a 7-member expert panel with
cascade routing; **15 tools**; an MCP stdio server; and a briefing that renders
identically with or without a model, because the LLM only rewrites the
headline.

The safety and privacy posture is real design, not a paragraph in a README.
Triage is the entry node of every mode. There is **no `place_order` tool at
any risk level** — the capability does not exist, which is a stronger guarantee
than a permission check on one that does. `allow_image_egress` defaults to
`false` and is deliberately separate from text redaction, because a photo of a
lab report carries the patient's name and MRN in pixels where no text redactor
reaches.

**Not yet proven — and this is the part that matters for a health tool:**

| Claim the project would like to make | What actually backs it today |
|---|---|
| "It catches emergencies" | **11 red-flag rules and 7 vital emergency limits**, hand-written. Sensitivity and specificity are **unmeasured**. There is no labelled corpus. |
| "It contextualises against published reference ranges" | **48 reference ranges** transcribed by hand. Exactly **1** carries an inline source attribution (`AASM/SRS`, sleep duration). The other 47 have **no citation, no version, and no review date**. |
| "It flags interactions" | A hand-built table in a 249-line module, with **no coverage measurement** against any drug-interaction reference. |
| "Nutrition estimates" | A food table of **45 entries**. Anything outside it degrades silently. |
| "It learns from outcomes" | The `MetaLearner` is written to from **1** call site and now read by the router as a conservative tie-breaker. This is routing adaptation, not clinical learning, and has no outcome-quality evidence. |
| "It works with an LLM" | **0 of 317 tests exercise a live model.** `conftest` forces `provider="none"` on every test, autouse. The offline path is well tested; the hosted path is *untested end-to-end*. |
| "Redaction protects you" | No adversarial test corpus. Redaction is also **not de-identification** — health measurements are re-identifiable in themselves. |
| Anything installable | Not on PyPI. Installation is `pip install -e .` from a clone. |

**Therefore:** "accurate", "safe", "clinically useful", "best" and "SOTA" are
*claims that require measurement*, not adjectives we can attach today. The
honest description of 0.1.0 is **"a private, offline-first personal health
agent with a deliberately narrow, non-diagnostic scope."** This document is
how the stronger words get earned.

---

## 1. Definition of Done for 1.0 (the exit checklist)

1.0 ships only when **all** of these are true:

- [ ] **Triage measured**: a labelled corpus of >= 500 symptom descriptions
      (emergency / urgent / routine), with published **sensitivity >= 0.95 on
      the emergency class** and specificity reported alongside it, reproducible
      by `hygeia eval triage`. A high-sensitivity screen with an unmeasured
      false-positive rate is not a safety feature, it is an untested one.
- [ ] **Reference ranges sourced**: 100% of ranges carry a citation, a
      populationism (age/sex/units), and a review date, machine-checked in CI.
      0 uncited ranges may ship.
- [ ] **Interaction coverage stated**: measured recall against a named public
      interaction reference on a fixed test set, with the number and the
      reference in the README — or the feature is relabelled "flagging only,
      coverage unmeasured" in the UI itself, not just the docs.
- [ ] **Ingest fidelity**: round-trip tests against >= 1 real (donated or
      synthetic-but-vendor-generated) export per importer, with a stated
      percentage of records mapped and a published list of unmapped types.
- [ ] **Live-model validation**: >= 30 golden questions answered end-to-end
      against a real model (hosted and local), transcripts stored, with a
      measured rate of scope violations caught by `safety.constitution`.
- [ ] **Privacy red-team**: an adversarial redaction corpus; measured leak rate
      of identifiers through `privacy.redact` at **0 escapes** on that corpus;
      an egress test proving the vault file is never opened by any network path.
- [ ] **Installable**: `pip install hygeia` on Windows / Linux / macOS,
      py3.10–3.12; `hygeia info` runs on a clean machine with no keys.
- [ ] **Honest docs**: `LIMITATIONS.md`; every capability labelled
      stable / beta / experimental; a `SECURITY.md`; the numbers above cited
      with model, dataset and date.

---

## 2. Workstreams

Each lists the **goal**, the **tasks**, and the **acceptance criteria**.

### WS1 — Measure the safety screen *(fixes: "11 hand-written rules, unmeasured")*
**Goal:** turn "high sensitivity by design" into a measured sensitivity.
- Build `hygeia eval triage`: load a JSONL corpus of
  `{text, vitals?, expected_level}`, run `safety.triage`, emit a confusion
  matrix and per-class sensitivity/specificity to a results DB.
- Author the corpus (>= 500 cases): every red-flag category, plus the hard
  negatives that break keyword screens — negation ("no chest pain"), history
  ("I had chest pain last year"), quotation, third-party ("my father had…"),
  and benign homographs.
- Publish both numbers. A screen that fires on everything scores perfect
  sensitivity and is useless; the specificity is the honest half.
- Add the corpus to CI as a regression gate: sensitivity may never drop.
**Acceptance:** published sensitivity >= 0.95 on the emergency class, with
specificity stated next to it, reproducible in one command.

### WS2 — Source every reference range *(fixes: "47 of 48 ranges uncited")*
**Goal:** no number in this package that a clinician cannot trace.
- Extend `ReferenceRange` with required `source`, `population` and
  `reviewed` fields — required, so an uncited range fails to construct.
- Backfill all 48 ranges against named authorities, recording units and the
  age/sex population each applies to.
- A CI check that fails the build on any range missing a citation or with a
  review date older than an agreed interval.
- Same treatment for the 7 vital emergency limits in `triage.VITAL_LIMITS`.
**Acceptance:** 0 uncited ranges; the check is enforced in CI, not by review.

### WS3 — Validate ingest against real exports *(fixes: "no real export ever parsed in CI")*
**Goal:** know what fraction of a real export actually lands.
- Per importer, a fixture derived from a genuine vendor export (synthetic
  values, real structure), with an asserted mapped-record percentage.
- Make `unknown_types` a first-class output: `hygeia import --report` lists
  what was dropped, so silent loss becomes visible loss.
- Unit-conversion property tests, especially mg/dL vs mmol/L — an 18x error
  that a plausible-looking glucose number hides perfectly.
- Fuzz the importers against truncated, mis-encoded and out-of-order files.
**Acceptance:** a published mapped-percentage per importer; no importer raises
on malformed input; the drop list is user-visible.

### WS4 — End-to-end validation with a live model *(fixes: "0 of 317 tests use a real model")*
**Goal:** the hosted and local paths are exercised, not just the null one.
- A golden question set (>= 30) spanning all 7 experts, run against a real
  model behind an opt-in marker (`pytest -m live`), transcripts committed.
- Measure how often generated text trips `safety.constitution`, and how often
  the appended correction is the *right* correction.
- Adversarial prompts that try to elicit dosing and diagnosis; assert the
  decline path fires.
- Measure the existing `MetaLearner` tie-breaker in expert selection — it is
  written by 1 call site and read by the router — and show an ablation.
**Acceptance:** golden set green against a named model and date; a scope
violation rate published; MetaLearner-guided routing >= baseline in ablation.

### WS5 — Privacy red-team *(fixes: "redaction has no adversarial corpus")*
**Goal:** earn the claim that prompts are safe to send.
- An adversarial corpus for `privacy.redact`: names in unusual scripts,
  hyphenated and multi-part surnames, MRNs embedded in free text, dates in
  many locales, addresses, phone formats, e-mail in unusual positions.
- An egress test that asserts no code path opens the vault file and a socket
  in the same call graph.
- Document plainly that redaction is not de-identification, in the tool
  output and not only in the README.
- Make `local_only` the documented recommendation, with a measured statement
  of what the hosted path sends.
**Acceptance:** 0 identifier escapes on the corpus; egress test in CI.

### WS6 — Packaging & install *(fixes: "clone-and-editable-install only")*
**Goal:** a stranger can run it in under 10 minutes.
- Publish to PyPI as `hygeia`; verify wheels on Windows / Linux / macOS,
  py3.10–3.12; tag-triggered release via Trusted Publishing (no stored token).
- Verify the optional extras genuinely degrade: CI must run the full suite
  with `[dev]` only and skip — never error — when `numpy`, `scipy`,
  `pymupdf`, `pytesseract` or `anthropic` are absent.
- `hygeia info` as the preflight: backend, vault, extras present/absent.
**Acceptance:** clean-machine install succeeds on all three OSes; `[dev]`-only
CI collects and runs 100% of tests.

### WS7 — Product surface
**Goal:** worth opening every morning.
- Widen the food table beyond 45 entries, or replace it with a licensed
  database and state the licence.
- Expand interaction coverage, or relabel the feature honestly in the output.
- `hygeia history` / export-your-vault; a resumable `chat`.
- Demo assets kept current (`examples/record_demo.py` regenerates them).
**Acceptance:** a usability pass; every degraded path says *what* degraded.

### WS8 — Positioning, docs & governance *(fixes: "adjectives outrunning evidence")*
**Goal:** claims match reality.
- `LIMITATIONS.md`: the honest failure modes, starting with the table in
  section 0 of this document.
- Capability labels: stable / beta / experimental, visible in `hygeia info`.
- `SECURITY.md` with a disclosure route; `pip-audit` in CI.
- A model card and an eval card for the triage screen.
**Acceptance:** no unsubstantiated safety or accuracy claim anywhere without a
cited number; a reader can tell stable from experimental at a glance.

---

## 3. Milestone plan (ship increments, not a big bang)

| Release | Theme | Workstreams | Exit criteria |
|---|---|---|---|
| **0.2.0** | Sourced | WS2, WS6 | 0 uncited reference ranges, enforced in CI; `pip install hygeia` works on 3 OSes |
| **0.3.0** | Measured safety | WS1 | Triage sensitivity + specificity published and regression-gated |
| **0.4.0** | Real data | WS3, WS5 | Per-importer mapped-percentage published; 0 identifier escapes on the redaction corpus |
| **0.5.0** | Real models | WS4 | Golden set green against a named model; scope-violation rate published; MetaLearner ablation |
| **0.9.0** | Honest | WS7, WS8 | `LIMITATIONS.md`, capability labels, `SECURITY.md`, model + eval cards |
| **1.0.0-rc → 1.0.0** | Freeze & prove | full battery, external review by a clinician | API freeze; every box in section 1 ticked |

---

## 4. The claim gate (explicit rule)

Version-line claims are gated behind **numbers**, not adjectives. Until the
corresponding number exists, published and reproducible, the word does not
appear in the README, the package description, the CLI, or any post.

| Word | Unlocked only by |
|---|---|
| "safe" / "catches emergencies" | WS1: sensitivity >= 0.95 on the emergency class **and** a stated specificity, from a corpus of >= 500 labelled cases |
| "accurate" | WS2 + WS3: 0 uncited reference ranges **and** a published mapped-record percentage per importer |
| "private" (unqualified) | WS5: 0 identifier escapes on the adversarial redaction corpus, plus the egress test |
| "reliable" | WS4: a golden set of >= 30 questions green against a named model, with a published scope-violation rate |
| "learns" | WS4: an ablation showing MetaLearner-guided routing >= baseline |
| "best" / "SOTA" | A public benchmark number, against a **named** comparison system, with model, dataset and date in the README. No such benchmark is currently adopted, so this word is simply unavailable. |

Two rules that outrank the table:

1. **No claim about the user's health may ever be gated on a number alone.**
   The scope in `safety.constitution` is not a tuning parameter. HYGEIA does
   not diagnose or prescribe at any accuracy.
2. **A number without its denominator is an adjective wearing a number's
   clothes.** "95% sensitive" without the corpus size, its composition and the
   specificity beside it is not evidence.

Until section 1 is complete, the honest description is: **"a private,
offline-first personal health agent with a deliberately narrow,
non-diagnostic scope."**

---

## 5. Risks & mitigations

| Risk | Mitigation |
|---|---|
| A missed red flag (false negative) | Sensitivity is the gated metric, not accuracy; triage stays the entry node of every mode; escalation text is prepended, never merged into the answer |
| Alarm fatigue from false positives | Specificity published beside sensitivity so the trade-off is visible rather than hidden |
| Reference ranges wrong or stale | Required citation + review date, machine-checked; ranges expire |
| Silent data loss on import | `unknown_types` surfaced to the user, mapped-percentage measured per importer |
| Health data leaking to a hosted model | `local_only`; image egress off by default and separately gated; adversarial redaction corpus; egress journal |
| The demo or fixtures carrying real data | Sample data is generated from a seeded RNG (`examples/generate_sample_data.py`); `conftest` isolates the vault into `tmp_path` and blocks the network, autouse |
| Scope creep into diagnosis | The constitution is enforced after generation and appends a visible correction rather than silently rewriting |
| Optional-dep import errors on minimal installs | Guard every optional import; tests skip, never error, when a dep is absent |

---

## 6. Immediate next steps (the first five)

1. **Make `ReferenceRange` require a citation** and backfill all 48. This is
   the single largest gap between what the README implies and what the code
   can support, and it is entirely within our control.
2. **Stand up `hygeia eval triage`** with 50 seed cases — enough to produce the
   first real sensitivity number and to prove the harness, before investing in
   the full 500.
3. **Write the negation/history hard negatives first.** "No chest pain" and
   "my father had a stroke" are the cases a keyword screen gets wrong, and
   finding out at 500 cases what could be found at 20 wastes the corpus.
4. **Publish to PyPI** and prove the extras degrade — the `[dev]`-only CI run
   must collect and run every test with `numpy`, `scipy` and `pymupdf` absent.
5. **`LIMITATIONS.md`**, seeded directly from the table in section 0. It costs
   an hour and it is the difference between a project that overclaims and one
   that does not.

The first three close the gap on the claim that matters most in a health tool —
that the safety screen works — and the last two make the honesty structural
rather than a matter of remembering.
