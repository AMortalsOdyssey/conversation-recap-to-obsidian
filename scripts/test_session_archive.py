import argparse
import contextlib
import io
import json
import multiprocessing
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import session_archive as archive
import recap_manager


def capture_worker(root, sid, transcript):
    archive.capture(Path(root), sid, transcript, 'precompact_auto')


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.root = archive.root_path(self.work / 'archives')
        self.sid = 'test-session-01'
        self.source = self.work / 'transcript.jsonl'
        self.add('session_meta', {'id': self.sid})

    def add(self, kind, payload):
        with self.source.open('ab') as f:
            f.write((json.dumps({'timestamp': '2026-10-23T09:00:00Z', 'type': kind, 'payload': payload}, ensure_ascii=False) + '\n').encode())

    def message(self, text, role='user', **extra):
        self.add('response_item', {'type': 'message', 'role': role,
                                  'content': [{'type': 'input_text', 'text': text}], **extra})

    def facts(self, snapshot_path):
        folder, snap = archive.get_snapshot(snapshot_path)
        records = archive.verify_segments(folder, snap)
        value = {'session_id': self.sid, 'snapshot_id': snap['snapshot_id'],
                 'segments': [{'file': s['file'], 'disposition': 'reviewed', 'reason': 'Compared original records.'} for s in snap['segments']],
                 'facts': [{'kind': 'metric', 'text': r['text'], 'evidence_ids': [r['id']]} for r in records],
                 'unresolved': []}
        p = self.work / 'authored-facts.json'
        p.write_text(json.dumps(value, ensure_ascii=False))
        return p, value

    def test_three_compactions_and_final_tail_keep_exact_evidence_in_daily_and_month(self):
        texts = [
            '测试环境12个样本，P95为8.4秒；生产未验证。',
            '丢回复后查询原订单并复用幂等键；只产生1笔20电池消费。',
            '改用事务锁后12/12恢复成功；跨用户并发和iOS未验。',
        ]
        for i, text in enumerate(texts):
            self.message(text)
            archive.hook(self.root, {'session_id': self.sid, 'transcript_path': str(self.source),
                         'hook_event_name': 'PreCompact', 'trigger': 'manual' if i == 1 else 'auto', 'turn_id': str(i)})
            # Deliberately lossy model summary must never replace source evidence.
            self.add('compacted', {'message': '已完成性能处理。'})
            restore = archive.hook(self.root, {'session_id': self.sid, 'hook_event_name': 'SessionStart', 'source': 'compact'})
            self.assertIn('prepare --session-id', restore['hookSpecificOutput']['additionalContext'])
        self.message('最终仍只完成测试验收；尚未部署生产。')
        snapshot_path, snap = archive.prepare(self.root, self.sid, self.source)
        facts_path, authored = self.facts(snapshot_path)
        saved_review = archive.review(snapshot_path, facts_path)
        self.assertEqual(len(snap['segments']), 4)
        self.assertEqual(len(authored['facts']), 4)
        for text in texts:
            self.assertIn(text, saved_review.with_suffix('.md').read_text())
        vault = self.work / 'vault'
        vault.mkdir()
        config = self.work / 'config.json'
        config.write_text(json.dumps({'vault_path': str(vault), 'queue_db': str(self.work / 'queue.db'),
                                      'obsidian_bin': '/missing/obsidian', 'daily_dir': 'daily'}))
        subprocess.run([sys.executable, recap_manager.__file__, 'append-entry', '--config', str(config),
                        '--date', '2026-10-23', '--time', '17:00', '--title', '订单恢复验收',
                        '--conclusion', '测试环境12/12恢复成功；尚未部署生产。',
                        '--problem', '丢回复后重试可能重复消费。',
                        '--solution', '查询原订单并复用幂等键，再用事务锁保护写入。',
                        '--key-points', '跨用户并发和iOS未验。',
                        '--observation', '测试环境12个样本，P95为8.4秒；只产生1笔20电池消费。',
                        '--progress', '从失败排查推进至恢复回归；等待生产发布与验证。',
                        '--session-review', str(saved_review)], check=True, capture_output=True)
        note = vault / 'daily/2026/10/2026-10-23.md'
        data = note.read_text()
        for expected in ['12/12', '8.4秒', '20电池', '幂等键', '事务锁', '尚未部署生产', '跨用户并发和iOS未验']:
            self.assertIn(expected, data)
        cfg = {**recap_manager.DEFAULTS, 'vault_path': str(vault), 'daily_dir': 'daily', 'obsidian_bin': '/missing/obsidian'}
        inv = recap_manager.gather_month_entries(cfg, 2026, 10)
        brief = recap_manager.build_month_ledger(inv, inv['entries'], [], '', brief=True)
        for expected in ['8.4秒', '20电池', '事务锁', '尚未部署生产', '跨用户并发和iOS未验']:
            self.assertIn(expected, brief)

    def test_partial_record_waits_and_preserves_utf8(self):
        raw = (json.dumps({'type': 'response_item', 'payload': {'type': 'message', 'role': 'user',
                       'content': [{'type': 'input_text', 'text': '关键数据：42项通过'}]}}, ensure_ascii=False) + '\n').encode()
        with self.source.open('ab') as f:
            f.write(raw[:-5])
        folder, manifest = archive.capture(self.root, self.sid, self.source)
        self.assertGreater(manifest['capture_events'][-1]['pending_bytes'], 0)
        with self.source.open('ab') as f:
            f.write(raw[-5:])
        path, snap = archive.prepare(self.root, self.sid, self.source)
        self.assertEqual(snap['pending_bytes'], 0)
        self.assertEqual(archive.verify_segments(folder, snap)[0]['text'], '关键数据：42项通过')

    def test_duplicate_and_concurrent_capture_do_not_duplicate_records(self):
        self.message('42项通过，未部署生产')
        jobs = [multiprocessing.Process(target=capture_worker, args=(str(self.root), self.sid, str(self.source))) for _ in range(3)]
        for job in jobs:
            job.start()
        for job in jobs:
            job.join(10)
            self.assertEqual(job.exitcode, 0)
        folder = self.root / self.sid
        manifest = archive.load_manifest(folder, self.sid)
        self.assertEqual(len(manifest['segments']), 1)
        self.assertEqual(len(archive.verify_segments(folder, manifest)), 1)

    def test_cross_session_source_is_rejected_before_copy(self):
        with self.assertRaisesRegex(ValueError, 'different session'):
            archive.capture(self.root, 'other-session', self.source)
        self.assertFalse((self.root / 'other-session/manifest.json').exists())

    def test_history_rewrite_is_a_gap_not_silent_success(self):
        self.message('旧数据')
        archive.capture(self.root, self.sid, self.source)
        self.source.write_text('')
        self.add('session_meta', {'id': self.sid})
        self.message('新数据')
        path, snap = archive.prepare(self.root, self.sid, self.source)
        self.assertTrue(snap['warnings'])
        facts_path, _ = self.facts(path)
        with self.assertRaisesRegex(ValueError, 'gaps'):
            archive.review(path, facts_path)

    def test_unknown_format_keeps_gap_and_refuses_complete_review(self):
        self.message('正常事实')
        self.add('response_item', {'type': 'future_public_data', 'value': '可能的新指标'})
        path, snap = archive.prepare(self.root, self.sid, self.source)
        self.assertEqual(snap['warnings'][0]['kind'], 'unknown_response_type:future_public_data')
        facts_path, _ = self.facts(path)
        with self.assertRaisesRegex(ValueError, 'gaps'):
            archive.review(path, facts_path)

    def test_corrupt_segment_is_detected(self):
        self.message('数据')
        path, snap = archive.prepare(self.root, self.sid, self.source)
        folder, _ = archive.get_snapshot(path)
        (folder / snap['segments'][0]['file']).write_text('corrupt')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            archive.verify_segments(folder, snap)

    def test_hidden_content_excluded_and_work_tool_output_exact(self):
        self.message('private instructions', role='developer')
        self.message('private reasoning', role='assistant', channel='analysis')
        self.add('response_item', {'type': 'reasoning', 'summary': 'private reasoning 2'})
        self.add('response_item', {'type': 'function_call', 'namespace': 'internal', 'name': 'helper', 'call_id': 'private', 'arguments': '{}'})
        self.add('response_item', {'type': 'function_call_output', 'call_id': 'private', 'output': 'internal data'})
        self.add('response_item', {'type': 'function_call', 'name': 'exec_command', 'call_id': 'public', 'arguments': '{"cmd":"run tests"}'})
        self.add('response_item', {'type': 'function_call_output', 'call_id': 'public', 'output': '42/42 passed\nP95=8.4 s\n生产未发布'})
        path, snap = archive.prepare(self.root, self.sid, self.source)
        folder, _ = archive.get_snapshot(path)
        records = archive.verify_segments(folder, snap)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[-1]['text'], '42/42 passed\nP95=8.4 s\n生产未发布')

    def test_desktop_code_mode_exec_keeps_nested_tool_output(self):
        self.add('response_item', {'type': 'custom_tool_call', 'name': 'exec', 'call_id': 'code-mode', 'input': 'run isolated checks'})
        self.add('response_item', {'type': 'custom_tool_call_output', 'call_id': 'code-mode', 'output': '42项通过；单次20电池；生产未发布'})
        path, snap = archive.prepare(self.root, self.sid, self.source)
        folder, _ = archive.get_snapshot(path)
        records = archive.verify_segments(folder, snap)
        self.assertEqual(len(records), 2)
        self.assertIn('42项通过', records[-1]['text'])

    def test_missing_segment_review_or_bad_fact_reference_refused(self):
        self.message('第一段')
        archive.capture(self.root, self.sid, self.source)
        self.message('第二段')
        path, _ = archive.prepare(self.root, self.sid, self.source)
        facts_path, value = self.facts(path)
        value['segments'].pop()
        facts_path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, 'every archived segment'):
            archive.review(path, facts_path)
        facts_path, value = self.facts(path)
        value['facts'][0]['evidence_ids'] = ['invented']
        facts_path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, 'valid archived evidence'):
            archive.review(path, facts_path)

    def test_repeated_review_is_stable_and_corrected_facts_keep_old_version(self):
        self.message('42项测试通过，尚未部署生产')
        path, _ = archive.prepare(self.root, self.sid, self.source)
        facts_path, value = self.facts(path)
        first = archive.review(path, facts_path)
        original = first.read_bytes()
        self.assertEqual(archive.review(path, facts_path), first)
        self.assertEqual(first.read_bytes(), original)
        value['facts'][0]['text'] = '测试42项通过；生产尚未部署，生产收益未知。'
        facts_path.write_text(json.dumps(value, ensure_ascii=False))
        corrected = archive.review(path, facts_path)
        self.assertNotEqual(first, corrected)
        self.assertEqual(first.read_bytes(), original)
        self.assertEqual(archive.review(path, facts_path), corrected)
        self.assertEqual(archive.verify_review(first)['session_id'], self.sid)
        self.assertEqual(archive.verify_review(corrected)['session_id'], self.sid)

    def test_paged_reads_never_silently_truncate(self):
        original = '指标123.45；限制为测试环境。' * 200
        self.message(original)
        path, snap = archive.prepare(self.root, self.sid, self.source)
        cursor = {'record': 0, 'offset': 0}
        recovered = ''
        while cursor is not None:
            result = subprocess.run([sys.executable, archive.__file__, 'read', '--snapshot', str(path),
                                     '--segment', snap['segments'][0]['file'], '--record', str(cursor['record']),
                                     '--offset', str(cursor['offset']), '--max-chars', '301'], capture_output=True, text=True, check=True)
            value = json.loads(result.stdout)
            recovered += ''.join(r['text'] for r in value['records'])
            cursor = value['next']
        self.assertEqual(recovered, original)

    def test_private_permissions_and_atomic_files(self):
        self.message('内容')
        path, _ = archive.prepare(self.root, self.sid, self.source)
        for p in (self.root / self.sid).rglob('*'):
            self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o700 if p.is_dir() else 0o600)

    def test_hook_failure_warns_without_claiming_saved(self):
        result = subprocess.run([sys.executable, archive.__file__, '--root', str(self.root), 'hook'],
                                input=json.dumps({'session_id': self.sid, 'hook_event_name': 'PreCompact'}),
                                text=True, capture_output=True, check=True)
        self.assertIn('归档失败', json.loads(result.stdout)['systemMessage'])
        self.assertFalse((self.root / self.sid / 'manifest.json').exists())

    def test_install_preserves_existing_hooks_and_is_idempotent(self):
        path = self.work / 'codex/hooks.json'
        path.parent.mkdir()
        existing = {'hooks': {'Stop': [{'hooks': [{'type': 'command', 'command': 'existing-check'}]}]}}
        path.write_text(json.dumps(existing))
        with mock.patch.object(Path, 'home', return_value=self.work):
            result = archive.install_hooks(path)
        saved = json.loads(path.read_text())
        self.assertEqual(saved['hooks']['Stop'], existing['hooks']['Stop'])
        self.assertTrue(result['changed'])
        with mock.patch.object(Path, 'home', return_value=self.work):
            self.assertFalse(archive.install_hooks(path)['changed'])
        self.assertEqual(len(saved['hooks']['PreCompact']), 1)
        self.assertEqual(len(saved['hooks']['SessionStart']), 1)


class AntigravityArchiveEvolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.work = Path(self.tmp.name)
        self.root = self.work / 'archive_root'
        self.sid = 'ag-mega-session-01'
        self.transcript = self.work / 'transcript_full.jsonl'

    def tearDown(self):
        self.tmp.cleanup()

    def write_records(self, rows):
        self.transcript.write_text(
            '\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n',
            encoding='utf-8',
        )

    def test_outline_plan_chunks_read_turns_and_search_handle_mega_sessions(self):
        import antigravity_session_archive as ag
        rows = []
        step = 0
        # 40 turns across 3 days with 11 compactions -> triggers map_reduce mode
        for i in range(1, 41):
            day = '2026-12-07' if i <= 10 else ('2026-12-08' if i <= 30 else '2026-12-09')
            ts = f'{day}T{(i % 12) + 1:02d}:00:00Z'
            wi = 'PLAT-FLOW-261207-2' if i <= 10 else ('PLAT-FLOW-261208-2' if i <= 30 else 'PLAT-FLOW-261209-2')
            rows.append({
                'type': 'USER_INPUT',
                'step_index': step,
                'created_at': ts,
                'content': f'<USER_REQUEST>\n第 {i} 轮讨论：为什么不直接用方案 B？请评估取舍。\n</USER_REQUEST>',
            })
            step += 1
            rows.append({
                'type': 'PLANNER_RESPONSE',
                'step_index': step,
                'created_at': ts,
                'content': f'已定位根因并完成 {wi}（org/repo!{100 + i}，流水线 #{90000 + i}），暂缓方案 B。' + ('细节' * 220),
            })
            step += 1
            if i % 4 == 0:
                rows.append({'type': 'CHECKPOINT', 'step_index': step, 'created_at': ts, 'content': 'compacted'})
                step += 1
        self.write_records(rows)

        folder, manifest = ag.capture(self.root, self.sid, transcript=str(self.transcript), reason='test')
        out = ag.build_outline(folder, manifest, tz_offset_hours=8)
        self.assertEqual(out['recommended']['mode'], 'map_reduce')
        self.assertEqual(out['recommended']['turns'], 40)
        self.assertEqual(out['recommended']['compactions'], 10)
        self.assertEqual(len(out['date_buckets']), 3)
        self.assertIn('PLAT-FLOW-261207-2', out['recommended']['signals']['work_items'])
        self.assertIn('PLAT-FLOW-261209-2', out['recommended']['signals']['work_items'])
        self.assertIn('org/repo!140', out['recommended']['signals']['mrs'])

        turns = ag.group_turns(ag.load_all_records(folder, manifest), tz_offset_hours=8)
        chunks = ag.plan_chunks(turns, max_chars=4000, max_turns=8)
        self.assertGreaterEqual(len(chunks), 5)
        self.assertEqual(chunks[0]['turn_from'], 1)
        self.assertEqual(chunks[-1]['turn_to'], 40)

        # Paged lossless read across turns 1..3
        combined = ''
        offset = 0
        while True:
            page = ag.read_turns(turns, 1, 3, max_chars=1000, offset=offset)
            combined += page['content']
            if page['next_offset'] is None:
                break
            offset = page['next_offset']
        self.assertIn('PLAT-FLOW-261207-2', combined)
        self.assertIn('=== Turn 3', combined)

        hits = ag.search_archive(turns, r'org/repo!135')
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]['turn'], 35)


if __name__ == '__main__':
    unittest.main()
