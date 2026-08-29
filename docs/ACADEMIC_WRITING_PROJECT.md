# Academic Writing Project

The Academic Writing Project is a persistent, evidence-first authoring layer between T-TAgent research artifacts and document formatting.

It stores an `academic-writing-session.json`, an evidence context, an accepted manuscript spine and plan, evidence-bound section artifacts, a full-review result and a rendered Markdown report. `FACT` and `OBSERVATION` evidence are not interchangeable. Unknown evidence or reference IDs fail closed.

The module can be used with:

```powershell
python -m tt_agent.academic_writing create --project output/my-writing-project --parent-run RUN-ID --title "Title" --target-characters 6000 --minimum-characters 5000 --model gpt-5.6
python -m tt_agent.academic_writing import-evidence --project output/my-writing-project --index evidence-index.json
python -m tt_agent.academic_writing set-plan --project output/my-writing-project --input plan.json
python -m tt_agent.academic_writing add-section --project output/my-writing-project --input section-01.json
python -m tt_agent.academic_writing review --project output/my-writing-project
```

The manager does not claim that a model call occurred. The session records its execution mode so API-backed, local, fixture and supervised drafts remain distinguishable.

`minimum_characters` is project-specific and defaults to zero. A course minimum
such as B001's 5,000 characters must come from that project's requirement ledger;
it is not a universal academic-writing rule.
