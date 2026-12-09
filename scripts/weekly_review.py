#!/usr/bin/env python3
"""Dual-version weekly reports and concurrent, source-backed progress notes."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

import recap_manager as recap

HEADINGS = ('已解决问题', '待解决问题', '计划内容')
VERSIONS = ('详细版', '总结版')
DUAL_FORMAT = 'dual-v1'
STAGES = {'调研完成', '方案完成', '本地实现', '代码合入', '测试部署', '测试验收',
          '正式上线', '正式验收', '生产观测', '故障排查'}
STATES = {'已完成', '推进中', '待验证', '待条件', '已搁置'}
HORIZONS = {'day', 'week', 'month', 'quarter', 'year'}
LIFECYCLES = {'active', 'completed', 'paused'}
RELATIONS = {'enables', 'depends_on', 'feeds_node', 'impacts'}
RELATION_LABELS = {
    'enables': '支撑/解锁',
    'depends_on': '依赖',
    'feeds_node': '节点挂接',
    'impacts': '联动影响',
}
EVENT_RE = re.compile(r'<!-- RECAP_PROGRESS_JSON (.*?) -->', re.S)
WS_SYNC_START = '<!-- WORKSTREAM_SYNC_START -->'
WS_SYNC_END = '<!-- WORKSTREAM_SYNC_END -->'


def visible_text(text):
    text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
    text = re.sub(r'\[\[([^\]]+)\]\]', lambda m: m[1].split('|')[-1], text)
    text = re.sub(r'\[([^\]]+)\]\([^\n]*?\)', r'\1', text)
    text = re.sub(r'<https?://[^>\n]+>', '', text)
    text = re.sub(r'https?://[^\s）\])>]+', '', text)
    text = re.sub(r'^\s*(?:[-*+] |\d+[.)] |#{1,6} |>)', '', text, flags=re.M)
    return re.sub(r'\s+', '', text.replace('**', '').replace('`', ''))


def heading_sections(body, level):
    matches = list(re.finditer(r'^' + '#' * level + r' (.+?)[ \t]*$', body, re.M))
    return [(match[1], body[match.end():matches[i + 1].start()
                           if i + 1 < len(matches) else len(body)].strip())
            for i, match in enumerate(matches)]


def report_versions(note):
    meta, body = recap.split_frontmatter(note)
    report_format = meta.get('report_format')
    if report_format not in (None, '', DUAL_FORMAT):
        raise ValueError('unsupported weekly report_format: ' + str(report_format))
    if report_format != DUAL_FORMAT:
        if any(title in VERSIONS for title, _ in heading_sections(body, 2)):
            raise ValueError('dual weekly reports require report_format: dual-v1')
        return {'总结版': body}
    top_sections = heading_sections(body, 2)
    versions = [(title, content) for title, content in top_sections
                if title in VERSIONS]
    if (tuple(title for title, _ in versions) != VERSIONS or
            tuple(title for title, _ in top_sections[:2]) != VERSIONS):
        raise ValueError('dual weekly report requires 详细版 then 总结版, exactly once each')
    if not all(visible_text(content) for _, content in versions):
        raise ValueError('weekly report contains an empty version')
    return dict(versions)


def form_sections(note):
    versions = report_versions(note)
    level = 3 if '详细版' in versions else 2
    sections = {}
    found = []
    for title, content in heading_sections(versions['总结版'], level):
        if title not in HEADINGS:
            if level == 3:
                raise ValueError('unexpected summary field: ' + title)
            continue
        if title in sections:
            raise ValueError('duplicate weekly heading: ' + title)
        sections[title] = content
        found.append(title)
    if tuple(found) != HEADINGS:
        raise ValueError('weekly form requires these three headings in order: ' + '、'.join(HEADINGS))
    if not all(sections.values()):
        raise ValueError('weekly form contains an empty section')
    return sections


def weekly_checks(note, max_chars=None):
    meta, body = recap.split_frontmatter(note)
    errors = []
    dual = meta.get('report_format') == DUAL_FORMAT
    try:
        max_chars = int(max_chars if max_chars is not None else
                        meta.get('report_max_chars', 1600 if dual else 700))
        if max_chars <= 0:
            raise ValueError
    except (TypeError, ValueError):
        return {'ok': False, 'errors': ['weekly character limit must be a positive integer']}
    if meta.get('type') != 'weekly-report':
        errors.append('type must be weekly-report')
    try:
        start, end = (dt.date.fromisoformat(str(meta[k])) for k in ('period_start', 'period_end'))
        plan_start, plan_end = (dt.date.fromisoformat(str(meta[k])) for k in ('plan_start', 'plan_end'))
        if end < start or plan_start <= end or plan_end < plan_start:
            errors.append('invalid report or plan dates')
    except (ValueError, KeyError):
        errors.append('explicit report and plan dates are required')
    if recap.START in body or recap.END in body:
        errors.append('reviewed weekly forms must not contain AI_SUMMARY markers')
    try:
        sections = form_sections(note)
    except ValueError as exc:
        return {'ok': False, 'errors': errors + [str(exc)]}
    counts = {k: len(visible_text(v)) for k, v in sections.items()}
    total = sum(counts.values())
    bullets = [line for value in sections.values() for line in value.splitlines()
               if re.match(r'^\s*(?:[-*+] |\d+[.)] )', line)]
    if total > max_chars:
        errors.append(f'weekly form exceeds {max_chars} characters by {total - max_chars}; rewrite without clipping')
    if not dual and len(bullets) > 14:
        errors.append(f'weekly form has {len(bullets)} items; maximum is 14')
    for index, line in enumerate(bullets, 1):
        size = len(visible_text(line))
        if not dual and size > 100:
            errors.append(f'item {index} has {size} characters; maximum is 100')
    return {'ok': not errors, 'report_format': DUAL_FORMAT if dual else 'legacy-form',
            'report_chars': total, 'max_chars': max_chars,
            'section_chars': counts, 'items': len(bullets), 'errors': errors}


def weekly_brief(note, max_chars=None):
    checks = weekly_checks(note, max_chars)
    if not checks['ok']:
        raise ValueError('; '.join(checks['errors']))
    return '\n\n'.join('## ' + key + '\n\n' + value for key, value in form_sections(note).items())


def weekly_output(note, version='both'):
    checks = weekly_checks(note)
    if not checks['ok']:
        raise ValueError('; '.join(checks['errors']))
    versions = report_versions(note)
    if version == 'summary':
        return weekly_brief(note)
    if '详细版' not in versions:
        raise ValueError('legacy weekly form has no detailed version')
    selected = VERSIONS if version == 'both' else ('详细版',)
    return '\n\n'.join('## ' + title + '\n\n' + versions[title] for title in selected)


def safe_target(config, path):
    root = recap.resolve_vault_root(config)
    if root is None:
        raise ValueError('vault_path is required for durable progress and weekly writes')
    target = (root / path).resolve()
    if not recap.path_is_within(target, root.resolve()) or target.suffix != '.md':
        raise ValueError('target must be a Markdown note inside the configured vault')
    return target


def atomic_write(target, content):
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = target.stat().st_mode & 0o777 if target.exists() else 0o600
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.recap-', delete=False) as handle:
            temp_path = Path(handle.name)
            os.fchmod(handle.fileno(), mode)
            handle.write(content.encode('utf-8'))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def inventory(config, start, end):
    if end < start:
        raise ValueError('period end precedes start')
    notes, entries, missing = [], [], []
    day = start
    while day <= end:
        path = recap.daily_path(config, day)
        target = safe_target(config, path)
        if not target.exists():
            missing.append(day.isoformat())
            day += dt.timedelta(days=1)
            continue
        text = target.read_text(encoding='utf-8')  # Unreadable is an error, not an absent day.
        body = recap.remove_generated_block(recap.strip_frontmatter(text))
        titles = re.findall(r'^####\s+(.+)$', body, re.M)
        sections = recap.extract_sections(text)
        for i, section in enumerate(sections):
            fields = recap.parse_structured_fields(section['body'])
            entries.append({**fields, 'date': day.isoformat(), 'title': section['title'],
                            'time': recap.section_time(titles[i]),
                            'source': f'[[{path[:-3]}#{titles[i]}]]',
                            'links': recap.extract_wikilinks(fields['links']) + recap.extract_inline_paths(fields['links']),
                            'tags': recap.parse_tags_text(fields['tags']),
                            'work_items': recap.parse_rendered_work_items(fields['work_items'])})
        notes.append({'date': day.isoformat(), 'path': path, 'entries': len(sections),
                      'sha256': hashlib.sha256(text.encode()).hexdigest()})
        day += dt.timedelta(days=1)
    return {'period_start': start.isoformat(), 'period_end': end.isoformat(),
            'notes': notes, 'missing_dates': missing, 'entries': entries}


def validate_event(event):
    required = ('key', 'project', 'workstream', 'kind', 'occurred_on', 'stage', 'environment',
                'state', 'result', 'next_action', 'sources')
    if not isinstance(event, dict) or any(not event.get(k) for k in required):
        raise ValueError('progress event requires: ' + ', '.join(required))
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', event['key']):
        raise ValueError('event key must be a stable ASCII source/date/milestone locator')
    dt.date.fromisoformat(event['occurred_on'])
    if event['kind'] not in {'重点项目', '专项任务'} or event['stage'] not in STAGES or event['state'] not in STATES:
        raise ValueError('invalid progress kind, stage or state')
    if not isinstance(event['sources'], list) or not all(isinstance(x, str) and x.strip() for x in event['sources']):
        raise ValueError('progress sources must be a nonempty list of durable references')
    for metric in event.get('metrics', []):
        if any(k not in metric or str(metric[k]).strip() == '' for k in ('name', 'value', 'unit', 'definition', 'window', 'sample')):
            raise ValueError('metric needs name, value, unit, definition, window and sample')
        if 'baseline' in metric and metric.get('comparability') not in {'可比', '有限可比', '不可比'}:
            raise ValueError('a baseline requires an explicit comparability judgment')
    for field in ('sources', 'work_items', 'supersedes'):
        if field in event and (not isinstance(event[field], list) or not all(isinstance(x, str) for x in event[field])):
            raise ValueError(field + ' must be a list of strings')
    for text_field in ('evolution', 'tradeoffs', 'milestone'):
        if text_field in event and (not isinstance(event[text_field], str) or not event[text_field].strip()):
            raise ValueError(text_field + ' must be a nonempty string when supplied')
    if 'horizon' in event and event['horizon'] not in HORIZONS:
        raise ValueError('horizon must be one of: day, week, month, quarter, year')
    if 'related_workstreams' in event:
        rels = event['related_workstreams']
        if not isinstance(rels, list):
            raise ValueError('related_workstreams must be a list')
        for item in rels:
            if isinstance(item, str):
                if not item.strip():
                    raise ValueError('related_workstreams entries must be nonempty')
            elif isinstance(item, dict):
                if not str(item.get('workstream') or '').strip():
                    raise ValueError('related_workstreams object requires nonempty workstream')
                if item.get('relation', 'impacts') not in RELATIONS:
                    raise ValueError('related_workstreams relation must be one of: ' + ', '.join(sorted(RELATIONS)))
            else:
                raise ValueError('related_workstreams entries must be strings or objects')
    if event['key'] in event.get('supersedes', []):
        raise ValueError('an event cannot supersede itself')


def normalize_related_workstreams(event: dict) -> list[dict]:
    out = []
    for item in event.get('related_workstreams', []):
        if isinstance(item, str):
            out.append({'workstream': item.strip(), 'relation': 'impacts', 'note': ''})
        elif isinstance(item, dict):
            out.append({
                'workstream': str(item['workstream']).strip(),
                'relation': item.get('relation') or 'impacts',
                'note': str(item.get('note') or '').strip(),
            })
    return out


def event_anchor(key):
    return 'progress-' + hashlib.sha256(key.encode()).hexdigest()[:16]


def render_event(event):
    lines = [f'### {event["occurred_on"]} · {event["workstream"]} · {event["stage"]}', '',
             f'- **类别与状态**：{event["kind"]}；{event["state"]}（本条范围）。',
             f'- **范围**：{event["environment"]}', f'- **结果**：{event["result"]}']
    if event.get('milestone'):
        h_label = {'day': '日级', 'week': '周级', 'month': '月级'}.get(event.get('horizon', ''), '')
        prefix = f'[{h_label}里程碑] ' if h_label else ''
        lines.append('- **里程碑**：' + prefix + event['milestone'])
    if event.get('previous'):
        lines.append('- **承接**：' + event['previous'])
    if event.get('evolution'):
        lines.append('- **演进**：' + event['evolution'])
    if event.get('tradeoffs'):
        lines.append('- **取舍**：' + event['tradeoffs'])
    rels = normalize_related_workstreams(event)
    if rels:
        parts = []
        for r in rels:
            lbl = RELATION_LABELS.get(r['relation'], r['relation'])
            note = f'（{r["note"]}）' if r['note'] else ''
            parts.append(f'{lbl} → {r["workstream"]}{note}')
        lines.append('- **跨主线关联**：' + '；'.join(parts))
    if event.get('work_items'):
        lines.append('- **工作项**：' + '、'.join(event['work_items']))
    for metric in event.get('metrics', []):
        value = str(metric['value']) + ' ' + metric['unit']
        if 'baseline' in metric:
            value = str(metric['baseline']) + ' → ' + value + '；' + metric['comparability']
        lines.append(f'- **指标**：{metric["name"]}：{value}；{metric["definition"]}；'
                     f'窗口 {metric["window"]}；样本 {metric["sample"]}。')
    lines += ['- **下一步**：' + event['next_action'],
              '- **验收**：' + event.get('acceptance', '沿来源记录核对'),
              '- **跟进方**：' + event.get('owner', '未指定'),
              '- **来源**：' + ' · '.join(event['sources'])]
    if event.get('supersedes'):
        lines.append('- **更正**：' + '、'.join(f'[[#^{event_anchor(key)}|原记录]]' for key in event['supersedes']))
    lines += ['', '^' + event_anchor(event['key']), '',
              '<!-- RECAP_PROGRESS_JSON ' + json.dumps(event, ensure_ascii=False, sort_keys=True).replace('-->', '\\u002d\\u002d>') + ' -->']
    return '\n'.join(lines)


def read_events(text):
    events = [json.loads(m[1]) for m in EVENT_RE.finditer(text)]
    keys = set()
    for event in events:
        validate_event(event)
        if event['key'] in keys:
            raise ValueError('duplicate event key in saved progress note')
        if render_event(event) not in text:
            raise ValueError('generated progress block was edited; reconcile it before appending')
        keys.add(event['key'])
    if text.count('<!-- RECAP_PROGRESS_JSON ') != len(events):
        raise ValueError('malformed progress metadata')
    return events


def record_progress(config, path, incoming, recorded_on):
    target = safe_target(config, path)
    incoming = incoming if isinstance(incoming, list) else [incoming]
    if not incoming:
        raise ValueError('no progress events supplied')
    dt.date.fromisoformat(recorded_on)
    for event in incoming:
        validate_event(event)
        if event['occurred_on'] > recorded_on:
            raise ValueError('future milestones belong in next_action, not observed events')
    added, duplicate = [], 0
    with recap.note_lock(config, path):
        existing = target.read_text() if target.exists() else ''
        events = read_events(existing)
        indexed = {e['key']: e for e in events}
        projects = {e['project'] for e in events + incoming}
        if len(projects) != 1:
            raise ValueError('one progress note holds one project')
        for event in incoming:
            old = indexed.get(event['key'])
            if old:
                comparable = {k: v for k, v in old.items() if k != 'recorded_on'}
                candidate = {k: v for k, v in event.items() if k != 'recorded_on'}
                if comparable != candidate:
                    raise ValueError('same event key has different facts; append a sourced correction with supersedes')
                duplicate += 1
                continue
            if any(key not in indexed for key in event.get('supersedes', [])):
                raise ValueError('supersedes refers to an unknown earlier event')
            saved = {**event, 'recorded_on': recorded_on}
            indexed[event['key']] = saved
            added.append(saved)
        if added:
            if existing:
                meta, body = recap.split_frontmatter(existing)
                if meta.get('type') != 'project-progress':
                    raise ValueError('existing target is not a project-progress note')
            else:
                project = incoming[0]['project']
                meta = {'title': project + '项目进展台账', 'date': recorded_on,
                        'type': 'project-progress', 'project': project, 'status': 'review-ready',
                        'tags': ['项目进展'], '执行人': config.get('author', '未指定')}
                body = f'# {project}项目进展台账\n\n## TL;DR\n\n- 按事实发生日期记录阶段结果，保留指标定义、来源和下一步。\n- 历史记录不等于当前状态；周报和月报按目标截止日读取。\n- 原实施记录、Badcase 和待回顾表继续负责详细证据与跟进。\n\n## 进展记录\n'
            body = body.rstrip() + '\n\n' + '\n\n'.join(render_event(e) for e in added) + '\n'
            meta.update(updated=recorded_on, word_count=recap.count_body_chars(body))
            atomic_write(target, recap.render_note(meta, body))
        result_text = target.read_text()
        saved_events = read_events(result_text)
    return {'path': path, 'added': len(added), 'duplicates': duplicate, 'total': len(saved_events),
            'anchors': {e['key']: event_anchor(e['key']) for e in incoming}}


def save_weekly(config, path, text, expected='', max_chars=None, replace_user_final=False):
    checks = weekly_checks(text, max_chars)
    if not checks['ok']:
        raise ValueError('; '.join(checks['errors']))
    target = safe_target(config, path)
    with recap.note_lock(config, path):
        original = target.read_bytes() if target.exists() else None
        if original is not None:
            if hashlib.sha256(original).hexdigest() != expected:
                raise ValueError('weekly note exists or changed; reread and merge before supplying its SHA-256')
            old_note = original.decode('utf-8')
            old_meta = recap.split_frontmatter(old_note)[0]
            new_meta = recap.split_frontmatter(text)[0]
            if old_meta.get('summary_status') == 'user-final' and not replace_user_final:
                if (new_meta.get('summary_status') != 'user-final' or
                        report_versions(old_note)['总结版'] != report_versions(text)['总结版']):
                    raise ValueError('user-final summary is preserved; use --replace-user-final only for a user-requested revision')
            backup = recap.queue_db_path(config).parent / 'backups' / ('weekly-' + expected + '.md')
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists():
                backup.write_bytes(original)
                backup.chmod(0o600)
            elif backup.read_bytes() != original:
                raise ValueError('weekly backup does not match original')
        elif expected:
            raise ValueError('expected an existing weekly note but target is absent')
        meta, body = recap.split_frontmatter(text)
        body = body.rstrip() + '\n'
        meta.update(word_count=recap.count_body_chars(body), report_chars=checks['report_chars'],
                    report_max_chars=checks['max_chars'])
        atomic_write(target, recap.render_note(meta, body))
        readback = target.read_text()
        if not weekly_checks(readback, max_chars)['ok']:
            raise ValueError('saved weekly failed readback validation')
    return {'path': path, **checks}


def safe_workstream_filename(workstream: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', '_', workstream.strip()).strip('. ')
    cleaned = re.sub(r'\s+', ' ', cleaned)
    if not cleaned:
        raise ValueError('invalid empty workstream name')
    return cleaned + '.md'


def iso_week_label(date_str: str) -> tuple[str, str]:
    d = dt.date.fromisoformat(date_str)
    iso = d.isocalendar()
    monday = d - dt.timedelta(days=d.weekday())
    sunday = monday + dt.timedelta(days=6)
    return f'{iso.year}-W{iso.week:02d}', f'{monday.strftime("%m.%d")}–{sunday.strftime("%m.%d")}'


def active_events_only(events: list[dict]) -> list[dict]:
    superseded = {k for e in events for k in e.get('supersedes', [])}
    return [e for e in events if e['key'] not in superseded]


def quarter_label(date_str: str) -> str:
    d = dt.date.fromisoformat(date_str)
    q = (d.month - 1) // 3 + 1
    return f'{d.year}-Q{q}'


def workstream_shard_relpath(config: dict, workstream: str, shard_dir: str = '') -> str:
    base = (shard_dir or config.get('event_shard_dir') or '').rstrip('/')
    if not base:
        raise ValueError('event_shard_dir is required for sharded progress storage')
    return f'{base}/{safe_workstream_filename(workstream)}'


def resolve_legacy_ledgers(config: dict, ledger_path: str = '') -> list[str]:
    paths: list[str] = []
    if ledger_path:
        paths.append(ledger_path)
    for key in ('legacy_progress_notes', 'progress_notes'):
        mapping = config.get(key)
        if isinstance(mapping, dict):
            for v in mapping.values():
                if isinstance(v, str) and v.strip() and v.strip() not in paths:
                    paths.append(v.strip())
    return paths


def read_all_events(config: dict, ledger_path: str = '', shard_dir: str = '') -> list[dict]:
    """Read and merge events from frozen legacy ledger(s) plus per-workstream shards, tagging _source_relpath."""
    merged: dict[str, dict] = {}
    root = recap.resolve_vault_root(config)

    def ingest_file(relpath: str):
        target = safe_target(config, relpath)
        if not target.exists():
            return
        for ev in read_events(target.read_text(encoding='utf-8')):
            key = ev['key']
            if key in merged:
                old_cmp = {k: v for k, v in merged[key].items() if k not in ('recorded_on', '_source_relpath')}
                new_cmp = {k: v for k, v in ev.items() if k != 'recorded_on'}
                if old_cmp != new_cmp:
                    raise ValueError(f'conflicting duplicate event key across ledgers/shards: {key}')
                continue
            merged[key] = {**ev, '_source_relpath': relpath}

    for lp in resolve_legacy_ledgers(config, ledger_path):
        ingest_file(lp)

    sdir = (shard_dir or config.get('event_shard_dir') or '').rstrip('/')
    if sdir and root is not None:
        fs_dir = (root / sdir).resolve()
        if fs_dir.exists() and fs_dir.is_dir() and recap.path_is_within(fs_dir, root.resolve()):
            for md_file in sorted(fs_dir.glob('*.md')):
                rel = md_file.relative_to(root.resolve()).as_posix()
                ingest_file(rel)

    return sorted(merged.values(), key=lambda e: (e['occurred_on'], e.get('recorded_on', ''), e['key']))


def record_progress_sharded(
    config: dict,
    incoming,
    recorded_on: str,
    shard_dir: str = '',
    legacy_path: str = '',
) -> dict:
    """Write incoming events to per-workstream shard files (zero cross-workstream lock contention)."""
    incoming = incoming if isinstance(incoming, list) else [incoming]
    if not incoming:
        raise ValueError('no progress events supplied')
    dt.date.fromisoformat(recorded_on)
    for event in incoming:
        validate_event(event)
        if event['occurred_on'] > recorded_on:
            raise ValueError('future milestones belong in next_action, not observed events')

    # Read legacy keys once (read-only) so `supersedes` can reference frozen historical events.
    legacy_keys: set[str] = set()
    for lp in resolve_legacy_ledgers(config, legacy_path):
        lt = safe_target(config, lp)
        if lt.exists():
            for ev in read_events(lt.read_text(encoding='utf-8')):
                legacy_keys.add(ev['key'])

    by_ws: dict[str, list[dict]] = {}
    for ev in incoming:
        by_ws.setdefault(ev['workstream'], []).append(ev)

    total_added = 0
    total_dup = 0
    shard_results: dict[str, dict] = {}
    anchors: dict[str, str] = {}
    anchor_links: dict[str, str] = {}

    for ws in sorted(by_ws.keys()):
        ws_incoming = by_ws[ws]
        relpath = workstream_shard_relpath(config, ws, shard_dir)
        target = safe_target(config, relpath)
        added: list[dict] = []
        duplicate = 0
        with recap.note_lock(config, relpath):
            existing = target.read_text(encoding='utf-8') if target.exists() else ''
            events = read_events(existing) if existing else []
            indexed = {e['key']: e for e in events}
            projects = {e['project'] for e in events + ws_incoming}
            if len(projects) != 1:
                raise ValueError(f'one workstream shard holds one project: {ws}')
            for event in ws_incoming:
                old = indexed.get(event['key'])
                if old:
                    comparable = {k: v for k, v in old.items() if k != 'recorded_on'}
                    candidate = {k: v for k, v in event.items() if k != 'recorded_on'}
                    if comparable != candidate:
                        raise ValueError('same event key has different facts; append a sourced correction with supersedes')
                    duplicate += 1
                    continue
                if any(k not in indexed and k not in legacy_keys for k in event.get('supersedes', [])):
                    raise ValueError('supersedes refers to an unknown earlier event')
                saved = {**event, 'recorded_on': recorded_on}
                indexed[event['key']] = saved
                added.append(saved)
            if added:
                if existing:
                    meta, body = recap.split_frontmatter(existing)
                    if meta.get('type') not in ('project-progress', 'workstream-event-shard'):
                        raise ValueError('existing shard is not a progress event shard')
                else:
                    project = ws_incoming[0]['project']
                    meta = {
                        'title': f'{project} · {ws} 事件分片日志',
                        'date': recorded_on,
                        'type': 'workstream-event-shard',
                        'project': project,
                        'workstream': ws,
                        'status': 'review-ready',
                        'tags': [project.lower(), '事件分片'],
                        '执行人': config.get('author', '未指定'),
                    }
                    body = (
                        f'# {project} · {ws} 事件分片日志\n\n'
                        f'> 本文件是长线主线「{ws}」的独立事件分片日志（按主线隔离并发锁，替代旧单文件大台账）。\n\n'
                        '## 进展记录\n'
                    )
                body = body.rstrip() + '\n\n' + '\n\n'.join(render_event(e) for e in added) + '\n'
                meta.update(updated=recorded_on, word_count=recap.count_body_chars(body))
                atomic_write(target, recap.render_note(meta, body))
            saved_events = read_events(target.read_text(encoding='utf-8')) if target.exists() else []
        stem = relpath[:-3] if relpath.endswith('.md') else relpath
        for ev in ws_incoming:
            anc = event_anchor(ev['key'])
            anchors[ev['key']] = anc
            anchor_links[ev['key']] = f'[[{stem}#^{anc}|{ev["kind"]} · {ws}]]'
        total_added += len(added)
        total_dup += duplicate
        shard_results[ws] = {'path': relpath, 'added': len(added), 'duplicates': duplicate, 'total': len(saved_events)}

    return {
        'sharded': True,
        'added': total_added,
        'duplicates': total_dup,
        'shards': shard_results,
        'anchors': anchors,
        'anchor_links': anchor_links,
    }


def workstream_dossier_relpath(config: dict, workstream: str, workstream_dir: str = '', lifecycle: str = 'active') -> str:
    base = (workstream_dir or config.get('workstream_dir') or 'Memory/workstreams').rstrip('/')
    sub = ''
    if lifecycle in ('completed', 'paused'):
        sub = str(config.get('archived_workstream_subdir') or '').strip('/')
    else:
        sub = str(config.get('active_workstream_subdir') or '').strip('/')
    fname = safe_workstream_filename(workstream)
    return f'{base}/{sub}/{fname}' if sub else f'{base}/{fname}'


def find_existing_dossier(config: dict, workstream: str, workstream_dir: str = '') -> tuple[str, str]:
    """Locate an existing dossier across active/archived/root subdirs and return (relpath, lifecycle)."""
    base = (workstream_dir or config.get('workstream_dir') or 'Memory/workstreams').rstrip('/')
    fname = safe_workstream_filename(workstream)
    active_sub = str(config.get('active_workstream_subdir') or '').strip('/')
    archived_sub = str(config.get('archived_workstream_subdir') or '').strip('/')
    candidates: list[tuple[str, str]] = []
    if active_sub:
        candidates.append((f'{base}/{active_sub}/{fname}', 'active'))
    if archived_sub:
        candidates.append((f'{base}/{archived_sub}/{fname}', 'completed'))
    candidates.append((f'{base}/{fname}', 'active'))
    for rel, fallback_lc in candidates:
        target = safe_target(config, rel)
        if target.exists():
            meta, _ = recap.split_frontmatter(target.read_text(encoding='utf-8'))
            lc = str(meta.get('lifecycle') or '').strip()
            return rel, (lc if lc in LIFECYCLES else fallback_lc)
    return '', ''


def render_workstream_sync_block(project: str, workstream: str, events: list[dict], ledger_relpath: str, incoming_links: list[dict] | None = None) -> str:
    ordered = sorted(events, key=lambda e: (e['occurred_on'], e.get('recorded_on', ''), e['key']))
    active = active_events_only(ordered)
    latest = active[-1] if active else ordered[-1]
    dates = sorted({e['occurred_on'] for e in ordered})
    weeks = sorted({iso_week_label(e['occurred_on'])[0] for e in ordered})
    months = sorted({e['occurred_on'][:7] for e in ordered})
    quarters = sorted({quarter_label(e['occurred_on']) for e in ordered})
    work_items = recap.uniq_keep_order([w for e in ordered for w in e.get('work_items', [])])
    sources = recap.uniq_keep_order([s for e in ordered for s in e.get('sources', [])])
    default_stem = ledger_relpath[:-3] if ledger_relpath.endswith('.md') else ledger_relpath
    incoming_links = incoming_links or []

    def source_stem_for(ev: dict) -> str:
        src = ev.get('_source_relpath') or ledger_relpath
        return src[:-3] if src.endswith('.md') else src

    outgoing_ws = recap.uniq_keep_order([
        f'{RELATION_LABELS.get(r["relation"], r["relation"])} → {r["workstream"]}'
        for e in active for r in normalize_related_workstreams(e)
        if r['workstream'] != workstream
    ])
    incoming_ws = recap.uniq_keep_order([
        f'{item["source_workstream"]}（{RELATION_LABELS.get(item["relation"], item["relation"])}）'
        for item in incoming_links
    ])

    all_metrics = [
        (e['occurred_on'], source_stem_for(e), event_anchor(e['key']), m)
        for e in active for m in e.get('metrics', [])
    ]

    lines = [
        WS_SYNC_START,
        '## 跨周期自动同步视图（事件库编译，勿手工改此区块）',
        '',
        '### 周期概览',
        '',
        '| 维度 | 当前状态 |',
        '| --- | --- |',
        f'| 所属项目 / 类别 | `{project}` / {latest["kind"]} |',
        f'| 跨度与活跃度 | `{dates[0]}` 至 `{dates[-1]}`（跨 **{len(quarters)} 个季度 / {len(months)} 个月 / {len(weeks)} 个自然周 / {len(dates)} 个工作日**，累计 **{len(ordered)}** 条阶段记录） |',
        f'| 最新阶段与状态 | **{latest["stage"]} · {latest["state"]}**（范围：{latest["environment"]}） |',
        f'| 关键里程碑 / 量化指标 | **{sum(1 for e in active if e.get("milestone"))} 个里程碑** · **{len(all_metrics)} 条实测指标** |',
        f'| 最新待推进动作 | {latest["next_action"]} |',
        f'| 关联工作项 | {" · ".join(work_items[-10:]) if work_items else "无"} |',
        f'| 对外关联主线 | {"；".join(outgoing_ws) if outgoing_ws else "无"} |',
        f'| 外部支撑/挂接来源 | {"；".join(incoming_ws) if incoming_ws else "无"} |',
        f'| 关键来源与实施记录 | {" · ".join(sources[-6:]) if sources else "无"} |',
        '',
    ]

    # Outcome & Metrics Ledger (high-value table for Monthly / Quarterly / Annual rollups)
    if all_metrics:
        lines.extend([
            '### 量化成效与指标总表（月报 / 年报核心依据）',
            '',
            '| 日期 | 指标名称 | 基线 → 实测结果 | 可比性 | 样本与窗口 | 溯源 |',
            '| --- | --- | --- | --- | --- | --- |',
        ])
        for m_date, stem, anc, m in reversed(all_metrics[-25:]):
            val_txt = (
                f'{m["baseline"]} → **{m["value"]} {m["unit"]}**'
                if 'baseline' in m
                else f'**{m["value"]} {m["unit"]}**'
            )
            comp = m.get('comparability', '单点实测')
            sample_win = f'{m["sample"]}（{m["window"]}）'
            safe_name = str(m['name']).replace('|', '/')
            safe_val = val_txt.replace('|', '/')
            safe_sw = sample_win.replace('|', '/')
            lines.append(
                f'| {m_date} | {safe_name} | {safe_val} | {comp} | {safe_sw} | [[{stem}#^{anc}\\|证据]] |'
            )
        lines.append('')

    if incoming_links:
        lines.extend([
            '### 跨主线联动节点（外部支撑与短线挂接，仅做关联视图、不重复计主交付）',
            '',
        ])
        for item in sorted(incoming_links, key=lambda x: (x['occurred_on'], x['key']), reverse=True)[:15]:
            lbl = RELATION_LABELS.get(item['relation'], item['relation'])
            anc = event_anchor(item['key'])
            stem = item.get('source_stem') or default_stem
            note_txt = f' — {item["note"]}' if item.get('note') else ''
            lines.append(
                f'- **{item["occurred_on"]} · 来自 `{item["source_workstream"]}`（{lbl}）**：'
                f'{item["result"]}{note_txt}（[[{stem}#^{anc}|原事件]]）'
            )
        lines.append('')

    # Collect explicit milestones across the whole timeline
    milestones = [e for e in active if e.get('milestone')]
    if milestones:
        lines.extend(['### 跨周期关键里程碑', '', '| 日期 | 季度 | 周期 | 阶段 | 里程碑 | 溯源 |', '| --- | --- | --- | --- | --- | --- |'])
        for e in milestones:
            h_lbl = {'day': '日', 'week': '周', 'month': '月', 'quarter': '季', 'year': '年'}.get(e.get('horizon', ''), '阶段')
            anc = event_anchor(e['key'])
            stem = source_stem_for(e)
            safe_ms = str(e['milestone']).replace('|', '/')
            lines.append(f'| {e["occurred_on"]} | {quarter_label(e["occurred_on"])} | {h_lbl} | {e["stage"]} | {safe_ms} | [[{stem}#^{anc}\\|事件]] |')
        lines.append('')

    # Group by Month -> ISO Week (newest month/week first so living review sees current progress immediately)
    lines.append('### 按月与周推进轨迹（含演进脉络与关键取舍）')
    lines.append('')
    by_month: dict[str, dict[str, list[dict]]] = {}
    for e in ordered:
        ym = e['occurred_on'][:7]
        wk, wk_span = iso_week_label(e['occurred_on'])
        by_month.setdefault(ym, {}).setdefault(f'{wk}（{wk_span}）', []).append(e)

    for ym in sorted(by_month.keys(), reverse=True):
        lines.append(f'#### {ym}（{quarter_label(ym + "-01")}）')
        lines.append('')
        for wk_title in sorted(by_month[ym].keys(), reverse=True):
            wk_events = by_month[ym][wk_title]
            wk_stages = ' → '.join(recap.uniq_keep_order([e['stage'] for e in wk_events]))
            lines.append(f'##### {wk_title}（{len(wk_events)} 条 · 阶段：{wk_stages}）')
            lines.append('')
            for e in wk_events:
                anc = event_anchor(e['key'])
                stem = source_stem_for(e)
                ms_tag = f'【里程碑：{e["milestone"]}】' if e.get('milestone') else ''
                lines.append(
                    f'- **{e["occurred_on"]} · {e["stage"]}（{e["state"]}）**{ms_tag}：{e["result"]} '
                    f'（[[{stem}#^{anc}|详情]]）'
                )
                if e.get('evolution'):
                    lines.append(f'  - **演进脉络**：{e["evolution"]}')
                if e.get('tradeoffs'):
                    lines.append(f'  - **关键取舍**：{e["tradeoffs"]}')
                for m in e.get('metrics', [])[:3]:
                    val = f'{m["baseline"]} → {m["value"]} {m["unit"]}（{m["comparability"]}）' if 'baseline' in m else f'{m["value"]} {m["unit"]}'
                    lines.append(f'  - **关键指标**：{m["name"]}：{val}（{m["definition"]}；样本 {m["sample"]}）')
            lines.append('')

    event_sources = recap.uniq_keep_order([e.get('_source_relpath') for e in ordered if e.get('_source_relpath')]) or ([ledger_relpath] if ledger_relpath else [])
    lines.extend([
        '### 当前未闭环下一步与验收标准',
        '',
        f'- **下一步**：{latest["next_action"]}',
        f'- **验收方式**：{latest.get("acceptance", "沿来源记录核对")}',
        f'- **跟进方**：{latest.get("owner", "未指定")}',
        f'- **底层事件溯源**：{" · ".join(f"[[{p}]]" for p in event_sources)}',
        WS_SYNC_END,
    ])
    return '\n'.join(lines)


def default_workstream_header(project: str, workstream: str, north_star: str = '', promotion_reason: str = '') -> str:
    ns_line = north_star.strip() if north_star.strip() else '待补充（说明这条长线持续解决什么业务或系统根因）。'
    lines = [
        f'# 长线主线档案：{workstream}',
        '',
        '> 本文件是跨周、跨月、跨年度长线任务的**活页总档**：上方保留长期目标、北极星指标与核心架构演进（人工或 Agent 精修，脚本刷新绝不覆盖）；下方由事件库自动编译量化成效总表、里程碑与按月/周推进轨迹，供周报、月度复盘与年度总结直接读取。',
        '',
        '## 长线目标与北极星指标',
        '',
        f'- **长期北极星目标**：{ns_line}',
        '- **本季度 / 本月核心目标**：待补充。',
        '- **本周关键里程碑**：待补充。',
    ]
    if promotion_reason.strip():
        lines.append(f'- **晋升长线依据**：{promotion_reason.strip()}')
    lines.extend([
        '',
        '## 核心思维演进与架构取舍总览',
        '',
        '- 待沉淀或由关联《演进与实施记录》提炼：记录最关键的认知翻转、为什么选当前路线、以及哪些方案被主动否定或暂缓。',
        '',
    ])
    return '\n'.join(lines)


def render_portfolio_map(
    project: str,
    synced: list[dict],
    edges: list[tuple[str, str, str]],
    ledger_relpath: str,
    shard_dir: str = '',
    promotion_candidates: list[dict] | None = None,
) -> str:
    active_items = [x for x in synced if x.get('lifecycle', 'active') == 'active']
    archived_items = [x for x in synced if x.get('lifecycle', 'active') != 'active']
    active_items.sort(key=lambda x: (0 if x['kind'] == '重点项目' else 1, x['last_occurred']), reverse=False)
    active_items.sort(key=lambda x: x['last_occurred'], reverse=True)
    archived_items.sort(key=lambda x: x['last_occurred'], reverse=True)

    lines = [
        f'# {project} 长线主线全景与跨项目关联地图',
        '',
        '> 由 `weekly_review.py sync-workstreams` 自动编译，供日常鸟瞰及周报 / 月报 / 年度总结首步定位使用。所有交付只归属唯一主主线，跨主线耦合通过关联边呈现，绝不重复计成果。',
        '',
        f'## 一、进行中长线主线（{len(active_items)} 条）',
        '',
        '| 主线活页总档 | 类别 | 当前阶段与状态 | 里程碑 / 指标 | 活跃周 / 事件 | 最近推进日 |',
        '| --- | --- | --- | --- | --- | --- |',
    ]
    for item in active_items:
        stem = item['path'][:-3] if item['path'].endswith('.md') else item['path']
        lines.append(
            f'| [[{stem}\\|{item["workstream"]}]] | {item["kind"]} | {item["stage"]} · {item["status"]} | '
            f'{item.get("milestones", 0)} 碑 / {item.get("metrics", 0)} 指标 | '
            f'{item["active_weeks"]} 周 / {item["events"]} 条 | {item["last_occurred"]} |'
        )
    lines.append('')

    if archived_items:
        lines.extend([
            f'## 二、已收官 / 归档长线（{len(archived_items)} 条，月报与年度总结可直取）',
            '',
            '| 主线活页总档 | 生命周期 | 收官阶段与状态 | 里程碑 / 指标 | 跨度与事件 | 最后推进日 |',
            '| --- | --- | --- | --- | --- | --- |',
        ])
        lc_labels = {'completed': '已收官', 'paused': '已搁置'}
        for item in archived_items:
            stem = item['path'][:-3] if item['path'].endswith('.md') else item['path']
            lc_lbl = lc_labels.get(item.get('lifecycle', 'completed'), '已归档')
            lines.append(
                f'| [[{stem}\\|{item["workstream"]}]] | {lc_lbl} | {item["stage"]} · {item["status"]} | '
                f'{item.get("milestones", 0)} 碑 / {item.get("metrics", 0)} 指标 | '
                f'{item["active_weeks"]} 周 / {item["events"]} 条 | {item["last_occurred"]} |'
            )
        lines.append('')

    if edges:
        lines.extend(['## 三、跨主线耦合与依赖关系图', '', '```mermaid', 'flowchart LR'])
        node_ids = {}
        for idx, name in enumerate(recap.uniq_keep_order([a for a, _, _ in edges] + [b for _, b, _ in edges]), 1):
            nid = f'W{idx}'
            node_ids[name] = nid
            safe_lbl = name.replace('"', "'")
            lines.append(f'    {nid}["{safe_lbl}"]')
        for src, dst, rel in recap.uniq_keep_order(edges):
            lbl = RELATION_LABELS.get(rel, rel)
            lines.append(f'    {node_ids[src]} -->|"{lbl}"| {node_ids[dst]}')
        lines.extend(['```', ''])

    if promotion_candidates:
        lines.extend([
            f'## 四、候选晋升长线提示（{len(promotion_candidates)} 项）',
            '',
            '> 以下短线或专项近期出现跨天/跨会话延续或阶段跃迁，下次 recap 可直接运行 `promote-workstream` 晋升为长线主线：',
            '',
            '| 候选主题 | 活跃天数 / 条目 | 晋升依据 |',
            '| --- | --- | --- |',
        ])
        for cand in promotion_candidates[:10]:
            reasons = '；'.join(cand.get('reasons', []))
            lines.append(f'| {cand["workstream"]} | {cand["days"]} 天 / {cand["events"]} 条 | {reasons} |')
        lines.append('')

    lines.extend([
        '## 五、目录结构与索引入口',
        '',
        '- **动态看板（Obsidian Bases）**：`Memory/index/Long-Line Workstreams.base`（含进行中 / 已收官 / 年报成效三视图）',
    ])
    if shard_dir:
        lines.append(f'- **按主线事件分片目录（并发写入源）**：`{shard_dir}/`')
    if ledger_relpath:
        lines.append(f'- **历史只读事件归档（冻结，不再追加）**：[[{ledger_relpath}]]')
    lines.append('')
    return '\n'.join(lines)


def detect_promotion_candidates(
    config: dict,
    ledger_path: str = '',
    shard_dir: str = '',
    workstream_dir: str = '',
    days: int = 30,
    end_date: dt.date | None = None,
) -> list[dict]:
    """Identify short-line topics or standalone tasks that warrant promotion to Long-Line workstreams."""
    end_d = end_date or dt.date.today()
    start_d = end_d - dt.timedelta(days=max(1, days - 1))
    events = read_all_events(config, ledger_path, shard_dir)
    candidates: list[dict] = []
    seen_names: set[str] = set()

    # 1. Check structured events whose workstream does not yet have a Living Dossier
    by_ws: dict[str, list[dict]] = {}
    for ev in events:
        by_ws.setdefault(ev['workstream'], []).append(ev)

    for ws, ws_events in sorted(by_ws.items()):
        existing_path, _ = find_existing_dossier(config, ws, workstream_dir)
        if existing_path:
            continue
        ev_days = {e['occurred_on'] for e in ws_events}
        ev_stages = {e['stage'] for e in ws_events}
        has_ms = any(e.get('milestone') for e in ws_events)
        has_rel = any(normalize_related_workstreams(e) for e in ws_events)
        reasons = []
        if len(ev_days) >= 2:
            reasons.append(f'跨 {len(ev_days)} 个工作日持续推进')
        if len(ws_events) >= 2:
            reasons.append(f'累计 {len(ws_events)} 次阶段记录')
        if len(ev_stages) >= 2:
            reasons.append(f'出现多阶段跃迁（{" → ".join(sorted(ev_stages))}）')
        if has_ms:
            reasons.append('包含明确里程碑')
        if has_rel:
            reasons.append('已与其他长线产生跨主线耦合')
        if reasons:
            seen_names.add(ws)
            candidates.append({
                'workstream': ws,
                'project': ws_events[-1]['project'],
                'source': 'events',
                'days': len(ev_days),
                'events': len(ws_events),
                'last_occurred': max(ev_days),
                'reasons': reasons,
            })

    # 2. Check recent short-line Daily Note entries not yet covered by structured long-line events
    tracked_work_items: set[str] = set()
    for ev in events:
        for wid in (ev.get('work_items') or []):
            tracked_work_items.add(str(wid).upper())
    inv = inventory(config, start_d, end_d)
    short_buckets: dict[str, list[dict]] = {}
    for entry in inv['entries']:
        if ('长线' in (entry.get('track') or '')) or entry.get('tracking') or entry.get('progress'):
            continue
        entry_wids = {str(w).upper() for w in (entry.get('work_items') or [])}
        if entry_wids and (entry_wids & tracked_work_items):
            continue
        norm_b = recap.normalize_bucket(entry['title'])
        bucket = ''
        if norm_b and len(norm_b) >= 2 and not re.fullmatch(r'[A-Z]{2,5}', norm_b):
            bucket = norm_b
        if bucket:
            short_buckets.setdefault(bucket, []).append(entry)

    for bucket, entries in sorted(short_buckets.items()):
        if bucket in seen_names:
            continue
        existing_path, _ = find_existing_dossier(config, bucket, workstream_dir)
        if existing_path:
            continue
        e_days = {e['date'] for e in entries}
        if len(e_days) >= 2 or len(entries) >= 3:
            reasons = []
            if len(e_days) >= 2:
                reasons.append(f'近 {days} 天内跨 {len(e_days)} 天反复出现在日报')
            if len(entries) >= 3:
                reasons.append(f'已累计 {len(entries)} 条短线记录')
            candidates.append({
                'workstream': bucket,
                'project': next(iter((config.get('progress_notes') or config.get('legacy_progress_notes') or {'Project': ''}).keys())),
                'source': 'daily_notes',
                'days': len(e_days),
                'events': len(entries),
                'last_occurred': max(e_days),
                'reasons': reasons,
                'sample_titles': [e['title'] for e in entries[:4]],
            })

    candidates.sort(key=lambda x: (-x['days'], -x['events'], x['workstream']))
    return candidates


def sync_workstreams(
    config: dict,
    ledger_path: str = '',
    workstream_dir: str = '',
    workstreams_filter: list[str] | None = None,
    min_events: int = 3,
    shard_dir: str = '',
) -> dict:
    resolved_shard_dir = (shard_dir or config.get('event_shard_dir') or '').rstrip('/')
    events = read_all_events(config, ledger_path, resolved_shard_dir)
    if not events:
        return {'synced': [], 'skipped': [], 'base_index': '', 'portfolio_map': '', 'promotion_candidates': []}
    active_all = active_events_only(events)
    by_ws: dict[str, list[dict]] = {}
    incoming_by_ws: dict[str, list[dict]] = {}
    edges: list[tuple[str, str, str]] = []
    for e in events:
        by_ws.setdefault(e['workstream'], []).append(e)
    for e in active_all:
        src_path = e.get('_source_relpath') or ledger_path
        src_stem = src_path[:-3] if src_path.endswith('.md') else src_path
        for r in normalize_related_workstreams(e):
            if r['workstream'] and r['workstream'] != e['workstream']:
                incoming_by_ws.setdefault(r['workstream'], []).append({
                    'key': e['key'],
                    'occurred_on': e['occurred_on'],
                    'source_workstream': e['workstream'],
                    'source_stem': src_stem,
                    'relation': r['relation'],
                    'note': r['note'],
                    'result': e['result'],
                })
                edges.append((e['workstream'], r['workstream'], r['relation']))

    filter_set = {w.strip() for w in (workstreams_filter or []) if w.strip()}
    synced, skipped = [], []
    project_name = events[-1]['project']
    primary_legacy = ledger_path or (resolve_legacy_ledgers(config)[0] if resolve_legacy_ledgers(config) else '')

    for ws, ws_events in sorted(by_ws.items()):
        if filter_set and ws not in filter_set:
            continue
        existing_rel, existing_lc = find_existing_dossier(config, ws, workstream_dir)
        days = {e['occurred_on'] for e in ws_events}
        is_key = any(e['kind'] == '重点项目' for e in ws_events)
        # Already-promoted dossiers ALWAYS sync even with 1 event!
        if not filter_set and not existing_rel and not (is_key or len(ws_events) >= min_events or len(days) >= 2):
            skipped.append({'workstream': ws, 'events': len(ws_events), 'days': len(days), 'reason': 'short_standalone'})
            continue

        project = ws_events[-1]['project']
        ordered = sorted(ws_events, key=lambda e: (e['occurred_on'], e.get('recorded_on', ''), e['key']))
        active = active_events_only(ordered)
        latest = active[-1] if active else ordered[-1]
        weeks = sorted({iso_week_label(e['occurred_on'])[0] for e in ordered})
        quarters = sorted({quarter_label(e['occurred_on']) for e in ordered})
        milestone_cnt = sum(1 for e in active if e.get('milestone'))
        metric_cnt = sum(len(e.get('metrics', [])) for e in active)

        lifecycle = existing_lc or 'active'
        relpath = existing_rel or workstream_dossier_relpath(config, ws, workstream_dir, lifecycle=lifecycle)
        target = safe_target(config, relpath)
        sync_block = render_workstream_sync_block(project, ws, ordered, primary_legacy, incoming_by_ws.get(ws, []))

        with recap.note_lock(config, relpath):
            if target.exists():
                existing = target.read_text(encoding='utf-8')
                old_meta, old_body = recap.split_frontmatter(existing)
                if WS_SYNC_START in old_body and WS_SYNC_END in old_body:
                    pre = old_body[:old_body.index(WS_SYNC_START)].rstrip()
                    post = old_body[old_body.index(WS_SYNC_END) + len(WS_SYNC_END):].lstrip()
                    body = pre + '\n\n' + sync_block + ('\n\n' + post if post else '\n')
                else:
                    body = old_body.rstrip() + '\n\n' + sync_block + '\n'
                meta = dict(old_meta)
                if meta.get('lifecycle') in LIFECYCLES:
                    lifecycle = str(meta['lifecycle'])
            else:
                body = default_workstream_header(project, ws) + sync_block + '\n'
                meta = {'date': ordered[0]['occurred_on'], 'tags': [project.lower(), '长线主线']}

            meta.update({
                'title': f'长线主线档案：{ws}',
                'type': 'workstream-dossier',
                'track_type': 'long_line',
                'lifecycle': lifecycle,
                'project': project,
                'workstream': ws,
                'kind': latest['kind'],
                'status': latest['state'],
                'current_stage': latest['stage'],
                'first_occurred': ordered[0]['occurred_on'],
                'last_occurred': latest['occurred_on'],
                'active_quarters': ', '.join(quarters),
                'active_days': len(days),
                'active_weeks': len(weeks),
                'milestone_count': milestone_cnt,
                'metric_count': metric_cnt,
                'event_count': len(ordered),
                'updated': dt.date.today().isoformat(),
                '执行人': config.get('author', ''),
                'word_count': recap.count_body_chars(body),
            })
            atomic_write(target, recap.render_note(meta, body))
        synced.append({
            'workstream': ws,
            'kind': latest['kind'],
            'lifecycle': lifecycle,
            'path': relpath,
            'events': len(ordered),
            'active_weeks': len(weeks),
            'milestones': milestone_cnt,
            'metrics': metric_cnt,
            'status': latest['state'],
            'stage': latest['stage'],
            'last_occurred': latest['occurred_on'],
        })

    # Include any promoted-but-zero-event dossiers living in active/archived dirs so portfolio map never drops them
    root = recap.resolve_vault_root(config)
    base_dir = (workstream_dir or config.get('workstream_dir') or 'Memory/workstreams').rstrip('/')
    if not filter_set and root is not None:
        synced_names = {s['workstream'] for s in synced}
        scan_dirs = [base_dir]
        for sub_key in ('active_workstream_subdir', 'archived_workstream_subdir'):
            sub = str(config.get(sub_key) or '').strip('/')
            if sub:
                scan_dirs.append(f'{base_dir}/{sub}')
        for d_rel in recap.uniq_keep_order(scan_dirs):
            d_fs = (root / d_rel).resolve()
            if not d_fs.exists() or not d_fs.is_dir():
                continue
            for md in sorted(d_fs.glob('*.md')):
                rel = md.relative_to(root.resolve()).as_posix()
                meta, _ = recap.split_frontmatter(md.read_text(encoding='utf-8'))
                if meta.get('type') != 'workstream-dossier':
                    continue
                ws_name = str(meta.get('workstream') or md.stem)
                if ws_name in synced_names:
                    continue
                synced_names.add(ws_name)
                synced.append({
                    'workstream': ws_name,
                    'kind': str(meta.get('kind') or '重点项目'),
                    'lifecycle': str(meta.get('lifecycle') or 'active'),
                    'path': rel,
                    'events': int(meta.get('event_count') or 0),
                    'active_weeks': int(meta.get('active_weeks') or 1),
                    'milestones': int(meta.get('milestone_count') or 0),
                    'metrics': int(meta.get('metric_count') or 0),
                    'status': str(meta.get('status') or '推进中'),
                    'stage': str(meta.get('current_stage') or '调研完成'),
                    'last_occurred': str(meta.get('last_occurred') or meta.get('date') or dt.date.today().isoformat()),
                })

    promo_candidates = []
    portfolio_rel = ''
    if not filter_set and synced:
        promo_candidates = detect_promotion_candidates(config, ledger_path, resolved_shard_dir, workstream_dir)
        portfolio_rel = f'{base_dir}/00_长线项目全景与关联地图.md'
        portfolio_body = render_portfolio_map(
            project_name, synced, edges, primary_legacy,
            shard_dir=resolved_shard_dir,
            promotion_candidates=promo_candidates,
        )
        portfolio_meta = {
            'title': f'{project_name} 长线主线全景与跨项目关联地图',
            'date': dt.date.today().isoformat(),
            'updated': dt.date.today().isoformat(),
            'type': 'workstream-portfolio-map',
            'project': project_name,
            'status': 'review-ready',
            'tags': [project_name.lower(), '长线主线', '项目全景'],
            '执行人': config.get('author', ''),
            'word_count': recap.count_body_chars(portfolio_body),
        }
        with recap.note_lock(config, portfolio_rel):
            atomic_write(safe_target(config, portfolio_rel), recap.render_note(portfolio_meta, portfolio_body))

    base_path = recap.base_index_path(config, 'workstreams')
    with recap.note_lock(config, base_path):
        recap.create_or_overwrite_note(config, base_path, recap.build_base_index_content('workstreams'))
    return {
        'synced': synced,
        'skipped': skipped,
        'base_index': base_path,
        'portfolio_map': portfolio_rel,
        'promotion_candidates': promo_candidates,
    }


def promote_workstream(
    config: dict,
    workstream: str,
    project: str,
    reason: str = '',
    north_star: str = '',
    backfill_days: int = 30,
    ledger_path: str = '',
    shard_dir: str = '',
    workstream_dir: str = '',
) -> dict:
    """Promote a short-line topic or new strategic track into an active Long-Line workstream dossier."""
    ws = workstream.strip()
    if not ws:
        raise ValueError('workstream name is required')
    today = dt.date.today()
    resolved_shard_dir = (shard_dir or config.get('event_shard_dir') or '').rstrip('/')
    existing_rel, existing_lc = find_existing_dossier(config, ws, workstream_dir)
    if existing_rel and existing_lc == 'active':
        return {'status': 'already_active', 'workstream': ws, 'path': existing_rel, 'backfilled': 0}

    # Backfill matching recent Daily Note entries into shard if requested and shard_dir is available
    backfilled = 0
    if backfill_days > 0 and resolved_shard_dir:
        inv = inventory(config, today - dt.timedelta(days=backfill_days - 1), today)
        seed_events: list[dict] = []
        ws_lower = ws.lower()
        for idx, entry in enumerate(inv['entries'], 1):
            haystack = ' '.join([
                entry.get('title', ''),
                entry.get('conclusion', ''),
                ' '.join(entry.get('tags', [])),
                ' '.join(entry.get('work_items', [])),
            ]).lower()
            if ws_lower not in haystack:
                continue
            key = f'promote-{hashlib.sha256((ws + entry["date"] + entry["title"]).encode()).hexdigest()[:12]}'
            seed_events.append({
                'key': key,
                'project': project,
                'workstream': ws,
                'kind': '重点项目',
                'occurred_on': entry['date'],
                'stage': '本地实现',
                'environment': '日常推进（由短线回填）',
                'state': '推进中',
                'result': entry.get('conclusion') or entry.get('solution') or entry['title'],
                'next_action': '承接长线主线推进。',
                'sources': [entry['source']],
                'work_items': entry.get('work_items', []),
            })
        if seed_events:
            res = record_progress_sharded(config, seed_events, today.isoformat(), resolved_shard_dir, ledger_path)
            backfilled = res['added']

    target_rel = workstream_dossier_relpath(config, ws, workstream_dir, lifecycle='active')
    target_fs = safe_target(config, target_rel)
    with recap.note_lock(config, target_rel):
        if existing_rel and existing_rel != target_rel:
            old_fs = safe_target(config, existing_rel)
            old_meta, old_body = recap.split_frontmatter(old_fs.read_text(encoding='utf-8'))
            meta = dict(old_meta)
            body = old_body
            old_fs.unlink(missing_ok=True)
        else:
            meta = {'date': today.isoformat(), 'tags': [project.lower(), '长线主线']}
            body = default_workstream_header(project, ws, north_star=north_star, promotion_reason=reason)
        meta.update({
            'title': f'长线主线档案：{ws}',
            'type': 'workstream-dossier',
            'track_type': 'long_line',
            'lifecycle': 'active',
            'promoted_from': 'short_line',
            'promoted_on': today.isoformat(),
            'promotion_reason': reason or '由 Agent / 用户动态晋升为长线主线',
            'project': project,
            'workstream': ws,
            'kind': '重点项目',
            'status': '推进中',
            'current_stage': str(meta.get('current_stage') or '调研完成'),
            'first_occurred': str(meta.get('first_occurred') or today.isoformat()),
            'last_occurred': str(meta.get('last_occurred') or today.isoformat()),
            'active_quarters': quarter_label(today.isoformat()),
            'updated': today.isoformat(),
            '执行人': config.get('author', ''),
            'word_count': recap.count_body_chars(body),
        })
        atomic_write(target_fs, recap.render_note(meta, body))

    sync_res = sync_workstreams(config, ledger_path, workstream_dir, shard_dir=resolved_shard_dir)
    return {
        'status': 'promoted',
        'workstream': ws,
        'path': target_rel,
        'backfilled': backfilled,
        'portfolio_map': sync_res.get('portfolio_map', ''),
    }


def transition_workstream_lifecycle(
    config: dict,
    workstream: str,
    target_lifecycle: str,
    status_label: str = '',
    reason: str = '',
    ledger_path: str = '',
    shard_dir: str = '',
    workstream_dir: str = '',
) -> dict:
    """Move a workstream dossier cleanly between active (进行中) and archived (已收官) directories."""
    if target_lifecycle not in LIFECYCLES:
        raise ValueError('lifecycle must be one of: active, completed, paused')
    ws = workstream.strip()
    existing_rel, existing_lc = find_existing_dossier(config, ws, workstream_dir)
    if not existing_rel:
        raise FileNotFoundError(f'workstream dossier not found: {ws}')
    dest_rel = workstream_dossier_relpath(config, ws, workstream_dir, lifecycle=target_lifecycle)
    today = dt.date.today().isoformat()
    with recap.multi_note_lock(config, [existing_rel, dest_rel]):
        src_fs = safe_target(config, existing_rel)
        dst_fs = safe_target(config, dest_rel)
        meta, body = recap.split_frontmatter(src_fs.read_text(encoding='utf-8'))
        meta['lifecycle'] = target_lifecycle
        if status_label:
            meta['status'] = status_label
        elif target_lifecycle == 'completed':
            meta['status'] = '已完成'
        elif target_lifecycle == 'paused':
            meta['status'] = '已搁置'
        else:
            meta['status'] = '推进中'
        if target_lifecycle in ('completed', 'paused'):
            meta['archived_on'] = today
            if reason:
                meta['archive_reason'] = reason
        else:
            meta['reopened_on'] = today
        meta['updated'] = today
        meta['word_count'] = recap.count_body_chars(body)
        atomic_write(dst_fs, recap.render_note(meta, body))
        if existing_rel != dest_rel and src_fs.exists():
            src_fs.unlink()

    resolved_shard_dir = (shard_dir or config.get('event_shard_dir') or '').rstrip('/')
    sync_res = sync_workstreams(config, ledger_path, workstream_dir, shard_dir=resolved_shard_dir)
    return {
        'workstream': ws,
        'from': existing_rel,
        'to': dest_rel,
        'lifecycle': target_lifecycle,
        'portfolio_map': sync_res.get('portfolio_map', ''),
    }


def verify_vault_health(
    config: dict,
    ledger_path: str = '',
    shard_dir: str = '',
    workstream_dir: str = '',
    days: int = 14,
) -> dict:
    """Quality & concurrency health verifier across shards, dossiers, portfolio map, and recent Daily Notes."""
    issues: list[str] = []
    resolved_shard_dir = (shard_dir or config.get('event_shard_dir') or '').rstrip('/')
    root = recap.resolve_vault_root(config)

    # 1. Event shards & legacy archive integrity + cross-file key uniqueness
    try:
        all_events = read_all_events(config, ledger_path, resolved_shard_dir)
    except Exception as exc:
        return {'ok': False, 'issues': [f'event_integrity_error: {exc}'], 'stats': {}}

    # 2. Dossier integrity across active / archived / root
    base_dir = (workstream_dir or config.get('workstream_dir') or 'Memory/workstreams').rstrip('/')
    dossier_count = 0
    active_count = 0
    archived_count = 0
    if root is not None:
        scan_dirs = [base_dir]
        for sub_key in ('active_workstream_subdir', 'archived_workstream_subdir'):
            sub = str(config.get(sub_key) or '').strip('/')
            if sub:
                scan_dirs.append(f'{base_dir}/{sub}')
        seen_ws: dict[str, str] = {}
        for d_rel in recap.uniq_keep_order(scan_dirs):
            d_fs = (root / d_rel).resolve()
            if not d_fs.exists() or not d_fs.is_dir():
                continue
            for md in sorted(d_fs.glob('*.md')):
                text = md.read_text(encoding='utf-8')
                rel = md.relative_to(root.resolve()).as_posix()
                if '\ufffd' in text:
                    issues.append(f'corrupted_utf8_char: {rel}')
                meta, body = recap.split_frontmatter(text)
                if meta.get('type') != 'workstream-dossier':
                    continue
                dossier_count += 1
                ws_name = str(meta.get('workstream') or md.stem)
                if ws_name in seen_ws:
                    issues.append(f'duplicate_dossier: {ws_name} in {seen_ws[ws_name]} and {rel}')
                seen_ws[ws_name] = rel
                lc = str(meta.get('lifecycle') or 'active')
                if lc == 'active':
                    active_count += 1
                else:
                    archived_count += 1
                if body.count(WS_SYNC_START) != body.count(WS_SYNC_END):
                    issues.append(f'unbalanced_sync_markers: {rel}')
                actual_wc = recap.count_body_chars(body)
                if meta.get('word_count') != actual_wc:
                    issues.append(f'word_count_mismatch: {rel} (meta={meta.get("word_count")}, actual={actual_wc})')

    # 3. Recent Daily Notes health (markers + duplicate section titles + UTF-8)
    today = dt.date.today()
    inv = inventory(config, today - dt.timedelta(days=max(1, days - 1)), today)
    for note_info in inv['notes']:
        rel = note_info['path']
        text = safe_target(config, rel).read_text(encoding='utf-8')
        if '\ufffd' in text:
            issues.append(f'corrupted_utf8_char: {rel}')
        if text.count(recap.START) != text.count(recap.END):
            issues.append(f'unbalanced_summary_markers: {rel}')
        meta, body = recap.split_frontmatter(text)
        actual_wc = recap.count_body_chars(body)
        if meta.get('word_count') and int(meta['word_count']) != actual_wc:
            issues.append(f'word_count_mismatch: {rel} (meta={meta.get("word_count")}, actual={actual_wc})')

    return {
        'ok': not issues,
        'issues': issues,
        'stats': {
            'total_events': len(all_events),
            'dossiers': dossier_count,
            'active_dossiers': active_count,
            'archived_dossiers': archived_count,
            'recent_daily_notes_checked': len(inv['notes']),
        },
    }


def build_period_digest(
    config: dict,
    start: dt.date,
    end: dt.date,
    ledger_path: str = '',
    workstream_dir: str = '',
    shard_dir: str = '',
    period_type: str = 'weekly',
) -> dict:
    """Combine period Daily Notes + Sharded/Legacy Events + Living Dossiers for weekly/monthly/quarterly/annual synthesis."""
    inv = inventory(config, start, end)
    long_daily, short_daily = [], []
    for entry in inv['entries']:
        is_long = ('长线' in (entry.get('track') or '')) or bool(entry.get('tracking'))
        (long_daily if is_long else short_daily).append(entry)

    resolved_shard_dir = (shard_dir or config.get('event_shard_dir') or '').rstrip('/')
    all_events = active_events_only(read_all_events(config, ledger_path, resolved_shard_dir))

    workstream_summaries = []
    all_period_metrics = []
    if all_events:
        by_ws: dict[str, list[dict]] = {}
        for e in all_events:
            by_ws.setdefault(e['workstream'], []).append(e)
        for ws, evs in by_ws.items():
            ordered = sorted(evs, key=lambda e: (e['occurred_on'], e['key']))
            in_period = [e for e in ordered if start.isoformat() <= e['occurred_on'] <= end.isoformat()]
            if not in_period:
                continue
            prior = [e for e in ordered if e['occurred_on'] < start.isoformat()]
            dossier_rel, dossier_lc = find_existing_dossier(config, ws, workstream_dir)
            ws_metrics = [
                {'date': e['occurred_on'], 'workstream': ws, **m}
                for e in in_period for m in e.get('metrics', [])
            ]
            all_period_metrics.extend(ws_metrics)
            workstream_summaries.append({
                'workstream': ws,
                'project': in_period[-1]['project'],
                'kind': in_period[-1]['kind'],
                'lifecycle': dossier_lc or ('completed' if in_period[-1]['state'] == '已完成' else 'active'),
                'dossier_path': dossier_rel,
                'period_events': len(in_period),
                'period_days': len({e['occurred_on'] for e in in_period}),
                'period_quarters': sorted({quarter_label(e['occurred_on']) for e in in_period}),
                'total_events': len(ordered),
                'first_occurred': ordered[0]['occurred_on'],
                'prior_state': {
                    'occurred_on': prior[-1]['occurred_on'],
                    'stage': prior[-1]['stage'],
                    'state': prior[-1]['state'],
                    'result': prior[-1]['result'],
                } if prior else None,
                'latest_state': {
                    'occurred_on': in_period[-1]['occurred_on'],
                    'stage': in_period[-1]['stage'],
                    'state': in_period[-1]['state'],
                    'result': in_period[-1]['result'],
                    'next_action': in_period[-1]['next_action'],
                },
                'milestones': [
                    {'date': e['occurred_on'], 'quarter': quarter_label(e['occurred_on']), 'horizon': e.get('horizon', ''), 'text': e['milestone']}
                    for e in in_period if e.get('milestone')
                ],
                'evolutions': [
                    {'date': e['occurred_on'], 'stage': e['stage'], 'text': e['evolution']}
                    for e in in_period if e.get('evolution')
                ],
                'tradeoffs': [
                    {'date': e['occurred_on'], 'stage': e['stage'], 'text': e['tradeoffs']}
                    for e in in_period if e.get('tradeoffs')
                ],
                'metrics': ws_metrics,
                'work_items': recap.uniq_keep_order([w for e in in_period for w in e.get('work_items', [])]),
                'sources': recap.uniq_keep_order([s for e in in_period for s in e.get('sources', [])]),
                'related_workstreams': recap.uniq_keep_order([
                    f'{RELATION_LABELS.get(r["relation"], r["relation"])} → {r["workstream"]}'
                    + (f'（{r["note"]}）' if r['note'] else '')
                    for e in in_period for r in normalize_related_workstreams(e)
                    if r['workstream'] != ws
                ]),
                'events': [{k: v for k, v in e.items() if k != '_source_relpath'} for e in in_period],
            })
        workstream_summaries.sort(
            key=lambda x: (0 if x['kind'] == '重点项目' else 1, -x['period_days'], -x['period_events'], x['workstream'])
        )

    promo_candidates = detect_promotion_candidates(
        config, ledger_path, resolved_shard_dir, workstream_dir,
        days=max(7, (end - start).days + 1),
        end_date=end,
    )

    return {
        'period_type': period_type,
        'period_start': start.isoformat(),
        'period_end': end.isoformat(),
        'notes': inv['notes'],
        'missing_dates': inv['missing_dates'],
        'daily_counts': {
            'total': len(inv['entries']),
            'long_line': len(long_daily),
            'short_line': len(short_daily),
        },
        'workstreams': workstream_summaries,
        'period_metrics': all_period_metrics,
        'promotion_candidates': promo_candidates,
        'short_line_entries': short_daily,
        'long_line_entries': long_daily,
    }


def render_digest_markdown(digest: dict) -> str:
    ptype_lbl = {
        'weekly': '周报汇总材料包',
        'monthly': '月度复盘汇总材料包',
        'quarterly': '季度复盘汇总材料包',
        'annual': '年度总结汇总材料包',
    }.get(digest.get('period_type', 'weekly'), '周期汇总材料包')
    total_ms = sum(len(ws.get('milestones', [])) for ws in digest['workstreams'])
    total_metrics = len(digest.get('period_metrics', []))
    lines = [
        f'# {ptype_lbl}（{digest["period_start"]} 至 {digest["period_end"]}）',
        '',
        f'- **盘点日报**：{len(digest["notes"])} 天（缺失日期：{", ".join(digest["missing_dates"][:10]) + (" 等" if len(digest["missing_dates"]) > 10 else "") if digest["missing_dates"] else "无"}）',
        f'- **日报条目拆分**：总计 {digest["daily_counts"]["total"]} 条（长线推进 {digest["daily_counts"]["long_line"]} 条 · 短线/排障 {digest["daily_counts"]["short_line"]} 条）',
        f'- **本期活跃长线主线**：{len(digest["workstreams"])} 条（含 **{total_ms}** 个里程碑 · **{total_metrics}** 条量化指标）',
        '',
    ]

    if digest.get('period_metrics'):
        lines.extend([
            '## 零、本期核心量化成效速览（直接供周/月/年报提炼）',
            '',
            '| 日期 | 主线 | 指标 | 基线 → 实测 | 样本与窗口 |',
            '| --- | --- | --- | --- | --- |',
        ])
        for m in digest['period_metrics'][:30]:
            val = f'{m["baseline"]} → **{m["value"]} {m["unit"]}**（{m["comparability"]}）' if 'baseline' in m else f'**{m["value"]} {m["unit"]}**'
            lines.append(f'| {m["date"]} | {m["workstream"]} | {m["name"]} | {val} | {m["sample"]}（{m["window"]}） |')
        lines.append('')

    lines.extend(['## 一、长线主线演进、里程碑与跨周期衔接', ''])
    for idx, ws in enumerate(digest['workstreams'], 1):
        lc_tag = '已收官' if ws.get('lifecycle') == 'completed' else ('已搁置' if ws.get('lifecycle') == 'paused' else '进行中')
        lines.append(f'### {idx}. {ws["workstream"]}（{ws["kind"]} · {lc_tag} · 本期 {ws["period_days"]} 天 / {ws["period_events"]} 条 · 累计 {ws["total_events"]} 条）')
        if ws['dossier_path']:
            lines.append(f'- **活页总档**：`{ws["dossier_path"]}`')
        if ws['prior_state']:
            p = ws['prior_state']
            lines.append(f'- **上期基线（{p["occurred_on"]}）**：{p["stage"]}（{p["state"]}）— {p["result"]}')
        lt = ws['latest_state']
        lines.append(f'- **本期最新（{lt["occurred_on"]}）**：{lt["stage"]}（{lt["state"]}）— {lt["result"]}')
        if ws['milestones']:
            lines.append('- **本期里程碑**：' + '；'.join(f'{m["date"]} {m["text"]}' for m in ws['milestones']))
        if ws['evolutions']:
            lines.append('- **演进心路**：')
            for ev in ws['evolutions']:
                lines.append(f'  - [{ev["date"]} {ev["stage"]}] {ev["text"]}')
        if ws['tradeoffs']:
            lines.append('- **关键取舍（为什么做 / 为什么不做）**：')
            for tr in ws['tradeoffs']:
                lines.append(f'  - [{tr["date"]} {tr["stage"]}] {tr["text"]}')
        if ws.get('related_workstreams'):
            lines.append('- **跨主线联动**：' + '；'.join(ws['related_workstreams']))
        if ws['metrics']:
            lines.append('- **关键指标**：')
            for m in ws['metrics'][:6]:
                val = f'{m["baseline"]} → {m["value"]} {m["unit"]}（{m["comparability"]}）' if 'baseline' in m else f'{m["value"]} {m["unit"]}'
                lines.append(f'  - [{m["date"]}] {m["name"]}：{val}（样本 {m["sample"]}）')
        lines.append(f'- **下一步**：{lt["next_action"]}')
        if ws['sources']:
            lines.append(f'- **主要来源**：{" · ".join(ws["sources"][:5])}')
        lines.append('')

    lines.extend(['## 二、短线交付与线上排障（源自日报）', ''])
    for e in digest['short_line_entries']:
        lines.append(f'- **[{e["date"]}] {e["title"]}**：{e.get("conclusion") or e.get("solution")}')
    lines.append('')

    if digest.get('promotion_candidates'):
        lines.extend(['## 三、候选晋升长线提醒', ''])
        for cand in digest['promotion_candidates']:
            lines.append(f'- **{cand["workstream"]}**（{cand["days"]} 天 / {cand["events"]} 条）：{"；".join(cand.get("reasons", []))}')
        lines.append('')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    inv = sub.add_parser('inventory')
    recap.add_common_args(inv)
    inv.add_argument('--start', required=True)
    inv.add_argument('--end', required=True)
    inv.add_argument('--tags', default='')
    inv.add_argument('--work-item-prefixes', default='')
    inv.add_argument('--keywords', default='')
    inv.add_argument('--out', required=True)

    sw = sub.add_parser('sync-workstreams')
    recap.add_common_args(sw)
    sw.add_argument('--path', default='', help='Optional legacy progress ledger path.')
    sw.add_argument('--shard-dir', default='', help='Per-workstream event shard directory.')
    sw.add_argument('--workstream-dir', default='', help='Override target directory for per-workstream living dossiers.')
    sw.add_argument('--workstream', action='append', default=[], help='Optional specific workstream name(s) to sync.')
    sw.add_argument('--min-events', type=int, default=3, help='Minimum events for non-key workstreams to get a dossier.')

    cp = sub.add_parser('check-promotions')
    recap.add_common_args(cp)
    cp.add_argument('--path', default='', help='Optional legacy progress ledger path.')
    cp.add_argument('--shard-dir', default='', help='Per-workstream event shard directory.')
    cp.add_argument('--workstream-dir', default='')
    cp.add_argument('--days', type=int, default=30)

    pw = sub.add_parser('promote-workstream')
    recap.add_common_args(pw)
    pw.add_argument('--workstream', required=True)
    pw.add_argument('--project', required=True)
    pw.add_argument('--reason', default='')
    pw.add_argument('--north-star', default='')
    pw.add_argument('--backfill-days', type=int, default=30)
    pw.add_argument('--path', default='')
    pw.add_argument('--shard-dir', default='')
    pw.add_argument('--workstream-dir', default='')

    aw = sub.add_parser('archive-workstream')
    recap.add_common_args(aw)
    aw.add_argument('--workstream', required=True)
    aw.add_argument('--lifecycle', choices=('completed', 'paused'), default='completed')
    aw.add_argument('--status', default='')
    aw.add_argument('--reason', default='')
    aw.add_argument('--path', default='')
    aw.add_argument('--shard-dir', default='')
    aw.add_argument('--workstream-dir', default='')

    rw = sub.add_parser('reopen-workstream')
    recap.add_common_args(rw)
    rw.add_argument('--workstream', required=True)
    rw.add_argument('--path', default='')
    rw.add_argument('--shard-dir', default='')
    rw.add_argument('--workstream-dir', default='')

    vh = sub.add_parser('verify-vault-health')
    recap.add_common_args(vh)
    vh.add_argument('--path', default='')
    vh.add_argument('--shard-dir', default='')
    vh.add_argument('--workstream-dir', default='')
    vh.add_argument('--days', type=int, default=14)

    dg = sub.add_parser('digest')
    recap.add_common_args(dg)
    dg.add_argument('--start', required=True)
    dg.add_argument('--end', required=True)
    dg.add_argument('--period-type', choices=('weekly', 'monthly', 'quarterly', 'annual'), default='weekly')
    dg.add_argument('--progress-path', default='', help='Optional legacy progress ledger path.')
    dg.add_argument('--shard-dir', default='', help='Per-workstream event shard directory.')
    dg.add_argument('--workstream-dir', default='')
    dg.add_argument('--out', required=True, help='JSON output path outside the vault.')
    dg.add_argument('--markdown-out', default='', help='Optional human-readable Markdown brief outside the vault.')

    for name in ('record-progress', 'read-progress', 'check-weekly', 'save-weekly', 'print-weekly'):
        command = sub.add_parser(name)
        recap.add_common_args(command)
        if name in {'record-progress', 'read-progress'}:
            command.add_argument('--path', default='', help='Single progress ledger path (omit to use configured event_shard_dir).')
            command.add_argument('--shard-dir', default='', help='Per-workstream event shard directory.')
        else:
            command.add_argument('--path', required=True)
        if name in {'record-progress', 'save-weekly'}:
            command.add_argument('--file', required=True)
        if name == 'record-progress':
            command.add_argument('--recorded-on', default=dt.date.today().isoformat())
            command.add_argument('--sharded', action='store_true', help='Write into per-workstream event shards instead of a single flat ledger.')
        if name == 'read-progress':
            command.add_argument('--until', default=dt.date.today().isoformat())
            command.add_argument('--workstream', default='')
        if name in {'check-weekly', 'save-weekly'}:
            command.add_argument('--max-chars', type=int, default=None,
                                 help='Override report_max_chars; defaults to 1600 for dual-v1, 700 for legacy forms.')
        if name == 'save-weekly':
            command.add_argument('--expected-sha256', default='')
            command.add_argument('--replace-user-final', action='store_true',
                                 help='Replace a preserved final only when the user requested that revision.')
        if name == 'print-weekly':
            command.add_argument('--version', choices=('both', 'detail', 'summary'), default='both')
    args = parser.parse_args()
    config = recap.load_config(args)
    if args.command == 'inventory':
        result = inventory(config, dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end))
        included, excluded = recap.scope_month_entries(result['entries'], args.tags.split(','),
                                                      args.work_item_prefixes.split(','), args.keywords.split(','))
        result.update(included=included, excluded=excluded)
        target = Path(args.out).expanduser().resolve()
        root = recap.resolve_vault_root(config)
        if root and recap.path_is_within(target, root.resolve()):
            raise ValueError('inventory is working material; save it outside the vault')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2))
        result = {'out': str(target), 'notes': len(result['notes']), 'entries': len(result['entries']),
                  'included': len(included), 'excluded': len(excluded), 'missing_dates': result['missing_dates']}
    elif args.command == 'sync-workstreams':
        result = sync_workstreams(config, args.path, args.workstream_dir, args.workstream, args.min_events, args.shard_dir)
    elif args.command == 'check-promotions':
        result = {'candidates': detect_promotion_candidates(config, args.path, args.shard_dir, args.workstream_dir, args.days)}
    elif args.command == 'promote-workstream':
        result = promote_workstream(
            config, args.workstream, args.project,
            reason=args.reason, north_star=args.north_star, backfill_days=args.backfill_days,
            ledger_path=args.path, shard_dir=args.shard_dir, workstream_dir=args.workstream_dir,
        )
    elif args.command == 'archive-workstream':
        result = transition_workstream_lifecycle(
            config, args.workstream, args.lifecycle,
            status_label=args.status, reason=args.reason,
            ledger_path=args.path, shard_dir=args.shard_dir, workstream_dir=args.workstream_dir,
        )
    elif args.command == 'reopen-workstream':
        result = transition_workstream_lifecycle(
            config, args.workstream, 'active',
            ledger_path=args.path, shard_dir=args.shard_dir, workstream_dir=args.workstream_dir,
        )
    elif args.command == 'verify-vault-health':
        result = verify_vault_health(config, args.path, args.shard_dir, args.workstream_dir, args.days)
    elif args.command == 'digest':
        result = build_period_digest(
            config,
            dt.date.fromisoformat(args.start),
            dt.date.fromisoformat(args.end),
            args.progress_path,
            args.workstream_dir,
            args.shard_dir,
            args.period_type,
        )
        target = Path(args.out).expanduser().resolve()
        root = recap.resolve_vault_root(config)
        if root and recap.path_is_within(target, root.resolve()):
            raise ValueError('digest is working material; save it outside the vault')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        md_out = ''
        if args.markdown_out:
            md_target = Path(args.markdown_out).expanduser().resolve()
            if root and recap.path_is_within(md_target, root.resolve()):
                raise ValueError('digest markdown is working material; save it outside the vault')
            md_target.parent.mkdir(parents=True, exist_ok=True)
            md_target.write_text(render_digest_markdown(result), encoding='utf-8')
            md_out = str(md_target)
        result = {
            'out': str(target),
            'markdown_out': md_out,
            'period_type': args.period_type,
            'notes': len(result['notes']),
            'daily_counts': result['daily_counts'],
            'active_workstreams': [w['workstream'] for w in result['workstreams']],
            'period_metrics_count': len(result['period_metrics']),
            'promotion_candidates': len(result['promotion_candidates']),
            'missing_dates': result['missing_dates'],
        }
    elif args.command == 'record-progress':
        incoming = json.loads(Path(args.file).read_text(encoding='utf-8'))
        use_sharded = bool(args.sharded or args.shard_dir or (not args.path and config.get('event_shard_dir')))
        if use_sharded:
            result = record_progress_sharded(config, incoming, args.recorded_on, args.shard_dir, args.path)
        else:
            if not args.path:
                raise ValueError('--path or --shard-dir (or config event_shard_dir) is required')
            result = record_progress(config, args.path, incoming, args.recorded_on)
    elif args.command == 'read-progress':
        dt.date.fromisoformat(args.until)
        if args.path and not args.shard_dir and not config.get('event_shard_dir'):
            events = read_events(safe_target(config, args.path).read_text(encoding='utf-8'))
        else:
            events = [{k: v for k, v in e.items() if k != '_source_relpath'}
                      for e in read_all_events(config, args.path, args.shard_dir)]
        result = sorted((e for e in events if e['occurred_on'] <= args.until and
                         (not args.workstream or e['workstream'] == args.workstream)),
                        key=lambda e: (e['occurred_on'], e['key']))
    elif args.command == 'save-weekly':
        result = save_weekly(config, args.path, Path(args.file).read_text(encoding='utf-8'), args.expected_sha256,
                             args.max_chars, args.replace_user_final)
    elif args.command == 'print-weekly':
        print(weekly_output(safe_target(config, args.path).read_text(encoding='utf-8'), args.version))
        return 0
    else:
        result = weekly_checks(safe_target(config, args.path).read_text(encoding='utf-8'), args.max_chars)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.command in {'check-weekly', 'verify-vault-health'} and not result['ok']:
        return 1
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
