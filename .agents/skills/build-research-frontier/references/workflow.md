# Workflow

## 1. Scope before search

Translate the direction into a bounded research object: working definition, adjacent concepts, questions the knowledge base must answer, inclusions, exclusions, populations, tasks, methods, domains, languages, geography, and expected outputs. Default to the most recent 24 months plus explicitly selected foundations.

If the phrase is broad, create a map first and ask the user to choose only when different scopes would materially change the result. Do not silently equate “AI” or another broad label with one subfield.

## 2. Build a query lattice

Combine canonical terms, synonyms, acronyms, translations, mechanisms, tasks, domains, evaluation terms, benchmark/data terms, replication/failure terms, known authors, venues, labs, standards, projects, and noise-reducing exclusions.

Store exact queries, platforms, intended fields, limits, dates, and content depth in `query-preview.json`. Hash it before approval. Any change invalidates the approval.

## 3. Search in passes

- **Orientation:** vocabulary, venues, surveys, and seed works.
- **Expansion:** citations, references, authors, labs, benchmarks, data, software, and official project pages.
- **Adversarial:** failures, negative results, replications, contradictions, retractions, and benchmark leakage.
- **Freshness:** recent proceedings, preprints, dataset/code releases, and standards updates.
- **Closure:** revisit uncovered evidence lanes until a stopping rule is met or record why they remain open.

Deduplicate by DOI, repository ID, canonical URL, normalized title, and content hash. Preserve materially different versions.

## 4. Select a portfolio

Score candidates on relevance, evidence strength, recency where relevant, methodological contribution, artifact availability, independence, and contradiction value. Citation count and social attention support discovery only.

The normal 10–20 paper core must contain multiple roles. A portfolio containing only recent positive papers fails review.

## 5. Extract evidence

Capture only what reviewed material supports. Distinguish metadata, abstract statements, full-text findings, and Agent inference. Link claims to evidence IDs and retain contrary evidence.

For experiments and surveys capture design, sample or environment, intervention/comparison, measures, analysis, outcomes, uncertainty, limitations, artifacts, and replication status when available. Unknown fields remain unknown.

## 6. Synthesize and freeze

Build a frontier map, evidence matrix, methods/data inventory, contradiction ledger, and gap register. Every gap needs an evidence basis, nearest prior work, contrary search, feasibility notes, and a falsification test.

Run validation, create a content-addressed snapshot, and label it `candidate`. Human acceptance promotes a candidate. Refreshes never overwrite an accepted snapshot.
