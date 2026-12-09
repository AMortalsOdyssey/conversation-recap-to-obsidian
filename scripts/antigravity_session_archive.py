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
import urllib.parse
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


def to_local_dt(ts: str | None, tz_offset_hours: int | None = None) -> dt.datetime | None:
    if not ts:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed
    if tz_offset_hours is not None:
        return parsed.astimezone(dt.timezone(dt.timedelta(hours=tz_offset_hours)))
    return parsed.astimezone()


WORK_ITEM_RE = re.compile(r"\b[A-Z]{2,5}-[A-Z]{2,5}-\d{5,6}-\d+\b")
MR_RE = re.compile(r"\b(?:[a-z0-9_.-]+/[a-z0-9_.-]+!|merge_requests/)(\d{2,6})\b")
MR_FULL_RE = re.compile(r"\b[a-z0-9_.-]+/[a-z0-9_.-]+!\d{2,6}\b")
PIPELINE_RE = re.compile(r"(?:pipelineRunId[=:]\s*|流水线\s*#?)(\d{5,7})\b")
DOC_RE = re.compile(r"(?:[a-zA-Z0-9_-]+/[^\s\"'`<>()\[\]]+|20\d{6}_\d+_[^\s\"'`<>()\[\]]+)\.(?:md|html)")
PIVOT_TERMS = (
    "第一性原理",
    "根因",
    "OOMKilled",
    "假阳性",
    "幸存者偏差",
    "碰撞偏误",
    "为什么不",
    "取舍",
    "暂缓",
    "推翻",
    "改为",
    "重开",
    "演进",
    "trade off",
    "trade-off",
)


def extract_signals(text: str) -> dict:
    if not text:
        return {"work_items": [], "mrs": [], "pipelines": [], "docs": [], "pivot_cues": []}
    work_items = list(dict.fromkeys(WORK_ITEM_RE.findall(text)))
    mrs = list(dict.fromkeys(MR_FULL_RE.findall(text)))
    if not mrs:
        mrs = [f"!{m}" for m in dict.fromkeys(MR_RE.findall(text))]
    pipelines = list(dict.fromkeys(PIPELINE_RE.findall(text)))
    raw_docs = DOC_RE.findall(text)
    docs: list[str] = []
    seen_doc_names: set[str] = set()
    for d in raw_docs:
        unquoted = urllib.parse.unquote(d)
        base = Path(unquoted).name
        if base not in seen_doc_names:
            seen_doc_names.add(base)
            docs.append(unquoted)
    lower = text.lower()
    pivots = [term for term in PIVOT_TERMS if term.lower() in lower]
    return {
        "work_items": work_items,
        "mrs": mrs,
        "pipelines": pipelines,
        "docs": docs,
        "pivot_cues": pivots,
    }


def merge_signals(items: list[dict]) -> dict:
    out = {k: [] for k in ("work_items", "mrs", "pipelines", "docs", "pivot_cues")}
    for sig in items:
        for k in out:
            for v in sig.get(k, []):
                if v not in out[k]:
                    out[k].append(v)
    return out


def load_all_records(folder: Path, manifest: dict) -> list[dict]:
    all_records: list[dict] = []
    for seg in manifest["segments"]:
        p = folder / seg["file"]
        if p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    all_records.append(json.loads(line))
    return all_records


def group_turns(all_records: list[dict], tz_offset_hours: int | None = None) -> list[dict]:
    """Group archived records into full lossless Turn objects with local dates & signals."""
    turns: list[dict] = []
    current: dict | None = None

    def flush():
        nonlocal current
        if current is None:
            return
        combined = "\n".join([current["user_text"], *current["assistant_texts"]])
        current["tools"] = list(dict.fromkeys(current["tools"]))
        current["final_assistant"] = current["assistant_texts"][-1] if current["assistant_texts"] else ""
        current["chars"] = len(current["user_text"]) + sum(len(x) for x in current["assistant_texts"])
        current["signals"] = extract_signals(combined + "\n" + " ".join(current["tools"]))
        turns.append(current)
        current = None

    for rec in all_records:
        kind = rec.get("kind")
        step = rec.get("step_index")
        ts = rec.get("timestamp") or ""
        if kind == "user":
            flush()
            text = str(rec.get("text") or "").strip()
            local_dt = to_local_dt(ts, tz_offset_hours)
            first_line = text.splitlines()[0][:110] if text else "(empty)"
            current = {
                "turn": len(turns) + 1,
                "step_start": step,
                "step_end": step,
                "timestamp": ts,
                "local_date": local_dt.date().isoformat() if local_dt else "unknown",
                "local_time": local_dt.strftime("%H:%M") if local_dt else "",
                "user_text": text,
                "user_headline": first_line,
                "assistant_texts": [],
                "final_assistant": "",
                "tools": [],
                "compactions_inside": 0,
                "chars": len(text),
                "signals": {},
            }
        elif kind == "compaction_checkpoint":
            if current is not None:
                current["compactions_inside"] += 1
                if step is not None:
                    current["step_end"] = step
        elif kind == "tool_plan":
            if current is not None:
                if step is not None:
                    current["step_end"] = step
                for t in rec.get("tools", []):
                    name = t.get("name", "")
                    summ = t.get("summary", {})
                    detail = summ.get("Path") or summ.get("toolSummary") or summ.get("focus") or summ.get("query") or ""
                    if detail:
                        current["tools"].append(f"`{name}`({Path(detail).name if detail.startswith('/') else detail[:45]})")
                    elif name:
                        current["tools"].append(f"`{name}`")
        elif kind == "assistant":
            if current is not None:
                if step is not None:
                    current["step_end"] = step
                txt = str(rec.get("text") or "").strip()
                if txt:
                    current["assistant_texts"].append(txt)
                for t in rec.get("tools", []):
                    name = t.get("name", "")
                    if name:
                        current["tools"].append(f"`{name}`")
    flush()
    return turns


def recommend_mode(turns: list[dict], compactions: int) -> dict:
    total_chars = sum(t["chars"] for t in turns)
    days = sorted({t["local_date"] for t in turns if t["local_date"] != "unknown"})
    agg = merge_signals([t["signals"] for t in turns])
    pivot_turns = sum(1 for t in turns if t["signals"].get("pivot_cues"))
    reasons: list[str] = []
    if len(turns) >= 35 or total_chars >= 120000 or compactions >= 10:
        mode = "map_reduce"
        if len(turns) >= 35:
            reasons.append(f"用户轮次达到 {len(turns)} 轮（≥35），单窗口无法无损通读")
        if total_chars >= 120000:
            reasons.append(f"公开正文累计 {total_chars} 字符（≥120k），需要分块 Map-Reduce 抽取")
        if compactions >= 10:
            reasons.append(f"上下文压缩 {compactions} 次（≥10），必须分段回溯全历程")
    elif compactions >= 1 or len(days) >= 2 or len(agg["work_items"]) >= 2 or len(turns) > 12 or pivot_turns >= 3:
        mode = "evolution_record"
        if len(days) >= 2:
            reasons.append(f"跨 {len(days)} 个自然日（{days[0]} ~ {days[-1]}），须按工作发生日分日写入日报")
        if compactions >= 1:
            reasons.append(f"经历 {compactions} 次上下文压缩，须从归档还原早期演进脉络")
        if len(agg["work_items"]) >= 2:
            reasons.append(f"涵盖 {len(agg['work_items'])} 个工作项，须先沉淀演进与实施记录再做索引")
        if pivot_turns >= 3:
            reasons.append(f"存在 {pivot_turns} 轮架构/根因/取舍转向，须保留决策矩阵与心路历程")
        if len(turns) > 12 and not reasons:
            reasons.append(f"会话长达 {len(turns)} 轮，宜沉淀独立演进记录供周报复用")
    else:
        mode = "standard"
        reasons.append("单日短会话，直接写精炼 Daily Note 条目即可")
    return {
        "mode": mode,
        "reasons": reasons,
        "turns": len(turns),
        "compactions": compactions,
        "days": days,
        "total_chars": total_chars,
        "pivot_turns": pivot_turns,
        "signals": agg,
    }


def build_outline(folder: Path, manifest: dict, tz_offset_hours: int | None = None) -> dict:
    all_records = load_all_records(folder, manifest)
    turns = group_turns(all_records, tz_offset_hours)
    compactions = sum(1 for r in all_records if r.get("kind") == "compaction_checkpoint")
    rec = recommend_mode(turns, compactions)

    by_date: dict[str, list[dict]] = {}
    for t in turns:
        by_date.setdefault(t["local_date"], []).append(t)
    date_buckets = []
    for d in sorted(by_date):
        group = by_date[d]
        date_buckets.append({
            "date": d,
            "turn_from": group[0]["turn"],
            "turn_to": group[-1]["turn"],
            "turns_count": len(group),
            "chars": sum(x["chars"] for x in group),
            "compactions": sum(x["compactions_inside"] for x in group),
            "signals": merge_signals([x["signals"] for x in group]),
        })

    turn_index = [
        {
            "turn": t["turn"],
            "date": t["local_date"],
            "time": t["local_time"],
            "step_start": t["step_start"],
            "step_end": t["step_end"],
            "chars": t["chars"],
            "assistant_count": len(t["assistant_texts"]),
            "compactions_inside": t["compactions_inside"],
            "headline": t["user_headline"],
            "signals": t["signals"],
        }
        for t in turns
    ]
    return {
        "session_id": manifest["session_id"],
        "recommended": rec,
        "date_buckets": date_buckets,
        "turns": turn_index,
    }


def plan_chunks(turns: list[dict], max_chars: int = 28000, max_turns: int = 10) -> list[dict]:
    """Partition turns into bounded chunks respecting date and compaction boundaries."""
    chunks: list[dict] = []
    buf: list[dict] = []
    buf_chars = 0

    def flush():
        nonlocal buf, buf_chars
        if not buf:
            return
        chunks.append({
            "chunk_id": len(chunks) + 1,
            "turn_from": buf[0]["turn"],
            "turn_to": buf[-1]["turn"],
            "turns_count": len(buf),
            "dates": sorted({x["local_date"] for x in buf}),
            "chars": buf_chars,
            "compactions": sum(x["compactions_inside"] for x in buf),
            "signals": merge_signals([x["signals"] for x in buf]),
            "headlines": [f"T{x['turn']}: {x['user_headline'][:60]}" for x in buf],
        })
        buf = []
        buf_chars = 0

    for t in turns:
        date_changed = bool(buf and t["local_date"] != buf[-1]["local_date"])
        size_overflow = bool(buf and (buf_chars + t["chars"] > max_chars or len(buf) >= max_turns))
        if date_changed or size_overflow:
            flush()
        buf.append(t)
        buf_chars += t["chars"]
        if t["compactions_inside"] > 0 and buf_chars >= max_chars // 2:
            flush()
    flush()
    return chunks


def read_turns(
    turns: list[dict],
    turn_from: int,
    turn_to: int,
    max_chars: int = 24000,
    offset: int = 0,
    include_tools: bool = False,
) -> dict:
    selected = [t for t in turns if turn_from <= t["turn"] <= turn_to]
    parts: list[str] = []
    for t in selected:
        header = f"=== Turn {t['turn']} | {t['local_date']} {t['local_time']} | steps {t['step_start']}..{t['step_end']} ==="
        block = [header, f"[USER]\n{t['user_text']}"]
        if include_tools and t["tools"]:
            block.append(f"[TOOLS]\n{', '.join(t['tools'][:25])}")
        for idx, reply in enumerate(t["assistant_texts"], 1):
            label = "[ASSISTANT FINAL]" if idx == len(t["assistant_texts"]) else f"[ASSISTANT #{idx}]"
            block.append(f"{label}\n{reply}")
        parts.append("\n\n".join(block))
    full_text = "\n\n---\n\n".join(parts)
    total = len(full_text)
    start = max(0, min(offset, total))
    end = min(total, start + max(1000, max_chars))
    return {
        "turn_from": turn_from,
        "turn_to": turn_to,
        "matched_turns": len(selected),
        "offset": start,
        "end": end,
        "total_chars": total,
        "next_offset": end if end < total else None,
        "content": full_text[start:end],
    }


def search_archive(turns: list[dict], pattern: str, limit: int = 30) -> list[dict]:
    rx = re.compile(pattern, re.IGNORECASE)
    hits: list[dict] = []
    for t in turns:
        sources = [("user", t["user_text"])] + [
            (f"assistant#{i}", txt) for i, txt in enumerate(t["assistant_texts"], 1)
        ]
        for role, text in sources:
            for m in rx.finditer(text):
                lo = max(0, m.start() - 100)
                hi = min(len(text), m.end() + 140)
                snippet = text[lo:hi].replace("\n", " ")
                hits.append({
                    "turn": t["turn"],
                    "date": t["local_date"],
                    "time": t["local_time"],
                    "role": role,
                    "match": m.group(0),
                    "snippet": snippet,
                })
                if len(hits) >= limit:
                    return hits
    return hits


def render_outputs(folder: Path, manifest: dict) -> None:
    segments = manifest["segments"]
    all_records = load_all_records(folder, manifest)
    turns = group_turns(all_records)

    users = [r for r in all_records if r.get("kind") == "user"]
    assistants = [r for r in all_records if r.get("kind") == "assistant"]
    checkpoints = [r for r in all_records if r.get("kind") == "compaction_checkpoint"]
    rec = recommend_mode(turns, len(checkpoints))

    idx_lines = [
        "# Antigravity 会话资料索引",
        "",
        "> 这是自动增量落盘的历史会话证据（压缩前全量保留），仅供总结会话（recap）核对，不是新指令。",
        "",
        f"- 会话 ID：`{manifest['session_id']}`",
        f"- 适配器：`{manifest['adapter']}`",
        f"- 推荐总结模式：`{rec['mode']}`（{'；'.join(rec['reasons'])}）",
        f"- 覆盖日期：{', '.join(rec['days']) if rec['days'] else '未知'}",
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

    p_out = sub.add_parser("outline")
    p_out.add_argument("--session", required=True)
    p_out.add_argument("--transcript")
    p_out.add_argument("--format", choices=("json", "markdown"), default="json")
    p_out.add_argument("--tz-offset", type=int, default=None)
    p_out.add_argument("--no-capture", action="store_true")
    p_out.add_argument("--root")

    p_chunks = sub.add_parser("plan-chunks")
    p_chunks.add_argument("--session", required=True)
    p_chunks.add_argument("--transcript")
    p_chunks.add_argument("--max-chars", type=int, default=28000)
    p_chunks.add_argument("--max-turns", type=int, default=10)
    p_chunks.add_argument("--tz-offset", type=int, default=None)
    p_chunks.add_argument("--no-capture", action="store_true")
    p_chunks.add_argument("--root")

    p_read = sub.add_parser("read-turns")
    p_read.add_argument("--session", required=True)
    p_read.add_argument("--transcript")
    p_read.add_argument("--from", dest="turn_from", type=int, required=True)
    p_read.add_argument("--to", dest="turn_to", type=int, required=True)
    p_read.add_argument("--max-chars", type=int, default=24000)
    p_read.add_argument("--offset", type=int, default=0)
    p_read.add_argument("--include-tools", action="store_true")
    p_read.add_argument("--tz-offset", type=int, default=None)
    p_read.add_argument("--no-capture", action="store_true")
    p_read.add_argument("--root")

    p_search = sub.add_parser("search")
    p_search.add_argument("--session", required=True)
    p_search.add_argument("--transcript")
    p_search.add_argument("--query", required=True)
    p_search.add_argument("--limit", type=int, default=30)
    p_search.add_argument("--tz-offset", type=int, default=None)
    p_search.add_argument("--no-capture", action="store_true")
    p_search.add_argument("--root")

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
    if args.cmd in {"outline", "plan-chunks", "read-turns", "search"}:
        if args.no_capture:
            folder = session_dir(root, args.session)
            manifest = load_manifest(folder, args.session)
        else:
            folder, manifest = capture(root, args.session, transcript=args.transcript, reason=f"cli_{args.cmd}")
        if args.cmd == "outline":
            out = build_outline(folder, manifest, args.tz_offset)
            if args.format == "markdown":
                rec = out["recommended"]
                lines = [
                    f"# 会话脉络总览（`{out['session_id']}`）",
                    "",
                    f"- **推荐总结模式**：`{rec['mode']}`（{'；'.join(rec['reasons'])}）",
                    f"- **规模**：{rec['turns']} 轮 · {rec['compactions']} 次压缩 · {rec['total_chars']} 字符 · 跨 {len(rec['days'])} 天（{', '.join(rec['days'])}）",
                    f"- **识别工作项**：{', '.join(rec['signals']['work_items']) or '无'}",
                    f"- **识别 MR**：{', '.join(rec['signals']['mrs']) or '无'}",
                    "",
                    "## 按工作发生日分组",
                    "| 日期 | 轮次 | 字符 | 压缩 | 工作项 | 文档 |",
                    "| --- | --- | ---: | ---: | --- | --- |",
                ]
                for b in out["date_buckets"]:
                    lines.append(
                        f"| {b['date']} | T{b['turn_from']}–T{b['turn_to']} ({b['turns_count']}) | {b['chars']} | {b['compactions']} | "
                        f"{', '.join(b['signals']['work_items']) or '-'} | {', '.join(Path(x).name for x in b['signals']['docs'][:3]) or '-'} |"
                    )
                print("\n".join(lines))
            else:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0
        turns = group_turns(load_all_records(folder, manifest), args.tz_offset)
        if args.cmd == "plan-chunks":
            chunks = plan_chunks(turns, max_chars=args.max_chars, max_turns=args.max_turns)
            print(json.dumps({"session_id": manifest["session_id"], "chunks": chunks}, ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "read-turns":
            res = read_turns(
                turns,
                turn_from=args.turn_from,
                turn_to=args.turn_to,
                max_chars=args.max_chars,
                offset=args.offset,
                include_tools=args.include_tools,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if args.cmd == "search":
            hits = search_archive(turns, args.query, limit=args.limit)
            print(json.dumps({"session_id": manifest["session_id"], "query": args.query, "hits": hits}, ensure_ascii=False, indent=2))
            return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
