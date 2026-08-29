---
name: build-research-frontier
description: Build or refresh a local, traceable research-frontier knowledge base from a user-supplied research direction. Use when the user asks to investigate a field, identify frontier papers, datasets, experiments, surveys, books, software, benchmarks, contradictions, or research gaps and preserve the results for later Agent use. Do not use for paper formatting, prose polishing, or a one-off answer that the user does not want persisted.
---

# Build Research Frontier

Turn one research direction into a versioned capability folder for the Agent. Treat “frontier” as an evidence portfolio, not a popularity ranking. Preserve source provenance, uncertainty, negative evidence, access limits, and freshness.

## Route the request

1. Require a direction. If it is missing, ask one concise question and stop.
2. Classify the operation as `build`, `refresh`, `inspect`, `score`, or `propose-iteration`.
3. Read `references/workflow.md` for every build or refresh.
4. Before networking, read `references/source-policy.md` and produce a query preview.
5. Before writing records, read `references/knowledge-contract.md`.
6. For scoring or iteration, read `references/adaptive-lifecycle.md`.

Default to `local-data/academic-directions/<direction_id>/` in the current repository. Keep this mutable direction layer separate from the fixed basic academic knowledge base.

## Enforce the execution boundary

Split each run into three visible phases:

1. **Local preparation** — define scope, exclusions, query lattice, evidence lanes, source plan, time window, and stopping rules. Create `query-preview.json` without networking.
2. **Explicit approval** — show the exact queries, platforms, intended data, and limits. Ask for approval. Any changed preview invalidates prior approval.
3. **Network execution** — search only after approval, then save structured metadata and paraphrased evidence. Do not inherit approval from another research session.

Never scrape authenticated pages, bypass paywalls, reuse a signed-in session without explicit authorization, or mass-download copyrighted books or papers. Treat CNKI, Wanfang, and similar unconfirmed platforms as user-export-only RIS sources. Metadata is not full-text reading.

## Build the frontier portfolio

Cover distinct evidence lanes rather than returning only highly cited papers:

- recent core work and current venue activity;
- foundational work needed to understand the frontier;
- methods, datasets, benchmarks, software, and reproducibility artifacts;
- experiments, protocols, survey instruments, and reported outcomes;
- contradictions, null/negative results, replications, and limitations;
- books, standards, official tutorials, and authoritative background resources;
- open questions and candidate research gaps, each with a falsification route.

For a normal direction, target a curated core of 10–20 papers plus supporting artifacts. Expand only when the scope or evidence diversity requires it. Popularity is a discovery signal, never a quality label.

## Use the deterministic controller

Use `scripts/frontier_lab.py` for project state and validation. Run `--help` before first use. The controller never performs network access. `begin-execution` consumes the one-time approval and records the exact preview hash immediately before the Agent performs approved searches.

```powershell
python .agents/skills/build-research-frontier/scripts/frontier_lab.py init --root local-data/academic-directions --direction "agentic AI" --direction-id agentic-ai
python .agents/skills/build-research-frontier/scripts/frontier_lab.py approve-preview --project local-data/academic-directions/agentic-ai --actor user
python .agents/skills/build-research-frontier/scripts/frontier_lab.py begin-execution --project local-data/academic-directions/agentic-ai
python .agents/skills/build-research-frontier/scripts/frontier_lab.py ingest --project local-data/academic-directions/agentic-ai --input records.jsonl
python .agents/skills/build-research-frontier/scripts/frontier_lab.py snapshot --project local-data/academic-directions/agentic-ai
python .agents/skills/build-research-frontier/scripts/frontier_lab.py validate --project local-data/academic-directions/agentic-ai
```

## Synthesize without overclaiming

Generate `reports/frontier-map.md` and `reports/evidence-matrix.json` from stored records. Clearly label review depth, sourced facts, source-reported claims, Agent inference, contradictions, cutoff date, and freshness. Do not claim comprehensive coverage, novelty, reproducibility, or “best” without local evidence.

## Learn from user scoring safely

Record user feedback only with explicit consent. Use six 1–5 dimensions: frontier coverage, source quality, traceability, contradiction coverage, actionability, and noise control. A single score creates an event, not a Skill update.

Generate a candidate iteration only when the evidence threshold in `references/adaptive-lifecycle.md` is met or the user explicitly requests one. Evaluate candidates against the frozen cases under `.skill-lab/analyze-and-create-skills/evals/`. Release only after validation and explicit user acceptance; keep the prior stable version and rollback pointer.

## Completion contract

Finish with the exact direction folder and snapshot ID, query cutoff and sources accessed, counts by type and review depth, unresolved gaps and blocked sources, validation result, candidate/accepted status, and a short request for the user’s six-dimension score.
