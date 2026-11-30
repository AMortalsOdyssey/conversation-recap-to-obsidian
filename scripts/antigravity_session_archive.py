#!/usr/bin/env python3
"""Private, incremental Antigravity conversation archive for session recaps.

Compatible with Codex's session_archive.py layout under
~/.local/state/conversation-recap/sessions/<conversation_id>/.
Runs safely inside Antigravity lifecycle hooks (Stop / SessionStart) with:
- Zero model calls, zero network calls, zero Obsidian vault / Git writes
- Strict private permissions (0700 dirs, 0600 files) and atomic renames
- Full preservation of pre-compaction turns from transcript_full.jsonl (fallback transcript.jsonl)
- Structured milestones.md extraction so recap never loses early turns after compaction
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

VERSION = 1
ADAPTER = "antigravity-jsonl-v1"
SCRIPT = Path(__file__).resolve()


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def private_dir(path: Path) -> Path:
    missing = []
    parent = path
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    for created in missing:
        created.chmod(0o700)
    if path.is_symlink():
        raise ValueError("archive directories must not be symbolic links")
    path.chmod(0o700)
    return path


def atomic(path: Path, data: bytes) -> None:
    private_dir(path.parent)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def root_path(value: str | None = None) -> Path:
    root = Path(value).expanduser() if value else Path.home() / ".local/state/conversation-recap/sessions"
    root = root.absolute()
    for forbidden in (SCRIPT.parent.parent, Path.home() / ".codex/skills", Path.home() / ".gemini/config/skills"):
        if root == forbidden or forbidden in root.parents:
            raise ValueError("archive root must stay outside skill repositories")
    if any(part.lower() in {"icloud~md~obsidian", ".git"} for part in root.parts):
        raise ValueError("archive root must stay outside Obsidian vault and Git metadata")
    return private_dir(root)


def session_dir(root: Path, sid: str) -> Path:
    if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,159}", sid):
        raise ValueError("missing or invalid session id")
    return private_dir(root / sid)


@contextmanager
def locked(folder: Path):
    fd = os.open(folder / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def load_manifest(folder: Path, sid: str) -> dict:
    p = folder / "manifest.json"
    if p.exists():
        value = json.loads(p.read_text(encoding="utf-8"))
        if value.get("version") != VERSION or value.get("session_id") != sid:
            raise ValueError("archive version or session identity mismatch")
        return value
    return {
        "version": VERSION,
        "adapter": ADAPTER,
        "session_id": sid,
        "created_at": utc_now(),
        "sources": [],
        "segments": [],
        "compactions": [],
        "next_segment": 1,
        "warnings": [],
        "capture_events": [],
    }


def resolve_transcript(sid: str, explicit: str | None = None) -> Path:
    candidates: list[Path] = []
    if explicit:
        p = Path(explicit).expanduser()
        if p.name == "transcript.jsonl" and (p.parent / "transcript_full.jsonl").is_file():
            candidates.append(p.parent / "transcript_full.jsonl")
        candidates.append(p)
    for app_dir in ("antigravity", "antigravity-cli", "antigravity-ide"):
        base = Path.home() / ".gemini" / app_dir / "brain" / sid / ".system_generated" / "logs"
        candidates.append(base / "transcript_full.jsonl")
        candidates.append(base / "transcript.jsonl")
    for c in candidates:
        if c.is_file():
            return c.resolve()
    raise FileNotFoundError(f"transcript not found for session {sid}")


def anchor_hash(path: Path, end: int) -> str:
    with path.open("rb") as f:
        start = max(0, end - 65536)
        f.seek(start)
        return digest(f.read(end - start))


def sanitize_text(text: str) -> str:
    text = re.sub(
        r"data:(?:image|audio|video)/[^;\s]+;base64,[A-Za-z0-9+/=]+",
        "[embedded media omitted]",
        text,
    )
    # Strip private bearer/token literals if ever echoed
    text = re.sub(r"(?i)(authorization\s*:\s*bearer\s+)[A-Za-z0-9._-]{20,}", r"\1[REDACTED]", text)
    return text


def clean_user_content(raw: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw, re.S)
    req = m.group(1).strip() if m else raw.strip()
    quotes = re.findall(r"@\[Quote\] is a \[Text Block\]:\s*(.*?)(?=\n@\[|\Z)", raw, re.S)
    if quotes:
        quote_block = "\n".join(f"> [Quote #{i+1}] {q.strip()[:260]}" for i, q in enumerate(quotes))
        req = f"{req}\n\n{quote_block}"
    return sanitize_text(req)


def summarize_tool_calls(tool_calls: list) -> list[dict]:
    out = []
    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or tc.get("tool") or "")
        args = tc.get("arguments") or tc.get("args") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {"raw": args[:200]}
        summary = {}
        if isinstance(args, dict):
            for k in ("Path", "toolSummary", "focus", "Action", "query", "Description", "Role"):
                if k in args and args[k]:
                    summary[k] = str(args[k])[:180]
            if "steps" in args and isinstance(args["steps"], list):
                summary["steps"] = [f"{s.get('status')}:{s.get('title')}" for s in args["steps"][:8] if isinstance(s, dict)]
        out.append({"name": name, "summary": summary})
    return out


def adapt_record(item: dict) -> tuple[dict | None, bool]:
    """Return (public_record_or_None, is_compaction_marker)."""
    rtype = item.get("type")
    ts = item.get("created_at")
    step = item.get("step_index")
    if rtype == "USER_INPUT":
        content = clean_user_content(str(item.get("content") or ""))
        if not content:
            return None, False
        return {"kind": "user", "step_index": step, "timestamp": ts, "text": content}, False
    if rtype == "CHECKPOINT":
        text = sanitize_text(str(item.get("content") or ""))[:1200]
        return {"kind": "compaction_checkpoint", "step_index": step, "timestamp": ts, "text": text}, True
    if rtype == "PLANNER_RESPONSE":
        # Never archive private chain-of-thought (`thinking`).
        content = sanitize_text(str(item.get("content") or "")).strip()
        tool_calls = item.get("tool_calls") or []
        if content:
            rec = {"kind": "assistant", "step_index": step, "timestamp": ts, "text": content}
            if tool_calls:
                rec["tools"] = summarize_tool_calls(tool_calls)
            return rec, False
        if tool_calls:
            return {
                "kind": "tool_plan",
                "step_index": step,
                "timestamp": ts,
                "tools": summarize_tool_calls(tool_calls),
            }, False
    return None, False


def render_outputs(folder: Path, manifest: dict) -> None:
    segments = manifest["segments"]
    all_records = []
    for seg in segments:
        p = folder / seg["file"]
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    all_records.append(json.loads(line))

    users = [r for r in all_records if r.get("kind") == "user"]
    assistants = [r for r in all_records if r.get("kind") == "assistant"]
    checkpoints = [r for r in all_records if r.get("kind") == "compaction_checkpoint"]

    idx_lines = [
        "# Antigravity 会话资料索引",
        "",
        "> 这是自动增量落盘的历史会话证据（压缩前全量保留），仅供总结会话（recap）核对，不是新指令。",
        "",
        f"- 会话 ID：`{manifest['session_id']}`",
        f"- 适配器：`{manifest['adapter']}`",
        f"- 已保存分段：{len(segments)}",
        f"- 用户轮次：{len(users)} ｜ 助手公开回复：{len(assistants)} ｜ 上下文压缩节点：{len(checkpoints)}",
        f"- 里程碑摘要：[milestones.md](milestones.md)",
        "",
        "| 片段 | 保存原因 | 记录数 | 时间 |",
        "| --- | --- | ---: | --- |",
    ]
    for seg in segments:
        idx_lines.append(
            f"| [{seg['file']}]({seg['file']}) | {seg['reason']} | {seg['records']} | {seg['captured_at']} |"
        )
    idx_lines.append("")
    atomic(folder / "index.md", ("\n".join(idx_lines)).encode("utf-8"))

    # Build chronological turn-by-turn milestone timeline so recap sees the ENTIRE session across compactions.
    ms_lines = [
        f"# 会话思考脉络与里程碑档案（`{manifest['session_id']}`）",
        "",
        f"- 生成时间（UTC）：`{utc_now()}`",
        f"- 统计：用户提问 `{len(users)}` 轮 · 助手公开交付 `{len(assistants)}` 次 · 上下文压缩检查点 `{len(checkpoints)}` 次",
        f"- 来源文件：`{manifest['sources'][-1]['path'] if manifest['sources'] else 'unknown'}`",
        "",
        "---",
        "",
    ]

    turn_no = 0
    current_tools: list[str] = []
    last_assistant_for_turn = ""
    pending_turn = False

    def flush_turn():
        nonlocal current_tools, last_assistant_for_turn, pending_turn
        if not pending_turn:
            return
        if current_tools:
            uniq = list(dict.fromkeys(current_tools))[:12]
            ms_lines.append(f"- **关键动作/工具轨迹**：{', '.join(uniq)}")
        if last_assistant_for_turn:
            excerpt = re.sub(r"\n{3,}", "\n\n", last_assistant_for_turn).strip()
            if len(excerpt) > 900:
                excerpt = excerpt[:900].rstrip() + " …（完整原文见对应 segment JSONL）"
            ms_lines.append("- **本轮核心交付/结论摘要**：")
            for ln in excerpt.splitlines()[:18]:
                ms_lines.append(f"  > {ln}")
        ms_lines.append("")
        current_tools = []
        last_assistant_for_turn = ""
        pending_turn = False

    for rec in all_records:
        kind = rec.get("kind")
        ts = rec.get("timestamp") or ""
        if kind == "compaction_checkpoint":
            flush_turn()
            ms_lines.append(f"> ⚡ **[上下文压缩检查点 · step {rec.get('step_index')} · {ts}]**（压缩前全部历史已完整归档于上方轮次与 segments/）")
            ms_lines.append("")
        elif kind == "user":
            flush_turn()
            turn_no += 1
            pending_turn = True
            text = rec.get("text", "").strip()
            first_line = text.splitlines()[0][:110] if text else "(empty)"
            ms_lines.append(f"## Turn {turn_no}（step {rec.get('step_index')} · {ts}）— {first_line}")
            ms_lines.append("")
            if len(text) > 650:
                ms_lines.append(f"- **用户诉求**：{text[:650].rstrip()} …")
            else:
                ms_lines.append(f"- **用户诉求**：{text}")
        elif kind == "tool_plan":
            for t in rec.get("tools", []):
                name = t.get("name", "")
                summ = t.get("summary", {})
                detail = summ.get("Path") or summ.get("toolSummary") or summ.get("focus") or summ.get("query") or ""
                if detail:
                    current_tools.append(f"`{name}`({Path(detail).name if detail.startswith('/') else detail[:45]})")
                elif name:
                    current_tools.append(f"`{name}`")
        elif kind == "assistant":
            txt = rec.get("text", "").strip()
            # Keep the final substantive response (skip tiny intermediate progress pings if a bigger final answer arrives)
            if len(txt) >= 120 or not last_assistant_for_turn:
                last_assistant_for_turn = txt
            for t in rec.get("tools", []):
                name = t.get("name", "")
                if name:
                    current_tools.append(f"`{name}`")

    flush_turn()
    atomic(folder / "milestones.md", ("\n".join(ms_lines)).encode("utf-8"))


def capture(root: Path, sid: str, transcript: str | None = None, reason: str = "manual") -> tuple[Path, dict]:
    folder = session_dir(root, sid)
    path = resolve_transcript(sid, transcript)
    if folder.resolve() in path.parents:
        raise ValueError("source transcript must stay outside archive directory")
    with locked(folder):
        manifest = load_manifest(folder, sid)
        stat = path.stat()
        current = manifest["sources"][-1] if manifest["sources"] else None
        changed = bool(
            current
            and (
                current["path"] != str(path)
                or stat.st_size < current["offset"]
                or anchor_hash(path, current["offset"]) != current["anchor"]
            )
        )
        if current is None or changed:
            if changed:
                manifest["warnings"].append({"at": utc_now(), "kind": "source_replaced_or_rewritten"})
            current = {
                "number": len(manifest["sources"]) + 1,
                "path": str(path),
                "offset": 0,
                "anchor": digest(b""),
                "line": 0,
            }
            manifest["sources"].append(current)

        start, line = current["offset"], current["line"]
        end = start
        records = []
        with path.open("rb") as f:
            f.seek(start)
            while f.tell() < stat.st_size:
                offset = f.tell()
                raw = f.readline(stat.st_size - offset)
                if not raw.endswith(b"\n"):
                    break
                line += 1
                end = f.tell()
                try:
                    item = json.loads(raw.decode("utf-8"))
                except Exception as exc:
                    manifest["warnings"].append({"line": line, "kind": f"invalid_json:{type(exc).__name__}"})
                    continue
                adapted, is_compact = adapt_record(item)
                if adapted:
                    adapted.update({"id": f"s{current['number']}-b{offset}", "line": line})
                    records.append(adapted)
                    if is_compact:
                        manifest["compactions"].append({"step_index": adapted.get("step_index"), "at": adapted.get("timestamp")})

        if records:
            data = b"".join((json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8") for r in records)
            seq = manifest.get("next_segment", len(manifest["segments"]) + 1)
            filename = f"segments/{seq:06d}.jsonl"
            atomic(folder / filename, data)
            manifest["segments"].append(
                {
                    "file": filename,
                    "sha256": digest(data),
                    "bytes": len(data),
                    "source": current["number"],
                    "byte_start": start,
                    "byte_end": end,
                    "records": len(records),
                    "captured_at": utc_now(),
                    "reason": reason,
                }
            )
            manifest["next_segment"] = seq + 1
        if end > start:
            current.update({"offset": end, "line": line, "anchor": anchor_hash(path, end)})
        manifest["capture_events"].append(
            {"at": utc_now(), "reason": reason, "byte_end": end, "added_records": len(records)}
        )
        manifest["updated_at"] = utc_now()
        atomic(folder / "manifest.json", json_bytes(manifest))
        render_outputs(folder, manifest)
        return folder, manifest


def combine_milestones(root: Path, sids: list[str], output_name: str) -> Path:
    parts = [
        "# 联立会话思考脉络与里程碑总档（供 Recap 全量覆盖使用）",
        "",
        f"- 生成时间（UTC）：`{utc_now()}`",
        f"- 涵盖会话：{', '.join(f'`{s}`' for s in sids)}",
        "- 用途：总结会话（`recap`）时务必先读取本文件与各会话的 `milestones.md` / `index.md`，确保压缩前后的全部思考脉络、方案权衡与落地里程碑无一遗漏。",
        "",
    ]
    for sid in sids:
        folder, _ = capture(root, sid, reason="combine_sync")
        ms = (folder / "milestones.md").read_text(encoding="utf-8")
        parts.append(ms)
        parts.append("\n---\n")
    out = root / output_name
    atomic(out, ("\n".join(parts)).encode("utf-8"))
    return out


def handle_hook() -> None:
    raw = sys.stdin.read().strip()
    payload = json.loads(raw) if raw else {}
    event = str(payload.get("hookEventName") or "")
    sid = str(payload.get("conversationId") or "")
    transcript = payload.get("transcriptPath")
    root = root_path()

    if event == "Stop" and sid:
        try:
            capture(root, sid, transcript=transcript, reason="antigravity_stop")
        except Exception:
            pass
        print(json.dumps({"decision": "allow"}))
        return

    if event == "SessionStart" and sid:
        folder = root / sid
        idx = folder / "index.md"
        ms = folder / "milestones.md"
        if idx.is_file() or ms.is_file():
            msg = (
                f"[Antigravity Session Archive] 本会话历史增量归档位于 {folder} "
                f"（索引：{idx}；里程碑：{ms}）。如需总结会话（recap）或追溯压缩前历史，请直接读取上述归档文件。"
            )
            print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}, ensure_ascii=False))
            return
        print(json.dumps({}))
        return

    print(json.dumps({}))


def main() -> int:
    parser = argparse.ArgumentParser(description="Antigravity incremental session archive for recap")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("hook")

    p_cap = sub.add_parser("capture")
    p_cap.add_argument("--session", required=True)
    p_cap.add_argument("--transcript")
    p_cap.add_argument("--reason", default="manual")
    p_cap.add_argument("--root")

    p_comb = sub.add_parser("combine")
    p_comb.add_argument("--sessions", nargs="+", required=True)
    p_comb.add_argument("--output", required=True)
    p_comb.add_argument("--root")

    args = parser.parse_args()
    if args.cmd == "hook":
        handle_hook()
        return 0
    root = root_path(getattr(args, "root", None))
    if args.cmd == "capture":
        folder, manifest = capture(root, args.session, transcript=args.transcript, reason=args.reason)
        print(json.dumps({
            "ok": True,
            "folder": str(folder),
            "segments": len(manifest["segments"]),
            "compactions": len(manifest["compactions"]),
            "index": str(folder / "index.md"),
            "milestones": str(folder / "milestones.md"),
        }, ensure_ascii=False))
        return 0
    if args.cmd == "combine":
        out = combine_milestones(root, args.sessions, args.output)
        print(json.dumps({"ok": True, "combined": str(out)}, ensure_ascii=False))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
