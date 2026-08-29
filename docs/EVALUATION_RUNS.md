# Real-task Evaluation Runs

## Purpose

An Evaluation Run observes a real Academic Agent task without changing the
research, writing, search, citation, language, or DOCX engines being evaluated.
It is a sidecar around the existing project sessions. A run root can contain
normal child projects such as `research/`, `format/`, and `language/`; the
workspace service walks upward from each child to the shared run root.

## Persistent files

- `evaluation-run.json`: run identity, status, stage list, baseline, source files,
  and baseline deviations.
- `baseline-files.json`: hash manifest of the Agent source used for the baseline.
- `evaluation-trace.jsonl`: observable messages/actions and redacted tool-call
  summaries. It does not contain hidden chain-of-thought.
- `evaluation-issues.json`: Candidate and Confirmed Issues with evidence links.
- `evaluation-interventions.json`: confirmations, corrections, and takeovers.
- `evaluation-failures.json`: typed failures, recovery, and final impact.
- `evaluation-artifacts.json`: artifact path, SHA-256, version, stage, and inputs.
- `evaluation-stages.json`: lightweight stage snapshots.
- `reports/<benchmark>-evaluation-report.md`: human-readable export and the
  evidence-led Postmortem scaffold.

Raw Trace and Issue Log are deliberately separate. A successful tool call is not
an Issue, and an output-quality problem may be an Issue even when no exception was
raised.

## Lifecycle

1. `evaluation create` freezes a `ready` baseline. It records the Git commit and
   branch, dirty status, diff hash, source manifest hash, Agent version,
   prompt-policy file hashes and their aggregate prompt version, model
   configuration state, and course-source hashes.
2. `evaluation activate` starts the real run. Only active runs receive automatic
   workspace RPC trace records.
3. Existing Agent projects are created below the run root. Their own session and
   approval rules remain authoritative.
4. `/issue <description>` in a child-project conversation creates a Candidate
   Issue linked to recent observable context. Explicit correction phrases also
   create a Human Intervention and a Candidate Issue; they do not automatically
   prove a defect.
5. `evaluation snapshot` saves a stage checkpoint. `evaluation report` may be run
   at any time. `evaluation complete` closes the run and exports the final report.
6. The final report produces evidence for an improvement proposal. It does not
   authorize modifying the Agent.

## Privacy and integrity

- Parameters and results are recursively redacted for API keys, tokens,
  Authorization headers, passwords, cookies, secrets, and credentials.
- Long strings are reduced to character count, SHA-256, and a short preview.
- The run stores observable inputs, outputs, public plans, tool summaries, errors,
  files, artifacts, feedback, and state changes only.
- The run does not collect environment dumps or hidden model reasoning.
- Course materials are referenced by absolute path, size, timestamp, and SHA-256;
  the original files are not copied or modified by baseline creation.

## Known boundary

Automatic tool tracing covers allowlisted calls through the React/WebView2
workspace service, which is the formal product entry. Existing domain sessions
remain the detailed authority for inner format stages, research-provider attempts,
model requests, and language decisions. Shell commands or third-party actions
performed outside T-T Agent must be added explicitly as Trace, Failure,
Intervention, or Artifact records when they matter to the benchmark.
