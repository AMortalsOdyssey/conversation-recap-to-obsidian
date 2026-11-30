# Observation capture and comparison

Apply this contract to session entries, daily/weekly synthesis and monthly reviews. Select evidence by meaning, without a fixed list of products, metrics, platforms or incident types.

## Keep evidence in the right place

The Daily Note answers what changed, what was achieved and what remains unverified. Keep key metrics that support those conclusions, with the environment, time, sample and limitation needed to interpret them. Usually one or two short observation lines are enough; do not fill a quota or repeat conclusions already stated in another field.

The work item's implementation or investigation record holds the full evidence: measurement series, baselines, stage breakdowns, exact precision, runtime coordinates and verification steps. Reuse its existing section and link it once from the entry's `文档`. Do not append a second copy of evidence that is already there. IDs, full hashes, fine-grained timestamps and tool cleanup belong in that record when needed for traceability, not in the Daily Note by default.

Scan the available conversation and tool results for material measurements and observed behaviour, including negative, unchanged and inconclusive results. Before shortening the recap, verify those facts are durably retained in the linked record. Add missing evidence there first. If no suitable record exists, use the project's normal implementation-record convention when substantial evidence needs a home; for a small self-contained result, keep the necessary evidence in the entry without creating an empty document hierarchy.

Sources include logs, queries, observability exports, test artifacts, screenshots, documents and user reports. Capture what was available; summarizing does not require a new platform query. When earlier context was compacted or a source is inaccessible, preserve the known fact with that limitation. Do not claim to have reread it. Never persist credentials, raw personal data or full log dumps.

Before finishing, reconcile the concise entry with its linked measurement/evidence section. The source must preserve material measures, stage breakdowns, conditions and negative results; the Daily Note need not duplicate them. If a source is inaccessible, state the gap and retain the known essential facts rather than claiming it was checked. Do not crawl unrelated documents. A link alone is not proof that the source contains the omitted evidence.

## Evidence contract for the source record

Preserve these dimensions where relevant in the implementation record. In the concise recap, keep only those needed to interpret the selected claim; do not mechanically print every label for every fact:

| Dimension | Content |
|---|---|
| Subject and measure | Project/object, feature or resource identity, metric or behaviour name; reuse proven names across sessions and retain source aliases where needed |
| Value/state | Original precision, unit, statistic, range/bound or concrete qualitative behaviour; distinguish baseline, target and outcome |
| Time | Observation time or covered window; timezone when material; recording date if different. A note date alone does not define a measurement window |
| Conditions/definition | Environment, version, relevant resource/configuration, load/cohort; start/end boundary, inclusion/exclusion rules, numerator/denominator or sample size |
| Evidence status | Measured, user-reported, derived, estimated, target/planned or unknown; retain formula and inputs for derived values |
| Source/limits | Proven durable link/export/query or run identifier plus time/filter locator; conversation and context for feedback; uncertainty, missing context and whether independently reproduced |

Do not force irrelevant fields or invent missing ones. Mark missing information needed for interpretation or comparison as `未知` / `未记录`. Missing is not zero; a count without a population does not establish a rate. A configuration is not an observed runtime result, and a qualitative report is not a measured distribution. Preserve component/stage boundaries and whether durations overlap before combining them.

Suggested shape, with labels adapted to the evidence:

```text
对象=…；指标/表现=…；值/状态=…；单位/统计=…；时间/窗口=…；条件/口径=…；样本/分母=…；性质=…；来源=…；限制=…
```

## Write and verify

- Use `--observation` for concise additional findings; each becomes a `- **观测**:` line. The queue and renderer retain supplied text without clipping. Select and summarize before writing; do not use the unlimited field to bypass compact prose budgets or paste an evidence report.
- Group records with the relevant work item. The same source/observation repeated across replies or forked recaps is one fact; check existing entries before appending. A new window, condition, result or correction is new evidence. Explicitly link corrections to the superseded source/value while preserving historical baselines.
- Reread the saved entry and linked source together: key values and acceptance boundaries must be clear in the entry, while full measurements and conditions remain retrievable in the source. `verify-note` checks structure and counts, not readability, evidence completeness or truth.
- Omit the field if no material observation exists. Record a missing measurement when it prevents judging an important outcome; never invent the value.

## Daily and weekly synthesis

Entries are the review index; their linked implementation records are the detailed evidence source. Daily highlights synthesize outcomes without repeating observation lists. An ordinary refresh preserves entries; a user-requested cleanup may condense them after verifying the linked evidence, using the guarded `replace-daily` command. Weekly drafts carry supplied observations; polish them into key findings and source pointers. Keep limitations needed to interpret numerical claims. Do not count an entry, its source and the generated summary as independent samples.

## Compare across periods

1. Read key observations and follow linked measurement sections for the workstreams being compared, including regressions and unresolved results. A concise or absent observation field does not mean there are no metrics. The brief retains concrete handling, key points, stage progress and source links; use the full ledger for additional context and retrieve the relevant series from the implementation records instead of requiring future Daily Notes to reproduce them.
2. Match subject, metric definition, unit/statistic, environment, population and windows. Record relevant version/resource/condition changes. Convert units only when unambiguous, retaining original values. Merge aliases only when definitions agree; changed measurement boundaries form separate series.
3. Compare an early comparable baseline with a later result within the period, and separately with previous-period evidence. Use the prior review to find sources, returning to raw records when context is missing. A missing prior counterpart creates a new baseline; a previously tracked measure without a current result remains a visible measurement gap.
4. Label comparisons `可比`, `有限可比` or `不可比` with reasons. Calculate unqualified improvement only for comparable evidence. Otherwise show bounded results side by side; temporal sequence alone does not establish causality.
5. Absolute change is `after - before`; relative change is `(after - before) / before` only for a meaningful nonzero baseline. Rate differences are percentage points; relative percent change is separate. Never average rates or percentiles: combine rates only from compatible non-overlapping numerators/denominators, and recompute percentiles from underlying samples. Otherwise show separate observations.
6. Keep individual runs, selected cases, partial-month windows and whole-month aggregates distinct. Deduplicate repeated sources and overlapping windows; do not sum snapshots or cumulative counters as disjoint events. Show covered dates/sample sizes and mark current-month reviews `截至 YYYY-MM-DD`.
7. Preserve the measured/covered period independently of the writing date. Evidence retrieved later for a historical window is a dated retrospective supplement, not a new runtime improvement in the retrieval month. A new measurement after period end is a post-period supplement. Do not claim the same result as progress in two months.

Use the monthly comparison table in `monthly-goal-review.md` to retain results, non-comparability and missing evidence. Never invent a favourable trend to fill it.
