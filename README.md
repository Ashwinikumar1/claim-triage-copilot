# Claim Triage Copilot

![Python](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Google ADK](https://img.shields.io/badge/Google%20ADK-2.x-4285F4?logo=google&logoColor=white)
![Gemini on Vertex AI](https://img.shields.io/badge/Gemini-Vertex%20AI-8E75B2?logo=googlegemini&logoColor=white)
![Tests](https://img.shields.io/badge/tests-85%20passing-2EA44F)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)

A multi-agent motor claims desk on Google ADK and Gemini: it takes the first notice of loss in the claimant's language, prices the damage from photos, explains cover with clause citations, flags fraud signals and recovery opportunities, and hands a scored file to a human adjuster.

## The problem it solves

When a driver has an accident, the first few days of the claim decide how it goes, and on most motor claims desks those days are slow and manual:

- **Intake is patchy.** First-notice-of-loss calls miss key details (time, place, third party, police report), so handlers call back and the clock keeps running. Claimants who don't speak the desk's language wait even longer.
- **Photo review is a queue.** Damage photos sit until a desk assessor can price them, even for simple bumper-and-headlamp jobs.
- **Coverage answers vary.** Whether something is covered depends on who answers the phone, and the answer rarely points to the policy clause behind it.
- **Fraud and recoveries get missed.** Red flags such as late reporting, a brand-new policy, or photos that don't match the story are spotted inconsistently. Money that could be recovered from an at-fault third party slips through because nobody read the narrative closely.
- **A chatbot alone is risky.** An LLM that quotes payouts or declines claims can invent numbers, leak personal data and make decisions nobody can explain.

This agent handles the front of the process and leaves decisions with adjusters. It collects a complete FNOL in the claimant's language, prices damage from photos, answers coverage questions with clause citations, scores fraud signals with transparent rules, spots subrogation opportunities, and hands the adjuster a scored file. Fraud scoring can fast-track a claim or send it for review, but it has no option to deny, and soft evidence never turns into a decline: anything that looks like a reason to decline goes to a person.

## Overview

Motor claims teams lose days at the front of the process. Intake calls miss details, photo review waits for a desk assessor, coverage answers depend on who picks up the phone, and recoverable third-party losses slip through because nobody read the narrative closely. This project puts an ADK agent graph in front of that process. Gemini handles the conversation and the photos; every number, coverage position and risk score comes from plain, tested Python, and anything that looks like a reason to decline goes to a person instead.

The insurer, Larkspur Mutual, its policies, customers and vehicles are all fictional.

## What I built — step by step

1. **Started with the data model, not the prompts.** Every structured object (FNOL, damage assessment, coverage decision, fraud assessment, subrogation finding, recovery notice, adjuster hand-off) is a pydantic model in [`claimsdesk/domain/models.py`](claimsdesk/domain/models.py). The FNOL is a draft where every field is optional, so a conversation can fill it over several turns, and a strict `Fnol` subclass that refuses to construct until the required fields are present. `missing_fields()` drives the follow-up questions.

2. **Kept the money and the judgement calls out of the LLM.** Pricing, coverage, fraud scoring and subrogation live in `claimsdesk/domain/` as deterministic functions. The agents call them through thin function tools. That gave me two things: the business rules have 50+ unit tests that run in under a second, and the model can't talk its way into a different payable amount.

3. **Made coverage answers cite the wording.** The policy wording is a Markdown file with numbered clauses ([`data/policy_wordings/PC-3.md`](data/policy_wordings/PC-3.md)). A small parser turns it into addressable clauses, and every coverage finding carries the clause ids and an excerpt. The coverage agent's instruction only allows statements backed by a finding.

4. **Separated hard facts from soft evidence.** A loss outside the policy period or on a third-party-only policy is a firm "not covered". An exclusion that only shows up as a keyword in the narrative ("after a few drinks") produces "refer", never a decline. Negations like "I had not been drinking" are handled.

5. **Designed the fraud engine so it can't deny.** Five transparent rules (late reporting, recent inception, prior claim frequency, narrative vs photo mismatch, theft without a police report) plus a z-score on the estimate against segment statistics. The `route` field is typed as `fast_track | standard_review | siu_review`; there is no "deny" value to return, and a test asserts it.

6. **Read the narrative for recoveries.** The subrogation detector checks for claimant admissions first ("I rear-ended a van"), then for rear-end, red-light and parked-vehicle scenarios in English, Spanish, French and Hindi. With an identified third party it drafts a demand for our payable plus the customer's deductible.

7. **Built the agent graph around the claim lifecycle.** A router hands off to intake, assessment and coverage specialists, then to a `SequentialAgent` that always runs fraud scoring before the subrogation check, then to a summary agent that writes the hand-off. Each sub-step writes its result to session state, so any agent can pick up where another left off.

8. **Put guardrails in callbacks, where they apply to every agent.** PII is swapped for stable tokens before any request reaches Gemini and swapped back in the reply the claimant sees; tools get the real values through the same vault. Health details are redacted outright. Each agent has a tool allow-list, tool arguments are size-checked, and structured tool results are validated against their pydantic schema before the model reads them.

9. **Tested the graph without a model.** A scripted fake `BaseLlm` drives `InMemoryRunner` through a full three-turn claim: transfer, intake with PII tokens, damage, coverage, fraud, subrogation and the saved hand-off. No network, no credentials.

10. **Gave adjusters somewhere to look.** A small FastAPI dashboard reads the claim store (SQLite locally, Firestore through the same interface in the cloud) and shows the queue sorted by fraud score.

## Architecture

![GCP architecture](docs/architecture/gcp_architecture.png)

Diagram source: `docs/architecture/gcp_architecture.py` (needs `pip install diagrams` for icons and Graphviz).

The diagram shows the request path; the supporting services below (Secret Manager, Cloud Build, Cloud Storage, logging) sit around it.

- **Vertex AI Agent Engine** runs the ADK agent graph as a managed endpoint (`deployment/agent_engine.py`), with sessions and tracing handled by the platform.
- **Gemini 2.5 Flash on Vertex AI** powers all seven agents and, with `CLAIMSDESK_LIVE_VISION=TRUE`, reads damage photos using a JSON response schema. The model is set by `CLAIMSDESK_MODEL`.
- **Cloud Run** is the alternative runtime: the ADK FastAPI server from `get_fast_api_app` with the adjuster dashboard mounted at `/dashboard`, deployed private (`--no-allow-unauthenticated`).
- **Identity-Aware Proxy** is where adjuster authentication belongs in front of the Cloud Run dashboard.
- **Firestore** stores claim records and adjuster decisions (`CLAIMSDESK_STORE=firestore`); SQLite is the local default.
- **Cloud Storage** is the Agent Engine staging bucket and the natural home for uploaded photos.
- **Secret Manager** supplies secrets as references: `SECRET_ENV_VARS` for Agent Engine and `--set-secrets` for Cloud Run. No secret value appears in code or config.
- **Cloud Build** runs `ruff` and `pytest` from `cloudbuild.yaml`, and builds the container image into **Artifact Registry** for `cloud_run.sh`.
- **Cloud Logging and Cloud Trace** receive agent traces when tracing is enabled.

### Agent graph

| Agent | Type | Tools |
|---|---|---|
| `claims_router` | LlmAgent (root) | `get_claim_progress` |
| `fnol_agent` | LlmAgent | `get_fnol_status`, `record_fnol_details` |
| `assessment_agent` | LlmAgent | `assess_vehicle_damage`, `get_fnol_status` |
| `coverage_agent` | LlmAgent | `check_coverage`, `lookup_policy`, `get_policy_clause` |
| `fraud_and_subrogation` | SequentialAgent | runs `fraud_agent` then `subrogation_agent` |
| `fraud_agent` | LlmAgent | `score_fraud_signals` |
| `subrogation_agent` | LlmAgent | `detect_subrogation_opportunity`, `prepare_recovery_notice` |
| `summary_agent` | LlmAgent | `finalize_adjuster_handoff`, `get_claim_progress` |

### A claim, end to end

```mermaid
sequenceDiagram
    autonumber
    actor C as Claimant
    participant R as claims_router
    participant G as Guardrail callbacks
    participant F as fnol_agent
    participant A as assessment_agent
    participant V as coverage_agent
    participant S as fraud_and_subrogation
    participant H as summary_agent
    participant DB as Claim store
    actor J as Adjuster

    C->>R: "A van rear-ended me, my phone is +1 555 ..."
    R->>G: before_model: mask PII, screen input
    G-->>R: "my phone is <PHONE_1>"
    R->>F: transfer_to_agent
    F->>F: record_fnol_details (tokens restored for the tool)
    F-->>C: follow-up questions in the claimant's language
    C->>F: remaining details + photos
    F->>A: transfer once FNOL is complete
    A->>A: assess_vehicle_damage (parts, severity, repair or replace, cost)
    A->>V: transfer
    V->>V: check_coverage (deductible, depreciation, add-ons, clause citations)
    V-->>C: coverage position with clause references
    V->>S: transfer
    S->>S: score_fraud_signals, then detect_subrogation_opportunity
    S->>S: prepare_recovery_notice if a third party is identified
    S->>H: next turn via router
    H->>DB: finalize_adjuster_handoff (validated, PII masked)
    J->>DB: dashboard queue, record decision
```

## Key features

- **Multilingual intake.** Language detection on each turn (English, Spanish, French, German, Hindi, Portuguese), localised follow-up questions, and an instruction to reply in the claimant's language.
- **Incremental, validated FNOL.** Bad values are rejected per field with a reason; the rest of the claim is kept. Future dates and report-before-incident dates are caught.
- **Photo damage assessment.** Gemini returns structured findings limited to known part names; repair-vs-replace and the estimate come from a parts and labour price table per vehicle segment. Offline, a deterministic fake reads photo file names.
- **Coverage with citations.** Policy period, vehicle match, product type, exclusions, Engine Protect and Zero Depreciation add-ons, material- and age-based depreciation, reduced glass deductible, possible total loss.
- **Explainable fraud signals.** Every point on the score has a reason string. High scores route to the SIU; nothing is declined automatically.
- **Subrogation detection and drafting.** Rear-end, red-light and parked-vehicle scenarios, claimant admissions, confidence based on plate and police report, and a ready-to-send recovery notice.
- **Adjuster hand-off and dashboard.** Deterministic next actions plus the model's one-line headline, persisted to SQLite or Firestore and shown in a read-only dashboard.
- **Guardrails as callbacks.** PII/PHI masking, prompt-injection and length screening, per-agent tool allow-lists, argument limits and schema validation of tool output.

## Repository structure

```
claim-triage-copilot/
├── claimsdesk/                  # ADK agent package (root_agent lives in agent.py)
│   ├── agent.py                 # agent graph
│   ├── prompts.py               # per-agent instructions, rendered with today's date and language
│   ├── tools/                   # function tools: intake, assessment, coverage, investigation, handoff
│   ├── domain/                  # deterministic engines and pydantic models
│   │   ├── models.py  fnol.py  pricing.py  damage.py
│   │   ├── policy.py  coverage.py  fraud.py  subrogation.py  handoff.py
│   ├── guardrails/              # pii.py (masking + vault), callbacks.py (ADK callbacks)
│   ├── store/                   # ClaimStore interface, SQLite and Firestore adapters
│   ├── dashboard/               # FastAPI adjuster dashboard (Jinja2 templates, CSS)
│   ├── pipeline.py              # LLM-free end-to-end run used by seeding and tests
│   ├── services.py  config.py  state_keys.py
├── data/                        # fictional policies, wording, price table, sample claims
├── evals/                       # ADK evalset, eval config, generator
├── tests/                       # offline pytest suite + scripted fake LLM
├── scripts/                     # seed_demo_claims.py, smoke_live.py
├── deployment/                  # agent_engine.py, server.py, Dockerfile, cloud_run.sh
├── docs/architecture/           # diagram source and rendered PNG
├── cloudbuild.yaml              # CI: ruff + pytest
├── pyproject.toml  uv.lock  .env.example  LICENSE
```

## Getting started

Prerequisites: Python 3.12, [uv](https://docs.astral.sh/uv/), and for live runs a Google Cloud project with the Vertex AI API enabled.

```bash
git clone https://github.com/Ashwinikumar1/claim-triage-copilot.git
cd claim-triage-copilot
uv sync                      # add --extra live for Agent Engine / Firestore clients
uv run pytest                # offline, no credentials needed
```

To talk to the agents with Gemini:

```bash
cp .env.example .env         # set GOOGLE_GENAI_USE_VERTEXAI=TRUE, GOOGLE_CLOUD_PROJECT, GOOGLE_CLOUD_LOCATION
gcloud auth application-default login
uv run adk web .             # pick "claimsdesk" in the UI; or: uv run adk run claimsdesk
```

The adjuster dashboard:

```bash
uv run python scripts/seed_demo_claims.py
uv run uvicorn claimsdesk.dashboard.app:app --host 127.0.0.1 --port 8080
# open http://127.0.0.1:8080
```

## Usage examples

**Try these in `adk web`:**

- "Hi, I need to report an accident. A van rear-ended my car this morning on Harbour Road."
- "Hola, ayer un coche me golpeó por detrás. Mi póliza es LMI-PV-100231."
- Upload a damage photo, then ask "How much will the repair cost?"
- "Does policy LMI-TP-200118 cover damage to my own car?"

**Seed the store with the six sample claims** (`uv run python scripts/seed_demo_claims.py`):

```
claim                  coverage             payable  fraud  route            recovery
CLM-20261128-6E6E56    covered               517.00      0  fast_track       rear_end
CLM-20261112-EAD794    covered               661.80     75  siu_review       -
CLM-20261120-CE28BB    covered               468.00      0  fast_track       -
CLM-20261126-2DCF8E    not_covered             0.00      0  fast_track       -
CLM-20261125-2291ED    covered               382.50      0  fast_track       red_light
CLM-20261129-EDD48E    refer                 397.00      0  fast_track       -

Saved 6 claims to sqlite store.
```

**Coverage explanation** returned by `check_coverage` for the red-light claim:

```
Coverage status: covered
- Policy was in force on the incident date (2026-11-25). [cl. 2.1]
- Collision damage is an insured event. [cl. 3.1]
- Depreciation of 105.00 is deducted from replaced parts for a 2-year-old vehicle. [cl. 1.3]
- A deductible of 250.00 applies to this incident. [cl. 1.2]
Gross 737.50 | depreciation 105.00 | deductible 250.00 | payable 382.50
```

**Recovery notice** drafted by `prepare_recovery_notice` for the same claim (excerpt):

```
Subrogation demand - our ref CLM-20261125-2291ED - red light

On 2026-11-25 at Fenwick Junction, Port Elling, your insured's vehicle entered the junction
against a red signal and collided with our policyholder's vehicle. ...
We demand 632.50 USD, made up of our outlay and our policyholder's uninsured deductible.
Supporting evidence: Narrative: "ran the red light"; Third-party vehicle identified (TXC-9020).
```

**Fraud signals** for the suspicious claim (front-scrape story, rear-end photos, 10-day-old policy):

```json
{
  "score": 75.0, "band": "high", "route": "siu_review",
  "signals": [
    {"code": "late_reporting", "weight": 10.0, "reason": "Reported 18 days after the incident (over 7)."},
    {"code": "recent_inception", "weight": 20.0, "reason": "Incident 10 days after the policy started."},
    {"code": "prior_claims_frequency", "weight": 15.0, "reason": "2 prior claims in the last 24 months."},
    {"code": "narrative_photo_mismatch", "weight": 20.0, "reason": "Narrative describes front impact but photos show rear damage."},
    {"code": "severity_mismatch", "weight": 10.0, "reason": "Narrative describes minor damage but the photos show severe damage."}
  ],
  "anomaly_z": 0.83
}
```

**Record an adjuster decision** (needs `DASHBOARD_TOKEN`):

```bash
curl -s -X POST http://127.0.0.1:8080/api/claims/CLM-20261112-EAD794/decision \
  -H "Authorization: Bearer $DASHBOARD_TOKEN" -H "Content-Type: application/json" \
  -d '{"decision": "refer_siu", "note": "Rear damage vs front-scrape story"}'
# {"claim_id":"CLM-20261112-EAD794","decision":"refer_siu"}
```

## Evaluation & testing

**Offline test suite:** `85 passed in 0.73s` (Python 3.12.7, google-adk 2.16.0, macOS).

| File | Tests | Covers |
|---|---:|---|
| `test_fnol.py` | 17 | field validation, incremental merge, date checks, language detection, localised questions |
| `test_fraud_subrogation.py` | 17 | fraud rules and tiers, z-score outlier, no-deny contract, 8 subrogation narratives, notice amounts |
| `test_guardrails.py` | 14 | PII/PHI masking, vault round trip, injection and length screens, allow-lists, output validation |
| `test_coverage.py` | 11 | wording parser, period, TP policies, Engine Protect, depreciation, exclusions with negation, glass, theft |
| `test_damage_pricing.py` | 8 | repair-vs-replace rules, estimate arithmetic, fake assessor, Gemini assessor with a fake client |
| `test_dashboard.py` | 6 | HTML and JSON routes, escaping, security headers, token-gated decisions, Firestore adapter |
| `test_agent_runner.py` | 4 | `InMemoryRunner` + scripted fake LLM: full 3-turn claim, injection block, tool refusal, long input |
| `test_evalset.py` | 4 | evalset schema, generator drift, tool names, offline replay of the guardrail case |
| `test_deployment.py` | 4 | Agent Engine config from env, Secret Manager refs, CLI dry run |

`ruff check .` is clean, and Cloud Build runs both on every build.

**ADK evals.** [`evals/claims_desk.evalset.json`](evals/claims_desk.evalset.json) has eight fictional cases: English and Spanish intake, coverage on a clean claim, a third-party-only policy question, a possible alcohol exclusion that must refer, risk checks that route to the SIU, a red-light recovery notice, and a prompt-injection attempt. Cases that start mid-claim preload session state from the deterministic pipeline (`evals/build_evalset.py`), so they stay in sync with the engines. Scoring uses `tool_trajectory_avg_score` (in-order, names only, threshold 0.8) and `response_match_score` (0.3).

```bash
export GOOGLE_GENAI_USE_VERTEXAI=TRUE GOOGLE_CLOUD_PROJECT=your-project GOOGLE_CLOUD_LOCATION=us-central1
export CLAIMSDESK_TODAY=2026-12-05           # pins "today" so relative dates match the cases
uv run adk eval claimsdesk evals/claims_desk.evalset.json \
  --config_file_path evals/test_config.json --print_detailed_results
```

**Live smoke test.** `scripts/smoke_live.py` runs three conversations against Gemini on Vertex AI (English FNOL through coverage, a Spanish policy question, a guardrail probe) and prints each tool call and reply. Pass `--photo path/to/image.jpg` to exercise the vision path.

## Security

- **PII never reaches the model.** Emails, phone numbers, card numbers (Luhn-checked), national ids and introduced names become tokens like `<PHONE_1>` in every request; the claimant sees real values in replies, tools receive real values, and the vault lives in session state.
- **PHI is redacted, not tokenised.** Injury descriptions, diagnoses, dates of birth and medical record numbers become `[HEALTH_INFO]`. The FNOL records only whether someone was hurt.
- **Least privilege for tools.** Each agent has an explicit allow-list; out-of-scope calls are refused and logged to `guardrail_events` in state.
- **Validated outputs.** Structured tool results must parse against their pydantic schema before the model sees them; the hand-off is validated again before it is stored.
- **Dashboard hardening.** Jinja2 autoescaping, strict CSP with no scripts, `X-Frame-Options: DENY`, `nosniff`, `no-store`, no OpenAPI docs, masked claimant names, parameterised SQL, claim id format checks, and a bearer token compared in constant time. With no token configured, writes fail closed.
- **Uploads.** Only JPEG, PNG and WebP up to 10 MB are accepted, renamed to content hashes and stored as ADK artifacts; local sample photos are resolved with path-traversal checks.
- **Secrets.** `.env.example` lists names only; deployments pull secrets from Secret Manager by reference.

## Path to Production

- **Identity.** Put the Cloud Run dashboard behind IAP and map adjuster roles to decisions; issue per-user tokens instead of one shared bearer token.
- **Rate limiting.** Front Cloud Run with a load balancer and Cloud Armor policies.
- **Sessions and memory.** Point `SESSION_SERVICE_URI` at Agent Engine sessions or Cloud SQL so conversations survive restarts; move the PII vault to a KMS-encrypted store with a retention policy.
- **Photos.** Write uploads to a private Cloud Storage bucket with malware scanning, and use a GCS artifact service.
- **Real policy data.** Replace the JSON schedules with the policy admin system and version the wordings; keep the clause-citation contract.
- **Model quality.** Grow the evalset from anonymised real conversations, add rubric-based judges for tone and citation accuracy, and gate releases on eval scores in Cloud Build.
- **Fraud model.** Calibrate rule weights on historical SIU outcomes and replace the z-score with a trained model, keeping reason codes and the no-deny contract.
- **ADK roadmap.** ADK 2.16 marks `SequentialAgent` as deprecated in favour of `Workflow`, which can't yet sit under an `LlmAgent`. The fraud-and-subrogation step will move to `Workflow` once that is supported.
- **Observability.** Enable Cloud Trace on Agent Engine, export `guardrail_events` to Cloud Logging, and alert on injection attempts and blocked tool calls.

## Author

**Ashwini Kumar**, Applied AI architect working on ML, NLP and LLM systems on Google Cloud.

- GitHub: https://github.com/Ashwinikumar1
- LinkedIn: https://www.linkedin.com/in/ashwini-k-01a381a9/

Licensed under the [Apache License 2.0](LICENSE).
