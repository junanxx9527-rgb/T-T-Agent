---
name: complete-academic-delivery
description: Complete evidence-grounded academic reports, course projects, papers, or major revisions from source requirements through T-TAgent DOCX formatting and final acceptance. Use when content, citations, a controlling template, and delivery quality must be coordinated; do not use for format-only repairs or one-off fact questions.
---

# Complete Academic Delivery

Treat the accepted academic artifact as the outcome. Process notes, searches,
and evaluator traces are supporting material, not substitutes for the work.

## Ownership

- Codex owns requirement interpretation, research judgment, evidence synthesis,
  planning, drafting, and revision.
- T-TAgent is the only owner allowed to mutate the final DOCX format. Route
  formatting through its deterministic inspect, staged repair, reinspection,
  template-fidelity, PDF export, and audit facilities.
- Reviewers, evidence checks, and prose checks may report or propose changes;
  they must not silently rewrite another owner's canonical artifact.
- Preserve user sources and accepted checkpoints. Keep one clear current
  deliverable and use checkpoints only at explicit review boundaries.

## Route by current need

1. If requirements are not yet source-grounded, read
   [requirements-and-evidence.md](references/requirements-and-evidence.md).
2. For full drafting, major revision, or material-to-report conversion, read
   [writing-contract.md](references/writing-contract.md).
3. When the accepted text must become a DOCX or the user supplies a template,
   read [format-acceptance.md](references/format-acceptance.md).

## Non-negotiable gates

- Distinguish `FACT`, `OBSERVATION`, `ANALYSIS`, `INFERENCE`, and `UNKNOWN`.
  An AI product response proves only the observed output until independently
  verified.
- Every material factual claim must resolve to known evidence; a citation is
  not proof that the cited source entails the wording.
- Never invent course requirements, interviews, fieldwork, results, citations,
  page limits, word counts, or minimum sample sizes.
- Written requirements and the controlling template are separate authorities.
  Record conflicts and ask only when the conflict changes the deliverable.
- Do not declare formatting complete from rule-checker zero alone. Final
  readiness requires deterministic rule inspection, template-fidelity review,
  rendered Word/WPS or PDF page inspection, and artifact readback.
- If render inspection or user acceptance cannot be performed, report
  `已修改，尚未验收` and name the missing gate.

## Completion

Deliver the requested artifact first, followed by a compact readiness summary:
current canonical file, passed gates, unresolved blockers, non-blocking gaps,
and the evidence/format audit locations. Do not expose internal trace volume
unless it affects the user's decision.
