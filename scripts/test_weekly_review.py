import concurrent.futures
import copy
import datetime as dt
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import recap_manager as recap
import weekly_review as weekly


def example_event(key='source-2026-11-15-acceptance', date='2026-11-15'):
    return {'key': key, 'project': 'Example', 'workstream': '推荐系统', 'kind': '重点项目',
            'occurred_on': date, 'stage': '测试验收', 'environment': '测试，v2',
            'state': '待验证', 'result': '首屏与翻页通过，旧包仍待验收。',
            'next_action': '补验旧包。', 'sources': ['[[项目/实施#测试]]'],
            'metrics': [{'name': '通过项', 'value': '2/3', 'unit': '组',
                         'definition': '同一清单，部分通过不算通过',
                         'window': date, 'sample': '3 组'}]}


def example_week(text='推荐系统：测试环境已启用个人推荐，旧包仍待验收。'):
    return recap.render_note({'type': 'weekly-report', 'period_start': '2026-11-08',
                              'period_end': '2026-11-15', 'plan_start': '2026-11-16',
                              'plan_end': '2026-11-22'},
                             '## 已解决问题\n\n- ' + text + '\n\n## 待解决问题\n\n- 旧包待验收。\n\n'
                             '## 计划内容\n\n- 重点项目：验证旧包首屏与翻页。\n\n'
                             '## 参考资料\n\n[[项目/台账]]\n')


def example_dual(detail='推荐系统已接通个人推荐。旧包仍待验收。', summary=None, final=False):
    meta, body = recap.split_frontmatter(example_week())
    meta['report_format'] = 'dual-v1'
    meta['summary_status'] = 'user-final' if final else 'draft'
    if summary is None:
        summary = weekly.weekly_brief(example_week())
    summary = summary.replace('## ', '### ')
    return recap.render_note(meta, '## 详细版\n\n' + detail + '\n\n## 总结版\n\n' +
                             summary + '\n\n## 编写说明\n\n仅供对照，不应导出。\n')


class WeeklyReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.vault = self.root / 'vault'
        self.vault.mkdir()
        self.config = {**recap.DEFAULTS, 'vault_path': str(self.vault),
                       'queue_db': str(self.root / 'state' / 'queue.db')}

    def tearDown(self):
        self.temp.cleanup()

    def test_exact_eight_day_inventory_crosses_month_and_ignores_generated_summary(self):
        for date in ('2026-10-31', '2026-11-01', '2026-11-07'):
            path = self.vault / recap.daily_path(self.config, dt.date.fromisoformat(date))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f'# {date}\n\n#### 真实事项 — 12:30\n- **结果**: 已验证。\n'
                            f'{recap.START}\n#### 不得重复计数 — 12:31\n- **结果**: 同一事实。\n{recap.END}\n')
        result = weekly.inventory(self.config, dt.date(2026, 10, 31), dt.date(2026, 11, 7))
        self.assertEqual(len(result['notes']), 3)
        self.assertEqual(len(result['missing_dates']), 5)
        self.assertEqual([x['date'] for x in result['entries']], ['2026-10-31', '2026-11-01', '2026-11-07'])
        self.assertTrue(all(e['title'] == '真实事项' for e in result['entries']))

    def test_brief_only_emits_form_without_evidence_and_counts_visible_characters(self):
        note = example_week('[推荐系统](https://example.invalid/a/very/long/address)：测试通过。')
        brief = weekly.weekly_brief(note)
        self.assertNotIn('参考资料', brief)
        self.assertNotIn('项目/台账', brief)
        self.assertEqual(weekly.visible_text('[指标](https://example.invalid) **2/3**'), '指标2/3')
        self.assertTrue(weekly.weekly_checks(note)['ok'])

    def test_rejects_overlong_form_before_write_without_truncating(self):
        note = example_week('很长。' * 250)
        with self.assertRaises(ValueError):
            weekly.save_weekly(self.config, 'weekly/report.md', note)
        self.assertFalse((self.vault / 'weekly/report.md').exists())

    def test_guarded_weekly_rewrite_preserves_existing_note_on_conflict(self):
        path = 'weekly/report.md'
        weekly.save_weekly(self.config, path, example_week())
        original = (self.vault / path).read_bytes()
        with self.assertRaises(ValueError):
            weekly.save_weekly(self.config, path, example_week('新版。'))
        self.assertEqual((self.vault / path).read_bytes(), original)
        digest = hashlib.sha256(original).hexdigest()
        weekly.save_weekly(self.config, path, example_week('新版。'), digest)
        self.assertIn('新版。', (self.vault / path).read_text())
        self.assertEqual((self.root / 'state/backups' / ('weekly-' + digest + '.md')).read_bytes(), original)

    def test_custom_limit_survives_save_check_and_brief(self):
        text = '\n- '.join(f'项目{i}：' + '效果' * 44 + '。' for i in range(8))
        note = example_week(text)
        self.assertFalse(weekly.weekly_checks(note)['ok'])
        path = 'weekly/report.md'
        weekly.save_weekly(self.config, path, note, max_chars=900)
        saved = (self.vault / path).read_text()
        self.assertEqual(weekly.weekly_checks(saved)['max_chars'], 900)
        self.assertIn(text, weekly.weekly_brief(saved))
        self.assertFalse(weekly.weekly_checks(saved, 700)['ok'])
        self.assertFalse(weekly.weekly_checks(saved, 0)['ok'])

    def test_dual_round_trip_keeps_full_detail_and_exports_summary_only(self):
        detail = '### 推荐系统\n\n' + '具体说明推荐行为和剩余验收。' * 150
        summary = weekly.weekly_brief(example_week()).replace(
            '- 推荐系统：测试环境已启用个人推荐，旧包仍待验收。',
            '\n'.join(f'{i}. 功能{i}已在测试验证，保留正式验收边界。' for i in range(1, 20)))
        note = example_dual(detail, summary)
        path = 'weekly/dual.md'
        result = weekly.save_weekly(self.config, path, note)
        saved = (self.vault / path).read_text()
        self.assertTrue(result['ok'])
        self.assertEqual(result['max_chars'], 1600)
        self.assertEqual(weekly.report_versions(saved)['详细版'], detail)
        self.assertEqual(weekly.weekly_brief(saved), summary)
        self.assertNotIn('具体说明', weekly.weekly_brief(saved))
        self.assertNotIn('仅供对照', weekly.weekly_output(saved))
        self.assertIn(detail, weekly.weekly_output(saved, 'both'))
        self.assertNotIn('## 总结版', weekly.weekly_output(saved, 'detail'))
        meta, body = recap.split_frontmatter(saved)
        self.assertEqual(int(meta['word_count']), len(body))
        self.assertLess(result['report_chars'], len(detail))

    def test_dual_rejects_missing_empty_duplicate_or_misordered_versions(self):
        note = example_dual()
        bad_notes = [note.replace('## 详细版', '## 其他'),
                     example_dual('<!-- no actual content -->'),
                     note + '\n## 总结版\n\n重复内容。',
                     note.replace('## 总结版', '## 意外章节\n\n遗漏内容。\n\n## 总结版'),
                     note.replace('report_format: dual-v1\n', ''),
                     note.replace('### 待解决问题', '### 新字段')]
        for bad in bad_notes:
            with self.subTest(note=bad[:100]):
                self.assertFalse(weekly.weekly_checks(bad)['ok'])
        with self.assertRaises(ValueError):
            weekly.weekly_output(example_week())

    def test_dual_length_limit_applies_only_to_summary_without_clipping(self):
        note = example_dual('详细解释。' * 1000)
        self.assertTrue(weekly.weekly_checks(note)['ok'])
        long_summary = weekly.weekly_brief(example_week()) + '\n\n' + '新增内容。' * 400
        too_long = example_dual(summary=long_summary)
        with self.assertRaises(ValueError):
            weekly.save_weekly(self.config, 'weekly/long.md', too_long)
        self.assertFalse((self.vault / 'weekly/long.md').exists())
        weekly.save_weekly(self.config, 'weekly/long.md', too_long, max_chars=3000)
        saved = (self.vault / 'weekly/long.md').read_text()
        self.assertEqual(weekly.weekly_brief(saved), long_summary)

    def test_user_final_survives_detail_updates_and_requires_explicit_replacement(self):
        path = 'weekly/final.md'
        weekly.save_weekly(self.config, path, example_dual(final=True))
        target = self.vault / path
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        weekly.save_weekly(self.config, path, example_dual('补充详细解释。', final=True), digest)
        original = target.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        changed = example_dual(summary=weekly.weekly_brief(example_week('改写用户定稿。')), final=True)
        for candidate in (changed, example_dual(final=False), example_week()):
            with self.assertRaisesRegex(ValueError, 'user-final summary is preserved'):
                weekly.save_weekly(self.config, path, candidate, digest)
            self.assertEqual(target.read_bytes(), original)
        weekly.save_weekly(self.config, path, changed, digest, replace_user_final=True)
        self.assertIn('改写用户定稿。', target.read_text())

    def test_legacy_generator_cannot_overwrite_reviewed_weekly(self):
        path = recap.weekly_path(self.config, dt.date(2026, 11, 15))
        weekly.save_weekly(self.config, path, example_week())
        original = (self.vault / path).read_bytes()
        args = SimpleNamespace(mode='current', date='2026-11-15')
        with mock.patch.object(recap, 'load_config', return_value=self.config):
            with mock.patch.object(recap, 'gather_week_items', return_value={}):
                with self.assertRaisesRegex(ValueError, 'reviewed weekly report exists'):
                    recap.cmd_generate_weekly_auto(args)
        self.assertEqual((self.vault / path).read_bytes(), original)

    def test_parallel_writers_keep_every_event_and_retries_are_idempotent(self):
        def write(index):
            return weekly.record_progress(self.config, 'project/progress.md',
                                          example_event(f'source-{index}'), '2026-11-16')
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(write, range(20)))
        self.assertEqual(sum(r['added'] for r in results), 20)
        retry = write(5)
        self.assertEqual((retry['added'], retry['duplicates'], retry['total']), (0, 1, 20))
        text = (self.vault / 'project/progress.md').read_text()
        self.assertEqual(len(weekly.read_events(text)), 20)
        meta, body = recap.split_frontmatter(text)
        self.assertEqual(int(meta['word_count']), len(body))

    def test_conflicts_require_correction_and_keep_older_baseline(self):
        event = example_event()
        weekly.record_progress(self.config, 'project/progress.md', event, '2026-11-16')
        changed = {**event, 'result': '三组均通过。'}
        with self.assertRaises(ValueError):
            weekly.record_progress(self.config, 'project/progress.md', changed, '2026-11-16')
        correction = {**changed, 'key': 'source-correction', 'supersedes': [event['key']]}
        weekly.record_progress(self.config, 'project/progress.md', correction, '2026-11-16')
        old = example_event('source-earlier', '2026-11-09')
        weekly.record_progress(self.config, 'project/progress.md', old, '2026-11-16')
        events = weekly.read_events((self.vault / 'project/progress.md').read_text())
        self.assertEqual(len(events), 3)
        self.assertEqual(events[0]['result'], event['result'])
        self.assertEqual(events[1]['supersedes'], [event['key']])
        self.assertEqual(events[2]['occurred_on'], '2026-11-09')

    def test_missing_metric_scope_future_events_and_unknown_corrections_are_rejected(self):
        bad = example_event()
        del bad['metrics'][0]['sample']
        with self.assertRaises(ValueError):
            weekly.record_progress(self.config, 'project/progress.md', bad, '2026-11-16')
        for event in (example_event(date='2026-11-17'),
                      {**example_event(), 'supersedes': ['missing-source']}):
            with self.assertRaises(ValueError):
                weekly.record_progress(self.config, 'project/progress.md', event, '2026-11-16')
        baseline = example_event()
        baseline['metrics'][0]['baseline'] = '1/3'
        with self.assertRaises(ValueError):
            weekly.validate_event(baseline)

    def test_manual_context_is_kept_but_edited_generated_facts_are_detected(self):
        path = 'project/progress.md'
        weekly.record_progress(self.config, path, example_event(), '2026-11-16')
        target = self.vault / path
        target.write_text(target.read_text() + '\n## 人工计划\n\n先验收旧包。\n')
        weekly.record_progress(self.config, path, example_event('source-next'), '2026-11-16')
        self.assertIn('先验收旧包。', target.read_text())
        original = target.read_text()
        target.write_text(original.replace('首屏与翻页通过，旧包仍待验收。', '全部通过。', 1))
        with self.assertRaises(ValueError):
            weekly.record_progress(self.config, path, example_event('source-third'), '2026-11-16')

    def test_no_write_can_escape_the_vault(self):
        with self.assertRaises(ValueError):
            weekly.record_progress(self.config, '../outside.md', example_event(), '2026-11-16')


if __name__ == '__main__':
    unittest.main()
