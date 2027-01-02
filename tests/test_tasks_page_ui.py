"""任务页搜索与收藏补丁的离屏回归（真实 TasksPage + 真实任务 + 打桩任务集）：

- 搜索框：子串 / 全拼（kun28）/ 首字母（sj）；叠加当前 tab 过滤；清空恢复
- 收藏切换走轻量刷新：行对象复用（不重建控件树）、置顶重排、徽标同步
- Config 与收藏文件重定向到临时目录，测试互不污染
"""
import os
import sys
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import requires_ok as _requires_ok


@_requires_ok
class TasksPageUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_instances import _qapp

        cls.app = _qapp()
        cls.state_dir = TemporaryDirectory()
        cls.enterClassContext(cls.state_dir)
        from ok import og
        from ok.util.config import Config
        cls._config_folder = patch.object(Config, 'config_folder', cls.state_dir.name, create=True)
        cls._config_folder.start()
        cls._og_config = patch.object(og, 'config', {'config_folder': cls.state_dir.name})
        cls._og_config.start()
        from src.ui import favorite_patch
        from src.ui.favorite_patch import install_favorite_patch
        from src.ui.search_patch import install_search_patch
        install_favorite_patch()
        install_search_patch()
        cls._page_folder = patch.object(favorite_patch, '_page_folder', lambda _page: cls.state_dir.name)
        cls._page_folder.start()

    @classmethod
    def tearDownClass(cls):
        cls._page_folder.stop()
        cls._og_config.stop()
        cls._config_folder.stop()

    def _tasks(self):
        from src.tasks.CourtyardAffairTask import CourtyardAffairTask
        from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask
        from src.tasks.SekijiTask import SekijiTask
        from src.tasks.ShardChallengeTask import ShardChallengeTask
        from src.tasks.SoulZonesTask import SoulZonesTask

        return [task_type(SimpleNamespace(scene=None), None)
                for task_type in (ExploreRaidLoopTask, SekijiTask, CourtyardAffairTask, SoulZonesTask,
                                  ShardChallengeTask)]

    def _page(self, tasks):
        from ok.ui.qt.tasks.tasks_page import TasksPage

        with patch.object(TasksPage, 'collect_tasks', return_value=(tasks, [])):
            page = TasksPage(title='测试')
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.show()
        self._flush_rows(page)
        return page

    def _flush_rows(self, page):
        """行是分块懒构建的：显示后泵事件循环直到全部建完。"""
        import time

        deadline = time.time() + 5
        while page._pending_rows and time.time() < deadline:
            self.app.processEvents()
        self.assertEqual(page._pending_rows, [])

    def _row(self, page, task):
        return page.rows[task]

    def _visible_tasks(self, page, tasks):
        return [t for t in tasks if not self._row(page, t).isHidden()]

    def test_search_matches_substring_pinyin_and_initials(self):
        tasks = self._tasks()
        page = self._page(tasks)
        from src.ui.search_patch import search_match

        for query, expect in (('kun28', '战斗-困28突破循环'), ('shiju', '战斗-石距'),
                              ('sj', None), ('庭院', None), ('yuhun', '战斗-八岐大蛇'),
                              ('huntu', '战斗-八岐大蛇'), ('suipian', '战斗-式神碎片'),
                              ('sssp', '战斗-式神碎片')):
            with self.subTest(query=query):
                page.set_search_text(query)
                hit = self._visible_tasks(page, tasks)
                self.assertTrue(hit, f'{query} 应至少命中一个任务')
                if expect is not None:
                    self.assertIn(expect, [t.name for t in hit], f'{query} 应命中 {expect}')
                for task in hit:   # 每个显示的行都应真被搜索匹配（含描述拼音命中）
                    self.assertTrue(search_match(task, query), f'{query} 应命中 {task.name}')
        page.set_search_text('')
        self.assertEqual(self._visible_tasks(page, tasks), tasks)   # 清空恢复全部

    def test_search_scopes_to_current_tab(self):
        """搜索叠加当前 tab 过滤：收藏 tab 内搜索只会命中收藏里的任务。"""
        from src.ui.favorites_store import FAVORITE_KEY, load_favorites, toggle_favorite

        tasks = self._tasks()
        favorited, other = tasks[0], tasks[1]
        toggle_favorite(favorited)
        page = self._page(tasks)
        page.set_filter(FAVORITE_KEY)
        self.assertIn(FAVORITE_KEY, page.filter_tabs.keys())
        page.set_search_text(other.name[-2:])         # 未收藏任务的尾字（只在它自己名内命中）
        self.assertEqual(self._visible_tasks(page, tasks), [])
        page.set_search_text(favorited.name[-2:])     # 收藏任务尾字 → 在收藏 tab 内可见
        self.assertIn(favorited, self._visible_tasks(page, tasks))
        page.set_search_text('')
        page.set_filter('all')
        toggle_favorite(favorited)
        self.assertNotIn(favorited.name, load_favorites())

    def test_search_covers_group_pinyin(self):
        tasks = self._tasks()
        page = self._page(tasks)
        from src.ui.search_patch import _pinyin_keys, search_match

        group = tasks[0].group_name
        page.set_search_text('zzz无可匹配')
        self.assertEqual(self._visible_tasks(page, tasks), [])
        full, _initial = _pinyin_keys(group)
        self.assertTrue(search_match(tasks[0], full[:3]))
        page.set_search_text(full[:3])
        self.assertIn(tasks[0], self._visible_tasks(page, tasks))
        page.set_search_text('')

    def test_search_state_is_isolated_per_page_instance(self):
        """搜索词挂在页面实例上：同进程两个 TasksPage 互不串台。"""
        tasks = self._tasks()
        page1 = self._page(tasks)
        page2 = self._page(tasks)
        page1.set_search_text('shiju')
        page2.set_search_text('suipian')
        self.assertEqual([t.name for t in self._visible_tasks(page1, tasks)], ['战斗-石距'])
        self.assertEqual([t.name for t in self._visible_tasks(page2, tasks)], ['战斗-式神碎片'])
        # 重新对 page1 应用过滤不会捡到 page2 的搜索词
        page1._apply_filter()
        self.assertEqual([t.name for t in self._visible_tasks(page1, tasks)], ['战斗-石距'])

    def test_favorite_toggle_uses_lightweight_refresh_and_reuses_rows(self):
        from src.ui.favorites_store import FAVORITE_KEY, load_favorites, toggle_favorite

        tasks = self._tasks()
        task = tasks[0]
        toggle_favorite(task)                    # 预置一颗收藏：建页时收藏 tab 已存在
        page = self._page(tasks)
        self.assertIn(FAVORITE_KEY, page.filter_tabs.keys())
        before_rows = {t: self._row(page, t) for t in tasks}

        with patch.object(type(page), 'refresh_tasks') as rebuild:
            toggle_favorite(task)                # 取消收藏
            page.refresh_favorite_state()
            toggle_favorite(task)                # 重新收藏
            page.refresh_favorite_state()
            rebuild.assert_not_called()          # 轻量路径：全程不重建行
        self.assertIs(self._row(page, task), before_rows[task])   # 行对象复用
        self.assertTrue(task.name in load_favorites())
        order = [row.task for section in (page.onetime_section, page.trigger_section)
                 for row in section.rows if not row.isHidden()]
        self.assertEqual(order[0], task)         # 收藏置顶

        toggle_favorite(task)                    # 清空收藏：收藏 tab 隐藏
        page.refresh_favorite_state()
        item = page.filter_tabs.item(FAVORITE_KEY)
        self.assertTrue(item is None or not item.isVisible())

    def test_row_reuse_across_refresh(self):
        """task_list_updated 触发的全量刷新复用行对象（不再 deleteLater 全部行），
        任务集变化时只增删差异行。"""
        from src.tasks.UtilizeTask import UtilizeTask

        tasks = self._tasks()
        page = self._page(tasks)
        removed = UtilizeTask(SimpleNamespace(scene=None), None)   # 任务集之外的第 4 个任务
        before = {t: page.rows[t] for t in tasks}
        with patch.object(type(page), 'collect_tasks', return_value=(tasks, [])):
            page.refresh_tasks()
            self._flush_rows(page)
        for t in tasks:
            self.assertIs(page.rows[t], before[t])   # 同任务集刷新：行对象复用
        with patch.object(type(page), 'collect_tasks', return_value=([removed], [])):
            page.refresh_tasks()
            self._flush_rows(page)
        self.assertIn(removed, page.rows)
        self.assertNotIn(tasks[0], page.rows)        # 换任务集：只增删差异行


if __name__ == '__main__':
    unittest.main()
