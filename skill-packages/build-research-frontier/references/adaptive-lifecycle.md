# Adaptive lifecycle

## Feedback event

Record feedback only with explicit consent. Store direction ID, snapshot ID, timestamp, overall score, six dimension scores, notes, cited locations, consent, and whether it concerns domain knowledge or Skill workflow.

Dimensions are `frontier_coverage`, `source_quality`, `traceability`, `contradiction_coverage`, `actionability`, and `noise_control`, each 1–5.

## Two iteration lanes

- New/corrected domain evidence creates a candidate successor for that direction.
- Repeated workflow/search failures across directions create a candidate Skill revision.

Never propagate a domain conclusion into the generic Skill. A single event never modifies stable behavior.

## Candidate threshold

Suggest a Skill iteration when at least five consented events show the same failure family across at least two directions, or when the user explicitly requests a candidate. This permits a proposal, not release. Preserve dissent and attach event IDs.

## Evaluation and release

Freeze regression cases, make a narrow candidate with rollback pointer, run trigger/non-trigger/data/safety/degraded-source/threshold cases, compare against stable, then require explicit user acceptance. Block release for unknown-license full-text acquisition, popularity-as-quality, metadata-as-fulltext, unsourced frontier claims, one-score stable updates, or unapproved releases.
