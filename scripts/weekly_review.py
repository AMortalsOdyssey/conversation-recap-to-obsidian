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
EVENT_RE = re.compile(r'<!-- RECAP_PROGRESS_JSON (.*?) -->', re.S)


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
    if event['key'] in event.get('supersedes', []):
        raise ValueError('an event cannot supersede itself')


def event_anchor(key):
    return 'progress-' + hashlib.sha256(key.encode()).hexdigest()[:16]


def render_event(event):
    lines = [f'### {event["occurred_on"]} · {event["workstream"]} · {event["stage"]}', '',
             f'- **类别与状态**：{event["kind"]}；{event["state"]}（本条范围）。',
             f'- **范围**：{event["environment"]}', f'- **结果**：{event["result"]}']
    if event.get('previous'):
        lines.append('- **承接**：' + event['previous'])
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
    for name in ('record-progress', 'read-progress', 'check-weekly', 'save-weekly', 'print-weekly'):
        command = sub.add_parser(name)
        recap.add_common_args(command)
        command.add_argument('--path', required=True)
        if name in {'record-progress', 'save-weekly'}:
            command.add_argument('--file', required=True)
        if name == 'record-progress':
            command.add_argument('--recorded-on', default=dt.date.today().isoformat())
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
    elif args.command == 'record-progress':
        result = record_progress(config, args.path, json.loads(Path(args.file).read_text()), args.recorded_on)
    elif args.command == 'read-progress':
        dt.date.fromisoformat(args.until)
        events = read_events(safe_target(config, args.path).read_text())
        result = sorted((e for e in events if e['occurred_on'] <= args.until and
                         (not args.workstream or e['workstream'] == args.workstream)),
                        key=lambda e: (e['occurred_on'], e['key']))
    elif args.command == 'save-weekly':
        result = save_weekly(config, args.path, Path(args.file).read_text(), args.expected_sha256,
                             args.max_chars, args.replace_user_final)
    elif args.command == 'print-weekly':
        print(weekly_output(safe_target(config, args.path).read_text(), args.version))
        return 0
    else:
        result = weekly_checks(safe_target(config, args.path).read_text(), args.max_chars)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.command == 'check-weekly' and not result['ok']:
        return 1
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
