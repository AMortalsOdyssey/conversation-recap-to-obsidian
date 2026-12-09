# conversation-recap-to-obsidian

A publishable skill for turning conversations or existing Obsidian notes into high-value daily and weekly review notes.

## What it does

- Turns a single conversation into a structured entry inside today’s daily note
- Preserves supported Codex conversation and work-tool text before compaction, then checks every saved stage before writing a session recap
- Ends every session recap by sweeping the conversation and reporting, in the reply, what is still waiting on you and what you likely scrolled past
- Serializes concurrent session entries through a local SQLite WAL queue and shared file lock
- Reads all entries from the current day and generates a **daily summary**
- Inventories the exact reporting period and writes a three-field **weekly report**, grouped into continuing projects and operational tasks, with a detailed explanation and a summary saved in one note
- Keeps sourced, dated project progress records for cross-session milestones, metric baselines and next actions; concurrent appends are locked and idempotent
- Carries stable work-item links through the entry, daily-summary, and weekly-report layers
- Verifies saved notes by checking generated-section markers and `word_count`
- Prints a concise group-sendable weekly version from the saved weekly note
- Creates optional Obsidian Bases indexes for daily notes and weekly reports
- Treats the whole note as usable source material, regardless of whether parts were written by a human, Claude Code, OpenClaw, or another AI/tool
- Rewrites only the generated summary block and leaves the rest of the note untouched

## Who this is for

This skill is useful if you:
- work with AI for many rounds every day and want to keep what matters
- want your conversations to become durable Obsidian notes instead of disappearing in chat history
- care more about reviewable work logs than generic chat summaries

## Everyday usage

| You say | Effect |
|---|---|
| `/summary` or `summary` | Summarize the current conversation, append one `####` entry to today’s daily note, and report the session’s open items in the reply |
| `/summary daily` or `daily` | Read all entries from today and regenerate the daily summary at the end of the file |
| `/summary weekly` or `weekly` | Read the exact period, connect the prior plan, then save detailed and summary versions together |
| `weekly brief` | Print a short weekly version suitable for sending to a group chat |

## A typical day

1. You finish one development session → say **summary** → one `####` entry is appended, and you get back a short list of anything still unanswered  
2. Later you fix a bug → say **summary** again → a second `####` entry is appended  
3. At the end of the day → say **daily** → the skill reads the day’s entries and regenerates the daily summary  
4. On Friday or Monday → say **weekly** or **last week** → the skill reads the week’s daily notes and generates a grouped weekly report

## Key behaviors

- **Daily summaries are regenerable**: if you add new entries after generating a daily summary, run **daily** again and the old summary will be replaced instead of duplicated
- **Handwritten content stays safe**: the skill only replaces the generated summary block and does not overwrite the rest of the note
- **Weekly reports emphasize outcomes**: merge continuing projects, deduplicate incidents, distinguish testing from production, retain meaningful metrics and perform a separate humanizing edit. See [weekly report](references/weekly-report.md) and [project progress](references/workstream-tracking.md).
- **Three-layer structure**: raw entries → daily summary → weekly report
- **Concurrent appends are durable**: `append-entry` commits to SQLite first, then blocks until its entry is flushed to Markdown; an interrupted flush leaves the row pending for the next run
- **Compacted sessions retain their sources**: native Codex hooks keep private, incremental archives under `~/.local/state/conversation-recap/sessions/<session-id>/`. Before a recap, capture the final tail, review all segments, and save source-backed `facts.json` / `facts.md`. `append-entry --session-review` verifies that review and retains its reference in the local queue. Hooks do not generate a model summary or write a Daily Note. Install, storage and verification: [session archive reference](references/session-archive.md).
- **Successful recaps release their temporary storage**: after all saved entries are compared with the reviewed facts, `finalize-session` rereads them and removes only the summarized archive range. A small `progress.json` keeps the continuation offset and Daily entry references. Later captures contain only new material; the source chat, saved Daily Notes and newer pending segments are preserved. Interrupted cleanup is recoverable and repeated finalization is harmless.
- **No background service**: queue draining happens inside `append-entry`, with `flush-pending` as a manual recovery command
- **Long sessions do not swallow open items**: after the entry is written, the skill rechecks the conversation for questions you never answered (the classic case: you reply to 4 of 6 items), assumptions it made on your behalf, steps blocked by permissions, retries that failed before they passed, work dropped when you changed topic mid-turn, and numbers it revised later. Findings are split into *needs your reply* and *just so you see it*, each naming the concrete branch/file/option and where it came up. This is report-only — it never goes into the note unless you ask — and when there is nothing, it says so in one line instead of padding the list
- **Concise notes, traceable evidence**: keep key metrics and acceptance boundaries in each entry; retain detailed evidence once in the linked implementation record. `--observation` preserves the concise findings you supply without clipping. Weekly/monthly reviews follow source links for full measurements. See `references/observations.md`. User-requested daily rewrites use `replace-daily` with a backup and an expected source hash.
- **Session entries support later reviews**: use concrete `结果` / `处理` / `要点`, plus `问题` when something was fixed and `进展` when a task continues across stages. Preserve the actual method, key measurements and acceptance limits; concise wording must not erase how the work was done.
- **Nothing is dropped silently**: a supplied `--problem` is persisted (it is the only source for the weekly `核心解决的问题` field), an entry whose fields exceed their budget is **refused before anything is written** rather than clipped, and every daily item keeps its outcome instead of collapsing into a titles-only list
- **Daily summaries are scannable**: the generated block uses `今日重点` / `关键判断` / `文档与标签` instead of long semicolon-heavy lines
- **Saved notes are verifiable**: the helper can reread a saved note, check `word_count`, and fix it when needed
- **Weekly reports can produce a shareable brief**: the helper reads the saved weekly report and prints a compact version
- **Optional Obsidian Bases indexes**: generate `.base` files for browsing daily and weekly notes inside Obsidian
- **Tags and document links are supported**: useful for later search, filtering, and review
- **Work-item references are safe**: complete `[[document#^block|ID]]` links stay clickable, while bare IDs render as code instead of phantom notes
- **Frontmatter is maintained automatically**: daily/weekly notes keep `date`/`type`/`word_count` and derived `tags`; `word_count` is the body character count after frontmatter

## Advantages

- **Saves time**: no need to manually rewrite chat history into notes
- **Consistent structure**: every summary follows the same shape
- **Actually reviewable**: focused on problem, solution, conclusion, and key takeaways instead of chat noise
- **Built for continuity**: daily and weekly notes become a reusable work record
- **Configurable**: the same shared skill can adapt to different vaults and directory layouts

## File structure

```text
conversation-recap-to-obsidian/
├── SKILL.md
├── README.md
├── config.example.json
├── .gitignore
├── references/
│   ├── monthly-goal-review.md
│   ├── observations.md
│   ├── session-archive.md
│   ├── weekly-report.md
│   └── workstream-tracking.md
└── scripts/
    ├── antigravity_session_archive.py
    ├── recap_manager.py
    ├── session_archive.py
    ├── test_session_cleanup.py
    ├── test_session_archive.py
    ├── weekly_review.py
    ├── test_weekly_review.py
    └── test_recap_manager.py
```

## Configuration

Copy `config.example.json` to `config.json` and edit it for your own environment:

```json
{
  "vault": "YOUR_VAULT_NAME",
  "vault_path": "/absolute/path/to/your/vault",
  "daily_dir": "daily",
  "weekly_dir": "weekly",
  "monthly_dir": "monthly",
  "index_dir": "index",
  "queue_db": "",
  "obsidian_bin": "obsidian"
}
```

Configuration precedence:
1. CLI arguments
2. `config.json`
3. built-in defaults

`queue_db` defaults to `~/.local/state/conversation-recap/queue.db`. Leave the example value empty to use that default. The queue database, its WAL/SHM files, and note locks must stay outside both the Obsidian vault and this repository; the script rejects unsafe overrides.

Daily Note writes use the resolved filesystem path so completion is synchronous and protected by the shared lock. Configure `vault_path` when the vault cannot be resolved from the standard platform locations. `obsidian_bin` remains available for reads and non-Daily-note workflows.

## CLI usage

### 1) Append one session entry

```bash
python scripts/recap_manager.py append-entry \
  --title "JWT verification fix and production debugging" \
  --problem "Users were redirected after login because the session validation path was wrong" \
  --solution "Add JWKS-based verification and fix the issuer configuration" \
  --conclusion "Both staging and production are working again" \
  --key-points "Confirm session claims before adding strict validation" \
  --work-items "[[docs/20260325_1_JWT_fix#^auth-jwt-26325-1|AUTH-JWT-26325-1]]" \
  --links "app/core/auth/jwt_auth.py,deploy/config.k8s.yaml" \
  --tags "jwt,auth,production-debugging"
```

`--work-items` accepts a comma-separated mixture of complete Obsidian links and bare IDs. Complete links are preserved; bare IDs are rendered as inline code.

Each rendered field has a character budget — `--conclusion` 120, `--problem` 132, `--solution` 140, `--key-points` 140 — and `--key-points` renders at most two atomic points. **An entry that exceeds any of these is refused before anything is written**, and the command exits `2` naming each overflowing flag, by how much, and the text that would have been cut:

```
条目字段超长，没有写入任何内容。请改短后重跑（或加 --allow-truncate 接受截断）：
  - 结果（--conclusion）154 字，上限 120 字，超出 34 字。会被切掉的是：「…也没部署」
```

Refusing is deliberate. Clipping used to happen at render time, after the entry was queued and written, and nothing in this tool rewrites an entry in place — so a sentence that lost its second half stayed that way. Shorten the field and rerun. `--allow-truncate` restores the old clipping behaviour for callers that want it.

### 2) Flush interrupted pending entries

```bash
python scripts/recap_manager.py flush-pending
```

The command prints JSON counts for `flushed`, `failed`, and `remaining`. Failed rows are retained with their error for manual inspection and are not retried automatically.

### 3) Refresh the daily summary

```bash
python scripts/recap_manager.py refresh-daily-auto --date 2026-03-25
```

### 4) Replace a polished daily summary

Save the new `## 今日总结` block without `AI_SUMMARY` markers, then apply it through the shared lock:

```bash
python scripts/recap_manager.py replace-summary \
  --date 2026-03-25 \
  --file /tmp/recap-summary-block.md
```

The command updates `word_count` and preserves content outside the generated block.

### 5) Inventory a reporting period

```bash
python3 scripts/weekly_review.py inventory --start 2026-11-08 --end 2026-11-15 --out /path/to/session-cache/week.json
```

### 6) Save the reviewed weekly form and progress records

Follow [weekly-report.md](references/weekly-report.md): explain functions and progress in the detailed version, then derive the three-field summary. New notes use `report_format: dual-v1`; only the summary has a default 1600-character ceiling. Preserve supplied user finals with `summary_status: user-final`. Save both versions together:

```bash
python3 scripts/weekly_review.py save-weekly --path weekly/2026/11/2026-11-15.md --file /path/to/session-cache/reviewed.md
python3 scripts/weekly_review.py check-weekly --path weekly/2026/11/2026-11-15.md
python3 scripts/weekly_review.py print-weekly --path weekly/2026/11/2026-11-15.md --version both
python3 scripts/weekly_review.py record-progress --path project/progress.md --file /path/to/session-cache/progress.json
```

Existing weekly notes require their original `--expected-sha256` before replacement. A user final is preserved during detail updates; `--replace-user-final` is only for a user-requested revision. The optional local `weekly_style_reference` points to a user-approved sample in the vault. The legacy `generate-weekly-auto` command remains available only for older `weekly-summary` module reports. Configure project-to-note mappings in the local `progress_notes` object; see [workstream-tracking.md](references/workstream-tracking.md).

### 7) Verify a saved note

```bash
python scripts/recap_manager.py verify-note \
  --path "weekly/2026/06/2026-06-21.md" \
  --fix
```

For a note with `type: monthly-goal-review` the same command also checks the five review headings, recounts `source_daily_notes` from the Daily Notes actually present in the period (corrected by `--fix`), rejects `AI_SUMMARY` markers, and lists every date later than `period_end` so post-period evidence can be labelled.

### 8) Print a group-sendable weekly brief

For `type: weekly-report`, this emits only the summary’s three validated form fields; detailed explanations and editorial notes stay out of the pasteable text. Legacy `weekly-summary` notes keep the older project-grouped output.

```bash
python scripts/recap_manager.py print-weekly-brief \
  --path "weekly/2026/06/2026-06-21.md"
```

### 9) Create Obsidian Bases indexes

```bash
python scripts/recap_manager.py ensure-index-base --kind all
```

This writes `Daily Notes.base`, `Weekly Reports.base` and `Monthly Reviews.base` under `index_dir`.

### 10) Inventory a month for a monthly goal review

```bash
python scripts/recap_manager.py inventory-month \
  --month 2026-08 \
  --tags app,checkout --work-item-prefixes CORE,PLAT --keywords gateway \
  --project MyProject \
  --brief --out ~/work/ledger-2026-08-brief.md
```

The command reads every Daily Note of the month once, drops the generated summary blocks, and writes a private evidence ledger: coverage count and dates, every in-scope entry with its structured fields, the excluded entries by title, a work-item prefix index, and the source links. Scope rules are OR-ed and a tag matches by prefix. `--brief` keeps title, 结果, 处理, 要点 (including acceptance boundaries), optional 进展, 工作项, supplied key observations and source links; follow those links for detailed measurements, including when the entry has no observation field. `--format json` returns the raw structure. The ledger is working material, so `--out` refuses paths inside the vault. The review itself is written by the reviewer following `references/monthly-goal-review.md`; the script only counts and verifies.

## Publishing guidance

If you want to publish this skill to GitHub or ClawHub, commit:
- `SKILL.md`
- `README.md`
- `config.example.json`
- `.gitignore`
- `scripts/recap_manager.py`
- `scripts/test_recap_manager.py`

Do **not** commit:
- `config.json`
- SQLite databases or `-wal` / `-shm` files
- note lock files
- `__pycache__/`
- `.DS_Store`

## Environment notes

- The queue uses only Python’s standard-library `sqlite3` module in WAL mode; no Redis, daemon, cron dependency, or third-party package is required
- Daily Note writes require a resolvable vault filesystem path and do not depend on the Obsidian App’s asynchronous create/overwrite behavior
- The same skill logic can be reused in Claude Code and OpenClaw as long as environment-specific paths stay in local `config.json`, not in the shared skill logic
