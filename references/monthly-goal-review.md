# Monthly Goal Review

A monthly goal review is not a larger weekly report. Convert one month of evidence into a defensible statement of user value, progress, results, open gaps, next actions, and requested support.

The split of labour is fixed: **the script counts, the reviewer judges.** `inventory-month` proves which Daily Notes exist and flattens every structured entry into a private ledger; the reviewer merges, weighs, labels and writes.

## Contents

- [1. Establish scope and inventory the source](#1-establish-scope-and-inventory-the-source)
- [2. Synthesize by goal-level workstream](#2-synthesize-by-goal-level-workstream)
- [Writing for the reporting audience](#writing-for-the-reporting-audience)
- [3. Produce the review form and private alignment note](#3-produce-the-review-form-and-private-alignment-note)
- [4. Add evidence after the pasteable review](#4-add-evidence-after-the-pasteable-review)
- [5. Write back safely](#5-write-back-safely)
- [6. Refresh an existing review](#6-refresh-an-existing-review)
- [Success bar](#success-bar)

Read [observations.md](observations.md) for the shared evidence and comparability contract before inventorying or refreshing a review.

## 1. Establish scope and inventory the source

1. Resolve the reporting month, the project or goal, the form headings, and the destination from the user request and any screenshot. Without a screenshot, use the default headings in section 3.
2. Read `<workstream_dir>/00_长线项目全景与关联地图.md`, active Long-Line Living Dossiers (`<workstream_dir>/<workstream>.md`), and run `weekly_review.py digest --start YYYY-MM-01 --end YYYY-MM-DD` alongside the relevant [project progress records](workstream-tracking.md) for dated milestones, cross-workstream links, `evolution`/`tradeoffs`, carried-forward actions, and metric baselines; follow their source records when facts are unclear. The tracker and living dossiers complement, rather than replace, the full Daily Note inventory. Read the previous month's review if one exists and keep its `下月重点动作` and key observations/baselines at hand. Plans feed alignment; observations feed the separate metric comparison. Follow their sources when definitions or windows are missing. The plan feeds the private alignment section (section 3), **not** this month's `本月目标`. Never let a planned item silently disappear between months.
3. Build the ledger with the script, writing it **outside the vault** (the scratchpad or a temp dir):

   ```bash
   python3 scripts/recap_manager.py inventory-month --month 2026-08 \
     --tags app,backend,checkout --work-item-prefixes CORE,PLAT \
     --keywords 结算,gateway,worker --project MyProject \
     --brief --out /path/outside/vault/ledger-brief.md
   python3 scripts/recap_manager.py inventory-month --month 2026-08 ... --out /path/outside/vault/ledger.md
   ```

   - Scope rules are OR-ed: a tag (matched by prefix, so `结算` also catches `结算服务`), a work-item domain prefix, or a title keyword puts an entry in scope. No rule means everything is in scope.
   - The header proves coverage: the count and dates of every Daily Note found, notes with no structured entries, and how many entries were included versus excluded. Copy the count into `source_daily_notes`; do not count by hand.
   - The generated `今日总结` block is dropped automatically. Only what the sessions themselves recorded feeds the ledger.
4. Read the **excluded list first** and fix the scope before reading anything else. Any excluded title that belongs to the goal means a tag, prefix, or keyword is missing; rerun rather than adding it by hand. Whatever stays excluded gets named in the review as deliberately excluded work.
5. Read the `--brief` ledger end to end: it retains title, 结果, 处理, 要点 (including acceptance boundaries), 进展, 工作项, supplied key observations and source links. Use 处理 to recover the concrete contribution and verified constraints, and 进展 plus work-item IDs to connect stages without counting the same delivery twice. Read the full entry and its implementation-record links for relevant measurement series, conditions, regressions and acceptance boundaries. A missing observation field is a prompt to check the source, not proof of absent metrics. Inspect in-scope legacy or unstructured material as needed. Do not require every detailed observation to be copied into a Daily Note for later retrieval.
6. Follow durable links when they resolve an ambiguity, supply missing metric context or prove an important artifact. Prefer live notes, code, logs, deployment state, and acceptance evidence over memory.
7. Keep private working notes with these fields while reading; they never go into the final review:

   ```text
   workstream | dates | user/core problem | result/output | artifact |
   code | automated tests | test deployment | device acceptance |
   release/production | open gap | needed collaborator
   ```

## 2. Synthesize by goal-level workstream

- Merge the same initiative across dates. Do not organize the review as a chronological diary.
- Rank workstreams by user/player value, importance of the solved problem, delivery maturity, duration, and decision weight.
- `本月目标` describes what the month actually pursued. Use the user's stated goal when one was given for the month; otherwise synthesize it from the ledger as `玩家/用户价值 → 核心问题 → 具体目标` and say so. Do not copy last month's plan into it: the plan and the reality are compared separately in the alignment section.
- Choose an honest completion label: `已达成`, `阶段性达成`, `推进中`, or `未启动`. Use a percentage only when a defined denominator or agreed milestone plan makes the number defensible.
- Keep these states separate: code implemented, automated tests passed, test environment deployed, real-device/business acceptance passed, client release merged, production impact measured.
- Never convert a test deployment into player impact. Never convert a target, plan, or pending acceptance into a completed result.
- Preserve quantitative baselines, targets, and measured outcomes. State explicitly when a target still lacks a comparable post-change measurement.
- Attribute observations to their measurement/covered period using the shared contract. New measurements after `period_end` appear only as `月后补充（YYYY-MM-DD）`; a later retrieval of historical data is labeled as retrospective evidence of its original window. Do not claim one result as progress in two months. For an unfinished month, label the cutoff and compare matching windows or state the limited comparability.

## Writing for the reporting audience

默认写成汇报人向上级提交的工作月报。读者应先看清本月最重要的交付、实际效果和下一步重点，再按需查阅证据。以下写法同时适用于新建月报和润色已有月报。

### 先判断重点，再组织文字

1. 先核对事实，分清已完成的工作、指定样本中的效果和后续动作。润色时以现有月报及用户修订为基础，不重新拼接所有日报，也不补入后续月份的成果；只有重要事实不清楚时才回查来源。
2. 按用户价值、交付结果和对后续工作的影响排列工作项。将同一目标下的排查、修复、发布和复测合并表达，通常形成 3–4 个重点；不要为凑数量拆分或合并无关事项。工作投入和技术复杂度可作背景，不能代替结果成为重点。
3. 开头用一个短段落说明本月主要推进什么、最重要的交付是什么，以及接下来继续优化什么。正文依次承接这些重点，避免开头讲一组事项、正文又换一套主线。
4. 每个重点先说明谁完成了什么、解决了什么问题，再用最有代表性的事实或数据支持，最后交代直接相关的后续动作。次要过程和技术细节放到来源或附注，不逐批罗列方案编号、函数名、提交与发布坐标。

### 用完整句子表达进展

- 采用自然的汇报人口吻。个人月报可用“我”，团队月报按实际主体用“我们”或具体团队；不要据此扩张个人贡献。每句话应有明确主体、动作和对象，前后句应存在解释、因果或递进关系。
- 标题概括一项进展，段落解释这项进展。不要用名词、短语、斜杠、箭头或分号堆叠代替叙述；结构模板只供思考，不原样写成正文。
- 对已取得进展、还需完善的工作，采用“已取得什么进展，后续持续优化什么”的表达。例如“性能与成本已有改善，优化工作持续推进”。不要把“尚未证明能够稳定达标”“尚不能认定整体目标达成”作为标题或反复出现的总结句。
- “持续优化”“持续推进”应接具体对象或动作，不能成为空泛收尾。实际未启动、验收未通过、生产事故和阻断依赖仍需如实说明；不要通过润色把它们改成已完成。将样本数量、环境、统计范围和待复测内容放在对应事实附近，避免整篇反复作否定判断。
- 使用平实、明确的动词，删除宣传式评价、刻意拔高和没有信息的过渡句。只在少数核心结论上加粗，不把每句话都写成强调句。

### 压缩重复，保留可对比的数据

- “本月目标”说明工作方向；“完成情况”说明主要交付；“解决效果”集中呈现效果和关键指标；“下月动作”说明下一步优先级。各节分工清楚，同一事实不在每节完整复述。允许开头点出亮点，正文再给依据。
- 指标保留数值、时间、单位、比较对象和必要限制。不同统计范围、结束点或环境的数据分开表达，不能为了突出成绩而强行计算改善幅度。
- 正文只保留支撑判断的代表性数据，其余有效观测留在有精确链接的指标附录或原始记录中。证据完整不等于正文重复；精简版不能成为唯一的数据副本。
- 计划对齐、次要事项和技术证据默认放在正文之后；Obsidian 可用折叠附注降低阅读负担。不要为了固定模板增加重复表格，也不把本次压缩比例或字数变成以后每篇的硬指标。

### 交付前按读者视角回读

先只读开头和各级标题，检查能否看清本月重点；再逐段检查主体是否明确、上下文是否连贯、有无重复和术语堆叠。最后核对数字与状态，确保删掉的是冗余表达，保留下来的是实际进展、必要限制和下一步动作。

## 3. Produce the review form and private alignment note

### 与上月计划的对齐（自留，不进表单）

When a previous month's review exists, compare its plans with actual progress. Place this private section after the main report by default, optionally as a collapsed Obsidian callout; follow an explicit user preference for another placement. Keep it factual and concise. A short paragraph is enough when the plan is simple; use the following table when item-by-item comparison helps:

```markdown
## 与上月计划的对齐（自留，不进表单）

| 上月规划的动作 | 本月实际做了什么 | 对齐判断 |
|---|---|---|

**计划外但占了大量精力**：…

**对齐总评**：…
```

- Account for every prior planned action and preserve its original metrics in the evidence or linked prior review. When using a table, use one row per action with dated facts and a concise judgment such as `达成` / `部分对齐` / `未启动` / `偏离`.
- List unplanned work that consumed real effort, and say whether it was a product insert, an incident, or a precondition of a planned item.
- Explain the main reasons for plan changes and any item that has slipped two months in a row. Count completion labels only when the categories are consistent and the count helps the reader.

### The form

When the user supplies form headings, reproduce them exactly. Otherwise use this default order:

```markdown
## 本月目标

## 本月目标完成情况

## 解决效果

## 下月重点动作

## 需要协同支持的事项
```

Write the first four sections so the user can paste them directly into a performance-review form.

### 本月目标

- Lead with player/user value.
- State the core problem being solved.
- Name the goals the month actually pursued, synthesized from the ledger, and say that they were derived from the month's work; point to the alignment section for the plan-versus-reality comparison.
- Keep it at the level of outcomes the month was after, not a list of technical tasks; but never restate last month's plan as if it had been this month's goal.

### 本月目标完成情况

- Lead with the main delivered result and describe ongoing work through its concrete next steps, using the writing guidance above.
- Group progress into a few ranked cross-day workstreams.
- For each workstream, name the durable result or output and its strongest delivery evidence.
- Distinguish completed work from testing-only, pending acceptance, and planned follow-up.
- Do not repeat the plan-versus-reality accounting here; it lives in the alignment section.

### 解决效果

- Describe `before → after → why it matters` from the user or business perspective.
- State the evidence scope, such as automated tests, testing, selected device cases, release, or production metrics.
- Do not claim broad business impact without production data.

### 下月重点动作

- Express each item as `价值/体验 → 未解决问题 → 重点动作 → 验证指标`.
- Prioritize closing acceptance and measurement gaps before starting unrelated expansion.
- Carry forward incomplete targets explicitly instead of silently resetting them.

### 需要协同支持的事项

- Name the function or team, the exact decision/resource/access needed, and why it blocks or accelerates the goal.
- Prefer concrete asks such as an acceptance matrix, stable test accounts/devices, provider retry policy, release window, or production metric access.
- Avoid vague requests such as “加强协同” or “希望支持”.

## 4. Add evidence after the pasteable review

Add only the evidence surfaces that help review and correction. These are options, not mandatory duplicate sections: a compact metric table may live under `解决效果`, and a separate workstream table is unnecessary when it only repeats `完成情况`. Keep detailed evidence after the main report or behind precise source links:

```markdown
## 事实依据与进展归并

| 工作主线 | 本月代表性进展/产出 | 状态判断 |
|---|---|---|

## 关键指标与表现对比

| 对象 / 指标或表现 / 口径 | 上月基线（窗口） | 本月前期 → 后期（窗口） | 月内变化 / 环比 | 可比性与限制 | 来源 |
|---|---|---|---|---|---|

## 月度日报来源
```

- Build the comparison table from the shared observation contract. Retain material quantitative results, qualitative capability/behaviour changes, regressions and unmeasured prior targets. Show current values even without a comparable prior baseline; say `新增基线`, `本月未测` or `口径不一致` as appropriate. Compare within-month changes and previous-month evidence separately. Do not silently select the best run or label a single sample as a monthly aggregate. If no material evidence exists, state the gap instead of inventing rows.
- The form's `解决效果` uses only conclusions supported by this table. Keep full conditions and source pointers here so next month can reuse the evidence. A table row alone is not proof of comparability.
- For a new synthesis, preserve the ledger's `日报来源链接` so every counted Daily Note is linked. For a polished derivative, a proven link to the unchanged original's source section may carry that inventory without repeating the full link list.
- State the exact source-note count, the scope rules used, and the intentionally excluded workstreams by name.
- Link only proven durable artifacts. Never invent a document, work-item ID, heading, or block anchor.

## 5. Write back safely

1. Use the user-provided destination. Otherwise write to the `monthly_dir` configured in `config.json`; the `suggested_note_path` printed by `inventory-month --out` is that path. Create the directory if it does not exist.
2. Use frontmatter with at least `title`, `date`, `type: monthly-goal-review`, `period_start`, `period_end`, `status`, `source_daily_notes`, `word_count`, and useful tags. Add `project` when the scope is project-specific. `date` is the authoring date and never changes afterwards; refreshes stamp `updated`.
3. Do not add `AI_SUMMARY` markers anywhere in the note. It is a reviewed artifact, not a disposable generated block.
4. Do not modify source Daily Notes while creating or refreshing the monthly review.
5. Run `verify-note --path <note> --fix`. For a `monthly-goal-review` note it reports, beyond `word_count` and markers:
   - `required_headings_ok` / `missing_headings`: the five form headings;
   - `has_alignment_section`: whether `## 与上月计划的对齐` is present (expected whenever a previous month's review exists);
   - `source_daily_notes_ok` / `actual_source_daily_notes`: recounted from the vault, corrected by `--fix`;
   - `no_summary_markers_ok`;
   - `post_period_dates`: every ISO date in the body later than `period_end`. Review each date: label new post-period results `月后补充（…）` and historical-window retrievals `追溯补充（…，覆盖窗口 …）`; preserve the observation period rather than moving historical data into the retrieval month.
6. Reread the comparison table against source observations and check arithmetic, deduplication, missing prior metrics, units and evidence status. The script does not verify these semantic claims. Confirm no sentence is truncated, no target is mislabeled as achieved, and testing, deployment, acceptance, release, and production claims remain distinct.

## 6. Refresh an existing review

A human-reviewed monthly note is authoritative. On refresh, preserve user corrections and revise only the requested sections; never regenerate the whole note from Daily Notes.

When the user requests overall polishing, rewrite the whole report using the audience-focused process above while preserving its facts and priorities. If the user asks to retain the original, create a clearly named derivative beside it, link back to the original, and verify that the original is unchanged. Apply subsequent wording corrections to that derivative rather than creating a new backup on every turn. Do not automatically replace or mark the original superseded without the user's request.

Every partial edit ends with the same consistency sweep, because a fact added to one section is usually contradicted by four others:

1. the opening summary and private alignment note, if the fact changes either;
2. the matching workstream under `本月目标完成情况`, including its actual validation scope and next steps;
3. `解决效果` and `下月重点动作`, if the new fact changes what is proven or what is next;
4. the matching evidence or metric table, wherever placed, including any changed baseline, window or comparability judgment; do not add a duplicate table just to perform this check;
5. frontmatter `status`, and `updated` (stamped by `verify-note --fix`);
6. dates later than `period_end` are labeled as post-period results or retrospective retrievals with their original covered windows, using the shared observation contract.

Then run `verify-note --fix` and reread.

## Success bar

A strong monthly review lets a manager understand, without reading the diary:

- the player/user value pursued;
- the most important real progress and durable outputs;
- what changed, which measurements or reported behaviours support it, and what can be compared within the month and with last month;
- what is genuinely complete versus still awaiting acceptance or measurement;
- what next month should close;
- separately, for the user's own eyes, what last month asked for and what actually happened to each item;
- exactly which cross-team support is needed.
