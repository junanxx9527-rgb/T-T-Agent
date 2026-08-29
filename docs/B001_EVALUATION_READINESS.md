# B001 Evaluation Readiness Audit

## Verdict

Before this change, T-T Agent could not record a long-running real task
comprehensively enough for later Agent Evaluation and improvement. It had strong
domain-specific audit evidence but no cross-domain Evaluation Run or unified Issue
lifecycle. The minimal sidecar described in `EVALUATION_RUNS.md` closes the
pre-B001 replay blockers without changing core Academic Agent capabilities.

## Existing

- Format projects persist questions, decisions, stages, events, intermediate
  documents, per-stage audits, hashes, review decisions, and PDF attempts in the
  existing `session.json` workflow.
- Research projects persist query previews, approval hashes, provider attempts,
  imports, results, reports, and errors.
- The local reading library binds documents, extracted chunks, and evidence
  candidates to source and content hashes.
- Language projects persist candidates, source integrity, user decisions, output
  artifacts, and audit data.
- Conversation messages, attachments, public actions, model-request previews,
  approvals, results, and failures are stored locally.
- Credentials are limited to environment variables or current-user DPAPI storage;
  status APIs do not return plaintext.

## Missing before B001 work

- One Run identity spanning research, drafting support, language review,
  formatting, export, and final review.
- Baseline binding to Git state, the dirty source tree, Agent version, model state,
  configuration, and original course files.
- A unified redacted Tool Trace with duration, result, failure, and retry context.
- Human Intervention records and observable correction detection.
- Candidate/Confirmed Issue separation with the requested taxonomy and evidence
  links.
- Typed Failure records for non-exception quality failures as well as tool errors.
- Cross-project artifact lineage and version hashes.
- Stage snapshots, simple trustworthy metrics, Markdown export, and a Postmortem
  scaffold.

## Must Add Before B001

The following are now implemented as the minimum pre-run closure:

- Persistent `ready -> active -> completed` Evaluation Run.
- Separate Raw Trace, Issue, Intervention, Failure, Artifact, and Stage files.
- Secret redaction and an explicit no-hidden-reasoning data contract.
- Candidate/Confirmed Issue lifecycle and natural-language `/issue` capture.
- Observable correction signals recorded as Candidate Issues plus Human
  Interventions, not automatically confirmed defects.
- Automatic tracing of allowlisted workspace RPC calls under an active run.
- Basic retry context, failure classification, artifact SHA-256/version records,
  stage snapshots, metrics, and Markdown report generation.

## Can Wait Until the Real Run Ends

- Complex Claim Graphs or automatic claim-to-source graphs.
- A new RAG, citation, writing, editor, or DOCX engine.
- Model-based automatic root-cause analysis or scoring.
- A course-specific dashboard or a new database.
- Automatic mutation of the Agent from the Postmortem.

## Course-material findings frozen for B001

- The class-specific DOCX is the controlling format template: A4 portrait; 2.5 cm
  margins; 0.5 cm left gutter; 1.25 multiple line spacing; no header content;
  centered 10.5-point Song page numbers; cover, body, references, appendices, and
  the review form as the last page.
- Every figure and table needs a number and title, must be referenced in the body,
  and must remain clear and accurate. Screenshots should be clear and free of
  unnecessary data.
- The report body is at least 5,000 Chinese characters, excluding cover, table of
  contents, and appendices.
- The recommended structure is research overview, focused industry/application
  background, one deeply reconstructed main case plus an optional comparison,
  findings, learning implications, conclusion/thanks, and optional evidence
  appendices.
- The materials distinguish observed facts, interview statements, public sources,
  and personal inference; uncertain technical implementation must remain
  explicitly unverified.
- The guidance recommends one quality observation plus one effective interview as
  a minimum, while the phase schedule separately asks for at least two substantive
  interviews or observations. This wording difference is preserved rather than
  silently converted into a new hard requirement.
- No unit, person, interview, product, model, numerical effect, paper, reference,
  or web fact may be invented. Privacy, consent, anonymization, and authorization
  boundaries are part of the academic integrity requirement.

## Start boundary

Creating the baseline does not start the course run or approve network access.
The baseline also freezes the aggregate prompt-policy version and the hashes of
the prompt-bearing policy files without copying prompt contents into the run.
After the user explicitly activates B001, the Academic Agent should prioritize the
real course outcome. Evaluation stays a sidecar; only blocking defects, data-loss
risks, security issues, or inability to continue justify a baseline deviation.
