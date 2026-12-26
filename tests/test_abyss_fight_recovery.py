"""从当日账本复现挑战、结算和回到地图之间的中断。"""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from unittest.mock import Mock, patch

from tests._support import OK_AVAILABLE, requires_ok
from tests.test_abyss_shadows import (BATTLE_HP, CHALLENGE_BTN, CONTINUE_CENTER, SCORE_LABEL, SETTLE_TXT,
                                      TAG, TIP, _fake_task)

if OK_AVAILABLE:
    from src.tasks.AbyssShadowsTask import AbyssShadowsTask


@requires_ok
class FightRecoveryTest(unittest.TestCase):
    key = '神龙暗域#1'
    result = [SETTLE_TXT, (0.508, 0.657, '129'), TIP]

    def task(self, folder):
        task = _fake_task()
        task._ledger_fresh = False
        task._game_day = lambda: '2030-01-01'
        task.day_state_path = lambda name: str(Path(folder) / name)
        task._ledger_save = lambda: AbyssShadowsTask._ledger_save(task)
        task._ledger_load()
        task._first_round = task._after_round = lambda: True
        task.wait_assembly = lambda: 'ready'
        task._switch_region_via_report = task._deploy_preset_and_lock = lambda *a: True
        task._card_sealed = task._monster_page_open = lambda *a: False
        task._read_hp = lambda: 90
        task._close_report_if_open = lambda: None
        task._start_challenge = lambda *a: 'settlement'
        task.texts = [TAG, CHALLENGE_BTN]
        task.on_click = lambda kind, key: task.texts.clear() if key == CONTINUE_CENTER else None
        return task

    def test_interrupted_settlement_is_applied_once_before_or_after_dismissal(self):
        for stage in ('before_read', 'before_dismiss', 'after_dismiss'):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as folder:
                task = self.task(folder)
                task._start_challenge = lambda *a: setattr(task, 'texts', self.result.copy()) or 'settlement'
                stop = Mock(side_effect=InterruptedError)
                if stage == 'before_read':
                    task._settle_click_through = stop
                elif stage == 'before_dismiss':
                    task._dismiss_continue_screens = stop
                else:
                    task._record_settlement = stop
                with self.assertRaises(InterruptedError):
                    task._fight_once('神龙暗域', task.CARDS[0], require_reward=True)

                restored = self.task(folder)
                restored.texts = task.texts.copy()
                state = 'scene' if stage == 'after_dismiss' else 'settlement'
                self.assertTrue(restored._hunt_loop((state, '神龙暗域')))
                for checkpoint in (restored, self.task(folder)):
                    record = checkpoint._ledger.monsters[self.key]
                    self.assertEqual((record['fights'], record['dmg'], record['rw']), (1, [129], True))
                    self.assertEqual(checkpoint._ledger.used('elite'), 1)
                    self.assertNotIn('pending', checkpoint._ledger.data)
                    self.assertEqual(checkpoint._pick_first_round(checkpoint.CARDS[:1], '神龙暗域', False), [])

    def test_resumed_battle_uses_saved_remaining_target_and_reward_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            task = self.task(folder)
            task.config.update({'Elite Mode': '自定义成绩', 'Elite Score': 1})
            task._ledger.fought(self.key, 'elite', 9_999, reward=True)
            task._start_challenge = Mock(side_effect=InterruptedError)
            with self.assertRaises(InterruptedError):
                task._fight_once('神龙暗域', task.CARDS[0], can_claim=False)
            restored = self.task(folder)
            restored._battle_watch = Mock(return_value=(True, 1))
            self.assertTrue(restored._hunt_loop(('battle', None)))
            restored._battle_watch.assert_called_once_with({}, self.key, target=1)
            record = self.task(folder)._ledger.monsters[self.key]
            self.assertEqual((record['dmg'], record['fights'], record['rw']), ([9_999, 1], 2, True))
            self.assertEqual(restored._ledger.used('elite'), 1)

    def test_unconfirmed_challenge_returned_to_scene_is_not_recorded(self):
        with tempfile.TemporaryDirectory() as folder:
            task = self.task(folder)
            task._start_challenge = Mock(side_effect=InterruptedError)
            with self.assertRaises(InterruptedError):
                task._fight_once('神龙暗域', task.CARDS[0], require_reward=True)
            restored = self.task(folder)
            self.assertTrue(restored._hunt_loop(('scene', '神龙暗域')))
            self.assertNotIn('pending', self.task(folder)._ledger.data)
            self.assertEqual(restored._ledger.used('elite'), 0)
            self.assertEqual(restored._ledger.monsters[self.key]['fights'], 0)

    def test_refused_or_unchanged_detail_cannot_charge_a_later_manual_fight(self):
        for reply, after_cooldown, detail in (('busy', 'busy', False), ('busy', None, False), (None, None, True)):
            with self.subTest(reply=reply, after_cooldown=after_cooldown), tempfile.TemporaryDirectory() as folder:
                task = self.task(folder)
                del task._start_challenge
                task._wait_challenge_reply = lambda *a: reply
                task._challenge_reply = lambda: after_cooldown
                task._monster_page_open = lambda: detail
                self.assertFalse(task._fight_once('神龙暗域', task.CARDS[0], require_reward=True))
                restored = self.task(folder)
                self.assertNotIn('pending', restored._ledger.data)
                restored.texts = [SETTLE_TXT, (0.508, 0.657, '251'), TIP]
                self.assertTrue(restored._hunt_loop(('settlement', None)))
                self.assertEqual(restored._ledger.monsters[self.key]['dmg'], [])
                self.assertEqual(restored._ledger.used('elite'), 0)

    def test_challenge_confirms_on_first_click_reply(self):
        """狭间挑战接入统一补点机制：点击后应答（battle/prepare 等任一状态）出现
        即确认进战斗。"""
        with tempfile.TemporaryDirectory() as folder:
            task = self.task(folder)
            del task._start_challenge
            task._check_finish = lambda: None
            task._challenge_reply = Mock(side_effect=[None, 'battle', 'battle'])
            ticks = iter(range(100, 200))
            clicks = []
            task.click_box = lambda b, **kw: clicks.append(b.name)
            with mock.patch('src.tasks.mixins.navigation.time.time',
                            side_effect=lambda: next(ticks)):
                entry = task._start_challenge(SimpleNamespace(name='挑战'), 'elite', False)
            self.assertEqual(entry, 'battle')
            self.assertEqual(clicks, ['挑战'])

    def test_challenge_reclicks_once_when_first_click_silent(self):
        """首点无响应（转场锚点未出现）：补点一次后确认，不再直接收尾退出。"""
        with tempfile.TemporaryDirectory() as folder:
            task = self.task(folder)
            del task._start_challenge
            task._check_finish = lambda: None
            task._challenge_reply = Mock(side_effect=[None, None, 'battle', 'battle'])
            ticks = iter(range(100, 300))
            clicks = []
            task.click_box = lambda b, **kw: clicks.append(b.name)
            with mock.patch('src.tasks.mixins.navigation.time.time',
                            side_effect=lambda: next(ticks)):
                entry = task._start_challenge(SimpleNamespace(name='挑战'), 'elite', False)
            self.assertEqual(entry, 'battle')
            self.assertEqual(clicks, ['挑战', '挑战'])

    def test_challenge_is_not_reclicked_once_the_button_is_gone(self):
        """首点已经开战而战斗锚点迟迟没出来：按钮已不在原位（那里是战斗页的技能区），不盲点补点。"""
        with tempfile.TemporaryDirectory() as folder:
            task = self.task(folder)
            del task._start_challenge
            task._check_finish = lambda: None
            task._ending = lambda: False
            task._wait_challenge_reply = lambda *a, **kw: None
            task._challenge_reply = Mock(return_value=None)
            task.on_click = lambda kind, key: task.texts.clear() if key == '挑战' else None
            ticks = iter(range(100, 500))
            clicks = []

            def click(hit, **_):
                clicks.append(hit.name)
                task.on_click('box', hit.name)

            task.click_box = click
            with mock.patch('src.tasks.mixins.navigation.time.time',
                            side_effect=lambda: next(ticks)):
                entry = task._start_challenge(SimpleNamespace(name='挑战'), 'elite', False)
            self.assertEqual(entry, 'failed')
            self.assertEqual(clicks, ['挑战'])

    def test_first_challenge_waits_until_the_assembly_countdown_has_run_out(self):
        """集结剩几秒先进场的那一次：「挑战」等到记下的结束时刻再加余量才点，期间一下都不点；
        只挡第一场，之后的挑战直接点；等待中停用任务照常抛出停止。"""
        from ok import TaskDisabledException

        with tempfile.TemporaryDirectory() as folder:
            task = self.task(folder)
            del task._start_challenge
            task._check_finish = lambda: None
            clock, tapped = [1000.0], []

            def click(hit, **_):
                tapped.append(clock[0])
                task.texts = [BATTLE_HP]

            task.click_box = click
            task.sleep = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
            button = SimpleNamespace(name='挑战')
            with mock.patch('src.tasks.AbyssShadowsTask.time.time', side_effect=lambda: clock[0]):
                task._assembly_ends = clock[0] + 5
                self.assertEqual(task._start_challenge(button, 'elite', False), 'battle')
                self.assertEqual(tapped, [1008.0])            # 剩 5 秒 + 3 秒余量
                task.texts = [TAG, CHALLENGE_BTN]
                self.assertEqual(task._start_challenge(button, 'elite', False), 'battle')
                self.assertEqual(tapped, [1008.0, 1008.0])    # 第二场不再等
                task._assembly_ends = clock[0] + 5
                task._enabled = False
                with self.assertRaises(TaskDisabledException):
                    task._start_challenge(button, 'elite', False)

    def test_silent_challenge_gives_up_after_grace_window(self):
        """补点后观察窗与 12 秒宽限窗全静默：按进场未响应收尾。"""
        with tempfile.TemporaryDirectory() as folder:
            task = self.task(folder)
            del task._start_challenge
            task._check_finish = lambda: None
            task._ending = lambda: False
            task._wait_challenge_reply = lambda *a, **kw: None
            task._challenge_reply = Mock(return_value=None)
            ticks = iter(range(100, 500))
            clicks = []
            task.click_box = lambda b, **kw: clicks.append(b.name)
            with mock.patch('src.tasks.mixins.navigation.time.time',
                            side_effect=lambda: next(ticks)):
                entry = task._start_challenge(SimpleNamespace(name='挑战'), 'elite', False)
            self.assertEqual(entry, 'failed')
            self.assertEqual(clicks, ['挑战', '挑战'])

    def test_unknown_transition_can_only_recover_during_the_original_fight(self):
        for delay, event_end, expected in ((10, None, [129]), (1_800, None, []),
                                           (80, 60, []), (-1, None, [])):
            with self.subTest(delay=delay, event_end=event_end), tempfile.TemporaryDirectory() as folder:
                start = 1_000_000
                task = self.task(folder)
                del task._start_challenge
                task._wait_challenge_reply = lambda *a: None
                task._deadline = start + event_end if event_end is not None else None
                task._check_finish = lambda: None
                task._ending = lambda: False
                # 时钟必须前进：click_entry_confirm 的观察窗按 time.time 判截止，
                # 常量时钟会让补点轮询死循环
                with patch('src.tasks.AbyssShadowsTask.time.time',
                           side_effect=iter(range(start, start + 600))):
                    self.assertFalse(task._fight_once('神龙暗域', task.CARDS[0], require_reward=True))
                restored = self.task(folder)
                self.assertIn('pending', restored._ledger.data)
                restored.texts = self.result.copy()
                with patch('src.tasks.AbyssShadowsTask.time.time', return_value=start + delay):
                    self.assertTrue(restored._hunt_loop(('settlement', None)))
                self.assertEqual(restored._ledger.monsters[self.key]['dmg'], expected)

    def test_expired_checkpoint_uses_its_own_result_and_never_takes_a_new_score(self):
        for damage in (129, 0, None):
            with self.subTest(damage=damage), tempfile.TemporaryDirectory() as folder:
                task = self.task(folder)
                task._ledger.rec(self.key, 'elite')
                task._ledger.data['pending'] = {'key': self.key, 'target': 1, 'claim': True,
                                                'started': 100, 'expires': 150, 'damage': damage}
                task._ledger_save()
                restored = self.task(folder)
                restored.texts = [SETTLE_TXT, (0.508, 0.657, '251'), TIP]
                self.assertTrue(restored._hunt_loop(('settlement', None)))
                rec = self.task(folder)._ledger.monsters[self.key]
                self.assertEqual((rec['fights'], rec['dmg'], rec['rw']),
                                 (1, [damage] if damage else [], bool(damage)))

    def test_new_activity_discards_old_result(self):
        with tempfile.TemporaryDirectory() as folder:
            task = self.task(folder)
            task._ledger.rec(self.key, 'elite')
            task._ledger.data['pending'] = {'key': self.key, 'target': 1, 'claim': True, 'damage': 129}
            task._ledger_save()
            task._ledger_fresh = True
            task._ledger_load()
            restored = self.task(folder)
            self.assertNotIn('pending', restored._ledger.data)
            self.assertNotIn(self.key, restored._ledger.monsters)

    def test_score_observed_before_interrupted_retreat_survives_an_unreadable_settlement(self):
        with tempfile.TemporaryDirectory() as folder:
            task = self.task(folder)
            task.config.update({'Elite Mode': '奖励挡位', 'Elite Tier': '1档'})
            task.change_auto = lambda: None
            task._start_challenge = lambda *a: setattr(task, 'texts', [SCORE_LABEL, (0.162, 0.186, '9')]) or 'battle'
            task._exit_via_topleft_confirm = Mock(side_effect=InterruptedError)
            with self.assertRaises(InterruptedError):
                task._fight_once('神龙暗域', task.CARDS[0], require_reward=True)
            restored = self.task(folder)
            restored.texts = [SETTLE_TXT, TIP]
            self.assertTrue(restored._hunt_loop(('settlement', None)))
            self.assertEqual(self.task(folder)._ledger.monsters[self.key]['dmg'], [9])

    def test_legacy_single_read_is_never_used_as_recovered_damage(self):
        for saved_damage, want in (({}, []), ({'damage': 900}, []), ({'damage': 87}, [87])):
            with self.subTest(saved_damage=saved_damage), tempfile.TemporaryDirectory() as folder:
                task = self.task(folder)
                task._ledger.rec(self.key, 'elite')
                task._ledger.data['pending'] = {'key': self.key, 'target': 100, 'claim': True,
                                                'started': 100, 'expires': 160, 'observed': 900, **saved_damage}
                task._ledger_save()
                restored = self.task(folder)
                restored.texts = [SETTLE_TXT, TIP]
                with patch('src.tasks.AbyssShadowsTask.time.time', return_value=120):
                    self.assertTrue(restored._hunt_loop(('settlement', None)))
                record = self.task(folder)._ledger.monsters[self.key]
                self.assertEqual((record['fights'], record['dmg'], record['rw']), (1, want, bool(want)))

    def test_interrupted_exit_dialog_requires_a_confirmed_score_for_its_own_target(self):
        for target, evidence, expected in ((1, {'confirmed_score': 1}, '确定'),
                                           (500, {'confirmed_score': 499}, '取消'),
                                           (500, {'observed': 800}, '取消'),
                                           (None, {'confirmed_score': 1000}, '取消')):
            with self.subTest(target=target, evidence=evidence), tempfile.TemporaryDirectory() as folder:
                task = self.task(folder)
                task._ledger.rec(self.key, 'elite')
                task._ledger.data['pending'] = {'key': self.key, 'target': target, 'claim': True,
                                                'started': 100, 'expires': 160, **evidence}
                task._ledger_save()
                restored = self.task(folder)
                restored.texts = [(0.5, 0.40, '确认退出战斗吗？'), (0.41, 0.61, '取消'), (0.58, 0.61, '确定')]
                restored._battle_watch = Mock(return_value=(True, 71))
                restored.apply_battle_controls = Mock(return_value=True)
                with patch('src.tasks.AbyssShadowsTask.time.time', return_value=120):
                    self.assertTrue(restored._hunt_loop(('battle', None)))
                self.assertEqual([key for kind, key in restored.clicks if kind == 'box'], [expected])
                restored._battle_watch.assert_called_once_with({}, self.key, target=None if expected == '确定' else target)
                if expected == '取消':
                    restored.apply_battle_controls.assert_called_once_with(first_battle=True)
                else:
                    restored.apply_battle_controls.assert_not_called()

    def test_interrupted_unreadable_settlement_prefers_actual_damage_on_replay(self):
        for state, final, want in (('settlement', 129, [129]), ('settlement', 0, []), ('scene', None, [7])):
            with self.subTest(state=state, final=final), tempfile.TemporaryDirectory() as folder:
                task = self.task(folder)
                task._ledger.rec(self.key, 'elite')
                task._ledger.data['pending'] = {'key': self.key, 'claim': True, 'target': None,
                                                'started': 100, 'expires': 160}
                task.texts = [SETTLE_TXT, TIP]
                task._dismiss_continue_screens = Mock(side_effect=InterruptedError)
                with self.assertRaises(InterruptedError):
                    task._settle_click_through(7)
                restored = self.task(folder)
                if final is not None:
                    restored.texts = [SETTLE_TXT, (0.508, 0.657, str(final)), TIP]
                with patch('src.tasks.AbyssShadowsTask.time.time', return_value=120):
                    self.assertTrue(restored._hunt_loop((state, '神龙暗域')))
                record = self.task(folder)._ledger.monsters[self.key]
                self.assertEqual((record['fights'], record['dmg'], record['rw']), (1, want, bool(want)))

    def test_single_outliers_cannot_trigger_retreat_or_credit_unconfirmed_damage(self):
        for mode, tap, previous in (('摸一下', False, 0), ('奖励挡位', False, 0),
                                    ('自定义成绩', False, 0), ('自定义成绩', True, 0),
                                    ('自定义成绩', False, 9999)):
            with self.subTest(mode=mode, tap=tap, previous=previous):
                task = _fake_task()
                task.config.update({'Elite Mode': mode, 'Elite Score': 1, 'Elite Tier': '2档'})
                if previous:
                    task._ledger.fought(self.key, 'elite', previous, reward=True)
                target = task._fight_target('elite', self.key, tap=tap)
                scores = [target + 300, target + 301, None, target, target - 1, target, target, target + 1_000_000]
                task._read_score = Mock(side_effect=scores)
                task._ledger.data['pending'] = {'key': self.key, 'claim': True, 'target': target}
                task._exit_via_topleft_confirm = Mock(side_effect=lambda: task.texts.extend([SETTLE_TXT, TIP]) or True)
                task.on_click = lambda kind, key: task.texts.clear() if key == CONTINUE_CENTER else None
                self.assertEqual(task._battle_watch(task.CARDS[0], self.key, target=target), (True, target))
                self.assertEqual(task._read_score.call_count, len(scores))
                task._exit_via_topleft_confirm.assert_called_once()
                self.assertEqual(task._ledger.data['pending']['confirmed_score'], target)

    def test_natural_settlement_under_target_uses_confirmed_lower_bound(self):
        for target in (None, 800):
            for scores, lower_bound in (([700], None), ([700, None, 700], None), ([700, 600], None),
                                        ([7, 700], None), ([7, 700, 701], 7),
                                        ([7, 7, 19, 19, 20], 7 if target is None else 19)):
                with self.subTest(target=target, scores=scores):
                    task = _fake_task()
                    task._read_score = Mock(side_effect=scores)
                    task._exit_via_topleft_confirm = Mock()
                    task._ledger.data['pending'] = {'key': self.key, 'claim': True, 'target': target}
                    ticks = 0
                    def next_frame(_):
                        nonlocal ticks
                        ticks += 1
                        if ticks == len(scores):
                            task.texts = [SETTLE_TXT, TIP]
                    task.sleep = next_frame
                    task.on_click = lambda kind, key: task.texts.clear() if key == CONTINUE_CENTER else None
                    self.assertEqual(task._battle_watch(task.CARDS[0], self.key, target=target), (True, lower_bound))
                    expected_reads = 3 if target is None and lower_bound else len(scores)
                    self.assertEqual(task._read_score.call_count, expected_reads)
                    task._exit_via_topleft_confirm.assert_not_called()
                    self.assertIsNone(task._ledger.data['pending']['damage'])
                    self.assertEqual(task._ledger.data['pending'].get('confirmed_score'), lower_bound)

    def test_settlement_is_left_open_if_its_checkpoint_cannot_be_written(self):
        with tempfile.TemporaryDirectory() as folder:
            task = self.task(folder)
            task._start_challenge = Mock(side_effect=InterruptedError)
            with self.assertRaises(InterruptedError):
                task._fight_once('神龙暗域', task.CARDS[0], require_reward=True)
            restored = self.task(folder)
            restored.texts = self.result.copy()
            restored.save_day_state = Mock(side_effect=OSError('disk full'))
            self.assertFalse(restored._hunt_loop(('settlement', None)))
            self.assertEqual(restored.texts, self.result)
            self.assertNotIn(('nav', 'back_home'), restored.clicks)
            recovered = self.task(folder)
            recovered.texts = restored.texts.copy()
            self.assertTrue(recovered._hunt_loop(('settlement', None)))
            self.assertEqual(self.task(folder)._ledger.monsters[self.key]['dmg'], [129])

    def test_zero_used_slots_restore_all_cards_of_only_that_type(self):
        task = _fake_task()
        for key, card_type in ((self.key, 'elite'), ('神龙暗域#6', 'boss')):
            task._ledger.fought(key, card_type, 1, reward=True)
            task._fought_run.add(key)
        task._note_reward_left('elite', (4, 6))
        task._note_reward_left('elite', (6, 6))
        self.assertEqual(task._fought_run, {'神龙暗域#6'})
        self.assertEqual(task._pick_first_round(task.CARDS[:1], '神龙暗域', False), task.CARDS[:1])

    def test_only_confirmed_retreat_counts_and_each_retry_checks_for_settlement(self):
        for confirmed in (True, False):
            with self.subTest(confirmed=confirmed):
                task = _fake_task()
                task.texts = [SCORE_LABEL, (0.162, 0.186, '1')]
                task._bump = Mock()
                task._read_score = Mock(return_value=1)
                attempts = []
                def try_exit():
                    attempts.append(1)
                    if len(attempts) == 3:
                        task.texts = self.result.copy()
                        return confirmed
                    return False
                task._exit_via_topleft_confirm = try_exit
                task.on_click = lambda kind, key: task.texts.clear() if key == CONTINUE_CENTER else None
                self.assertEqual(task._battle_watch(task.CARDS[0], self.key, target=1), (True, 129))
                self.assertEqual(len(attempts), 3)
                self.assertEqual(task._read_score.call_count, 9)
                if confirmed:
                    task._bump.assert_called_once_with('retreat')
                else:
                    task._bump.assert_not_called()
