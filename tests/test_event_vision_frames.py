"""用真实截图验证日常、突破和悬赏任务的识别条件。"""

from unittest.mock import Mock, patch

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest, requires_local_frames

if OK_AVAILABLE:
    from src.feature_boxes import BOX
    from src.tasks.CourtyardAffairTask import CourtyardAffairTask
    from src.tasks.DailyTask import DailyTask
    from src.tasks.DelegationTask import DelegationTask
    from src.tasks.MailTask import MailTask
    from src.tasks.OrchidsTask import OrchidsTask
    from src.tasks.RealmRaidTask import RealmRaidTask
    from src.tasks.SecretTask import SecretTask
    from src.tasks.SoulZonesTask import SoulZonesTask
    from src.tasks.UtilizeTask import UtilizeTask
    from src.tasks.WantedQuestsTask import WantedQuestsTask


class _StepClock:
    """脚本时钟：每次 time() 返回当前值并 +step，替代真实确认窗等待。"""

    def __init__(self, step=0.2, start=1000.0):
        self.now = start
        self.step = step

    def time(self):
        t = self.now
        self.now += self.step
        return t


class EventVisionFrameTest(VisionFrameTest):

    def test_raid_waits_for_stable_drum_or_direct_entry(self):
        cases = [
            (('313', '314', '314', '313', '314', '314', '314', '211'), 'battle', [2, 5]),
            (('127', '313', '211'), 'battle', []),
            (('129c', '129c'), 'not_started', []),
            (('129c', '313', '211'), 'battle', []),
            (('313', '314', '195'), 'settled', []),
            (('313', '313', '313'), None, []),
        ]
        for frames, expected, click_frames in cases:
            with self.subTest(frames=frames):
                task = self.task(RealmRaidTask)
                clicks = []

                def poll(condition, **_):
                    for index, frame in enumerate(frames):
                        self.set_frame(frame)
                        self.executor.frame = self.executor.frame.copy()
                        task.click_box = lambda _button, **_kw: clicks.append(index)
                        if state := condition():
                            return state
                    return None

                task.wait_until = poll
                task.Lock_team = Mock(return_value=True)
                task._prepare_personal_lineup()
                self.assertEqual(task._wait_raid_entry(), expected)
                self.assertEqual(clicks, click_frames)
                task._prepare_personal_lineup()
                self.assertEqual(task.Lock_team.call_count, 2 if click_frames else 1)

    def test_raid_skips_lineup_on_zero_tickets_and_completed_guild(self):
        task = self.task(RealmRaidTask)
        task.config.update({'Preset Enable': True, 'Team Name': '突破', 'Tickets': 0})
        self.replay_wait_ocr(task)
        task.click_relative = Mock()
        task._apply_raid_team = Mock(side_effect=AssertionError('空盘不应换队'))
        task.Lock_team = task._ryou_lock_state = Mock(side_effect=AssertionError('空盘不应检查阵容锁'))
        for number in ('126', '128'):
            self.set_frame(number)
            self.assertEqual(task._personal_tickets(), 0)
            self.assertFalse(task.realmraid_battle())

        task.handle_coop_invite = task.remember_frame = task.snapshot = Mock()
        task._ryou_failed_today = lambda: set()
        task.wait_feature = lambda name, box, threshold, **_: task.find_one(name, box=box, threshold=threshold)
        for number in ('42', '127'):
            self.set_frame(number)
            self.assertEqual(task._ryou_attempts(), 6)
            self.assertTrue(task.ryoutoppa_battle())
            self.assertTrue(task.ryou_certainly_done)
            # 即使破标模板漏检，也能从同一原图的寮突破总进度确认全破。
            with patch.object(task, 'find_feature', return_value=[]):
                self.assertTrue(task.ryoutoppa_battle())
                self.assertTrue(task.ryou_certainly_done)

    def test_raid_retreat_reads_prompt_and_button_on_one_frame(self):
        for first, replacement, should_exit in (('61', None, True), ('43', None, False), ('61', '43', False)):
            with self.subTest(first=first, replacement=replacement):
                self.set_frame(first)
                task = self.task(RealmRaidTask)
                task._raid_page_visible = lambda: True
                task.click_relative = Mock()
                task._raid_cap_hit = lambda _: False
                task._wait_raid_entry = lambda: 'battle'
                task.Lock_team = Mock(return_value=True)
                task.wait_click_feature = Mock(return_value=True)
                task.wait_until = lambda condition, **_: condition()
                task.executor.sleep = lambda *_: None  # 补点轮询不进真实等待
                confirmed = {'done': False}
                task.click_box = Mock(side_effect=lambda box=None, **kw:
                                      confirmed.__setitem__('done', True)
                                      if getattr(box, 'name', '') == '确定' else None)
                read = task.ocr

                def ocr(**kwargs):
                    hits = read(**kwargs)
                    if replacement and kwargs.get('match') is task.BATTLE_EXIT_PROMPT_RE:
                        self.set_frame(replacement)
                    if confirmed['done']:
                        # 点中确定后弹窗消失（真实行为）：退出确认的消失类信号依赖此建模
                        hits = [h for h in hits if h.name != '确定']
                    return hits

                task.ocr = ocr
                self.assertEqual(task._raid_retreat_once(0.6, 0.7), should_exit)
                self.assertEqual(bool(task.click_box.call_count), should_exit)
                self.assertEqual(task.wait_click_feature.call_args.args[0],
                                 'Battle_Failure' if should_exit else 'Battle_Back')
                if should_exit:
                    self.assertEqual(task.click_box.call_args.args[0].name, '确定')

    def test_raid_tickets_levels_attempts_and_settlement(self):
        task = self.task(RealmRaidTask)
        self.assert_template(task, '48', 'Exploration_RealmRaid', BOX['bottom'])
        for number, tickets in [('41', 4), ('41b', 4), ('126', 0), ('128', 0),
                                ('129a', 0), ('129b', 0), ('129c', 0)]:
            self.assert_ocr(task, number, rf'^{tickets}/30$', (0.89, 0.02, 0.95, 0.10), threshold=0.8)
            self.assertEqual(task._board_level_majority(), 58)
            self.assertIsNone(task._ryou_attempts())
        for number in ('127', '42'):
            self.set_frame(number)
            self.assertEqual(task._ryou_attempts(), 6)
        for number in ('194', '195'):
            self.assert_ocr(task, number, task.CONTINUE_TIP_RE.pattern, task.CONTINUE_TIP_BOX)

    def test_guild_lock_templates_on_guild_and_personal_boards(self):
        task = self.task(RealmRaidTask)
        task.wait_until = lambda scan, **_: scan()
        for number, expected in [('42', 'locked'), ('127', 'locked'), ('41', None), ('41b', None)]:
            with self.subTest(number=number):
                self.set_frame(number)
                self.assertEqual(task._ryou_lock_state(wait_for_lock=True)[0], expected)

    def test_secret_entry_and_layer_status(self):
        task = self.task(SecretTask)
        self.assert_template(task, '48', 'Exploration_Secret', BOX['bottom'])
        self.assert_ocr(task, '34', '秘闻|副本', (0, 0, 0.25, 0.12))
        self.assert_ocr(task, '34', '进入', (0.87, 0.82, 0.98, 0.95))
        self.assert_template(task, '34e', 'Secret_Lock', task._LOCK_BOX, threshold=0.8)
        for number in ('34', '34b', '34c', '34d', '34e', '49', '216', '217'):
            self.assert_ocr(task, number, task._LAYER_STATUS_RE.pattern, task._LAYER_STATUS_BOX,
                            expected=number == '34e')
        self.assert_ocr(task, '34e', '未通关', task._LAYER_STATUS_BOX, expected=False)

    def test_secret_settlements_return_to_layer_table(self):
        for number, hide_banner, expected in (('315', False, 1), ('65', False, 2), ('65', True, 2)):
            with self.subTest(frame=number, hide_banner=hide_banner):
                task = self.task(SecretTask)
                self.set_frame(number)
                if hide_banner:
                    frame = self.executor.frame.copy()
                    box = task.B('Battle_Failure')
                    frame[box.y:box.y + box.height, box.x:box.x + box.width] = 0
                    self.executor.frame = frame
                if hide_banner or number == '315':
                    self.assertIsNone(task._settlement_page())
                self.assertEqual(task.secret_battle_entry_state(), 'settled')
                now = 0

                def poll(condition, **_):
                    nonlocal now
                    for _ in range(6):
                        now += 1
                        self.executor.frame = self.executor.frame.copy()
                        if result := condition():
                            return result
                    return None

                def dismiss(target, **_):
                    if hide_banner:
                        self.assertEqual(target, task.CONTINUE_TAP_RECT)
                    elif number == '315':
                        self.assertEqual(target, task._SECRET_RANK_TAP_RECT)
                    else:
                        self.assertEqual(target.name, 'Battle_Failure')
                    self.set_frame('319')

                task.wait_until = poll
                task.click_rect_random = Mock(side_effect=dismiss)
                with patch('src.tasks.mixins.battle_settlement.time.monotonic', side_effect=lambda: now):
                    self.assertEqual(task.Find_finish(task.BattleTime, secret=True), expected)
                task.click_rect_random.assert_called_once()
                self.assertIsNone(task.secret_battle_entry_state())

    @requires_local_frames('345', '340', '55', '147', '189', '333')
    def test_soul_drop_page_is_recognized_and_closed(self):
        """御魂掉落展示页只有「点击屏幕继续」和宝箱，没有式神等级行，走不进经验页判据：
        靠同一区域的宝箱底边认成奖励页并点掉。石距组队胜利页照旧走胜利横幅；房间、悬赏、
        大厅、准备页这些没有结算的页面不会被当成奖励页。"""
        task = self.task(SoulZonesTask)
        self.set_frame('345')
        page = task._settlement_page(read_tip=True, read_time=True)
        self.assertEqual(page[0], 'reward')
        clicked = []

        def tap(target, **_):
            clicked.append((round((target.x + target.width / 2) / 1920, 3),
                            round((target.y + target.height / 2) / 1080, 3)))
            self.set_frame('55')                       # 点掉后回到协战房间

        task.click_rect_random = tap
        task.wait_until = lambda condition, **_: condition() or 'closed'
        self.assertEqual(task.Find_finish(5), 1)
        self.assertEqual(clicked, [(0.495, 0.85)])
        self.set_frame('340')
        self.assertEqual(task._settlement_page()[0], 'Battle_Success')
        for number in ('55', '147', '189', '333'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertIsNone(task._settlement_page(read_tip=True, read_time=True))

    @requires_local_frames('345', '340', '76', '55')
    def test_continue_tip_after_a_fought_battle_is_a_settlement_page_whatever_it_looks_like(self):
        """奖励展示页中央的样式会随皮肤和活动换，展示物模板认不出时靠上下文兜底：这场读过
        战斗中的操作按钮之后出现的「点击屏幕继续」就是结算提示；点掉一层结算页之后再出现的
        是下一层。照样点掉，不看等级行也不看样式。没打过就出现的同名提示不认（别处也可能有）。"""
        task = self.task(SoulZonesTask)
        real_find_feature = task.find_feature

        def find_feature(feature_name, **kw):          # 展示物换了样式：达摩和宝箱模板都不中
            names = [feature_name] if isinstance(feature_name, str) else list(feature_name)
            if any('Battle_Finish' in name for name in names):
                return []
            return real_find_feature(feature_name, **kw)

        task.find_feature = find_feature
        task.snapshot = Mock()
        taps = []

        def tap(target, **_):
            taps.append(getattr(target, 'name', target))
            if len(taps) >= 2:
                stage[0] = 'closed'

        task.click_rect_random = tap
        # 回放脚本：等结算时依次出现的画面 → 点掉一层后出现的画面 → 两层都点完后的画面
        script = {'waiting': [], 'following': [], 'closed': ['55']}
        stage = ['waiting']

        def poll(condition, **_):
            numbers = script[stage[0]]
            if stage[0] == 'waiting':
                stage[0] = 'following'
            for number in numbers:
                self.set_frame(number)
                if hit := condition():
                    return hit
            return None

        task.wait_until = poll

        def run(waiting, following, limit):
            stage[:] = ['waiting']
            script.update(waiting=waiting, following=following)
            taps.clear()
            task.snapshot.reset_mock()
            return task.Find_finish(limit), list(taps)

        # 两层：胜利横幅点掉后才是掉落展示页，展示物模板都不中，接续按提示文字点掉
        self.assertEqual(run(['76', '340'], ['345'] * 6, 5), (1, ['Battle_Success', '点击屏幕继续']))
        # 没有横幅：战斗里直接切到掉落展示页，读过战斗按钮后按提示文字点掉
        self.assertEqual(run(['76'] + ['345'] * 3, ['55'], 5), (1, [task.CONTINUE_TAP_RECT]))
        # 没读过战斗按钮就出现「点击屏幕继续」：不凭提示文字认，等到超时
        self.assertEqual(run(['345'] * 4, ['55'], 0.5), (3, []))
        task.snapshot.assert_called_once()

    def test_wanted_rows_pagination_and_challenge_button(self):
        task = self.task(WantedQuestsTask)
        self.assert_template(task, '79', ['Wanted', 'Wanted2'], (0.15, 0.17, 0.27, 0.6))
        self.assert_ocr(task, '80', '悬赏|悬賞', (0.43, 0.05, 0.57, 0.14))
        for number in ('147', '148'):
            self.assert_template(task, number, 'Wanted_Page_Next', (0.88, 0.44, 0.99, 0.62),
                                 expected=number == '147')
            slot = task.CARD_ROWS[4]
            match = task.find_one('Wanted_Sealed', threshold=0.62,
                                  box=task.box_of_screen(slot[0], 0.28, slot[2], 0.73),
                                  mask_function=task._sealed_stamp_mask)
            self.assertEqual(bool(match), number == '147')
        for number, values in [('81', [('式神碎片', 14), ('探索', 9), ('妖气', 8)]),
                               ('214', [('秘闻', 2), ('秘闻', 1)]), ('215', [('秘闻', 4)])]:
            self.set_frame(number)
            rows, conclusive, locked = task._parse_clue_rows()
            self.assertTrue(conclusive)
            self.assertFalse(locked)
            self.assertEqual([(row['type'], row['qty']) for row in rows if row['recommended']], values)
        for number in ('216', '217'):
            self.assert_ocr(task, number, '^挑战$', task._SECRET_CHALLENGE_BOX)
            self.assert_ocr(task, number, r'[xX×]\s*3', (0.852, 0.848, 0.898, 0.902))

    def test_uninvited_coop_card_opens_its_own_shard_route(self):
        from ok import TaskDisabledException

        task = self.task(WantedQuestsTask)
        self.replay_wait_ocr(task)
        task._swipe = Mock()                                   # 进列表先左拖确认首页：拖不动
        task.wait_until = lambda condition, **_: condition()
        self.set_frame('297')
        labels = {b.name: b for b in task.ocr(box=task.box_of_screen(0.07, 0.54, 0.285, 0.74))}
        self.assertTrue({'邀请好友', '自己击败河童', '0/12', '好友击败鲤鱼精', '0/8'} <= labels.keys())
        invite_button = labels['邀请好友']

        def open_detail(rect, **_):
            self.assertLess(rect[3] * self.executor.method.height, invite_button.y)
            self.assertTrue(0.09 < rect[0] < rect[2] < 0.29)
            self.set_frame('298')

        def stop_at_destination(box, **_):
            self.assertEqual(box.name, '前往')
            self.assertAlmostEqual((box.y + box.height / 2) / self.executor.method.height, 0.417, delta=0.02)
            raise TaskDisabledException()

        task.click_rect_random = Mock(side_effect=open_detail)
        task.click_box = Mock(side_effect=stop_at_destination)
        with self.assertRaises(TaskDisabledException):
            task.wanted_battle()
        task.click_rect_random.assert_called_once()
        task.click_box.assert_called_once()
        self.assertEqual(task._wanted_remaining(), 12)
        rows, _, _ = task._parse_clue_rows()
        self.assertEqual((rows[0]['type'], rows[0]['name'], rows[0]['qty']), ('式神碎片', '第七章(数量:14)', 14))

    def test_wanted_last_page_and_reentry(self):
        """翻页靠横拖列表：从右往左拖到下一屏，末屏再拖没反应即到头；重开列表后先左拖
        回首页再拖回正在处理的那一屏。箭头只在、拖不动时按失败处理。"""
        task = self.task(WantedQuestsTask)
        task.wait_until = lambda condition, **_: condition()
        self.set_frame('147')

        def swipe(x1, y1, x2, y2, duration):
            self.assertAlmostEqual(y1, .45, delta=.01)
            self.assertAlmostEqual(y2, .45, delta=.01)
            right = x1 > x2                                   # 从右往左拖=看后面的卡
            self.assertAlmostEqual(x1, .80 if right else .18, delta=.01)
            self.assertAlmostEqual(x2, .18 if right else .80, delta=.01)
            self.set_frame('148' if right else '147')

        task._swipe = Mock(side_effect=swipe)
        self.assertEqual(task._turn_list_page(right=True), 4)      # 末屏只补进第 4 张
        self.assertIsNone(task._turn_list_page(right=True))        # 再拖没反应：到头
        task._wanted_page_index = 1
        task.Back_Home = Mock(return_value=True)
        for reopened, swipes in (('147', 2), ('148', 3)):
            with self.subTest(reopened=reopened):
                task._swipe.reset_mock()
                task.wanted_page = lambda: self.set_frame(reopened) or True
                self.assertTrue(task._back_to_wanted())
                # 已在首页也要左拖一次确认（不单凭箭头判断），再右拖回第 2 屏；
                # 重开落在第 2 屏时多一次左拖
                self.assertEqual(task._swipe.call_count, swipes)
                self.assertIsNone(task._turn_list_page(right=True))
        self.set_frame('147')
        task._swipe = Mock()                                       # 箭头还在，拖了却没反应
        task._list_swipe_ok = False                                 # 本次运行还从没拖动成功过：手势可疑
        self.assertIs(task._turn_list_page(right=True), False)
        self.assertEqual(task._swipe.call_count, 2)                 # 多试一次才认失败
        task._list_swipe_ok = True                                  # 拖动成功过：拖不动按到头处理
        self.assertIsNone(task._turn_list_page(right=True))
        task.log_warning.assert_called()

    def test_wanted_list_grid_shift_follows_the_cards(self):
        """按卡片边框的竖向边缘量网格偏移：首屏 0、末屏天然偏右约 8 像素；整帧平移多少
        就量出多少，卡位几何跟着平移。"""
        import numpy as np

        task = self.task(WantedQuestsTask)
        for number, expected in (('147', 0), ('148', 8), ('80', 0), ('297', 0), ('146', 0), ('87', 0)):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertAlmostEqual(task._list_grid_shift(self.executor.frame) * 1920, expected, delta=2)
        self.assertEqual(task._card_row(2), task.CARD_ROWS[2])
        self.set_frame('147')
        base = self.executor.frame.copy()
        for dx in (-120, -60, 25, 95, 180):
            with self.subTest(dx=dx):
                self.set_image(np.roll(base, dx, axis=1))
                shift = task._list_grid_shift(self.executor.frame)
                self.assertAlmostEqual(shift * 1920, dx, delta=2)
                task._list_shift = shift
                self.assertAlmostEqual(task._card_row(3)[0], task.CARD_ROWS[3][0] + dx / 1920)
        # 拖完停在网格外的落位：首拍不收（网格没对上、也还没看到停稳），要等卡面确认不再
        # 变化才认（见下一个用例）；等满超时仍没停稳时，卡面已离开原样就按当前帧处理
        self.set_image(base)
        before = task._list_cards(self.executor.frame)
        self.set_frame('148')
        self.set_image(np.roll(self.executor.frame, 120, axis=1))
        polls = []

        def never_settles(condition, **_):
            polls.append(condition())
            return None

        task.wait_until = never_settles
        hit = task._settled_cards(before)
        self.assertIsNone(polls[0])
        self.assertAlmostEqual(hit[0] * 1920, 128, delta=3)       # 120 + 末屏自带的 8

    def test_wanted_list_cards_hold_their_shape_at_either_end_of_the_grid_travel(self):
        """列表拖着还没停稳时，网格会经过半格的尽头：边上的卡位有几列落在画面外。缩略图
        按画面边界裁、缺的列用边缘像素补齐，四个卡位照样是同样大小的缩略图，尽头处
        每个卡位看到的仍是原来那张卡。"""
        import numpy as np

        task = self.task(WantedQuestsTask)
        for number in ('80', '146', '297', '85'):
            with self.subTest(frame=number):
                self.set_frame(number)
                base = self.executor.frame.copy()
                resting = task._list_cards(base)
                for dx in (-201, -199, 199, 201):
                    with self.subTest(dx=dx):
                        self.set_image(np.roll(base, dx, axis=1))
                        shift = task._list_grid_shift(self.executor.frame)
                        self.assertAlmostEqual(shift * 1920, dx, delta=2)
                        moved = task._list_cards(self.executor.frame, shift)
                        self.assertEqual([card.shape for card in moved], [(90, 80)] * 4)
                        for rest, now in zip(resting, moved, strict=True):
                            self.assertTrue(task._same_card(rest, now))

    def test_wanted_turn_survives_a_frame_caught_mid_scroll_at_the_edge_of_the_grid(self):
        """拖完列表的第一拍常还在回弹动画里，网格可能正停在半格的尽头（边上的卡位有几列
        落在画面外）：这一拍只记下卡面（网格没对上、也还没停稳，不收），下一拍吸附回卡位
        照常翻页，不能因为裁到画面外的列让整个任务抛错。"""
        import numpy as np

        task = self.task(WantedQuestsTask)
        self.set_frame('148')
        landing = self.executor.frame.copy()
        self.set_frame('147')                                     # 末屏自带的偏移 +8：横移 -209 后落在尽头 -201
        task._swipe = Mock(side_effect=lambda *a, **k: self.set_image(np.roll(landing, -209, axis=1)))
        polls = []

        def settle_on_second_poll(condition, **_):
            polls.append(condition())
            self.set_image(landing)
            return condition()

        task.wait_until = settle_on_second_poll
        self.assertEqual(task._turn_list_page(right=True), 4)
        self.assertEqual(polls, [None])
        self.assertAlmostEqual(task._list_shift * 1920, 8, delta=3)

    def test_wanted_turn_accepts_an_unsnapped_landing_at_its_measured_offset(self):
        """列表拖完没吸附回卡位（停在网格外）：等卡面不再变化后按实测偏移处理，
        重叠的卡照样认得出，之后的卡位几何跟着偏移。"""
        import numpy as np

        task = self.task(WantedQuestsTask)
        self.set_frame('148')
        landing = np.roll(self.executor.frame, 120, axis=1)     # 第 2 屏停在偏右 120 像素处
        self.set_frame('147')
        task._swipe = Mock(side_effect=lambda *a, **k: self.set_image(landing))

        def two_polls(condition, **_):                            # 第一拍记下卡面，第二拍确认不再变化
            condition()
            return condition()

        task.wait_until = two_polls
        self.assertEqual(task._turn_list_page(right=True), 4)
        self.assertAlmostEqual(task._list_shift * 1920, 128, delta=3)   # 120 + 末屏自带的 8
        self.assertAlmostEqual(task._card_row(4)[0], task.CARD_ROWS[4][0] + 128 / 1920, delta=.002)

    def test_wanted_claim_requires_reward_to_close(self):
        task = self.task(WantedQuestsTask)
        self.replay_wait_ocr(task)
        task.snapshot = Mock()
        for closes in (False, True):
            with self.subTest(closes=closes):
                self.set_frame('85')
                task.click_box = Mock(side_effect=lambda *a, **kw: self.set_frame('86'))
                task.click_rect_random = Mock(side_effect=lambda *a, **kw: self.set_frame('87') if closes else None)
                self.assertEqual(task._claim_ready(), closes)
                task.click_box.assert_called_once()

    def test_invite_friends_panel_is_not_an_incoming_request(self):
        task = self.task(WantedQuestsTask)
        self.replay_wait_ocr(task)
        task.wait_click_ocr = Mock()
        for frame in ('297', '298', '299'):
            self.set_frame(frame)
            self.assertFalse(task.handle_coop_invite())
        self.assert_ocr(task, '299', '^邀请$', (0.36, 0.72, 0.54, 0.85))
        task.wait_click_ocr.assert_not_called()

    def test_completed_personal_shard_target_returns_to_list(self):
        from ok import TaskDisabledException

        task = self.task(WantedQuestsTask)
        self.replay_wait_ocr(task)
        task._swipe = Mock()                                   # 进列表先左拖确认首页：拖不动
        task.wait_until = lambda condition, **_: condition()
        self.set_frame('297')
        task.click_rect_random = Mock(side_effect=lambda *_: self.set_frame('298'))
        task._wanted_remaining = Mock(return_value=0)
        task._close_detail_or_back = Mock(side_effect=TaskDisabledException())
        task.click_box = Mock()
        with self.assertRaises(TaskDisabledException):
            task.wanted_battle()
        task._close_detail_or_back.assert_called_once()
        task.click_box.assert_not_called()

    def test_daily_gift_affairs_and_mail(self):
        daily = self.task(DailyTask)
        self.assert_template(daily, '171', 'Courtyard_Sign_Slip_Fox', daily.SIGN_SLIP_BOX)
        self.assert_template(daily, '173', 'Courtyard_Sign_Slip', daily.SIGN_SLIP_BOX)
        self.assert_ocr(daily, '168', '^领取$', (0.135, 0.40, 0.245, 0.47))
        self.assert_ocr(daily, '169', '已?[领領]取', (0.18, 0.40, 0.35, 0.58))
        affairs = self.task(CourtyardAffairTask)
        self.assert_template(affairs, '172', 'Sign_Button', affairs.ONE_KEY_BOX)
        self.assertFalse(affairs._is_all_complete())
        self.set_frame('185')
        self.assertTrue(affairs._is_all_complete())
        self.assert_ocr(affairs, '178', '确定|确认', affairs.CONFIRM_OK_BOX)
        mail = self.task(MailTask)
        self.assert_ocr(mail, '181', '邮箱', mail.TITLE_BOX)
        self.assertTrue(mail._claim_sign_visible())
        self.set_frame('184')
        self.assertFalse(mail._claim_sign_visible())
        self.assert_ocr(mail, '182', '确定', mail.DIALOG_OK_BOX)
        self.assert_ocr(mail, '183', '获得奖励', mail.REWARD_SCROLL_BOX)

    def test_gift_shop_reports_only_claimed_or_already_claimed(self):
        daily = self.task(DailyTask)
        self.replay_wait_ocr(daily)
        daily.wait_until = lambda condition, **_: condition()
        daily.in_home_and_back = daily._store_entered = daily.Back_Home = Mock(return_value=True)
        daily.ocr_and_click = Mock()
        daily._claim_reward_scroll = Mock(return_value=None)
        for start, after, expected in (('168', '137b', True), ('168', '168', False),
                                       ('137b', '137c', True), ('137a', '137a', False)):
            with self.subTest(start=start, after=after):
                self.set_frame(start)

                def click_ocr(match, box, **_):
                    if not daily.ocr(match=match, box=box):
                        return False
                    if match.pattern == '^领取$':
                        self.set_frame(after)
                    return True

                daily.wait_click_ocr = click_ocr
                daily.wait_click_feature = Mock(return_value=False)
                daily.click_box = Mock(side_effect=lambda *a, **kw: self.set_frame(after))
                daily.click_relative = Mock(side_effect=lambda *a, **kw: self.set_frame('137b'))
                self.assertEqual(daily.Gift_Shop_Sign(), expected)

    def test_delegation_and_orchids_entry(self):
        delegation = self.task(DelegationTask)
        self.assert_template(delegation, '48', 'Exploration_Delegation', BOX['bottom'])
        self.assert_ocr(delegation, '138', '式神委派', (0, 0, 0.24, 0.1))
        self.assert_ocr(delegation, '138', '^完成$', BOX['Delegation'], expected=False)
        orchids = self.task(OrchidsTask)
        self.assert_template(orchids, '154', 'Home_Friend', (0.66, 0.82, 0.76, 0.97))
        self.assert_ocr(orchids, '142', '最近', (0.20, 0.13, 0.27, 0.19))

    def test_delegation_requires_its_title_after_the_entry_click(self):
        task = self.task(DelegationTask)
        task.into_explore = task.info_set = Mock()
        task.sleep = Mock()  # 入口确认窗轮询间隙（真实确认窗用 navigation.time 假时钟缩步）
        self.replay_wait_ocr(task)
        clock = _StepClock()
        for after, expected in (('48', False), ('138', True)):
            with self.subTest(after=after), \
                    patch('src.tasks.mixins.navigation.time', clock):
                self.set_frame('48')
                task.wait_click_feature = lambda *a, **kw: self.set_frame(after) or True
                self.assertEqual(task.Delegation_page(), expected)

    def test_orchid_recipient_is_an_exact_literal_name(self):
        task = self.task(OrchidsTask)
        task.config['Friend 1'] = '缘[1]'
        task.wait_click_feature = Mock(return_value=True)
        task.wait_ocr = Mock(return_value=None)
        task.ocr_and_click = Mock(side_effect=(True, False))
        self.set_frame('142')
        self.assertFalse(task.Orchids())
        pattern = task.ocr_and_click.call_args.args[0]
        self.assertTrue(pattern.search('缘[1]'))
        for other in ('缘1', '缘[1]二号'):
            self.assertIsNone(pattern.search(other))
        task.wait_click_feature.assert_called_once()

    def test_card_panel_and_fostering_entry(self):
        task = self.task(UtilizeTask)
        for number in ('140', '141', '149', '150', '151'):
            panel = number in ('149', '150', '151')
            self.assert_template(task, number, 'Kekkai_Utilize', (0.43, 0.36, 0.53, 0.60), expected=number == '140')
            self.assert_template(task, number, 'Cancel_Old', (0.88, 0.08, 1.0, 0.24), expected=panel)
            self.assert_ocr(task, number, '[结結]界卡', (0.45, 0.05, 0.56, 0.13), expected=panel)
            self.assert_ocr(task, number, r'\d{2}:\d{2}:\d{2}', (0.52, 0.33, 0.82, 0.50), expected=panel)
            self.assert_ocr(task, number, '卸下', (0.66, 0.83, 0.79, 0.94), expected=panel)
