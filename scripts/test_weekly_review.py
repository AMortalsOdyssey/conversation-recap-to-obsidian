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

    def test_evolution_and_tradeoffs_round_trip_and_keep_legacy_compatible(self):
        legacy = example_event('legacy-event', '2026-11-14')
        weekly.record_progress(self.config, 'project/progress.md', legacy, '2026-11-16')
        evolved = {
            **example_event('evolved-event', '2026-11-15'),
            'evolution': '从关闭嵌套层 SRM 误报出发，经 OOM 事故演进至 SQL 下推与序贯防偷看引擎。',
            'tradeoffs': '选择 OBF 序贯检验加只读池隔离；暂缓全量 CUPED 与页面位置拆分，避免干扰首轮实验。',
        }
        weekly.record_progress(self.config, 'project/progress.md', evolved, '2026-11-16')
        text = (self.vault / 'project/progress.md').read_text(encoding='utf-8')
        self.assertIn('- **演进**：从关闭嵌套层 SRM 误报出发', text)
        self.assertIn('- **取舍**：选择 OBF 序贯检验加只读池隔离', text)
        parsed = weekly.read_events(text)
        self.assertEqual(len(parsed), 2)
        self.assertNotIn('evolution', parsed[0])
        self.assertEqual(parsed[1]['tradeoffs'], evolved['tradeoffs'])

        bad = {**evolved, 'key': 'bad-empty-evo', 'evolution': '   '}
        with self.assertRaises(ValueError):
            weekly.validate_event(bad)

    def test_sync_workstreams_projects_cross_links_preserves_header_and_builds_digest(self):
        cfg = {**self.config, 'workstream_dir': 'project/workstreams', 'progress_notes': {'Demo': 'project/progress.md'}}
        # Pre-period baseline for AB platform & Recommendation
        weekly.record_progress(cfg, 'project/progress.md', {
            **example_event('ab-prev', '2026-11-30'),
            'workstream': 'AB 实验平台',
            'result': '完成离线 100 轮 AA 校验并上线实验秤。',
        }, '2026-12-09')
        weekly.record_progress(cfg, 'project/progress.md', {
            **example_event('rec-prev', '2026-12-01'),
            'workstream': '推荐系统',
            'result': '完成 2.2.0 推荐引擎在新加坡正式发布。',
        }, '2026-12-09')
        # In-period event on AB platform enabling Recommendation, plus a short task plugged into Recommendation
        weekly.record_progress(cfg, 'project/progress.md', {
            **example_event('ab-now', '2026-12-08'),
            'workstream': 'AB 实验平台',
            'milestone': '海外正式上线 OBF 序贯防偷看与 OOM SQL 下推治理',
            'horizon': 'week',
            'evolution': '由现场 OOMKilled 事故演进至 PostgreSQL SQL 下推与序贯早停。',
            'tradeoffs': '选 SQL 下推与只读池；暂缓全量 CUPED 与 ClickHouse。',
            'related_workstreams': [
                {'workstream': '推荐系统', 'relation': 'enables', 'note': '版本切片与 OOM 治理直接解锁推荐 2.2.0 实盘归因'},
            ],
            'result': '嵌套报表内存降 99%+ 且 14 次查看假阳性率压至 5.38%。',
        }, '2026-12-09')
        weekly.record_progress(cfg, 'project/progress.md', {
            **example_event('short-node', '2026-12-08'),
            'workstream': '决策岗小功能',
            'kind': '专项任务',
            'related_workstreams': [
                {'workstream': '推荐系统', 'relation': 'feeds_node', 'note': '作为推荐运营闭环的一个短线节点'},
            ],
            'result': '给决策岗新增快捷配置入口并上线。',
        }, '2026-12-09')

        res = weekly.sync_workstreams(cfg, 'project/progress.md')
        synced_names = [x['workstream'] for x in res['synced']]
        self.assertIn('AB 实验平台', synced_names)
        self.assertIn('推荐系统', synced_names)
        self.assertNotIn('决策岗小功能', synced_names)  # short standalone task doesn't clutter long-line folder

        # Verify incoming cross-links appeared in 推荐系统 dossier without inflating its primary event count
        rec_file = self.vault / 'project/workstreams/推荐系统.md'
        rec_text = rec_file.read_text(encoding='utf-8')
        self.assertIn('跨主线联动节点', rec_text)
        self.assertIn('来自 `AB 实验平台`（支撑/解锁）', rec_text)
        self.assertIn('来自 `决策岗小功能`（节点挂接）', rec_text)
        self.assertIn('event_count: 1', rec_text)

        # Verify custom human narrative above WORKSTREAM_SYNC_START survives re-sync
        custom_note = rec_text.replace('待补充（说明这条长线持续解决什么业务或系统根因）。', '人工定调：让发现页兼顾精准与长期留存。')
        rec_file.write_text(custom_note, encoding='utf-8')
        weekly.sync_workstreams(cfg, 'project/progress.md')
        self.assertIn('人工定调：让发现页兼顾精准与长期留存。', rec_file.read_text(encoding='utf-8'))

        # Verify portfolio map & Bases file generated
        pmap = (self.vault / res['portfolio_map']).read_text(encoding='utf-8')
        self.assertIn('flowchart LR', pmap)
        self.assertIn('支撑/解锁', pmap)
        self.assertTrue((self.vault / res['base_index']).exists())

        # Verify digest joins prior baseline + evolutions + tradeoffs + cross-links
        digest = weekly.build_period_digest(cfg, dt.date(2026, 12, 7), dt.date(2026, 12, 9), 'project/progress.md')
        ab_ws = next(w for w in digest['workstreams'] if w['workstream'] == 'AB 实验平台')
        self.assertEqual(ab_ws['prior_state']['occurred_on'], '2026-11-30')
        self.assertEqual(len(ab_ws['evolutions']), 1)
        self.assertEqual(len(ab_ws['tradeoffs']), 1)
        self.assertIn('支撑/解锁 → 推荐系统', ab_ws['related_workstreams'][0])
        md = weekly.render_digest_markdown(digest)
        self.assertIn('演进心路', md)
        self.assertIn('关键取舍', md)
        self.assertIn('跨主线联动', md)

    def test_sharded_concurrent_recap_promotion_lifecycle_and_annual_digest(self):
        from concurrent.futures import ThreadPoolExecutor

        cfg = {
            **self.config,
            'workstream_dir': 'project/进展',
            'active_workstream_subdir': '进行中',
            'archived_workstream_subdir': '已收官',
            'event_shard_dir': 'project/进展/事件分片',
            'legacy_progress_notes': {'Demo': 'project/进展/legacy.md'},
        }
        # 1. Seed a frozen legacy ledger with 1 historical event
        legacy_ev = {
            **example_event('legacy-rec-2026-11-10', '2026-11-10'),
            'project': 'Demo',
            'workstream': '推荐系统',
            'stage': '调研完成',
            'state': '推进中',
            'result': '完成 2026-11 历史调研基线。',
        }
        weekly.record_progress(cfg, 'project/进展/legacy.md', legacy_ev, '2026-11-10')
        legacy_before = (self.vault / 'project/进展/legacy.md').read_bytes()

        # 2. Stress test 8 parallel workers writing to 4 different shards + same shard + concurrent Daily Note dedup
        def worker(idx: int):
            ws = ['推荐系统', 'AB 实验平台', '观测平台', '推荐系统'][idx % 4]
            ev = {
                **example_event(f'concurrent-ws{idx % 4}-{idx}', f'2026-12-0{(idx % 5) + 1}'),
                'project': 'Demo',
                'workstream': ws,
                'stage': '正式上线',
                'state': '推进中',
                'result': f'并发工作线程 #{idx} 推进 {ws} 关键节点。',
            }
            if idx % 2 == 0:
                ev['milestone'] = f'{ws} 里程碑 #{idx}'
                ev['horizon'] = 'month'
            res = weekly.record_progress_sharded(cfg, ev, '2026-12-09')
            # Also enqueue identical duplicate Daily Note entries from pairs of workers
            payload = {
                'title': f'并行总结条目 {idx // 2}',
                'time': '10:00',
                'conclusion': f'并行结论 {idx // 2} 已确认。',
                'problem': '',
                'solution': f'通过分片锁与原子写落盘条目 {idx // 2}。',
                'key_points': '验证并发锁与去重。',
                'links': '',
                'tags': 'concurrent',
                'work_items': '',
                'observations': '',
                'progress': '',
                'tracking': '',
                'track': '短线',
            }
            recap.enqueue_entry(cfg, dt.date(2026, 12, 9), payload)
            flush_res = recap.flush_pending(cfg)
            self.assertEqual(flush_res['failed'], 0)
            return res

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(worker, range(8)))

        self.assertEqual(sum(r['added'] for r in results), 8)
        # Frozen legacy ledger must remain byte-for-byte untouched!
        self.assertEqual((self.vault / 'project/进展/legacy.md').read_bytes(), legacy_before)

        # Daily Note must have 4 unique entries (8 enqueued -> 4 deduplicated!)
        dn = (self.vault / recap.daily_path(cfg, dt.date(2026, 12, 9))).read_text(encoding='utf-8')
        self.assertEqual(len(recap.extract_sections(dn)), 4)

        # Supersedes referencing frozen legacy event works inside shard without touching legacy file!
        correction = {
            **example_event('shard-rec-correction', '2026-12-08'),
            'project': 'Demo',
            'workstream': '推荐系统',
            'stage': '方案完成',
            'state': '推进中',
            'result': '修正 11-10 历史基线口径。',
            'supersedes': ['legacy-rec-2026-11-10'],
        }
        corr_res = weekly.record_progress_sharded(cfg, correction, '2026-12-09')
        self.assertEqual(corr_res['added'], 1)
        self.assertEqual((self.vault / 'project/进展/legacy.md').read_bytes(), legacy_before)

        # 3. Sync workstreams -> active dossiers go to 进行中/ and portfolio map sits at root
        sync_res = weekly.sync_workstreams(cfg)
        self.assertTrue((self.vault / 'project/进展/进行中/推荐系统.md').exists())
        self.assertTrue((self.vault / 'project/进展/进行中/AB 实验平台.md').exists())
        rec_text = (self.vault / 'project/进展/进行中/推荐系统.md').read_text(encoding='utf-8')
        self.assertIn('量化成效与指标总表', rec_text)
        self.assertIn('lifecycle: active', rec_text)

        # 4. Dynamic Short-Line -> Long-Line Promotion (backfills prior Daily Note entries!)
        for d in (dt.date(2026, 12, 7), dt.date(2026, 12, 8)):
            p = {
                'title': '决策岗配置优化迭代',
                'time': '11:00',
                'conclusion': f'{d.isoformat()} 完成决策岗一期改造。',
                'problem': '',
                'solution': '补充快捷面板与校验规则。',
                'key_points': '连续两天演进可晋升长线。',
                'links': '',
                'tags': '决策岗',
                'work_items': '',
                'observations': '',
                'progress': '',
                'tracking': '',
                'track': '短线',
            }
            recap.enqueue_entry(cfg, d, p)
        recap.flush_pending(cfg)

        cands = weekly.detect_promotion_candidates(cfg, days=14, end_date=dt.date(2026, 12, 9))
        self.assertTrue(any('决策岗' in c['workstream'] for c in cands))
        promo = weekly.promote_workstream(
            cfg, '决策岗效率升级', 'Demo',
            reason='跨多天持续演进，由短线正式晋升为长线主线',
            north_star='把决策岗高频操作从 5 分钟降到 30 秒内。',
            backfill_days=14,
        )
        self.assertEqual(promo['status'], 'promoted')
        self.assertTrue((self.vault / 'project/进展/进行中/决策岗效率升级.md').exists())

        # 5. Archive lifecycle transition (进行中 -> 已收官) & Reopen
        arch = weekly.transition_workstream_lifecycle(cfg, '观测平台', 'completed', reason='年度一期已收官')
        self.assertEqual(arch['to'], 'project/进展/已收官/观测平台.md')
        self.assertFalse((self.vault / 'project/进展/进行中/观测平台.md').exists())
        self.assertTrue((self.vault / 'project/进展/已收官/观测平台.md').exists())
        pmap = (self.vault / 'project/进展/00_长线项目全景与关联地图.md').read_text(encoding='utf-8')
        self.assertIn('已收官 / 归档长线', pmap)
        self.assertIn('进行中长线主线', pmap)

        # 6. Annual digest merges active + archived + shards + legacy seamlessly
        annual = weekly.build_period_digest(
            cfg, dt.date(2026, 1, 1), dt.date(2026, 12, 31), period_type='annual'
        )
        self.assertEqual(annual['period_type'], 'annual')
        self.assertGreaterEqual(len(annual['workstreams']), 3)
        self.assertGreaterEqual(len(annual['period_metrics']), 8)
        annual_md = weekly.render_digest_markdown(annual)
        self.assertIn('年度总结汇总材料包', annual_md)
        self.assertIn('本期核心量化成效速览', annual_md)

        # 7. Vault health check passes with 0 issues
        health = weekly.verify_vault_health(cfg, days=14)
        self.assertTrue(health['ok'], msg=f'unexpected health issues: {health["issues"]}')


if __name__ == '__main__':
    unittest.main()
