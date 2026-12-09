import datetime as dt
import argparse
import contextlib
import io
import json
import hashlib
import multiprocessing
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recap_manager


def run_append_process(script: str, config_path: str, index: int) -> None:
    subprocess.run(
        [
            sys.executable,
            script,
            'append-entry',
            '--config',
            config_path,
            '--date',
            '2026-08-10',
            '--time',
            f'10:{index:02d}',
            '--title',
            f'Concurrent item {index}',
            '--solution',
            f'Applied change {index}.',
            '--conclusion',
            f'Completed result {index}.',
            '--key-points',
            f'Keep decision {index}.',
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def kill_on_direct_write(config, path, content) -> None:
    os.kill(os.getpid(), signal.SIGKILL)


def crash_during_flush(config) -> None:
    recap_manager.write_note_direct = kill_on_direct_write
    recap_manager.flush_pending(config)


def make_test_config(root: Path):
    vault = root / 'vault'
    vault.mkdir()
    return {
        **recap_manager.DEFAULTS,
        'obsidian_bin': '/missing/obsidian',
        'vault': 'TestVault',
        'vault_path': str(vault),
        'daily_dir': 'daily',
        'weekly_dir': 'weekly',
        'monthly_dir': 'monthly',
        'index_dir': 'index',
        'queue_db': str(root / 'state' / 'queue.db'),
    }


class DailyRewriteTests(unittest.TestCase):
    def test_progress_survives_append_queue_weekly_and_monthly(self):
        subprocess.run([
            sys.executable, str(Path(recap_manager.__file__)), 'append-entry',
            '--config', str(self.config_path), '--date', '2026-08-10',
            '--title', 'Retry recovery', '--conclusion', 'Testing passed; production pending.',
            '--problem', 'Lost response could duplicate a charge.',
            '--solution', 'Query the original order before retrying.',
            '--key-points', 'Two interrupted samples; not a production rate.',
            '--progress', 'Continues the order audit; device acceptance is next.',
        ], check=True, stdout=subprocess.DEVNULL)
        inv = recap_manager.gather_month_entries(self.config, 2026, 8)
        entry = next(e for e in inv['entries'] if e['title'] == 'Retry recovery')
        self.assertEqual(entry['progress'], 'Continues the order audit; device acceptance is next.')
        for brief in (False, True):
            ledger = recap_manager.build_month_ledger(inv, [entry], [], '', brief=brief)
            for value in (entry['solution'], entry['progress'], entry['key_points'], entry['conclusion']):
                self.assertIn(value, ledger)
        start = dt.date(2026, 8, 10)
        items = recap_manager.gather_week_items(self.config, start, start + dt.timedelta(days=6))
        weekly = recap_manager.build_weekly_report(start, start + dt.timedelta(days=6), items)
        self.assertIn(entry['progress'], weekly)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = make_test_config(self.root)
        self.config_path = self.root / 'config.json'
        self.config_path.write_text(json.dumps(self.config))
        self.path = recap_manager.daily_path(self.config, dt.date(2026, 8, 10))
        self.original = recap_manager.normalize_daily_note(
            '# 2026-08-10\n\n#### Existing entry — 08:00\n- **结果**: Original evidence.\n',
            dt.date(2026, 8, 10),
        )
        recap_manager.write_note_direct(self.config, self.path, self.original)
        self.file = self.root / 'revised.md'
        self.file.write_text(
            '---\ndate: 2026-08-10\ntype: daily\nword_count: 1\n---\n'
            '# 2026-08-10\n\n#### Existing entry — 08:00\n'
            '- **结果**: Testing passed.\n'
            '- **要点**: Production not verified; n=2 only.\n'
            '- **观测**: Two samples: 4s and 5s.\n'
            '- **文档**: [[implementation#Measurements]]\n'
            + recap_manager.START + '\n## 今日总结\nKey outcome.\n' + recap_manager.END + '\n'
        )
        self.args = argparse.Namespace(
            config=str(self.config_path), date='2026-08-10', file=str(self.file),
            expected_sha256=hashlib.sha256(self.original.encode()).hexdigest(),
        )

    def apply(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            recap_manager.cmd_replace_daily(self.args)
        return json.loads(output.getvalue())

    def test_rewrite_backs_up_original_and_preserves_evidence_for_synthesis(self):
        result = self.apply()
        self.assertEqual(Path(result['backup']).read_bytes(), self.original.encode())
        self.assertFalse(recap_manager.path_is_within(Path(result['backup']), Path(self.config['vault_path'])))
        revised = recap_manager.read_note_direct(self.config, self.path)
        meta, body = recap_manager.split_frontmatter(revised)
        self.assertEqual(meta['word_count'], len(body))
        self.assertEqual(revised.count(recap_manager.START), 1)
        inv = recap_manager.gather_month_entries(self.config, 2026, 8)
        self.assertEqual(len(inv['entries']), 1)
        entry = inv['entries'][0]
        self.assertIn('Production not verified', entry['key_points'])
        self.assertIn('4s and 5s', entry['observations'])
        self.assertTrue(any('implementation#Measurements' in link for link in entry['links']))
        brief = recap_manager.build_month_ledger(inv, inv['entries'], [], '', brief=True)
        self.assertIn('Production not verified; n=2 only.', brief)
        self.assertIn('implementation#Measurements', brief)
        self.assertIn('4s and 5s', brief)

    def test_stale_rewrite_refuses_to_overwrite_another_entry(self):
        concurrent = self.original + '\n#### Another session — 09:00\n- **结果**: Keep this.\n'
        recap_manager.write_note_direct(self.config, self.path, concurrent)
        with self.assertRaisesRegex(ValueError, 'daily note changed'):
            self.apply()
        self.assertEqual(recap_manager.read_note_direct(self.config, self.path), concurrent)

    def test_invalid_date_or_markers_leave_original_untouched(self):
        candidate = self.file.read_text()
        for malformed in [candidate.replace('date: 2026-08-10', 'date: 2026-08-11'),
                          candidate.replace(recap_manager.END, ''),
                          candidate.replace(recap_manager.START, recap_manager.START * 2)]:
            with self.subTest(candidate=malformed[:70]):
                self.file.write_text(malformed)
                with self.assertRaises(ValueError):
                    self.apply()
                self.assertEqual(recap_manager.read_note_direct(self.config, self.path), self.original)


class DailySummaryFormatTests(unittest.TestCase):
    def test_entry_block_is_compact(self):
        class Args:
            time = "18:40"
            title = "Skill 摘要格式优化"
            problem = "今日总结和原始条目字段过长，阅读成本高。"
            solution = "把 entry 层压缩为结果、处理、要点、文档、标签。"
            conclusion = "Daily Note 变成更适合快速回看的结构。"
            key_points = "详细证据留在原始上下文；日报只保留可复用结论。"
            links = "project/changelog/features/browser-layout.md"
            tags = "summary-skill,obsidian"

        entry = recap_manager.build_entry_block(Args)

        self.assertIn("- **结果**:", entry)
        self.assertIn("- **处理**:", entry)
        self.assertIn("- **要点**:", entry)
        self.assertIn("- **文档**:", entry)
        self.assertNotIn("- **方案**:", entry)
        # A supplied problem must be persisted: it is the only source for the weekly
        # 核心解决的问题 field, so discarding it made --problem a no-op argument.
        self.assertIn("- **问题**:", entry)
        self.assertIn("阅读成本高", entry)

    def test_entry_block_omits_problem_line_when_not_supplied(self):
        class Args:
            time = "18:40"
            title = "Skill 摘要格式优化"
            problem = ""
            solution = "把 entry 层压缩为结果、处理、要点、文档、标签。"
            conclusion = "Daily Note 变成更适合快速回看的结构。"
            key_points = "详细证据留在原始上下文；日报只保留可复用结论。"
            links = "project/changelog/features/browser-layout.md"
            tags = "summary-skill,obsidian"

        entry = recap_manager.build_entry_block(Args)

        self.assertNotIn("- **问题**:", entry)
        self.assertEqual(entry.count("- **"), 5)

    def test_entry_problem_survives_round_trip_into_weekly_field(self):
        class Args:
            time = "09:00"
            title = "登录 401 排障"
            problem = "登录后立刻 401 被踢回，测试与正式环境都复现。"
            solution = "补 JWKS 公钥验签并修正 issuer。"
            conclusion = "两个环境恢复正常。"
            key_points = "先确认 session claims，再加严格校验。"
            links = ""
            tags = "auth"

        entry = recap_manager.build_entry_block(Args)
        body = entry.split("\n", 2)[2]
        fields = recap_manager.parse_structured_fields(body)

        self.assertIn("401", fields["problem"])

    def test_daily_summary_keeps_outcome_for_overflow_items(self):
        # Overflow items used to collapse into a titles-only "其余事项" blob, which hid
        # what a major item actually achieved on a busy day.
        entries = []
        for i in range(1, recap_manager.DAILY_SUMMARY_HIGHLIGHT_LIMIT + 2):
            entries.append(
                f"#### 事项{i} — 0{i % 10}:00\n\n"
                f"- **结果**: 结果{i}落地并部署\n"
                f"- **处理**: 做法{i}\n"
                f"- **要点**: 要点{i}\n"
                f"- **文档**: 无\n"
                f"- **标签**: #t\n"
            )
        note = "---\ndate: 2026-08-04\ntype: daily\n---\n# 2026-08-04\n\n" + "\n".join(entries)

        summary = recap_manager.build_daily_summary_from_note(note)
        highlights = summary.split("### 关键判断")[0]
        last = recap_manager.DAILY_SUMMARY_HIGHLIGHT_LIMIT + 1

        self.assertNotIn("其余事项", highlights)
        self.assertIn(f"**事项{last}**：结果{last}落地并部署", highlights)

    def test_weekly_module_omits_problem_line_when_never_recorded(self):
        # "核心解决的问题：无" reads as "this solved nothing" rather than "nobody wrote
        # it down"; entries in the compact shape legitimately have no 问题 line.
        without_problem = {
            'compact': {
                'title': '只有紧凑字段的事项',
                'dates': ['2026-08-04'],
                'problems': [],
                'key_points': ['一条可复用结论'],
                'conclusions': ['已部署并验证'],
                'links': [],
                'tags': ['t'],
            }
        }
        body = recap_manager.build_weekly_report(
            dt.date(2026, 8, 3), dt.date(2026, 8, 9), without_problem
        )

        self.assertNotIn('核心解决的问题', body)
        self.assertIn('结论/产出：已部署并验证', body)

        with_problem = dict(without_problem)
        with_problem['compact'] = dict(without_problem['compact'], problems=['登录后 401'])
        body_with = recap_manager.build_weekly_report(
            dt.date(2026, 8, 3), dt.date(2026, 8, 9), with_problem
        )

        self.assertIn('核心解决的问题：登录后 401', body_with)

    def test_shorten_text_always_marks_truncation(self):
        # Cutting at a clause separator used to return the head with no marker, so a
        # line that lost its second half still read as a finished sentence.
        text = "根因是里程碑调度只对 Path B 生效，因此 Path A 全程只剩一个落档点，改 flushReason 一处即可"
        short = recap_manager.shorten_text(text, 40)

        self.assertLessEqual(len(short), 41)
        self.assertTrue(short.endswith("…"), short)
        self.assertEqual(recap_manager.shorten_text("很短的一句话", 40), "很短的一句话")

    def test_daily_summary_uses_scannable_sections(self):
        note = """---
date: 2026-05-18
type: daily
---
# 2026-05-18

#### Project 中等宽度 Thread 可见性修复 — 18:13

- **问题**: Safari 在约 890px 宽度下点击 reply 后 Thread 状态已打开但面板不可见，问题集中在 768px-1099px 平板/窄桌面断点。
- **方案**: 新增 tablet-inspector-main/thread-open 布局类，在该断点把 Thread inspector 提升到主内容列。
- **结论**: Thread 修复提交 5e9fb7f 已推送到 GitLab 与 GitHub，Feature changelog 已同步移动端/窄桌面浏览器体验边界。
- **关键点**: 参考产品在相同尺寸下保留左侧 Chat rail 并把 Thread 放到主区域；本项目用 890px、760px、1200px 三宽度验证。
- **关联**: [[project/changelog/features/browser-layout.md]]
- **标签**: #Project #thread #响应式布局

#### Project Human 与 Server 权限管理补齐 — 18:18

- **问题**: Human 详情页和 Server settings 缺少完整 Owner/Admin 管理入口。
- **方案**: Human 详情页新增 Permissions 角色表单，Server settings 改成 Owners & Admins 面板。
- **结论**: Human 与 Server 权限补齐提交 982977d 已推送到 gitlab/main 与 origin/main。
- **关键点**: Owner 可以管理其他 Owner 但不能移除自己；权限约束由后端 capability 兜底。
- **关联**: [[project/changelog/features/permissions.md]]
- **标签**: #Project #权限管理
"""
        summary = recap_manager.build_daily_summary_from_note(note)

        self.assertIn("### 今日重点", summary)
        self.assertIn("### 关键判断", summary)
        self.assertIn("### 文档与标签", summary)
        self.assertIn("Project 中等宽度 Thread 可见性修复", summary)
        self.assertIn("Project Human 与 Server 权限管理补齐", summary)
        self.assertNotIn("- 今日主要事项：", summary)
        self.assertNotIn("- 核心解决的问题：", summary)

    def test_daily_word_count_is_body_character_count(self):
        normalized = recap_manager.normalize_daily_note("", dt.date(2026, 5, 18))
        meta, body = recap_manager.split_frontmatter(normalized)

        self.assertEqual(meta["word_count"], len(body))

    def test_tags_support_hierarchy_and_hyphen(self):
        tags = recap_manager.parse_tags_text("#summary-skill #project/weekly #线上排障")

        self.assertEqual(tags, ["summary-skill", "project/weekly", "线上排障"])

    def test_weekly_brief_uses_generated_modules(self):
        note = """---
type: weekly-summary
week_start: 2026-06-15
week_end: 2026-06-21
word_count: 1
---
# 周报 - 2026-06-21

<!-- AI_SUMMARY_START -->
## 本周重点事项（按复杂度 / 投入度排序）

### 1. Team Sharing
- 涉及日期：2026-06-16、2026-06-17
- 核心解决的问题：同步上报在网关超时边界下容易误判失败。
- 关键点：receipt-first 先返回收据，再由后台 worker 完成索引。
- 结论/产出：完成异步上报边界梳理，并把验证方式沉淀进 Daily Note。
- 相关文档：[[myproject/beta/changelog/features/team-sharing.md]]
- 标签：#team-sharing

### 2. Obsidian 与 Skill 工作流
- 涉及日期：2026-06-18
- 核心解决的问题：周报整理缺少可复用索引。
- 关键点：Base 适合做周报视图。
- 结论/产出：新增周报索引思路。
- 相关文档：无
- 标签：#obsidian #summary-skill

## 本周总体结论
- 本周主要推进了 Team Sharing。
<!-- AI_SUMMARY_END -->
"""

        brief = recap_manager.build_weekly_brief_from_note(note)

        self.assertIn("上周工作：", brief)
        self.assertIn("1. Team Sharing：完成异步上报边界梳理", brief)
        self.assertIn("2. Obsidian 与 Skill 工作流：新增周报索引思路", brief)

    def test_weekly_brief_groups_repeated_project_prefixes(self):
        note = """<!-- AI_SUMMARY_START -->
### 1. Alpha 结算问题修复
- 结论/产出：修复状态栏消失和弹窗被覆盖。

### 2. Alpha 性能优化
- 结论/产出：优化远程图片与多图缩略图处理。

### 3. Alpha 测试验证
- 结论/产出：完成测试环境部署和真机验收。

### 4. Beta Team Sharing
- 结论/产出：修复误触发并发布新版本。
<!-- AI_SUMMARY_END -->
"""

        brief = recap_manager.build_weekly_brief_from_note(note)

        self.assertIn("1. Alpha", brief)
        self.assertIn("   - 结算问题修复：修复状态栏消失和弹窗被覆盖。", brief)
        self.assertIn("   - 性能优化：优化远程图片与多图缩略图处理。", brief)
        self.assertIn("   - 测试验证：完成测试环境部署和真机验收。", brief)
        self.assertIn("2. Beta Team Sharing：修复误触发并发布新版本。", brief)
        self.assertNotIn("2. Alpha", brief)

    def test_weekly_brief_groups_repeated_cjk_project_prefixes(self):
        # Latin-only prefix detection left Chinese project names ungrouped, so a week of
        # 结算* modules still printed several top-level items with the same leading words.
        note = """<!-- AI_SUMMARY_START -->
### 1. 结算问题修复
- 结论/产出：修复状态栏消失。

### 2. 结算性能优化
- 结论/产出：优化多图缩略图。

### 3. 记忆系统迁移
- 结论/产出：完成端口切换。
<!-- AI_SUMMARY_END -->
"""

        brief = recap_manager.build_weekly_brief_from_note(note)

        self.assertIn("1. 结算", brief)
        self.assertIn("   - 问题修复：修复状态栏消失。", brief)
        self.assertIn("   - 性能优化：优化多图缩略图。", brief)
        self.assertIn("2. 记忆系统迁移：完成端口切换。", brief)
        self.assertNotIn("2. 结算", brief)

    def test_weekly_brief_never_drops_work_silently(self):
        mods = "".join(
            f"### {i}. Alpha 模块{i}\n- 结论/产出：产出{i}。\n\n"
            for i in range(1, recap_manager.MAX_BRIEF_SUBITEMS + 3)
        )

        brief = recap_manager.build_weekly_brief_from_note(
            "<!-- AI_SUMMARY_START -->\n" + mods + "<!-- AI_SUMMARY_END -->\n"
        )

        self.assertIn("另有 2 项同项目工作", brief)

    def test_weekly_brief_prefix_tolerates_empty_title(self):
        # A malformed "### 1. " heading used to raise IndexError and kill the command.
        self.assertEqual(recap_manager.weekly_brief_prefix(""), "")
        self.assertEqual(recap_manager.weekly_brief_prefix("   "), "")

    def test_base_index_content_is_valid_yaml_shape(self):
        for kind in ("daily", "weekly"):
            content = recap_manager.build_base_index_content(kind)
            self.assertIn("filters:", content)
            self.assertIn("views:", content)
            self.assertIn("- type: table", content)

    def test_verify_note_can_fix_word_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note_path = root / "Memory" / "daily" / "2026" / "06" / "2026-06-24.md"
            note_path.parent.mkdir(parents=True)
            note_path.write_text("---\nword_count: 1\n---\n# 2026-06-24\n\n正文\n")

            class Args:
                config = None
                obsidian_bin = "/missing/obsidian"
                vault = "TestVault"
                vault_path = str(root)
                daily_dir = None
                weekly_dir = None
                index_dir = None
                path = "Memory/daily/2026/06/2026-06-24.md"
                fix = True

            with contextlib.redirect_stdout(io.StringIO()):
                recap_manager.cmd_verify_note(Args)
            meta, body = recap_manager.split_frontmatter(note_path.read_text())

            self.assertEqual(meta["word_count"], len(body))

    def test_queue_insert_flush_round_trip_uses_wal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_test_config(root)
            payload = {
                'title': 'Queue round trip',
                'problem': '',
                'solution': 'Drain the SQLite row.',
                'conclusion': 'The entry reached the Daily Note.',
                'key_points': 'Mark done only after the Markdown write.',
                'links': '',
                'tags': 'queue',
                'time': '10:00',
                'work_items': '',
            }

            entry_id = recap_manager.enqueue_entry(config, dt.date(2026, 8, 10), payload)
            result = recap_manager.flush_pending(config)
            status, error = recap_manager.queue_entry_result(config, entry_id)
            note = (root / 'vault' / 'daily' / '2026' / '08' / '2026-08-10.md').read_text()
            with contextlib.closing(recap_manager.queue_connect(config)) as conn:
                journal_mode = conn.execute('PRAGMA journal_mode').fetchone()[0]

            self.assertEqual(result, {'flushed': 1, 'failed': 0, 'remaining': 0})
            self.assertEqual((status, error), ('done', None))
            self.assertEqual(journal_mode.lower(), 'wal')
            self.assertIn('#### Queue round trip — 10:00', note)
            self.assertEqual(note.count(recap_manager.START), 1)
            self.assertEqual(note.count(recap_manager.END), 1)

    def test_six_concurrent_appends_lose_nothing_and_leave_vault_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_test_config(root)
            config_path = root / 'config.json'
            config_path.write_text(json.dumps(config))
            script = str(Path(recap_manager.__file__).resolve())
            ctx = multiprocessing.get_context('fork')
            processes = [
                ctx.Process(target=run_append_process, args=(script, str(config_path), i))
                for i in range(6)
            ]

            for process in processes:
                process.start()
            for process in processes:
                process.join(30)
                self.assertFalse(process.is_alive())
                self.assertEqual(process.exitcode, 0)

            note_path = root / 'vault' / 'daily' / '2026' / '08' / '2026-08-10.md'
            note = note_path.read_text()
            verify = subprocess.run(
                [
                    sys.executable,
                    script,
                    'verify-note',
                    '--config',
                    str(config_path),
                    '--path',
                    'daily/2026/08/2026-08-10.md',
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            verification = json.loads(verify.stdout)
            with contextlib.closing(recap_manager.queue_connect(config)) as conn:
                pending = conn.execute(
                    "SELECT COUNT(*) FROM entry_queue WHERE status = 'pending'"
                ).fetchone()[0]

            self.assertEqual(note.count('#### Concurrent item '), 6)
            self.assertEqual(note.count(recap_manager.START), 1)
            self.assertEqual(note.count(recap_manager.END), 1)
            self.assertTrue(verification['word_count_ok'])
            self.assertTrue(verification['summary_markers_ok'])
            self.assertEqual(pending, 0)
            vault_files = [path.name for path in (root / 'vault').rglob('*') if path.is_file()]
            self.assertFalse(any(name.endswith(('.lock', '.db', '.db-wal', '.db-shm')) for name in vault_files))

    def test_killed_flush_is_recovered_by_the_next_flush(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_test_config(root)
            payload = {
                'title': 'Crash recovery',
                'problem': '',
                'solution': 'Replay the pending row.',
                'conclusion': 'The entry is recovered.',
                'key_points': 'Pending is durable.',
                'links': '',
                'tags': '',
                'time': '11:00',
                'work_items': '',
            }
            recap_manager.enqueue_entry(config, dt.date(2026, 8, 10), payload)
            ctx = multiprocessing.get_context('fork')
            process = ctx.Process(target=crash_during_flush, args=(config,))

            process.start()
            process.join(30)
            self.assertEqual(process.exitcode, -signal.SIGKILL)
            with contextlib.closing(recap_manager.queue_connect(config)) as conn:
                pending_before = conn.execute(
                    "SELECT COUNT(*) FROM entry_queue WHERE status = 'pending'"
                ).fetchone()[0]

            result = recap_manager.flush_pending(config)
            note = (root / 'vault' / 'daily' / '2026' / '08' / '2026-08-10.md').read_text()

            self.assertEqual(pending_before, 1)
            self.assertEqual(result['remaining'], 0)
            self.assertIn('#### Crash recovery — 11:00', note)

    def test_work_items_render_across_entry_daily_and_weekly_and_resolve(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_test_config(root)
            config_path = root / 'config.json'
            config_path.write_text(json.dumps(config))
            source = root / 'vault' / 'docs' / 'real-work-items.md'
            source.parent.mkdir(parents=True)
            source.write_text(
                '### RECAP-CORE-26810-1 — Queue rollout\n\n'
                'The implementation is accepted. ^recap-core-26810-1\n'
            )
            link = '[[docs/real-work-items#^recap-core-26810-1|RECAP-CORE-26810-1]]'
            bare_id = 'RECAP-CORE-26810-2'
            script = str(Path(recap_manager.__file__).resolve())
            base_cmd = [sys.executable, script]

            subprocess.run(
                base_cmd + [
                    'append-entry', '--config', str(config_path), '--date', '2026-08-10',
                    '--time', '12:00', '--title', 'Work item links', '--solution', 'Pass links through.',
                    '--conclusion', 'All three recap layers retain them.', '--key-points', 'Never invent targets.',
                    '--work-items', f'{link},{bare_id}',
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            subprocess.run(
                base_cmd + ['refresh-daily-auto', '--config', str(config_path), '--date', '2026-08-10'],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            subprocess.run(
                base_cmd + [
                    'generate-weekly-auto', '--config', str(config_path),
                    '--mode', 'current', '--date', '2026-08-10',
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )

            daily = (root / 'vault' / 'daily' / '2026' / '08' / '2026-08-10.md').read_text()
            weekly = (root / 'vault' / 'weekly' / '2026' / '08' / '2026-08-16.md').read_text()
            target, anchor = link[2:-2].split('|', 1)[0].split('#^', 1)
            target_path = root / 'vault' / f'{target}.md'

            self.assertGreaterEqual(daily.count(link), 2)
            self.assertIn('- 相关工作项：' + link, weekly)
            self.assertIn(f'`{bare_id}`', daily)
            self.assertIn(f'`{bare_id}`', weekly)
            self.assertTrue(target_path.exists())
            self.assertIn(f'^{anchor}', target_path.read_text())

    def test_empty_work_items_keeps_legacy_bytes(self):
        class Args:
            time = '09:00'
            title = '兼容性检查'
            problem = ''
            solution = '保持原输出。'
            conclusion = '兼容完成。'
            key_points = '不增加空字段。'
            links = ''
            tags = 'compat'
            work_items = ''

        entry = recap_manager.build_entry_block(Args)
        expected_entry = (
            '#### 兼容性检查 — 09:00\n\n'
            '- **结果**: 兼容完成。\n'
            '- **处理**: 保持原输出。\n'
            '- **要点**: 不增加空字段\n'
            '- **文档**: 无\n'
            '- **标签**: #compat\n'
        )
        self.assertEqual(entry, expected_entry)

        daily = recap_manager.build_daily_summary_from_note(entry)
        expected_daily = (
            '## 今日总结\n\n### 今日重点\n'
            '1. **兼容性检查**：兼容完成。\n\n'
            '### 关键判断\n- 不增加空字段\n\n'
            '### 文档与标签\n- 文档：无\n- 标签：#compat'
        )
        self.assertEqual(daily, expected_daily)

        items = {
            'compat': {
                'title': '兼容性检查', 'dates': ['2026-08-10'], 'problems': [],
                'key_points': ['不增加空字段'], 'conclusions': ['兼容完成。'],
                'links': [], 'tags': ['compat'],
            }
        }
        weekly_body = (
            '# 周报 - 2026-08-16\n\n'
            '<!-- AI_SUMMARY_START -->\n'
            '## 本周重点事项（按复杂度 / 投入度排序）\n\n'
            '### 1. 兼容性检查\n'
            '- 涉及日期：2026-08-10\n'
            '- 关键点：不增加空字段\n'
            '- 结论/产出：兼容完成。\n'
            '- 相关文档：无\n'
            '- 标签：#compat\n\n'
            '## 本周总体结论\n'
            '- 本周主要推进了 兼容性检查\n'
            '<!-- AI_SUMMARY_END -->\n'
        )
        expected_weekly = (
            '---\n'
            'type: weekly-summary\n'
            'week_start: 2026-08-10\n'
            'week_end: 2026-08-16\n'
            f'word_count: {len(weekly_body)}\n'
            'tags: [compat]\n'
            '---\n'
            + weekly_body
        )
        weekly = recap_manager.build_weekly_report(
            dt.date(2026, 8, 10), dt.date(2026, 8, 16), items
        )
        self.assertEqual(weekly, expected_weekly)

    def test_replace_summary_preserves_other_content_and_verifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_test_config(root)
            date = dt.date(2026, 8, 10)
            path = recap_manager.daily_path(config, date)
            original = recap_manager.normalize_daily_note(
                '# 2026-08-10\n\n#### Existing entry — 08:00\n\n- **结果**: Keep me.\n',
                date,
            )
            original = recap_manager.replace_summary_block(original, '## 今日总结\n\n旧总结')
            original = recap_manager.normalize_daily_note(original, date)
            recap_manager.write_note_direct(config, path, original)
            replacement = root / 'replacement.md'
            replacement.write_text('## 今日总结\n\n### 今日重点\n- 新总结')

            class ReplaceArgs:
                obsidian_bin = None
                vault = None
                vault_path = config['vault_path']
                daily_dir = config['daily_dir']
                weekly_dir = None
                index_dir = None
                queue_db = config['queue_db']
                date = '2026-08-10'
                file = str(replacement)

            with contextlib.redirect_stdout(io.StringIO()):
                recap_manager.cmd_replace_summary(ReplaceArgs)
            updated = recap_manager.read_note_direct(config, path)
            before_body = recap_manager.split_frontmatter(original)[1]
            after_body = recap_manager.split_frontmatter(updated)[1]

            class VerifyArgs:
                obsidian_bin = '/missing/obsidian'
                vault = 'TestVault'
                vault_path = config['vault_path']
                daily_dir = config['daily_dir']
                weekly_dir = None
                index_dir = None
                queue_db = config['queue_db']
                path = 'daily/2026/08/2026-08-10.md'
                fix = False

            verify_output = io.StringIO()
            with contextlib.redirect_stdout(verify_output):
                recap_manager.cmd_verify_note(VerifyArgs)
            verification = json.loads(verify_output.getvalue())

            self.assertEqual(
                recap_manager.remove_generated_block(before_body),
                recap_manager.remove_generated_block(after_body),
            )
            self.assertIn('### 今日重点\n- 新总结', updated)
            self.assertEqual(updated.count(recap_manager.START), 1)
            self.assertEqual(updated.count(recap_manager.END), 1)
            meta, body = recap_manager.split_frontmatter(updated)
            self.assertEqual(meta['word_count'], len(body))
            self.assertTrue(verification['word_count_ok'])
            self.assertTrue(verification['summary_markers_ok'])

    def test_queue_path_rejects_vault_and_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_test_config(root)
            config['queue_db'] = str(root / 'vault' / 'queue.db')
            with self.assertRaises(ValueError):
                recap_manager.queue_db_path(config)

            config['queue_db'] = str(Path(recap_manager.__file__).resolve().parent / 'queue.db')
            with self.assertRaises(ValueError):
                recap_manager.queue_db_path(config)


if __name__ == "__main__":
    unittest.main()


class ObservationRetentionTests(unittest.TestCase):
    def test_observations_survive_queue_refresh_week_and_month(self):
        observations = [
            '对象=示例服务/实例A；指标=完成时长；值=12.50 s；统计=p95；'
            '窗口=2026-09-01 09:00–10:00 UTC；n=200；环境=testing；版本=v2；'
            '来源=平台导出 report-17；性质=实测；口径=接收到完成；限制=仅此实例。'
            '补充条件=固定负载，同一批样本，未包含失败请求，不代表整月或所有用户。',
            '对象=示例功能；表现=仍偶发卡顿；时间=2026-09-01；来源=本会话用户反馈；'
            '性质=用户报告；n=未知；尚未复现，不能推算发生率。',
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_test_config(root)
            config_path = root / 'config.json'
            config_path.write_text(json.dumps(config))
            command = [sys.executable, recap_manager.__file__, 'append-entry',
                       '--config', str(config_path), '--date', '2026-09-01',
                       '--time', '10:00', '--title', '示例观测', '--solution', '核对样本',
                       '--conclusion', '仍需扩大验证', '--key-points', '保留统计口径']
            for observation in observations:
                command.extend(['--observation', observation])
            subprocess.run(command, check=True, capture_output=True, text=True)
            path = recap_manager.daily_path(config, dt.date(2026, 9, 1))
            note = recap_manager.read_note(config, path)
            fields = recap_manager.parse_structured_fields(recap_manager.extract_sections(note)[0]['body'])
            self.assertEqual(fields['observations'].splitlines(), observations)
            refreshed = recap_manager.replace_summary_block(note, recap_manager.build_daily_summary_from_note(note))
            self.assertEqual(recap_manager.remove_generated_block(note),
                             recap_manager.remove_generated_block(refreshed))
            recap_manager.write_note_direct(config, path, refreshed)
            week = recap_manager.build_weekly_report(
                dt.date(2026, 8, 31), dt.date(2026, 9, 6),
                recap_manager.gather_week_items(config, dt.date(2026, 8, 31), dt.date(2026, 9, 6)))
            inv = recap_manager.gather_month_entries(config, 2026, 9)
            self.assertEqual(len(inv['entries']), 1)
            for text in [week, recap_manager.build_month_ledger(inv, inv['entries'], [], ''),
                         recap_manager.build_month_ledger(inv, inv['entries'], [], '', brief=True),
                         json.dumps(inv, ensure_ascii=False)]:
                for observation in observations:
                    self.assertIn(observation, text)
            # Old pending payloads without the new field still drain normally.
            payload = dict(title='旧条目', problem='', solution='处理', conclusion='结果',
                           key_points='要点', links='', tags='', time='11:00')
            recap_manager.enqueue_entry(config, dt.date(2026, 9, 1), payload)
            self.assertEqual(recap_manager.flush_pending(config)['failed'], 0)


class EntryDateResolutionTests(unittest.TestCase):
    """An entry must be dated by when the work happened, not by when someone
    typed 总结会话. A batch of recaps written days later used to land on the
    summarizing day, which silently corrupts the weekly 涉及日期 field."""

    class Args:
        date = ''
        time = ''
        cli_session = ''

    def _args(self, **overrides):
        args = EntryDateResolutionTests.Args()
        for key, value in overrides.items():
            setattr(args, key, value)
        return args

    def _claude_transcript(self, root: Path, session_id: str, records) -> None:
        project = root / '.claude' / 'projects' / '-Users-tt-code-demo'
        project.mkdir(parents=True, exist_ok=True)
        with (project / f'{session_id}.jsonl').open('w', encoding='utf-8') as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + '\n')

    def _codex_rollout(self, root: Path, session_id: str, records) -> None:
        day = root / '.codex' / 'sessions' / '2026' / '08' / '27'
        day.mkdir(parents=True, exist_ok=True)
        name = f'rollout-2026-08-27T02-56-39-{session_id}.jsonl'
        with (day / name).open('w', encoding='utf-8') as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + '\n')

    @contextlib.contextmanager
    def _home(self, root: Path):
        original_claude = recap_manager.CLAUDE_SESSION_ROOT
        original_codex = recap_manager.CODEX_SESSION_ROOT
        recap_manager.CLAUDE_SESSION_ROOT = root / '.claude' / 'projects'
        recap_manager.CODEX_SESSION_ROOT = root / '.codex' / 'sessions'
        try:
            yield
        finally:
            recap_manager.CLAUDE_SESSION_ROOT = original_claude
            recap_manager.CODEX_SESSION_ROOT = original_codex

    def test_claude_session_dates_the_entry_by_first_real_user_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._claude_transcript(root, 'sess-a', [
                # Synthetic turns carry the wrong clock and must be skipped.
                {'type': 'user', 'timestamp': '2026-08-26T18:00:00.000Z',
                 'message': {'content': '<system-reminder>ignore me</system-reminder>'}},
                {'type': 'user', 'timestamp': '2026-08-26T18:56:39.784Z',
                 'message': {'content': '根据下面的方案，执行落地，部署测试环境'}},
                # The summarize request days later must never win.
                {'type': 'user', 'timestamp': '2026-08-31T02:38:37.308Z',
                 'message': {'content': '总结会话'}},
            ])
            with self._home(root):
                date, entry_time, source = recap_manager.resolve_entry_datetime(
                    self._args(cli_session='sess-a'))

        self.assertEqual(source, 'session')
        self.assertEqual(date, dt.date(2026, 8, 27))
        self.assertEqual(entry_time, '02:56')

    def test_codex_rollout_shape_is_understood_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._codex_rollout(root, 'thread-b', [
                {'type': 'session_meta', 'timestamp': '2026-08-27T02:56:00.000Z', 'payload': {}},
                {'type': 'response_item', 'timestamp': '2026-08-26T18:56:39.000Z',
                 'payload': {'type': 'message', 'role': 'user',
                             'content': [{'type': 'input_text', 'text': '把这批改动落地'}]}},
            ])
            with self._home(root):
                date, _, source = recap_manager.resolve_entry_datetime(
                    self._args(cli_session='thread-b'))

        self.assertEqual(source, 'session')
        self.assertEqual(date, dt.date(2026, 8, 27))

    def test_explicit_date_always_beats_the_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._claude_transcript(root, 'sess-c', [
                {'type': 'user', 'timestamp': '2026-08-26T18:56:39.784Z',
                 'message': {'content': '真实用户轮'}},
            ])
            with self._home(root):
                date, entry_time, source = recap_manager.resolve_entry_datetime(
                    self._args(date='2026-08-28', time='17:07', cli_session='sess-c'))

        self.assertEqual(source, 'explicit')
        self.assertEqual(date, dt.date(2026, 8, 28))
        self.assertEqual(entry_time, '17:07')

    def test_missing_date_and_session_warns_loudly_instead_of_defaulting_silently(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self._home(Path(tmp)):
                date, _, source = recap_manager.resolve_entry_datetime(self._args())
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    recap_manager.warn_entry_date_source(source, date, '')

        self.assertEqual(source, 'today')
        self.assertEqual(date, dt.date.today())
        message = stderr.getvalue()
        self.assertIn('WARNING', message)
        # The warning has to say the entry cannot be moved afterwards; there is no
        # move/remove command, so a silent default is unrecoverable.
        self.assertIn('no command to move an entry', message)

    def test_unreadable_session_falls_back_to_today_with_the_session_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self._home(Path(tmp)):
                date, _, source = recap_manager.resolve_entry_datetime(
                    self._args(cli_session='does-not-exist'))
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    recap_manager.warn_entry_date_source(source, date, 'does-not-exist')

        self.assertEqual(source, 'today')
        self.assertIn('does-not-exist', stderr.getvalue())


class MonthlyReviewTests(unittest.TestCase):
    """Mode 4 support: the script does the counting, the reviewer does the judging."""

    def write_daily(self, root: Path, date: str, body: str) -> None:
        note = root / 'vault' / 'daily' / date[:4] / date[5:7] / f'{date}.md'
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(f'---\ndate: {date}\ntype: daily\n---\n# {date}\n\n{body}')

    def seed_month(self, root: Path) -> None:
        self.write_daily(root, '2026-01-03', (
            '#### Nova 结算恢复状态首批实现 — 10:05\n\n'
            '- **结果**: 后端幂等恢复已实现，自动化测试通过并部署测试环境；尚未真机验收。\n'
            '- **问题**: 支付中途切后台会停在处理中。\n'
            '- **处理**: 增加服务端恢复 outcome 和前端重进对账。\n'
            '- **要点**: 测试部署不能替代真实支付验收。\n'
            '- **工作项**: `NV-PAY-26103-1`\n'
            '- **标签**: #nova #支付\n\n'
            '#### Atlas 搜索索引升级 — 11:00\n\n'
            '- **结果**: Atlas 索引迁移完成。\n'
            '- **处理**: 重建索引并切流。\n'
            '- **标签**: #atlas\n\n'
            f'{recap_manager.START}\n## 今日总结\n\n#### 假条目 不该进台账\n\n- **结果**: 生成块里的内容。\n{recap_manager.END}\n'
        ))
        self.write_daily(root, '2026-01-15', (
            '#### Nova 支付中断恢复真机验收 — 18:20\n\n'
            '- **结果**: 双端各完成一次切后台恢复验收；release MR 已创建未合并。\n'
            '- **要点**: 真机 Case 通过不等于 release 已交付。\n'
            '- **工作项**: `NV-PAY-26103-1` · `NV-WEB-26115-2`\n'
        ))
        self.write_daily(root, '2026-01-29', '随手记一句，没有结构化条目。\n')

    def test_monthly_path_follows_monthly_dir_and_project(self):
        config = {**recap_manager.DEFAULTS, 'monthly_dir': 'Memory/月度目标复盘'}
        self.assertEqual(
            recap_manager.monthly_path(config, 2026, 8, 'Alpha'),
            'Memory/月度目标复盘/2026/08/2026-08_Alpha个人目标月度Review.md',
        )
        self.assertEqual(recap_manager.month_bounds(2026, 12), (dt.date(2026, 12, 1), dt.date(2026, 12, 31)))
        with self.assertRaises(ValueError):
            recap_manager.parse_month('2026/08')

    def test_inventory_counts_every_note_and_keeps_excluded_work_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_test_config(root)
            self.seed_month(root)
            inv = recap_manager.gather_month_entries(config, 2026, 1)
            self.assertEqual([n['date'] for n in inv['notes']], ['2026-01-03', '2026-01-15', '2026-01-29'])
            titles = [e['title'] for e in inv['entries']]
            self.assertEqual(len(titles), 3)
            self.assertNotIn('假条目 不该进台账', titles, 'generated 今日总结 block must not feed the ledger')
            self.assertEqual(inv['entries'][0]['time'], '10:05')

            by_prefix_tag, _ = recap_manager.scope_month_entries(inv['entries'], ['支'], [], [])
            self.assertEqual([e['title'] for e in by_prefix_tag], ['Nova 结算恢复状态首批实现'], '#支付 must match the wanted tag 支 by prefix')

            included, excluded = recap_manager.scope_month_entries(inv['entries'], ['nova'], ['NV'], [])
            self.assertEqual([e['title'] for e in included], ['Nova 结算恢复状态首批实现', 'Nova 支付中断恢复真机验收'])
            self.assertEqual([e['title'] for e in excluded], ['Atlas 搜索索引升级'])
            # the second Nova entry has no tag line; the work-item prefix alone must pull it in
            self.assertEqual(included[1]['work_items'], ['NV-PAY-26103-1', 'NV-WEB-26115-2'])

            ledger = recap_manager.build_month_ledger(inv, included, excluded, '标签 #nova；工作项前缀 NV')
            self.assertIn('日报覆盖：3 篇', ledger)
            self.assertIn('无结构化条目的日报：2026-01-29', ledger)
            self.assertIn('纳入 2 条，排除 1 条', ledger)
            self.assertIn('- 2026-01-03 · Atlas 搜索索引升级 · #atlas', ledger)
            self.assertIn('- NV: 3 处', ledger)
            self.assertIn('[[daily/2026/01/2026-01-03]]', ledger)

            brief = recap_manager.build_month_ledger(inv, included, excluded, '', brief=True)
            self.assertIn('- 结果: 后端幂等恢复已实现', brief)
            self.assertIn('- 处理:', brief)
            self.assertIn('精简版', brief)

            everything, nothing = recap_manager.scope_month_entries(inv['entries'], [], [], [])
            self.assertEqual((len(everything), nothing), (3, []))

    def test_inventory_month_command_refuses_to_write_ledger_into_vault(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_test_config(root)
            self.seed_month(root)
            config_path = root / 'config.json'
            config_path.write_text(json.dumps(config))

            class Args:
                config = str(config_path)
                obsidian_bin = vault = vault_path = daily_dir = weekly_dir = monthly_dir = index_dir = queue_db = None
                month = '2026-01'
                tags = 'nova'
                work_item_prefixes = 'NV'
                keywords = ''
                project = 'Nova'
                format = 'markdown'
                brief = False
                out = str(root / 'vault' / 'ledger.md')

            with self.assertRaises(ValueError):
                recap_manager.cmd_inventory_month(Args)

            Args.out = str(root / 'work' / 'ledger.md')
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                recap_manager.cmd_inventory_month(Args)
            summary = json.loads(buf.getvalue())
            self.assertEqual((summary['notes'], summary['entries'], summary['included'], summary['excluded']), (3, 3, 2, 1))
            self.assertEqual(summary['suggested_note_path'], 'monthly/2026/01/2026-01_Nova个人目标月度Review.md')
            self.assertTrue((root / 'work' / 'ledger.md').exists())

    def test_verify_note_checks_monthly_headings_count_and_flags_post_period_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = make_test_config(root)
            self.seed_month(root)
            note = root / 'vault' / 'monthly' / '2026' / '01' / '2026-01_Nova个人目标月度Review.md'
            note.parent.mkdir(parents=True)
            note.write_text(
                '---\ntitle: "2026-01 Nova"\ndate: 2026-02-02\ntype: monthly-goal-review\n'
                'period_start: 2026-01-01\nperiod_end: 2026-01-31\nsource_daily_notes: 9\nword_count: 1\n---\n'
                '# 2026-01 Nova\n\n## 本月目标\n\n目标。\n\n## 本月目标完成情况\n\n阶段性达成。\n\n## 解决效果\n\n效果。\n\n'
                '## 下月重点动作\n\n- 月后补充（2026-02-11 复测）：结算 120 秒。\n'
            )
            config_path = root / 'config.json'
            config_path.write_text(json.dumps(config))

            class Args:
                config = str(config_path)
                obsidian_bin = vault = vault_path = daily_dir = weekly_dir = monthly_dir = index_dir = queue_db = None
                path = 'monthly/2026/01/2026-01_Nova个人目标月度Review.md'
                fix = True

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                recap_manager.cmd_verify_note(Args)
            result = json.loads(buf.getvalue())
            self.assertFalse(result['required_headings_ok'])
            self.assertEqual(result['missing_headings'], ['## 需要协同支持的事项'])
            self.assertFalse(result['has_alignment_section'])
            self.assertTrue(result['no_summary_markers_ok'])
            self.assertEqual(result['actual_source_daily_notes'], 3)
            self.assertTrue(result['source_daily_notes_ok'], 'fix must correct the count to what is actually on disk')
            self.assertEqual(result['post_period_dates'], ['2026-02-11'])
            self.assertTrue(result['fixed'])

            meta, body = recap_manager.split_frontmatter(note.read_text())
            self.assertEqual(meta['source_daily_notes'], 3)
            self.assertEqual(meta['word_count'], len(body))
            self.assertEqual(meta['date'], '2026-02-02', 'authoring date must survive a refresh')
            self.assertEqual(meta['updated'], dt.date.today().isoformat())

    def test_work_item_prefix_sees_through_wikilinks_and_backticks(self):
        self.assertEqual(recap_manager.work_item_prefix('[[projects/plan#^proj-mod-26810-1|PROJ-MOD-26810-1]]'), 'PROJ')
        self.assertEqual(recap_manager.work_item_display('[[projects/plan#^proj-mod-26810-1|PROJ-MOD-26810-1]]'), 'PROJ-MOD-26810-1')
        self.assertEqual(recap_manager.work_item_prefix('`PLAT-DPLY-26825-1`'), 'PLAT')
        self.assertEqual(recap_manager.work_item_prefix('随便一句'), '')

    def test_block_list_frontmatter_survives_a_rewrite(self):
        text = '---\ntitle: "T"\ntype: monthly-goal-review\nword_count: 1\ntags:\n  - Alpha\n  - 月度复盘\n---\n正文\n'
        meta, body = recap_manager.split_frontmatter(text)
        self.assertEqual(meta['tags'], ['Alpha', '月度复盘'])
        rendered = recap_manager.render_note(meta, body)
        self.assertIn('tags: [Alpha, 月度复盘]', rendered)
        again, _ = recap_manager.split_frontmatter(rendered)
        self.assertEqual(again['tags'], ['Alpha', '月度复盘'])

    def test_verify_fix_settles_in_one_pass_even_with_trailing_blank_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note = root / 'Memory' / 'daily' / '2026' / '06' / '2026-06-24.md'
            note.parent.mkdir(parents=True)
            note.write_text('---\nword_count: 1\n---\n# 2026-06-24\n\n正文\n\n\n')

            class Args:
                config = None
                obsidian_bin = '/missing/obsidian'
                vault = 'TestVault'
                vault_path = str(root)
                daily_dir = weekly_dir = monthly_dir = index_dir = None
                path = 'Memory/daily/2026/06/2026-06-24.md'
                fix = True

            with contextlib.redirect_stdout(io.StringIO()):
                recap_manager.cmd_verify_note(Args)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                recap_manager.cmd_verify_note(Args)
            second = json.loads(buf.getvalue())
            self.assertFalse(second['fixed'])
            self.assertTrue(second['word_count_ok'])

    def test_monthly_base_index_exists(self):
        content = recap_manager.build_base_index_content('monthly')
        self.assertIn('type == "monthly-goal-review"', content)
        self.assertEqual(recap_manager.base_index_path({'index_dir': 'index'}, 'monthly'), 'index/Monthly Reviews.base')



class EntryLengthGuardTests(unittest.TestCase):
    """append-entry must refuse over-long fields instead of silently clipping them.

    Truncation used to happen at render time, after the entry was queued and
    written, and no command rewrites an entry in place — so a clipped 要点 stayed
    clipped forever. These tests pin the check to *before* the write.
    """

    @staticmethod
    def payload(**overrides):
        base = {
            'title': '长度守卫',
            'problem': '',
            'solution': '把校验挪到写入之前。',
            'conclusion': '条目不再被悄悄截断。',
            'key_points': '写入前拦住，比写完再补救便宜。',
            'links': '',
            'tags': '',
            'time': '09:00',
            'work_items': '',
        }
        base.update(overrides)
        return base

    def test_fitting_entry_reports_no_problem(self):
        self.assertEqual(recap_manager.check_entry_field_lengths(self.payload()), [])

    def test_over_long_field_is_reported_with_flag_and_overflow(self):
        limit = recap_manager.ENTRY_FIELD_LIMITS['solution']
        problems = recap_manager.check_entry_field_lengths(
            self.payload(solution='处' * (limit + 12))
        )

        self.assertEqual(len(problems), 1)
        self.assertIn('--solution', problems[0])
        self.assertIn(f'上限 {limit} 字', problems[0])
        self.assertIn('超出 12 字', problems[0])

    def test_third_key_point_is_reported_because_it_would_vanish(self):
        points = '；'.join(['第一条结论', '第二条结论', '第三条结论'])
        problems = recap_manager.check_entry_field_lengths(self.payload(key_points=points))

        self.assertEqual(len(problems), 1)
        self.assertIn('第三条结论', problems[0])

    def test_empty_problem_is_not_flagged(self):
        # --problem is optional; an omitted field must not look like a violation.
        self.assertEqual(recap_manager.check_entry_field_lengths(self.payload(problem='')), [])

    def test_append_entry_writes_nothing_when_a_field_is_too_long(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = make_test_config(root)
            limit = recap_manager.ENTRY_FIELD_LIMITS['conclusion']
            bin_, vault_, vpath, ddir, qdb = (
                cfg['obsidian_bin'], cfg['vault'], cfg['vault_path'], cfg['daily_dir'], cfg['queue_db'])

            class Args:
                config = None
                obsidian_bin = bin_
                vault = vault_
                vault_path = vpath
                daily_dir = ddir
                weekly_dir = None
                monthly_dir = None
                index_dir = None
                queue_db = qdb
                date = '2026-08-10'
                time = '10:00'
                cli_session = ''
                title = '超长条目'
                problem = ''
                solution = '短的。'
                conclusion = '结' * (limit + 5)
                key_points = '短的。'
                links = ''
                work_items = ''
                tags = ''
                allow_truncate = False

            with self.assertRaises(ValueError) as caught:
                with contextlib.redirect_stdout(io.StringIO()):
                    recap_manager.cmd_append_entry(Args)

            note = root / 'vault' / 'daily' / '2026' / '08' / '2026-08-10.md'
            with contextlib.closing(recap_manager.queue_connect(cfg)) as conn:
                queued = conn.execute('SELECT COUNT(*) FROM entry_queue').fetchone()[0]

            self.assertIn('--conclusion', str(caught.exception))
            self.assertIn('没有写入任何内容', str(caught.exception))
            self.assertFalse(note.exists())
            self.assertEqual(queued, 0)

    def test_allow_truncate_restores_the_old_clipping_behaviour(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = make_test_config(root)
            limit = recap_manager.ENTRY_FIELD_LIMITS['conclusion']
            bin_, vault_, vpath, ddir, qdb = (
                cfg['obsidian_bin'], cfg['vault'], cfg['vault_path'], cfg['daily_dir'], cfg['queue_db'])

            class Args:
                config = None
                obsidian_bin = bin_
                vault = vault_
                vault_path = vpath
                daily_dir = ddir
                weekly_dir = None
                monthly_dir = None
                index_dir = None
                queue_db = qdb
                date = '2026-08-10'
                time = '10:00'
                cli_session = ''
                title = '允许截断'
                problem = ''
                solution = '短的。'
                conclusion = '结' * (limit + 5)
                key_points = '短的。'
                links = ''
                work_items = ''
                tags = ''
                allow_truncate = True

            with contextlib.redirect_stdout(io.StringIO()):
                recap_manager.cmd_append_entry(Args)

            note = (root / 'vault' / 'daily' / '2026' / '08' / '2026-08-10.md').read_text()

            self.assertIn('#### 允许截断 — 10:00', note)
            self.assertIn('…', note)

    def test_parse_tags_ignores_numeric_refs_and_anchors(self):
        text = '发布流水线 #102030 与构建 #227 及 #544部署成功；锚点 [[doc#^plat-flow-1]] 和 https://x.com/a#section；真实标签 #alpha #summary-skill #线上排障'
        tags = recap_manager.parse_tags_text(text)
        self.assertEqual(tags, ['alpha', 'summary-skill', '线上排障'])

    def test_validate_vault_links_rejects_external_paths_and_urls(self):
        self.assertEqual(recap_manager.validate_vault_links('projects/AB实验平台/doc.md,[[projects/a#^id|A]]'), [])
        bad = recap_manager.validate_vault_links('/path/to/local/rules.md,https://example.com')
        self.assertEqual(len(bad), 2)

    def test_replace_summary_rejects_empty_or_missing_heading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = make_test_config(root)
            empty_file = root / 'empty.md'
            empty_file.write_text('   \n', encoding='utf-8')
            bad_file = root / 'bad.md'
            bad_file.write_text('只有正文没有标题\n', encoding='utf-8')

            for fpath in (empty_file, bad_file):
                class Args:
                    config = None
                    obsidian_bin = cfg['obsidian_bin']
                    vault = cfg['vault']
                    vault_path = cfg['vault_path']
                    daily_dir = cfg['daily_dir']
                    weekly_dir = None
                    monthly_dir = None
                    index_dir = None
                    queue_db = cfg['queue_db']
                    date = '2026-08-10'
                    file = str(fpath)

                with self.assertRaises(ValueError):
                    recap_manager.cmd_replace_summary(Args)

    def test_antigravity_transcript_timestamps_are_parsed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'transcript_full.jsonl'
            rows = [
                {'type': 'USER_INPUT', 'created_at': '2026-12-07T13:55:57Z', 'content': '<USER_REQUEST>\n帮我查正式环境\n</USER_REQUEST>'},
                {'type': 'USER_INPUT', 'created_at': '2026-12-08T04:24:41Z', 'content': '<USER_REQUEST>\n第一性原理审视\n</USER_REQUEST>'},
            ]
            p.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n', encoding='utf-8')
            stamps = recap_manager.transcript_user_turn_timestamps(p)
            self.assertEqual(stamps, ['2026-12-07T13:55:57Z', '2026-12-08T04:24:41Z'])

    def test_dual_track_daily_summary_splits_long_line_and_short_line(self):
        note = """---
date: 2026-12-09
type: daily
---
# 2026-12-09

#### AB 序贯防偷看上线 — 01:45

- **结果**: 已上线海外正式双服务。
- **处理**: 落地 OBF 序贯保护与只读池隔离。
- **要点**: 期中防偷看同时保留护栏安全优先。
- **项目进展**: [[projects/ledger#^progress-1|重点项目 · AB 实验平台]]
- **类型**: 长线主线
- **文档**: 无
- **标签**: #alpha

#### 排查单个账号异常 — 09:30

- **结果**: 已定位并回复运营。
- **处理**: 核对旧缓存键并清理。
- **要点**: 历史键须按版本号失效。
- **类型**: 短线事项
- **文档**: 无
- **标签**: #线上排障
"""
        summary = recap_manager.build_daily_summary_from_note(note)
        self.assertIn('#### 长线主线推进', summary)
        self.assertIn('#### 短线交付与线上排障', summary)
        self.assertIn('AB 序贯防偷看上线', summary)
        self.assertIn('排查单个账号异常', summary)
