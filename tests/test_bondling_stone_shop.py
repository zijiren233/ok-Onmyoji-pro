from unittest.mock import Mock

from tests._vision_frames import VisionFrameTest, requires_local_frames
from tests.test_abyss_shadows import _set_vision_frame


class StoneShopFrameTest(VisionFrameTest):
    def setUp(self):
        from src.tasks.BondlingTask import BondlingTask

        self.t = self.task(BondlingTask)
        self.t.config.update({'Summon Mode': '鸣契石召唤', 'Buy Summon Stone': True, 'Bondling Class': '狐火'})
        self.t.wait_until = lambda condition, **_: condition()
        self.t._stone_purchase_week = Mock(return_value='2030-01-07')
        self.t._stone_purchase_capped = Mock(return_value=False)
        self.t._mark_stone_purchase_capped = Mock()

    def open_slot(self, transitions, *, after_map_wait=None):
        """每次点击必须与当前帧和动作相符，禁止意外的第二次购买或召唤。"""
        task = self.t
        current = '301'
        self.set_frame(current)
        self.actions = []
        x, y = task.BALL_SLOTS[task.CLASS_SLOT[task.config['Bondling Class']]]
        slot = (x - .03, y - .03, x + .03, y + .03)

        def show(frame):
            nonlocal current
            current = frame
            if current == 'fox_catch':
                # 结契页原图是月魔兔。以鸣契原图的狐火名牌模拟召唤后同一目标的结契页。
                self.set_frame('310')
                h, w = task.frame.shape[:2]
                x1, y1, x2, y2 = task.TARGET_NAME_BOX
                region = (slice(round(y1*h), round(y2*h)), slice(round(x1*w), round(x2*w)))
                plaque = task.frame[region].copy()
                self.set_frame('44')
                self.executor.frame = task.frame.copy()
                task.frame[region] = plaque
            else:
                self.set_frame(current)

        def advance(action):
            self.actions.append(action)
            show(transitions[(current, action)])

        def wait_on_map(seconds):
            if seconds != 3:      # 补点轮询的 0.3~0.6s 小睡不动场景，只校验整秒地图等待
                return
            self.assertEqual(task._stone_screen(), 'search')
            self.actions.append('wait_on_map')
            if after_map_wait:
                show(after_map_wait)

        self.executor.sleep = wait_on_map

        def rect_click(rect, **_):
            rects = {slot: 'slot', task.SUMMON_CLOSE_BOX: 'leave', task.REWARD_SCROLL_TAP_RECT: 'reward',
                     (.15, .20, .23, .28): 'close_shop'}
            advance(rects[rect])

        task.click_rect_random = rect_click
        task.click_box = lambda hit, **_: advance(hit.name)
        return type(task)._click_ball_slot(task)

    def test_shop_screen_and_resources_are_specific_to_the_foreground(self):
        t = self.t
        for frame, screen, remaining, funds in (
                ('301', 'search', None, None), ('302', 'summon', None, None), ('44', 'catch', None, None),
                ('103', 'area', None, None), ('300', 'shop', 10, None), ('303', 'shop', 10, 6),
                ('304', 'shop', 10, 6), ('305', 'shop', 10, 24), ('306', 'shop', 10, 33),
                ('307', 'reward', 9, 3), ('308', 'shop', 9, 3), ('309', 'reward', None, None),
                ('310', 'summon', None, None), ('311', 'shop', 0, 182), ('312', 'shop', 0, 182)):
            with self.subTest(frame=frame):
                self.set_frame(frame)
                self.assertEqual(t._stone_screen(), screen)
                self.assertEqual(t._stone_field(t.STONE_SHOP_LEFT, r'[（(]?剩余(\d+)个[）)]?'), remaining)
                self.assertEqual(t._stone_field(t.STONE_SHOP_FUNDS, r'(\d+)/4000'), funds)
        self.assert_ocr(t, '311', '鸣契石不足', t.STONE_SHOP_NOTICE)
        self.assert_ocr(t, '311', t.STONE_LIMIT_RE, t.STONE_SHOP_NOTICE, expected=False)
        self.assert_ocr(t, '312', t.STONE_LIMIT_RE, t.STONE_SHOP_NOTICE)
        self.assert_ocr(t, '304', '契忆不足', t.STONE_SHOP_NOTICE)

    def test_buys_one_then_summons_one_and_opens_the_same_slot(self):
        transitions = {('301', 'slot'): '302', ('302', 'Bondling_Plate_Plus'): '306',
                       ('306', '30'): '307', ('307', 'reward'): '308', ('308', 'close_shop'): '310',
                       ('310', '1鸣契'): '102', ('102', 'slot'): 'fox_catch'}
        self.assertEqual(self.open_slot(transitions), 'catch')
        self.assertEqual(self.actions.count('30'), 1)
        self.assertEqual(self.actions[-3:], ['1鸣契', 'wait_on_map', 'slot'])
        self.t._mark_stone_purchase_capped.assert_not_called()

    def test_explore_can_fund_the_next_purchase_in_the_same_task(self):
        t = self.t
        t.config.update({'Bondling Mode': '中级盘子', 'Summon Mode': '优先召唤再探查', 'AttackNumber': 5})
        poor = {('301', 'slot'): '302', ('302', 'Bondling_Plate_Plus'): '305',
                ('305', 'close_shop'): '302', ('302', 'leave'): '301'}
        funded = {('301', 'slot'): '302', ('302', 'Bondling_Plate_Plus'): '306',
                  ('306', '30'): '307', ('307', 'reward'): '308', ('308', 'close_shop'): '310',
                  ('310', '1鸣契'): 'fox_catch'}
        t.count = 1
        t._time_up = t._daily_capped = Mock(return_value=False)
        t._ensure_search_ui = t._apply_catch_settings = Mock(return_value=True)
        t._plate_left = Mock(return_value=2)
        t._apply_spell_link = Mock()
        t._run_catch = Mock(return_value='done')
        t._click_ball_slot = lambda: self.open_slot(poor if t.count == 1 else funded)

        def explore(*, refill):
            self.assertTrue(refill)
            self.assertNotIn('30', self.actions)
            t.count += 1
            return True

        t._run_search = Mock(side_effect=explore)
        self.assertTrue(t._run_catch_mode())
        t._run_search.assert_called_once_with(refill=True)
        self.assertEqual(self.actions.count('30'), 1)
        t._run_catch.assert_called_once()
        t._mark_stone_purchase_capped.assert_not_called()

    def test_transaction_fields_at_supported_resolutions(self):
        t = self.t
        for width in (1280, 1600, 1920, 2560):
            size = width, width * 9 // 16
            with self.subTest(width=width):
                _set_vision_frame(t, '302', size)
                self.assertEqual(t._stone_screen(), 'summon')
                self.assertEqual(t._stone_field(t.SUMMON_STOCK_BOX, r'(\d+)/30'), 0)
                t.click_box = Mock()
                self.assertTrue(t._click_one_summon())
                self.assertEqual(t.click_box.call_args.args[0].name, '1鸣契')
                _set_vision_frame(t, '306', size)
                self.assertEqual(t._stone_screen(), 'shop')
                self.assertEqual(t._stone_field(t.STONE_SHOP_LEFT, t.STONE_REMAINING), 10)
                self.assertEqual(t._stone_field(t.STONE_SHOP_FUNDS, r'(\d+)/4000'), 33)
                self.assertEqual(t._stone_field(t.STONE_SHOP_PRICE, r'(\d+)'), 30)
                self.assertEqual(t._stone_field(t.STONE_SHOP_QUANTITY, r'(\d+)'), 1)
                _set_vision_frame(t, '311', size)
                self.assertEqual(t._stone_field(t.STONE_SHOP_LEFT, t.STONE_REMAINING), 0)
                _set_vision_frame(t, '312', size)
                self.assertTrue(t.ocr(match=t.STONE_LIMIT_RE, box=t.box_of_screen(*t.STONE_SHOP_NOTICE)))

    def test_final_weekly_purchase_returns_directly_to_summon(self):
        t = self.t
        read = t._stone_field
        # 最后一颗购买前的实帧缺失。末次领奖 309 和返回鸣契 310 都取自实帧。
        t._stone_field = lambda rect, pattern: 1 if rect == t.STONE_SHOP_LEFT else read(rect, pattern)
        transitions = {('301', 'slot'): '302', ('302', 'Bondling_Plate_Plus'): '306',
                       ('306', '30'): '309', ('309', 'reward'): '310', ('310', '1鸣契'): 'fox_catch'}
        self.assertEqual(self.open_slot(transitions), 'catch')
        t._mark_stone_purchase_capped.assert_called_once_with('2030-01-07')

    def test_single_zero_or_one_remaining_cannot_set_weekly_cap(self):
        t = self.t
        read = t._stone_field
        readings = iter((0, 10))
        t._stone_field = lambda rect, pattern: next(readings) if rect == t.STONE_SHOP_LEFT else read(rect, pattern)
        partial = {('301', 'slot'): '302', ('302', 'Bondling_Plate_Plus'): '306'}
        self.assertEqual(self.open_slot(partial), 'error')
        t._mark_stone_purchase_capped.assert_not_called()
        t._stone_field = lambda rect, pattern: 1 if rect == t.STONE_SHOP_LEFT else read(rect, pattern)
        partial.update({('306', '30'): '307', ('307', 'reward'): '308', ('308', 'close_shop'): '310',
                        ('310', '1鸣契'): 'fox_catch'})
        self.assertEqual(self.open_slot(partial), 'catch')
        t._mark_stone_purchase_capped.assert_not_called()

    def test_nonresponsive_plus_returns_empty_only_while_zero_stock_is_still_visible(self):
        t = self.t
        for frame, expected in (('302', 'empty'), ('310', 'error'), ('103', 'error')):
            with self.subTest(frame=frame):
                steps = {('301', 'slot'): '302', ('302', 'Bondling_Plate_Plus'): frame, ('302', 'leave'): '301'}
                self.assertEqual(self.open_slot(steps), expected)
                t._mark_stone_purchase_capped.assert_not_called()

    def test_known_empty_quota_and_insufficient_currency_close_both_panels(self):
        for frame in ('303', '304', '305', '311', '312'):
            with self.subTest(frame=frame):
                self.t._mark_stone_purchase_capped.reset_mock()
                transitions = {('301', 'slot'): '302', ('302', 'Bondling_Plate_Plus'): frame,
                               (frame, 'close_shop'): '302', ('302', 'leave'): '301'}
                self.assertEqual(self.open_slot(transitions), 'empty')
                self.assertNotIn('30', self.actions)
                self.assertEqual(self.t._mark_stone_purchase_capped.call_count, int(frame in ('311', '312')))

    def test_zero_stock_without_plus_can_open_shop_with_one_summon(self):
        self.t.find_one = Mock(return_value=None)
        transitions = {('301', 'slot'): '302', ('302', '1鸣契'): '311',
                       ('311', 'close_shop'): '302', ('302', 'leave'): '301'}
        self.assertEqual(self.open_slot(transitions), 'empty')
        self.t._mark_stone_purchase_capped.assert_called_once_with('2030-01-07')

    def test_in_stock_is_used_even_after_weekly_cap(self):
        self.t._stone_purchase_capped.return_value = True
        self.assertEqual(self.open_slot({('301', 'slot'): '310', ('310', '1鸣契'): 'fox_catch'}), 'catch')
        self.assertEqual(self.actions, ['slot', '1鸣契'])
        self.t._stone_purchase_capped.assert_not_called()

    @requires_local_frames('325')
    def test_summoned_target_page_changes_during_map_animation(self):
        self.t.config['Bondling Class'] = '月魔兔'
        steps = {('301', 'slot'): '325', ('325', '1鸣契'): '102'}
        for frame, expected in (('44', 'catch'), ('325', 'error')):
            with self.subTest(frame=frame):
                self.assertEqual(self.open_slot(steps, after_map_wait=frame), expected)
                self.assertEqual(self.actions, ['slot', '1鸣契', 'wait_on_map'])

    def test_purchase_screen_with_an_existing_stone_returns_to_summon_without_charge(self):
        transitions = {('301', 'slot'): '302', ('302', 'Bondling_Plate_Plus'): '308',
                       ('308', 'close_shop'): '310', ('310', '1鸣契'): 'fox_catch'}
        self.assertEqual(self.open_slot(transitions), 'catch')
        self.assertNotIn('30', self.actions)
        self.t._mark_stone_purchase_capped.assert_not_called()

    def test_mismatched_target_stops_before_purchase_summon_or_challenge(self):
        for frame in ('302', '310', '44'):
            with self.subTest(frame=frame):
                self.t.config['Bondling Class'] = '镇墓兽'
                self.assertEqual(self.open_slot({('301', 'slot'): frame}), 'error')
                self.assertEqual(self.actions, ['slot'])
        self.t.config['Bondling Class'] = '狐火'
        self.assertEqual(self.open_slot({('301', 'slot'): '310', ('310', '1鸣契'): '44'}), 'error')

    def test_four_widths_distinguish_target_name_and_exact_plate_counter(self):
        t = self.t
        for width in (1280, 1600, 1920, 2560):
            size = (width, width*9//16)
            with self.subTest(width=width):
                for frame in ('302', '306', '310'):
                    _set_vision_frame(t, frame, size)
                    t.config['Bondling Class'] = '狐火'
                    self.assertTrue(t._target_matches())
                    t.config['Bondling Class'] = '月魔兔'
                    self.assertFalse(t._target_matches())
                _set_vision_frame(t, '44', size)
                self.assertTrue(t._target_matches())
                for mode, count in zip(t.PLATE_BOXES, (0, 42, 43), strict=True):
                    t.config['Bondling Mode'] = mode
                    self.assertEqual(t._plate_left(), count)
                for frame in ('145', '306', '311'):
                    _set_vision_frame(t, frame, size)
                    self.assertIsNone(t._plate_left())

    def test_existing_plate_plus_never_pays_a_stone_shop_or_an_unrelated_panel(self):
        t = self.t
        t.config.update({'Bondling Class': '月魔兔', 'Bondling Mode': '中级盘子', 'Buy Mid Plate': True})
        # 44 的中级加号确实可见。在回放中设库存已耗尽，开店后完全用真实画面识别。
        t._plate_left = Mock(return_value=0)
        for frame in ('306', '311', '144b', '44b'):
            with self.subTest(frame=frame):
                self.set_frame('44')
                t.click_box = Mock(side_effect=lambda *_, **__: self.set_frame(frame))
                self.assertEqual(t._try_buy_plate(), 'error')
                t.click_box.assert_called_once()
                self.assertEqual(t.click_box.call_args.args[0].name, 'Bondling_Plate_Plus')
        for value in (False, 'false', 1):
            with self.subTest(toggle=value):
                t.config['Buy Mid Plate'] = value
                self.set_frame('44')
                t.click_box = Mock()
                self.assertEqual(t._try_buy_plate(), 'exhausted')
                t.click_box.assert_not_called()

    def test_empty_slot_never_buys_when_disabled_or_already_capped(self):
        for mode, buy, capped in (('鸣契石召唤', False, False), ('优先召唤再探查', True, True),
                                  ('直接结束', True, False), ('探查', True, False)):
            with self.subTest(mode=mode, buy=buy, capped=capped):
                self.t.config.update({'Summon Mode': mode, 'Buy Summon Stone': buy})
                self.t._stone_purchase_capped.return_value = capped
                self.assertEqual(self.open_slot({('301', 'slot'): '302', ('302', 'leave'): '301'}), 'empty')

    def test_charge_is_never_repeated_even_if_response_is_missing(self):
        for response, expected in (('306', 'error'), ('304', 'empty'), ('312', 'empty')):
            with self.subTest(response=response):
                self.t._mark_stone_purchase_capped.reset_mock()
                transitions = {('301', 'slot'): '302', ('302', 'Bondling_Plate_Plus'): '306',
                               ('306', '30'): response, (response, 'close_shop'): '302', ('302', 'leave'): '301'}
                self.assertEqual(self.open_slot(transitions), expected)
                self.assertEqual(self.actions.count('30'), 1)
                self.assertEqual(self.t._mark_stone_purchase_capped.call_count, int(response == '312'))

    def test_ambiguous_or_multiple_purchase_cannot_charge(self):
        t = self.t
        read = t._stone_field
        transitions = {('301', 'slot'): '302', ('302', 'Bondling_Plate_Plus'): '306'}
        for field, value in ((t.STONE_SHOP_QUANTITY, 2), (t.STONE_SHOP_QUANTITY, None),
                             (t.STONE_SHOP_LEFT, None), (t.STONE_SHOP_FUNDS, None)):
            with self.subTest(field=field, value=value):
                t._stone_field = lambda rect, pattern: value if rect == field else read(rect, pattern)
                self.assertEqual(self.open_slot(transitions), 'error')
                self.assertNotIn('30', self.actions)
                t._mark_stone_purchase_capped.assert_not_called()
