# Direction knowledge contract

## Folder contract

```text
<direction>/
  direction.json
  query-preview.json
  approval.json
  execution.json
  records.jsonl
  claims.jsonl
  gaps.jsonl
  lineage.jsonl
  feedback/events.jsonl
  candidates/
  reports/frontier-map.md
  reports/evidence-matrix.json
  snapshots/<snapshot_id>/manifest.json
  releases/stable.json
```

JSON/JSONL are canonical; Markdown reports are generated views. Raw or private full text is outside this contract.

## Record schema

Required fields are `record_id`, `record_type`, `title`, `canonical_url`, `source_name`, `evidence_tier`, `review_depth`, `frontier_roles`, `access_status`, `license_status`, `summary`, `evidence_refs`, `limitations`, and `provenance`. Use dates when known.

`record_type` is `paper`, `dataset`, `experiment`, `survey`, `book`, `software`, `standard`, or `resource`. `review_depth` is `metadata_only`, `abstract_checked`, `fulltext_checked`, or `user_imported_fulltext`. Roles are `recent_core`, `foundation`, `method`, `data`, `benchmark`, `replication`, `contradiction`, `negative`, or `context`.

Optional fields include authors, venue, DOI, abstract, methods, artifacts, sample, metrics, outcomes, uncertainty, correction state, and dedupe keys.

## Claim and gap schemas

Every claim requires `claim_id`, paraphrased `statement`, `claim_type`, supporting and contradicting record IDs, scope, uncertainty, and `agent_inference`.

Every gap requires `gap_id`, description, evidence basis, nearest prior work, contrary search, feasibility, falsification test, novelty status, and risks. Default novelty is `unverified`.

## Snapshot contract

The manifest stores hashes for canonical inputs, counts by type/depth, cutoff, source coverage, validation result, status, predecessor ID, and timestamp. Accepted snapshots are immutable.
