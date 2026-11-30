import argparse
import io
import json
import multiprocessing
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recap_manager as recap
import session_archive as archive


def capture_parallel(root, sid, source):
    archive.capture(Path(root), sid, source, 'precompact_auto')


def cleanup_parallel(config, ids):
    recap.finalize_session(config, ids, True)


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.root = archive.root_path(self.work / 'archives')
        self.sid = 'cleanup-session-01'
        self.folder = self.root / self.sid
        self.source = self.work / 'original.jsonl'
        self.source.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': self.sid}}) + '\n')
        self.vault = self.work / 'vault'
        self.vault.mkdir()
        self.config = {**recap.DEFAULTS, 'vault_path': str(self.vault), 'daily_dir': 'daily',
                       'queue_db': str(self.work / 'state/queue.db'), 'obsidian_bin': '/missing/obsidian'}
        self.config_path = self.work / 'config.json'
        self.config_path.write_text(json.dumps(self.config))
        self.note = self.vault / 'daily/2026/10/2026-10-23.md'

    def message(self, text):
        with self.source.open('a') as handle:
            handle.write(json.dumps({'type': 'response_item', 'payload': {'type': 'message',
                'role': 'user', 'content': [{'type': 'input_text', 'text': text}]}}) + '\n')

    def prepared(self):
        snapshot_path, snapshot = archive.prepare(self.root, self.sid, self.source)
        records = archive.verify_segments(self.folder, snapshot)
        facts = {'session_id': self.sid, 'snapshot_id': snapshot['snapshot_id'],
                 'segments': [{'file': s['file'], 'disposition': 'reviewed', 'reason': 'Checked all stage records.'}
                              for s in snapshot['segments']],
                 'facts': [{'kind': 'metric', 'text': r['text'], 'evidence_ids': [r['id']]} for r in records],
                 'unresolved': []}
        authored = self.folder / 'drafts' / snapshot['snapshot_id'] / 'facts.json'
        archive.atomic(authored, archive.json_bytes(facts))
        reviewed = archive.review(snapshot_path, authored)
        return snapshot_path, snapshot, reviewed

    def append(self, reviewed, title='订单恢复验收'):
        args = argparse.Namespace(config=str(self.config_path), date='2026-10-23', time='17:00',
             cli_session='', title=title, problem='支付回复丢失可能重复扣费。',
             solution='查询原订单并复用幂等键，用事务锁保护写入。',
             conclusion='测试环境12/12恢复成功；尚未部署生产。',
             key_points='Android模拟器已验，iOS和跨用户并发未验。',
             observations=['12个样本P95为8.4秒，重复回调只产生1笔20电池消费。'],
             progress='从回调排查推进到测试回归；补验后再决定发布。',
             links='', work_items='', tags='acceptance', session_review=str(reviewed),
             json_result=True, allow_truncate=False)
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            recap.cmd_append_entry(args)
        return json.loads(stdout.getvalue())['entry_id']

    def ready(self):
        self.message('测试环境12个样本P95为8.4秒；尚未部署生产。')
        path, snapshot, reviewed = self.prepared()
        return path, snapshot, reviewed, self.append(reviewed)

    def files(self):
        return {str(p.relative_to(self.folder)): p.read_bytes()
                for p in self.folder.rglob('*') if p.is_file()}

    def finish(self, ids, reviewed=True):
        return recap.finalize_session(self.config, ids, reviewed)

    def test_full_flow_cleans_then_captures_only_new_work_and_keeps_original_and_daily(self):
        for text in ['12个样本P95为8.4秒', '先查询原订单并复用幂等键，再用事务锁', '12/12恢复且仅1笔20电池消费']:
            self.message(text)
            archive.hook(self.root, {'session_id': self.sid, 'transcript_path': str(self.source),
                                    'hook_event_name': 'PreCompact', 'trigger': 'auto'})
        self.message('最后仍未部署生产，iOS与跨用户并发未验。')
        _, snapshot, reviewed = self.prepared()
        entry = self.append(reviewed)
        source_before, note_before = self.source.read_bytes(), self.note.read_bytes()
        result = self.finish([entry])
        self.assertEqual(result['status'], 'cleaned')
        self.assertEqual(set(self.files()), {'progress.json', '.lock'})
        self.assertLess((self.folder / 'progress.json').stat().st_size, 6000)
        self.assertEqual(self.source.read_bytes(), source_before)
        self.assertEqual(self.note.read_bytes(), note_before)
        self.assertEqual(self.finish([entry])['status'], 'already_cleaned')
        path, empty = archive.prepare(self.root, self.sid, self.source)
        self.assertIsNone(path)
        self.assertTrue(empty['nothing_new'])
        self.assertEqual(set(self.files()), {'progress.json', '.lock'})
        self.message('新增回归18/18，生产仍未部署。')
        _, new_snapshot, new_review = self.prepared()
        records = archive.verify_segments(self.folder, new_snapshot)
        self.assertEqual([r['text'] for r in records], ['新增回归18/18，生产仍未部署。'])
        self.assertGreaterEqual(records[0]['byte_start'], len(source_before))
        self.assertEqual(new_snapshot['progress_head'], snapshot['snapshot_id'])
        self.assertGreater(int(Path(new_snapshot['segments'][0]['file']).stem), 4)
        second = self.append(new_review, '后续新增回归')
        current_source, current_note = self.source.read_bytes(), self.note.read_bytes()
        self.finish([second])
        self.assertEqual(self.source.read_bytes(), current_source)
        self.assertEqual(self.note.read_bytes(), current_note)
        progress = json.loads((self.folder / 'progress.json').read_text())
        self.assertEqual(len(progress['summaries']), 2)
        self.assertEqual(set(self.files()), {'progress.json', '.lock'})

    def test_missing_author_review_or_failed_writeback_keeps_cache(self):
        _, _, _, entry = self.ready()
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'compare all reviewed facts'):
            self.finish([entry], reviewed=False)
        with closing(sqlite3.connect(self.config['queue_db'])) as db, db:
            db.execute("UPDATE entry_queue SET status='failed' WHERE id=?", (entry,))
        with self.assertRaisesRegex(ValueError, 'completed writeback'):
            self.finish([entry])
        self.assertEqual(self.files(), before)

    def test_all_entries_must_finish_before_cleanup(self):
        _, _, reviewed, first = self.ready()
        second = self.append(reviewed, '第二个事项')
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'all queued entries'):
            self.finish([first])
        self.assertEqual(self.files(), before)
        self.assertEqual(self.finish([second, first])['status'], 'cleaned')

    def test_note_content_changed_with_same_length_blocks_cleanup(self):
        _, _, _, entry = self.ready()
        self.note.write_text(self.note.read_text().replace('事务锁', '排队锁'))
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'differs from queued'):
            self.finish([entry])
        self.assertEqual(self.files(), before)

    def test_invalid_note_metadata_keeps_cache(self):
        _, _, _, entry = self.ready()
        self.note.write_text(self.note.read_text().replace('AI_SUMMARY_END', 'BROKEN_END'))
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'word-count or summary-marker'):
            self.finish([entry])
        self.assertEqual(self.files(), before)

    def test_changed_review_after_queueing_keeps_cache(self):
        _, _, reviewed, entry = self.ready()
        facts = json.loads(reviewed.read_text())
        facts['facts'][0]['text'] = '篡改后的解释'
        reviewed.write_text(json.dumps(facts))
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'review changed'):
            self.finish([entry])
        self.assertEqual(self.files(), before)

    def test_new_tail_captured_during_recap_is_retained(self):
        _, _, _, entry = self.ready()
        self.message('总结期间新增的数据99，不可清理。')
        archive.capture(self.root, self.sid, self.source)
        self.finish([entry])
        manifest = archive.load_manifest(self.folder, self.sid)
        self.assertEqual([r['text'] for r in archive.verify_segments(self.folder, manifest)],
                         ['总结期间新增的数据99，不可清理。'])
        before = len(manifest['segments'])
        archive.capture(self.root, self.sid, self.source)
        self.assertEqual(len(archive.load_manifest(self.folder, self.sid)['segments']), before)

    def test_newer_overlapping_snapshot_blocks_older_cleanup(self):
        _, _, _, entry = self.ready()
        self.message('新阶段还未完成总结')
        self.prepared()
        before = self.files()
        with self.assertRaisesRegex(ValueError, 'newer snapshot'):
            self.finish([entry])
        self.assertEqual(self.files(), before)

    def test_interrupted_cleanup_recovers_before_next_capture(self):
        _, _, _, entry = self.ready()
        original, daily = self.source.read_bytes(), self.note.read_bytes()
        remove = archive.remove_file
        calls = []
        def fail_second(path):
            calls.append(path)
            if len(calls) == 2:
                raise OSError('simulated process interruption')
            remove(path)
        with mock.patch.object(archive, 'remove_file', side_effect=fail_second):
            with self.assertRaisesRegex(OSError, 'simulated'):
                self.finish([entry])
        progress = json.loads((self.folder / 'progress.json').read_text())
        self.assertIn('pending_cleanup', progress)
        archive.capture(self.root, self.sid, self.source)
        self.assertEqual(set(self.files()), {'progress.json', '.lock'})
        self.assertEqual(self.finish([entry])['status'], 'already_cleaned')
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(self.note.read_bytes(), daily)

    def test_progress_write_failure_deletes_nothing(self):
        _, _, _, entry = self.ready()
        before = self.files()
        atomic = archive.atomic
        def fail_progress(path, data):
            if path.name == 'progress.json':
                raise OSError('simulated disk full')
            return atomic(path, data)
        with mock.patch.object(archive, 'atomic', side_effect=fail_progress):
            with self.assertRaisesRegex(OSError, 'disk full'):
                self.finish([entry])
        self.assertEqual(self.files(), before)

    def test_queue_commit_failure_after_cleanup_is_retryable(self):
        _, _, _, entry = self.ready()
        connection = recap.queue_connect(self.config)
        class InterruptedConnection:
            def execute(self, *args):
                return connection.execute(*args)
            def commit(self):
                raise OSError('simulated commit interruption')
            def close(self):
                connection.close()
        with mock.patch.object(recap, 'queue_connect', return_value=InterruptedConnection()):
            with self.assertRaisesRegex(OSError, 'commit interruption'):
                self.finish([entry])
        self.assertEqual(set(self.files()), {'progress.json', '.lock'})
        self.assertEqual(self.finish([entry])['status'], 'already_cleaned')

    def test_original_source_inside_archive_is_refused(self):
        self.folder.mkdir()
        inside = self.folder / 'original.jsonl'
        inside.write_bytes(self.source.read_bytes())
        before = inside.read_bytes()
        with self.assertRaisesRegex(ValueError, 'outside the archive'):
            archive.capture(self.root, self.sid, inside)
        self.assertEqual(inside.read_bytes(), before)

    def test_changed_pending_delete_target_stops_recovery(self):
        _, _, _, entry = self.ready()
        with mock.patch.object(archive, 'remove_file', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.finish([entry])
        plan = json.loads((self.folder / 'progress.json').read_text())['pending_cleanup']['files']
        target = self.folder / plan[0]['file']
        target.write_text('changed outside the archive writer')
        with self.assertRaisesRegex(ValueError, 'cleanup target changed'):
            archive.capture(self.root, self.sid, self.source)
        self.assertTrue(target.exists())

    def test_symlink_to_external_data_is_never_deleted(self):
        _, snap, _, entry = self.ready()
        segment = self.folder / snap['segments'][0]['file']
        external = self.work / 'keep-this.jsonl'
        external.write_bytes(segment.read_bytes())
        segment.unlink()
        segment.symlink_to(external)
        original = external.read_bytes()
        with self.assertRaisesRegex(ValueError, 'symbolic link'):
            self.finish([entry])
        self.assertEqual(external.read_bytes(), original)
        self.assertTrue(segment.is_symlink())

    def test_rewritten_source_after_cleanup_does_not_rearchive_old_content(self):
        _, _, _, entry = self.ready()
        self.finish([entry])
        before = self.files()
        self.source.write_text(self.source.read_text().replace('8.4', '9.9'))
        with self.assertRaisesRegex(ValueError, 'refusing to replay'):
            archive.capture(self.root, self.sid, self.source)
        self.assertEqual(self.files(), before)

    def test_resume_hook_points_to_progress_after_cleanup(self):
        _, _, _, entry = self.ready()
        self.finish([entry])
        output = archive.hook(self.root, {'session_id': self.sid, 'hook_event_name': 'SessionStart', 'source': 'resume'})
        context = output['hookSpecificOutput']['additionalContext']
        self.assertIn('progress.json', context)
        self.assertNotIn('/index.md', context)
        self.assertIn('只归档新增内容', context)

    def test_other_session_files_are_unchanged(self):
        _, _, _, entry = self.ready()
        other = self.root / 'unrelated-session'
        other.mkdir()
        (other / 'precious.txt').write_text('other session data')
        self.finish([entry])
        self.assertEqual((other / 'precious.txt').read_text(), 'other session data')

    def test_concurrent_capture_and_cleanup_preserve_exactly_one_new_record(self):
        _, _, _, entry = self.ready()
        self.message('并发写入的新增内容123')
        processes = [multiprocessing.Process(target=capture_parallel, args=(str(self.root), self.sid, str(self.source))),
                     multiprocessing.Process(target=cleanup_parallel, args=(self.config, [entry]))]
        for process in processes:
            process.start()
        for process in processes:
            process.join(15)
            self.assertEqual(process.exitcode, 0)
        manifest = archive.load_manifest(self.folder, self.sid)
        self.assertEqual([r['text'] for r in archive.verify_segments(self.folder, manifest)], ['并发写入的新增内容123'])


if __name__ == '__main__':
    unittest.main()
