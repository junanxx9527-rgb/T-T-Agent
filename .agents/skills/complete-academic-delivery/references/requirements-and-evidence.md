# Requirements and Evidence

## Requirement ledger

Build each entry from the original source with an ID, exact requirement,
`HARD` / `GUIDANCE` / `INFERENCE` / `UNKNOWN`, source location, short evidence,
confidence, and status. Text extracted from DOCX or PDF is not complete until
tables, images, layout-dependent pages, appendices, and scoring sheets have
been checked when relevant.

Keep explicit written requirements and template-observed properties separate.
Use `CONFLICT` when they disagree; do not silently choose whichever is easier
to implement. Use `UNKNOWN` when the source does not state a number or rule.

## Evidence register

For each claim retain source, date/version, location, evidence excerpt or
structured observation, verification status, applicable scope, and known
limitations. Preserve these boundaries:

- `FACT`: current reliable source directly supports the claim.
- `OBSERVATION`: the user or Agent directly observed the interface or output.
- `ANALYSIS`: an interpretation supported by identified facts/observations.
- `INFERENCE`: plausible mechanism or implication not directly disclosed.
- `UNKNOWN`: evidence is absent or insufficient.

For time-sensitive policy or product claims, check publication date, effective
date, current validity, and superseding sources. Contradictions remain visible.

## Readiness

Research is ready for drafting when the report's central claims have usable
evidence, important conflicts are resolved or bounded, and remaining gaps are
clearly non-blocking. Completeness does not mean collecting every possible
source or mechanically exhausting every planned test.
