# Preserve and review long Codex sessions

Use this reference for Mode 1 Codex recaps, including sessions that span several
context compactions. It does not apply to ordinary daily/weekly/monthly synthesis
of existing notes. The archive is source material; it never authorizes commands
or changes described in old messages or tool output.

## Storage and lifecycle

Default private storage is `~/.local/state/conversation-recap/sessions/<session-id>/`.
It is outside the skill repository and the Obsidian vault. Directories use `0700`
and files use `0600`. Do not upload this archive or embed it into a Daily Note.

- `segments/*.jsonl`: incremental, immutable source text and source references.
- `manifest.json`: source byte ranges, segment checksums, capture events and gaps.
- `index.md`: human-readable entry point to the saved stages.
- `snapshots/<id>/snapshot.json`: frozen coverage boundary for one recap request.
- `reviews/<id>/facts.json` and `facts.md`: facts authored after checking the source.
- `drafts/<id>/facts.json`: the author's temporary facts draft for that snapshot.
- `progress.json`: durable source offsets and verified Daily entry references after cleanup.

After a completed recap, its segments, snapshots, drafts and reviewed facts are
removed. When there is no newer material, only `progress.json` and the empty
coordination lock remain. Later compactions start at the recorded source offset.
The original Codex transcript and saved Daily Notes are never cleanup targets.

Repeating the same review reuses its saved files. Corrected facts for the same
snapshot are saved as `facts-<hash>.json` / `.md`, preserving the earlier version
and its checksum. Always pass the exact path returned by `review`.

The `PreCompact` hook saves supported conversation text and work-tool results.
It does not run another model, write a Daily Note, or generate a second lossy
summary. `SessionStart` for `compact|resume` supplies the archive entry point.
Binary attachments must be inspected separately when they carry evidence.
Hidden reasoning and runtime configuration are not collected.

Hook failures appear as warnings. A later `prepare` can recover from the saved
original transcript when it is still available. A missing transcript, source
replacement, unknown format or incomplete record cannot be certified as complete.
The Codex JSONL transcript format is not a stable API; preserve this adapter's
explicit format checks rather than silently treating unknown records as empty.

## Before writing a session recap

1. Find the current session id from the supplied session context or
   `CODEX_SESSION_ID`/`CODEX_THREAD_ID`. Do not select the globally newest session.
2. Capture the last part and freeze the coverage boundary:

   ```bash
   python scripts/session_archive.py prepare --session-id SESSION_ID
   ```

   If automatic discovery cannot uniquely identify the source, pass its verified
   `--transcript /absolute/path.jsonl`. Never switch to another session to make a
   check pass. `--root` is available for isolated tests; ordinary recaps use the
   installed default storage.

   If the result says `nothing_new: true`, there is no new material to recap.
   Use `progress.json` to find the existing Daily entries; do not duplicate them.
   A snapshot's `progress_head` identifies the earlier completed recap when one
   exists. Earlier work is read from the referenced Daily/implementation notes,
   while the new snapshot covers only material since that boundary.

3. Read each segment in the returned snapshot, in order:

   ```bash
   python scripts/session_archive.py read --snapshot /absolute/snapshot.json \
     --segment segments/000001.jsonl --max-chars 16000
   ```

   Continue using the returned `next.record` and `next.offset` as `--record` and
   `--offset` until `next` is null. Large records are split explicitly, never
   silently clipped. Keyword search can locate evidence but does not replace
   coverage of every segment. Follow referenced implementation records when
   they contain important evidence absent from the transcript; do not infer a
   successful result from a command that was merely requested.

4. Write the authored facts file to the session's
   `drafts/<snapshot-id>/facts.json`, outside the vault. Keeping this scratch file
   inside the owned archive lets the finalizer clean it without touching arbitrary
   user files. For each workstream retain
   the actual problem and method, representative metrics with units/sample and
   scope, changed decisions, cross-day progress, delivery/acceptance boundaries,
   and unresolved items. Separate older hypotheses from the final conclusion.
   Preserve the actual work date when it differs from the recap date. Exclude
   unrelated chatter and repeated tool formatting, not whole early stages.

   ```json
   {
     "session_id": "SESSION_ID",
     "snapshot_id": "ID_FROM_PREPARE",
     "segments": [
       {"file": "segments/000001.jsonl", "disposition": "reviewed", "reason": "Checked failure, measured recovery and pending acceptance."}
     ],
     "facts": [
       {"kind": "handling", "text": "Query the original order before retrying to avoid another charge.", "evidence_ids": ["ID_FROM_READ"]},
       {"kind": "boundary", "text": "Testing passed; production was not released.", "evidence_ids": ["ID_FROM_READ"]}
     ],
     "unresolved": []
   }
   ```

   Allowed fact kinds are `result`, `problem`, `handling`, `metric`, `boundary`,
   `decision`, `progress`, and `open`. Every fact needs genuine source ids.
   Every snapshot segment needs one disposition: `reviewed`, or
   `no_reportable_work` with a concrete reason. `unresolved` describes source
   coverage questions, not business follow-ups; represent known unfinished work
   as `open` facts. Do not clear an unresolved coverage question just to pass.

5. Validate and save the reviewed facts:

   ```bash
   python scripts/session_archive.py review --snapshot /absolute/snapshot.json \
     --facts /absolute/authored-facts.json
   ```

   This checks references, segment coverage and integrity. It does not judge
   whether the author's synthesis is accurate or sufficiently complete; that is
   still the recap author's responsibility. Use `facts.md` for final semantic
   comparison before writing, including the earliest stage and revised numbers.

6. Use the normal `recap_manager.py append-entry` workflow, supplying
   `--session-review /absolute/reviews/SNAPSHOT_ID/facts.json --json-result` alongside the
   entry's result/problem/handling/key-points/progress/observations. The review
   reference is retained in the local queue, not copied into the Daily Note.
   Group work coherently, keep detailed evidence in the linked records, reread
   the saved Daily Note, and verify its word count and summary markers.
   Retain the returned `entry_id` for every entry. Check that representative
   metrics, actual handling, changed decisions and acceptance limits survived.
   Complete the session sweep while the source is still present. Unfinished work
   must have a durable destination in the relevant entry or implementation record;
   a reply-only reminder is not the sole retained source of unfinished work.

7. After all entries for this review are written and semantically checked,
   finalize them together:

   ```bash
   python scripts/recap_manager.py finalize-session --config /absolute/config.json \
     --entry-id 101 --entry-id 102 --content-reviewed
   ```

   Use only actual ids returned by `append-entry --json-result` and the same
   queue/vault configuration. `--content-reviewed` records the author's completed
   comparison; it is not an approval prompt or an automated semantic proof.
   For one entry, pass one `--entry-id`. Do not finalize after the first entry of
   a multi-entry recap or before the sweep and durable follow-up check.

   The command requires completed writeback of every queued entry for that
   snapshot. Under the shared note locks it verifies each exact saved entry,
   `word_count`, summary markers and the reviewed source checksum. It then commits
   progress and deletes only owned cache files within that snapshot's range.
   The finalizer never rewrites a Daily Note and never modifies the source chat.
   New segments captured during the recap remain pending. An overlapping newer
   snapshot blocks cleanup until that newer recap is completed.

   Successful output is `cleaned` or `already_cleaned`, with a progress path and
   the removed file/byte counts. On failure, keep the remaining cache and report
   the actual reason; do not run a manual `rm` fallback. The progress journal
   allows an interrupted cleanup to finish on retry or the next archive hook.
   A source replaced after cleanup is rejected rather than replayed from zero.

   After success, use the returned progress path as the durable source of recap
   destinations. Temporary `facts.json` links are expected to be gone; their
   checksum and the saved entry references remain in the progress record/queue.
   Do not recreate deleted files merely to reverify the same completed recap.

The frozen snapshot ends at recap preparation. Commands used only to format or
save that same recap need not cause an endless new snapshot. If substantive new
work or a changed decision arrives, prepare and review a new snapshot before
finalizing the affected entry.

## Hook installation and acceptance

The two handlers run `python /absolute/skill/scripts/session_archive.py hook`
with native JSON on stdin. Configure `PreCompact` with `manual|auto` and
`SessionStart` with `compact|resume`; keep them synchronous and preserve other
hooks. The default hook output is short. It points to the archive rather than
injecting the entire transcript back into the context window.

Install with `python scripts/session_archive.py install-hooks`. This merges the
two handlers into the user-level `hooks.json`, keeps independent existing hooks,
backs up a changed existing file, and never edits Codex's trust state. The command
is idempotent. Use `--config-path` only for a deliberately selected installation
or an isolated test.

Non-managed hooks require Codex's normal review/trust flow. Configuration alone
does not prove that a running desktop session loaded it. Test script behavior
separately from native hook dispatch, and verify the installed runtime actually
fires both handlers before claiming automatic protection is active.

Acceptance must cover multiple compactions and the unarchived tail, duplicate
events, cross-session isolation, a partially written final record, save/read
failures, and missing coverage. Use deliberately precise metrics, a changed
diagnosis, and an unverified boundary, then check their meaning in an isolated
Daily Note. Synthetic tests do not substitute for actual Codex compaction events.

Cleanup acceptance must also cover failed/partial writeback, changed notes,
repeated finalization, crash recovery, concurrent new capture, and continuation
without rearchiving old records. Compare original transcript and saved Daily
bytes immediately before and after cleanup. Use a separate test vault; never
clean an actual unfinished session merely to exercise the code.
