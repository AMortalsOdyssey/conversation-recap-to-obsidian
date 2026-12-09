---
name: conversation-recap-to-obsidian
description: Use when summarizing chats or existing Obsidian daily, weekly, or monthly notes into review-ready entries, daily summaries, weekly reports, monthly goal reviews, session recaps, work-item groupings, wikilinks, tags, conclusions, key points, Obsidian Bases indexes, or concise project-grouped briefs. A session recap always ends with a response-only conversation sweep in two separate blocks, “需要我答复” and “只是提醒看一眼”; empty blocks explicitly say “无”. Also use when the user says “总结会话”, “总结上周周报”, “月度 review”, “本月目标”, “可发群版本”, asks to refresh Daily Note/weekly notes, asks 还有什么遗留/漏看的, or asks to improve the recap workflow.
---

# Conversation Recap to Obsidian

This skill turns raw conversation or existing Obsidian markdown into **review-ready notes**, not generic summaries. Treat the whole source note as input content regardless of who wrote each part.

The default goal is to help the user answer:
- What were the main things done?
- What problems did those things solve?
- What were the key points?
- What conclusions or outputs matter later?
- Which notes/documents should be linked for follow-up?

## Use this skill for

- writing a structured recap of the current conversation into Obsidian
- surfacing a long session's unanswered questions, blocked steps, and unconfirmed assumptions back to the user
- appending a single session entry into a daily note
- regenerating a daily summary by reading the full daily note first
- creating a weekly report from multiple daily notes
- creating a weekly report in Obsidian and then outputting a concise group-sendable summary
- creating a monthly goal review from every Daily Note in the reporting month
- merging a multi-day thread into one weekly module
- replacing stale generated summary blocks while preserving all non-target content
- producing Obsidian wikilinks for relevant artifacts
- consolidating notes that may contain mixed content from humans, this assistant, and other AI/tools

## Core design

Split the work in five layers:

1. **Entry layer = concise work-item recap**
   - append a single session recap into the daily note
   - preserve the outcome, core problem, key change, representative metrics and acceptance boundary
   - act as the source material for later daily and weekly synthesis
   - close by sweeping the conversation for open items and reporting them in the reply, not in the note

2. **Daily summary layer = same-day aggregation**
   - read the full daily note
   - merge duplicate work threads
   - compress the day into a small number of reusable conclusions

3. **Weekly layer = detailed explanation and delivery summary**
   - connect continuing projects and deduplicate operational tasks across days
   - rank by user value, measured results and delivery milestones
   - write the detailed explanation first, then derive the three-field summary
   - save both versions in one weekly note, preserving a supplied user final

4. **Monthly goal-review layer = outcome and value synthesis**
   - inventory every Daily Note in the reporting month
   - merge cross-day work into goal-level workstreams
   - separate implementation, testing, deployment, acceptance, release, and production impact
   - map progress to player/user value, completion status, next actions, and collaboration needs

5. **Verification and review layer = durable Obsidian writeback**
   - reread saved notes after writing
   - verify `word_count` against the actual body character count
   - keep generated summary markers balanced
   - optionally create `.base` index files for browsing daily and weekly notes inside Obsidian

### Concise notes with traceable evidence

Before capturing or comparing evidence, read [references/observations.md](references/observations.md). Daily entries are for quick review: keep the result, key change, representative metrics and acceptance boundary. Store detailed measurements, deployment coordinates and verification steps once in the work item's implementation or investigation record, then link its exact section. Preserve evidence in the source; do not reproduce it all in the Daily Note.

Choose facts that change the reader's understanding of delivery, impact or next action. Do not repeat the same fact across result, handling, key points and observations. Normally one or two short observation lines suffice; additional metrics belong in the linked record unless independently important to the day's conclusion. Keep environment, sample size, units and material limitations beside the claim. The daily summary then synthesizes these entries without repeating their evidence lists.

Daily entries also supply future monthly reviews. Preserve enough context to explain the work's value, concrete handling, representative data, stage of delivery, and actual difficulty. Show difficulty through verified constraints or decisions (for example compatibility, incomplete evidence, cross-service consistency), not adjectives, command counts or inferred effort. For continuing work, use an optional `进展` / `--progress` line to connect the prior stage, today's advance, and remaining dependency. Reuse the same work-item ID and link the related source; distinguish continuation, a prerequisite, and a separate incident. Do not repeat the result or invent associations for standalone tasks.

Write complete sentences with subjects, actions and objects. A future reviewer should understand what changed and how the evidence supports it without decoding noun stacks, slashes or internal IDs. Keep numeric definitions, sample size and acceptance limits close to the claim. The `处理` field must retain the actual method and the constraint it addressed. The monthly brief retains it alongside progress so these contributions survive synthesis.

Compression is subordinate to useful meaning. Do not optimize ordinary recaps for a reduction percentage. If a user explicitly requests a percentage, verify that target but retain concrete methods, key metrics, task relationships and acceptance limits; surface a real conflict rather than producing abstract labels. Store detailed measurements once in the linked implementation record. When the Daily Note is the only source, preserve dated evidence in a linked vault-local historical record before condensing it.

For a substantial historical rewrite, review a small representative sample first. Read it as a manager: can you identify the outcome/value, the specific contribution and real difficulty, representative evidence, progression across days, and what is still unproven? Repair weak entries before applying the style to the rest. Review the generated monthly ledger as well as the Daily Notes; complete inventory and correct character counts do not establish writing quality.

Use scripts when they improve reliability. Do not avoid them just to stay “pure prompt only.”

## Obsidian companion skills

When this skill writes Obsidian content, apply these installed skill conventions as needed:

- `obsidian-markdown`: use valid properties/frontmatter, wikilinks, tags, embeds, and callouts. Use wikilinks only for durable vault-local notes or artifacts.
- `obsidian-cli`: prefer the configured vault and exact `path=` when paths are known; after writes, reread the target file instead of trusting command output.
- `obsidian-bases`: use `.base` files for index/review surfaces, not for replacing prose recaps. Keep Bases valid YAML and test with a parser when possible.
- `json-canvas`: use only when the user asks for a visual map, relationship board, or project canvas; do not add canvas files to ordinary recap flows by default.

## Daily note target

Default path:
- `daily/YYYY/MM/YYYY-MM-DD.md` (organized by year and month)
- Users may override the base directory through local config

## Mode 1: Session recap mode

Use this when the user has just finished one conversation or one work block and wants to **record a new entry** instead of refreshing the whole day.

### Session recap principle

Create a new item in the daily note as source material for later summaries.

For work with continuing goals, material metrics, milestones or follow-up dependencies, also read [references/workstream-tracking.md](references/workstream-tracking.md). Link the existing workstream, append only this session’s dated advance to its progress note with `record-progress` (populating `evolution` and `tradeoffs` when architecture or design decisions shifted), and keep the Daily Note’s `进展` line concise. Verify both destinations before archive cleanup. Standalone minor tasks do not need a new tracking hierarchy.

For multi-day, multi-compaction, multi-work-item, or deep architecture/performance evolution sessions (including 100× mega-sessions), first read [references/evolution-session-recap.md](references/evolution-session-recap.md). Run `scripts/antigravity_session_archive.py outline` (Antigravity) or `scripts/session_archive.py prepare` (Codex) to choose `standard`, `evolution_record`, or `map_reduce`. When `evolution_record` or `map_reduce` triggers, author the durable project 《演进与实施记录》 (capturing the chronological thinking path, Mermaid evolution map, why-vs-why-not decision matrix, metric baselines, and `^work-item` anchors) BEFORE writing concise per-work-date Daily Note entries and progress-ledger records so future weekly reports inherit the full reasoning rather than dry endpoint bullets.

For a Codex session recap, first read [references/session-archive.md](references/session-archive.md).
Run its prepare/read/review workflow before writing: collect the final unarchived tail,
review every saved segment, and retain sourced facts for important results, metrics,
handling, decisions and acceptance boundaries. A compacted context summary alone
does not establish coverage of the whole conversation. Pass the verified review to
`append-entry --session-review` so source coverage is checked before queueing.
Use `--json-result` to retain each queued entry id. After all entries are saved,
finish the semantic comparison and session sweep, then run `finalize-session`
as described in the reference. It rereads the saved entries and cleans only the
reviewed temporary archive, leaving a small continuation record. This is the
normal end of a successful Codex recap; it does not require a separate cleanup
request. If verification fails, keep the archive and report the reason.
If a source is unavailable, state the specific coverage gap; do not imply a complete
session recap. Other agents should use their available original records and linked
evidence; the bundled adapter currently accepts Codex JSONL only.

For the current Codex chat, `finalize-session` also invokes the local artifact
cleanup helper if installed. If the current chat's archive reports `nothing_new`,
run `python3 ~/.codex/storage-cleanup/session_artifacts.py recap` directly when
the helper is installed. Report files removed or any cleanup that could not
finish. Apply this step only to Mode 1 and to registered disposable artifacts
from earlier turns of the current chat.

### Default entry structure

```markdown
#### 事项标题 — HH:mm

- **结果**: ...
- **问题**: ...
- **处理**: ...
- **要点**: ...
- **进展**: 可选；承接什么、本日推进到哪、后续依赖，独立小任务可省略
- **项目进展**: 可选；`--tracking` 指向台账的已核验记录，供周报和月报承接
- **观测**: 必要的关键指标及样本、环境、时间和限制；无独立信息则省略
- **工作项**: [[文档#^块锚|工作项ID]] · `裸工作项ID`
- **文档**: [[...]] · [[...]]
- **标签**: #tag-a #tag-b
```

`问题` is optional and only rendered when `--problem` is supplied. Supply it whenever the item fixed something: it supplies the problem statement for later synthesis (and the legacy weekly `核心解决的问题` field). A new weekly form may describe verified capability milestones, but must not invent a solved problem from missing evidence.

`工作项` is optional and only rendered when `--work-items` is supplied. When the conversation contains work-item IDs, pass the 1-3 most important ones. If you know the source document, use a complete stable link such as `[[20260806_01_修复方案#^proj-mod-26806-4|PROJ-MOD-26806-4]]`; otherwise pass the bare ID, which is rendered as inline code instead of a phantom link. Never invent an ID, document path, heading, or block anchor.

### Session recap guidance

`观测` is optional. Use `--observation` for a concise metric or finding that adds information beyond the other fields. Before omitting detailed evidence, verify it exists in the linked implementation record; add missing material evidence there first. One source link in `文档` can serve the whole entry. The script preserves supplied text without clipping; this is a data-integrity guarantee, not permission for unlimited detail in the Daily Note.

- Prefer one concrete work item per entry.
- If the conversation truly covered multiple unrelated things, either split into 2 entries or name the entry at a higher level.
- Keep each field tight and useful; the raw entry should still be reviewable without becoming a transcript.
- The title should describe the work item, not just say “对话总结”.
- Use tags sparingly; 1-3 strong tags are enough.
- `结果` is the final outcome or durable state.
- `问题` is the user-visible symptom or the gap being closed. Keep it about what was wrong, never about the fix.
- `处理` is the shortest useful description of what changed or how it was handled. Make it a self-contained statement that names the fix, not only the root cause — a reader who sees only this line should still know what was done.
- `要点` is for 1-2 reusable decisions, constraints, or lessons. Do not paste test logs or every implementation detail.
- Keep process evidence such as tests, commits, pushes, and dirty-tree handling out of `要点` unless it is the actual lesson.
- `文档` should include only the strongest durable links, normally 1-3.
- `工作项` should point to the source document's lowercase block anchor when one is known. Prefer block links over heading links because description edits should not break the reference.
- Preserve document hierarchy: session entries belong in the raw entry section of the daily note, and the generated `## 今日总结` block should stay as a higher-level summary section near the end of the note.
- When appending an entry to a daily note that already contains `## 今日总结`, insert the new entry **before** the generated summary block, then refresh the summary if needed.

### Session sweep: open questions and easy-to-miss points

After a session recap is written and reread, **always end the final reply with a sweep of the session itself**. A long session scrolls past the user; the recap captures what was delivered, and this sweep catches what is still hanging or what went by unread. It is part of Mode 1's deliverable, not an optional extra — run it even when the recap itself went smoothly.

This sweep is **response-only**. Do not write it into the daily note unless the user asks. The daily note records what happened; this tells the user what still needs their eyes.

Skip it only for requests solely using Modes 2–4 to synthesize notes across sessions. A request to summarize the current conversation (including “总结会话”) is Mode 1 and must include both sweep blocks, even when the work also refreshes a daily, weekly, or monthly note.

#### What to look for

Walk the session from the first user message forward and collect, by evidence rather than impression:

1. **Questions asked but never answered.** An `AskUserQuestion` option the user did not pick, a list of items where the user replied about only some, an inline question that the next user message skipped past. Multi-part answers are the biggest source of silent drops — when the user answers 4 of 6 items, the other 2 vanish unless named here.
2. **Things handed back for a decision.** Anywhere the reply said "建议你自己看一眼", "留给你决定", "要不要…" and no decision followed.
3. **Blocked or refused actions.** A tool denied by permissions, a push rejected for lack of access, an API returning 401/403, a step abandoned after a failure. The user may have missed that it never completed.
4. **Stated assumptions.** Every "我按 X 理解处理了" / "默认取了 Y" that the user never confirmed. If the assumption was wrong, the work built on it is wrong.
5. **Retries and failures that ended in success.** A test, deploy, or pipeline that failed and then passed on retry. The user usually sees only the green result — name the failure count and cause.
6. **Work dropped when the conversation turned.** A mid-turn instruction or a topic change often leaves the previous thread unfinished. Say what was left where.
7. **Actions taken beyond the explicit ask.** Anything done on your own judgment — a file cleaned up in passing, a config touched, a branch deleted — that the user did not name.
8. **Numbers and conclusions that were revised mid-session.** If a count, size, or root cause was corrected later, the user may still be holding the first version. Give both and say which stands.
9. **Outputs not yet durable.** Committed but unpushed, written but undeployed, changed but unverified, created locally with no remote.
10. **Deferred items with an owner elsewhere.** Anything logged into a backlog, review registry, or badcase table during the session — name it so the user knows where it now lives.

#### Required output shape (MUST)

Every Mode 1 session recap must retain both blocks below, in this order, using these exact labels. This requirement applies to Claude and Codex equally and takes precedence over default brevity or compression preferences.

```markdown
## 本次会话遗留与容易漏看的点

**需要我答复**

1. **<一句话说清是什么>** — 出现在<大致位置：哪个环节／第几轮>。不处理的后果是<具体后果>。建议：<可执行的下一步>。

**只是提醒看一眼**

1. **<是什么>** — <为什么容易漏>。<当前状态或我的处理>。
```

- Put only unresolved matters requiring the user's answer, choice, clarification, or authorization in **需要我答复**. State what reply is needed and which step depends on it; do not turn a resolved decision or a non-blocking reminder into a new question.
- Put informational boundaries, known failures, corrections, retained artifacts, and deferred work that do not require a user reply in **只是提醒看一眼**. List each independent matter separately with its current state and impact or next action.
- If either block has no items, retain its label and write `无。` on a separate line beneath it. If both are empty, render both labels with `无。`; do not invent items to fill them.
- Never merge the two blocks, omit an empty block, or replace the sweep with a single sentence or paragraph such as “没有待答复事项；遗留提醒：……”. Even one item must stay under its own block.
- Before sending the final reply, check that both blocks are present, every real unresolved question is classified, and every empty block explicitly says `无。`. A successful note write or verification does not satisfy this response requirement.

#### Discipline

- **Every item must point back to something real in the session.** If you cannot say roughly where it happened, it does not go in the list.
- **Anything resolved later in the same session is not an open item.** Check the rest of the conversation before listing something from the middle of it.
- Separate *your* assumption from *the user's* decision. A choice the user made explicitly is closed, even if you disagreed with it.
- Rank by cost of missing it, not by when it occurred. The thing that silently breaks something goes first.
- Keep it to the items that matter — usually 2–8. A list of twenty is a second transcript and will not get read.
- Name the concrete thing: the branch, the file, the option, the number. "有些配置没确认" is not actionable; "`AUTH_PASSWORD` 还是本地那份，没确认要不要改" is.
- **If this session was compacted**, use the reviewed source archive as well as the current context. Sweep before finalizing cleanup. For stages already summarized and cleaned, follow the Daily Note references in `progress.json`; do not regenerate or reappend those stages. If part of the original material cannot be recovered, name that gap and limit the completeness claim; do not silently restrict the sweep to the latest context or ask the user to reconstruct material you can retrieve.
- Offer to log any item into a durable backlog, but only write it there when the user asks.

## Mode 2: Daily summary mode

A daily summary is **regenerable**. It is not an append-only log.

When asked to refresh the daily summary:
1. Read the full daily note.
2. Treat the whole note as usable source material regardless of whether parts were written by a person or another AI/tool.
3. Ignore only the previous generated summary block for this skill to avoid recursive self-copying.
4. Extract the day’s main work items from the note content.
5. Compress them into a concise review section.
6. Replace only the generated summary block.

### Default daily output shape

```markdown
## 今日总结

### 今日重点
1. **事项名**：结果或产出

### 关键判断
- ...

### 文档与标签
- 工作项：[[文档#^块锚|工作项ID]]
- 文档：[[...]] · [[...]]
- 标签：#tag-a #tag-b
```

### Daily writing guidance

- Prefer outcomes over chronology.
- Merge duplicate points.
- If multiple sessions worked on the same thing, describe it once more strongly.
- Keep all major same-day work visible, but compress each item to the smallest useful unit.
- The default item shape is one line: `事项名：结果或产出`.
- Every work item keeps its outcome. Items past the numbered highlight limit drop to a terser bullet, but never to a titles-only list — a bare title tells a reviewer nothing about what the item achieved.
- The script's output is a draft and you own the final block. Judge it yourself: if the ordering buries an item that actually mattered more than the ones above it, or `关键判断` ends up dominated by a single topic, save the revised block to a temporary Markdown file and apply it with `replace-summary`. Decide from the day's content, not from the script's ordering — file order reflects when entries were appended, not importance. The raw entries remain the source of truth, so a later refresh can safely regenerate it.
- Put detailed diagnosis and evidence in the linked implementation record. Both session entries and the daily summary stay concise.
- Use `关键判断` only for reusable decisions, constraints, or lessons; do not copy every key point from every entry, and skip process evidence such as tests, commits, pushes, and dirty-tree handling.
- Keep links limited to durable notes or outputs.
- Treat the entire note as evidence; do not downgrade a section just because it was written by another AI/tool.
- Ignore only the current skill's previous generated summary block when refreshing, so the summary does not recursively paraphrase itself.
- Keep the summary compact and high-density rather than long and chatty.
- Avoid semicolon-heavy mega-lines. Prefer short numbered modules and short bullets.

## Mode 3: Weekly report mode

Read [references/weekly-report.md](references/weekly-report.md) before producing or refreshing a weekly report. Produce **two versions in one weekly note**: a chaptered detailed version that explains the function, purpose, progression and actual stage of each delivery; then a summary with the three pasteable form fields. Read the configured `weekly_style_reference` when present, or a user-specified final, to learn the user's selection and expression choices. Do not copy its historical results into a new period.

Inventory the user's exact period with `scripts/weekly_review.py inventory`; read the preceding plan and the relevant [project progress records](references/workstream-tracking.md). Connect related deliveries before shortening them. Select representative metrics and milestones without mixing operational counts with improvement claims, and back online/release issue totals with a verifiable deduplicated list and status breakdown. Preserve testing/production and incomplete acceptance boundaries, then perform a separate humanizing edit: use plain cross-role wording and external release version labels, surface reusable platform interfaces (such as MCP) clearly, and keep open/plan fields focused on real blockers without prescribing another team's fix before root cause is settled. The detailed version has no fixed length cap; the summary normally targets 900–1300 visible characters, with a default 1600-character ceiling. User-specified limits take precedence.

Save and validate with `save-weekly` and `check-weekly`. New notes use `type: weekly-report`, `report_format: dual-v1`; `print-weekly --version both` returns both versions, while `print-weekly-brief` returns only the summary fields. Preserve a supplied user final verbatim apart from format conversion, mark it `summary_status: user-final`, and put comparisons or factual questions outside the two versions. Weekly generation writes locally; publishing to Feishu requires a separate user request.

The older single-form and `weekly-summary` formats remain readable. Do not use `generate-weekly-auto` to overwrite reviewed reports. Explain functions in the detailed version; keep raw logs, full test matrices and source inventories in their linked evidence records.

## Mode 4: Monthly goal review mode

Use this mode when the user asks for a monthly review, monthly goal recap, performance-review input, or a synthesis of one month of Daily Notes.

Before working, read [`references/monthly-goal-review.md`](references/monthly-goal-review.md) completely and follow its evidence, synthesis, output, writeback, and refresh rules.

Write for the reporting person's manager: rank the main deliveries, explain progress in complete connected sentences, and use concrete next steps for ongoing optimization. Keep representative metrics and their limits without repeating every workstream in multiple sections. Apply the reference's audience-focused writing process to both new reviews and full-document polishing; keep a user-requested original backup unchanged.

The script counts, the reviewer judges. Start with `scripts/recap_manager.py inventory-month --month YYYY-MM --tags … --work-item-prefixes … --keywords … --project … --out <file outside the vault>`: it reads every Daily Note of the month once, proves the coverage count, drops the generated 今日总结 blocks, splits entries into in-scope and excluded, and prints the note path under the configured `monthly_dir`. Read the excluded list first and fix the scope by rerunning, then read the `--brief` ledger end to end to form cross-day workstreams. Read retained key observations and follow the implementation-record links for relevant measurement series and acceptance boundaries. A short entry or absent observation field does not mean evidence is missing.

Treat monthly review as a high-judgment synthesis, not as a larger weekly report or a mechanical script output. Two things stay separate: a private `与上月计划的对齐` section placed after the main report by default compares last month's `下月重点动作` with what actually happened, item by item; the form's `本月目标` is synthesized from what the month actually did and never restates last month's plan. Keep code, automated tests, testing deployment, real-device acceptance, release merge, and production impact separate. A new result measured after the period ends is `月后补充（YYYY-MM-DD）`; later retrieval of a historical window remains retrospective evidence of that window, as defined in the observation contract. When the user supplies form headings or a screenshot, reproduce those headings exactly and place the directly pasteable review content first.

Do not modify source Daily Notes while generating a monthly review. After writing, run `scripts/recap_manager.py verify-note --path <monthly-note-path> --fix`, which for `type: monthly-goal-review` also checks the five form headings, reports whether the alignment section exists, recounts `source_daily_notes` from the vault, rejects `AI_SUMMARY` markers, and lists every date later than `period_end`; then reread the saved note. When refreshing an existing review, follow the consistency sweep in the reference instead of regenerating.

## Tagging guidance

Tags are optional but useful.

### Principles

- Prefer existing tags already present in the note.
- Add tags only when they improve retrieval or weekly grouping.
- Keep tags lightweight.
- Good tag sources:
  - project or product name
  - work type (`#summary-skill`, `#线上排障`)
  - technical topic (`#jwt`, `#auth`, `#obsidian`)

### Avoid

- over-tagging
- generic tags with no retrieval value
- tags that merely restate the obvious

## Safe rewrite rule

Generated daily summaries and legacy `weekly-summary` modules use markers for safe replacement. Reviewed `weekly-report` forms and monthly goal reviews must not contain these markers; update them with their guarded write/review workflows.

```markdown
<!-- AI_SUMMARY_START -->
...
<!-- AI_SUMMARY_END -->
```

Preserve all non-target content outside the markers.

## Bundled script

Use the bundled script for stable maintenance tasks:
- `scripts/recap_manager.py`

The script is publishable because it supports shared defaults plus local overrides.
Resolve configuration in this order:
1. CLI arguments
2. `config.json` next to the skill
3. built-in defaults

Concurrent session entries are first committed to a standard-library SQLite queue, then synchronously drained under one shared file lock. The queue database, WAL/SHM files, and locks default to `~/.local/state/conversation-recap/`; they must never be placed in the Obsidian vault or the skill repository. There is no daemon or third-party queue service.

### Commands

Append a session entry:

```bash
python scripts/recap_manager.py append-entry \
  --title "JWT验签修复与线上排障" \
  --problem "登录后 401，被踢回" \
  --solution "补 JWKS 公钥验签并修正 issuer" \
  --conclusion "测试和正式环境恢复正常" \
  --key-points "先确认 session claims，再加严格校验" \
  --work-items "[[docs/20260325_1_JWT修复方案#^auth-jwt-26325-1|AUTH-JWT-26325-1]]" \
  --links "app/core/auth/jwt_auth.py,deploy/config.k8s.yaml" \
  --tags "jwt,auth,线上排障"
```

For a useful additional metric, add `--observation "关键指标及值/单位；必要的环境、时间、样本与限制"`. Link the exact measurements and verification conditions once through `--links`. Supplied observations survive weekly and monthly synthesis without clipping; select concise content before invoking the command.

Manually drain any entries left pending after an interrupted process:

```bash
python scripts/recap_manager.py flush-pending
```

Refresh a daily summary:

```bash
python scripts/recap_manager.py refresh-daily-auto --date 2026-03-25
```

Apply an Agent-polished daily summary block through the shared lock. The file contains the `## 今日总结` block without `AI_SUMMARY` markers:

```bash
python scripts/recap_manager.py replace-summary \
  --date 2026-03-25 \
  --file /tmp/recap-summary-block.md
```

When the user asks to shorten or revise existing daily entries, prepare the complete revised note outside the vault, retaining all work items and necessary metrics/boundaries. Verify detailed evidence in the linked records first. Apply it through the shared lock with the SHA-256 of the note you read:

```bash
python scripts/recap_manager.py replace-daily \
  --date 2026-03-25 --file /tmp/revised-daily.md \
  --expected-sha256 <sha256-of-original-note>
```

The command saves an exact backup outside the vault and refuses a stale rewrite if another writer changed the note. On a mismatch, reread and incorporate the new content; do not merely substitute the new hash. Ordinary summary refreshes still use `replace-summary`.

Inventory the exact reporting period before writing weekly, monthly, quarterly, or annual reports (merging Daily Notes, sharded per-workstream events + frozen historical ledger, pre-period baselines, `evolution`/`tradeoffs`, outcome metrics tables, milestones, cross-workstream links, and active/archived Living Dossiers):

```bash
python3 scripts/weekly_review.py digest --start 2026-12-08 --end 2026-12-15 --period-type weekly \
  --out <session-cache>/digest.json --markdown-out <session-cache>/digest.md
# For monthly / quarterly / annual reviews, pass --period-type monthly|quarterly|annual and the full period range.
```

Record new progress events into per-workstream event shards (zero cross-workstream lock contention; frozen legacy monolithic ledger stays read-only), check/promote emerging short-line topics into long-line tracks flexibly, sync Living Dossiers (`进行中/` + `已收官/` + `00_长线项目全景与关联地图.md` + `Long-Line Workstreams.base`), and run post-write health verification:

```bash
python3 scripts/weekly_review.py record-progress --file <events.json> --recorded-on YYYY-MM-DD
python3 scripts/weekly_review.py check-promotions --days 30
python3 scripts/weekly_review.py promote-workstream --workstream "<名称>" --project "<项目名>" --reason "<晋升依据>"
python3 scripts/weekly_review.py sync-workstreams
python3 scripts/weekly_review.py verify-vault-health --days 14
```

Use `save-weekly` and `check-weekly` as described in [weekly-report.md](references/weekly-report.md). `generate-weekly-auto` is only the legacy module-report generator.

Verify a saved note and fix `word_count` if needed:

```bash
python scripts/recap_manager.py verify-note \
  --path "Memory/weekly/2026/06/2026-06-21.md" \
  --fix
```

Print a concise group-sendable weekly version from the saved weekly note:

```bash
python scripts/recap_manager.py print-weekly-brief \
  --path "Memory/weekly/2026/06/2026-06-21.md"
```

Create or refresh Obsidian Bases indexes for review:

```bash
python scripts/recap_manager.py ensure-index-base --kind all
```

This creates `.base` files under `Memory/index/` by default:
- `Daily Notes.base`
- `Weekly Reports.base`

Use these indexes as browsing/review surfaces inside Obsidian. Do not treat them as the source of truth; Daily Notes and weekly notes remain the source material.

## Important constraints

- Do not invent documents or wikilinks.
- Do not invent work-item IDs or targets. Pass complete `[[document#^lowercase-block-id|WORK-ITEM-ID]]` links when proven; pass a bare ID when the target is unknown.
- All Daily Note content writes must go through `append-entry`, `refresh-daily-auto`, `replace-summary`, or user-requested `replace-daily`. Do not use Obsidian CLI `append`/`create`, direct filesystem edits, or an editor tool to modify a Daily Note; bypassing the queue and shared lock breaks concurrent-write safety.
- Prefer documents explicitly connected to the current work item; do not sweep unrelated paths from the whole note into “相关文档”.
- Do not blindly append a second stale summary if the user asked for refresh/regeneration.
- Do not reduce weekly review into a chronological diary.
- If source notes are weak, still try to infer stable work modules from headings and structured bullets.
- Read the target note before summarizing. Other agents and sessions append to the same daily note, so it may already contain entries for today — check for an existing entry covering the same work instead of adding a near-duplicate, and give the entry a title that distinguishes it from similarly-named work already there.
- When a session spans past midnight, file each work item under the date it actually happened rather than forcing everything into today's note. Creating the earlier date's note is correct and keeps weekly synthesis accurate.
- Never end a session recap without both required sweep blocks, **需要我答复** and **只是提醒看一眼**. Keep empty blocks with `无。`, never compress the sweep into one sentence, and never invent items to fill it.
- Entry fields have character budgets (结果 120、问题 132、处理 140、要点 140、进展 160，要点 also renders at most 2 atomic points). `append-entry` **refuses over-long input and writes nothing**, printing which flag overflowed by how much and what would have been cut. Shorten that field and rerun — do not reach for `--allow-truncate`, which exists only for callers that genuinely want the old clipping behaviour. Do not move overflow into `观测`; put detailed evidence in the linked record.
- After every write, reread the saved file and confirm the fields are complete sentences.
- Preserve material evidence in the linked implementation record, including negative results and exact measurement conditions. Remove duplication and incidental detail from the Daily Note; never shorten a claim by deleting its meaningful acceptance boundary. Reread the note for quick comprehension as well as correct numbers and links.

## Success bar

A good result lets the user quickly review:
- what the major work items were
- what each item actually solved
- why it mattered
- what measured or reported states changed, under which conditions, and which baselines remain usable for later comparisons
- what durable outputs or notes exist
- which tags or themes recur across the day or week

For a session recap, it also lets the user answer: is anything still waiting on me, and did I miss something while the session scrolled by.
