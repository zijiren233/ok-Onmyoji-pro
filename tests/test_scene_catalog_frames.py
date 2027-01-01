"""回放素材索引里的面板、组队与地图状态，检查任务真正使用的识别区域。"""
import re
from unittest.mock import Mock

import cv2

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest, requires_local_frames

if OK_AVAILABLE:
    from src.feature_boxes import BOX
    from src.tasks.AbyssShadowsTask import AbyssShadowsTask
    from src.tasks.AreaBossTask import AreaBossTask
    from src.tasks.BaseBattleTask import BaseBattleTask
    from src.tasks.CourtyardAffairTask import CourtyardAffairTask
    from src.tasks.DuelTask import DuelTask
    from src.tasks.ExplorationTask import ExplorationTask
    from src.tasks.GameEventsBattleTask import GameEventsBattleTask
    from src.tasks.HeroTask import HeroTask
    from src.tasks.RealmRaidTask import RealmRaidTask
from src.tasks.SekijiTask import SekijiTask
from src.tasks.SoulZonesTask import SoulZonesTask
from src.tasks.TrueOrochiTask import TrueOrochiTask
from src.tasks.WantedQuestsTask import WantedQuestsTask


class SceneCatalogFrameTest(VisionFrameTest):
    def test_dungeon_and_area_boss_preset_panels(self):
        boss = self.task(AreaBossTask)
        for number in ('03', '04'):
            self.assert_ocr(boss, number, '^出战$', boss._PRESET_GO_BOX)
            self.assert_ocr(boss, number, '分组', boss._PRESET_GROUP_BOX)
        self.assert_template(boss, '02', 'Areaboss_Not_Lock', (0.82, 0.84, 0.92, 0.98), threshold=0.8)
        for number in ('68', '70', '120'):
            self.assert_ocr(boss, number, '队伍预设', boss._PRESET_ENTRY_BOX)
        self.assert_ocr(boss, '69', '获得奖励', boss.REWARD_SCROLL_BOX)
        self.assert_ocr(boss, '09', '^确定$', boss.POPUP_OK_BOX)
        dungeon = self.task(SoulZonesTask)
        for number in ('27', '31', '补10'):
            self.assert_ocr(dungeon, number, '分组', dungeon.PANEL_GROUP_BOX)
        self.assert_ocr(dungeon, '31', '^出战$', dungeon.PANEL_GO_BOX)
        self.assert_ocr(dungeon, '补10', '挖土|退治|阴界', dungeon.PANEL_NAME_BOX, expected=False)

    def test_town_duel_entries_and_hero_tab(self):
        duel = self.task(DuelTask)
        self.assert_ocr(duel, '补6', '町中武馆|武馆', BOX['Town_Wuguan'])
        self.set_frame('补7')
        self.assertTrue(duel.find_one('Duel', threshold=0.8, box=duel.B('Duel')) or
                        duel.ocr(match=re.compile('^斗[技枝]$'), box=duel.B('Duel_Ocr')))
        self.assert_ocr(duel, '补8', '^斗[技枝]$', BOX['Town_Wuguan_Duel'])
        hero = self.task(HeroTask)
        self.assert_ocr(hero, '10b', '英杰|试炼', (0, 0, 0.23, 0.20))
        self.assert_ocr(hero, '12', '真蛇', hero._PRESET_NAME_BOX)
        self.assert_ocr(hero, '12', '^出战$', hero._PRESET_GO_BOX)
        self.assert_ocr(duel, '33b', '匹配中', (0.38, 0.70, 0.63, 0.82))
        self.assert_ocr(duel, '33b', '取消', (0.39, 0.81, 0.62, 0.90))
        self.set_frame('33b')
        self.assertIsNone(duel.ready_drum_button())

    def test_shikigami_presets_and_soul_confirmation(self):
        task = self.task(BaseBattleTask)
        self.assert_ocr(task, '37', '^预设$', BOX['Home_Shikigami_Presets'])
        self.assert_ocr(task, '38', '葛叶土单', BOX['Home_Shikigami_Group_Name'])
        self.assert_ocr(task, '38', '默认分组', BOX['Home_Shikigami_Group'])
        self.assert_ocr(task, '39', '分组10', BOX['Home_Shikigami_Group'])
        # 「队伍预设」标题=预设页已开锚点：字大位稳、式神页顶部没有它
        self.assert_ocr(task, '38', '队伍预设', BOX['Home_Shikigami_Preset_Title'])
        self.assert_ocr(task, '39', '队伍预设', BOX['Home_Shikigami_Preset_Title'])
        self.assert_ocr(task, '37', '队伍预设', BOX['Home_Shikigami_Preset_Title'], expected=False)
        self.assert_ocr(task, '40', '^确定$', task.POPUP_OK_BOX)

    def test_team_hub_rooms_and_creation(self):
        task = self.task(SekijiTask)
        for number in ('53', '158', '164', '165', '167', '192', '344'):
            self.set_frame(number)
            self.assertTrue(task._hub_page_visible(), number)
        for number, item in (('158', '御魂'), ('164', '探索'), ('165', '觉醒'), ('192', '石距')):
            self.assert_ocr(task, number, item, task.TITLE_BOX)
        for number in ('54', '156', '159'):
            self.assert_ocr(task, number, '创建', task.DLG_TITLE_BOX)
        for number in ('51', '113', '223'):
            self.assert_ocr(task, number, '创建', task.SEKIJI_DLG_TITLE_BOX)
        self.set_frame('51')
        self.assertTrue(task._private_confirmed(box=task.SEKIJI_PRIVATE_BOX, patch=task.SEKIJI_PRIVATE_CHECK_PATCH))
        self.set_frame('54')
        self.assertTrue(task._private_confirmed())
        self.assert_ocr(task, '159', '御魂', task.PRESELECT_BAND)
        self.set_frame('160')
        self.assertTrue(task._still_in_room())
        self.set_frame('191')
        self.assertTrue(task._still_in_room())
        self.set_frame('192')
        self.assertTrue(task._hub_rotation_on())

    @requires_local_frames('327', '328', '329', '330', '331', '332', '333', '334')
    def test_true_orochi_chain_from_explore_entry_to_auto_ready(self):
        """真蛇全链实帧（327-334）：入口/详情/确认弹窗/建队弹窗/房间/准备页两态。"""
        orochi = self.task(TrueOrochiTask)
        self.assert_template(orochi, '327', 'Trueorochi', orochi.ENTRY_ICON_BOX)
        self.assert_ocr(orochi, '327', '真八岐|八岐|大蛇', orochi.ENTRY_OCR_BOX)
        self.assert_template(orochi, '328', 'Trueorochi_Attack_Ocr', orochi.DETAIL_ATTACK_BOX)
        self.assert_ocr(orochi, '329', '确定|确认', orochi.ENTER_CONFIRM_BOX)
        self.assert_ocr(orochi, '330', '创建队伍', orochi.CREATE_TITLE_BOX)
        self.set_frame('330')
        self.assertTrue(orochi._private_confirmed(box=orochi.CREATE_DIALOG_BOX,
                                                  patch=orochi.CREATE_CHECK_PATCH))
        self.assert_ocr(orochi, '330', '创建', orochi.CREATE_BTN_BOX)
        self.assert_ocr(orochi, '331', '协战|队伍', (0, 0, 0.18, 0.1))
        self.assert_template(orochi, '331', 'Challenge_Featrue', orochi.ROOM_CHALLENGE_BOX)
        self.assert_ocr(orochi, '332', '准备', orochi.READY_BOX)
        self.assert_template(orochi, '332', 'Trueorochi_Auto_Ready', orochi.AUTO_READY_BOX, expected=False)
        # 「自动准备」开关模板两态同位命中，必须靠蓝勾色块判态（333 未勾 / 334 已开）
        self.assert_template(orochi, '333', 'Trueorochi_Auto_Ready', orochi.AUTO_READY_BOX)
        self.set_frame('333')
        self.assertFalse(orochi._blue_patch_checked(orochi.AUTO_READY_CHECK_PATCH))
        self.assert_ocr(orochi, '334', '自动准备已开启', (0.35, 0.30, 0.65, 0.37))
        self.set_frame('334')
        self.assertTrue(orochi._blue_patch_checked(orochi.AUTO_READY_CHECK_PATCH))

    @requires_local_frames('335')
    def test_idle_buff_expired_prompt_lands_in_gate_scan(self):
        """挂机「加成已自动关闭」询问（335 实帧）：门禁宽框命中正文关键词，
        「取消」在点框内、「确认」在场但门禁只点取消。"""
        from src.tasks.mixins.navigation import HomeNavMixin
        task = self.task(BaseBattleTask)
        self.set_frame('335')
        hits = task.ocr(match=HomeNavMixin.COOP_GATE_RE,
                        box=task.box_of_screen(0.30, 0.03, 0.70, 0.55))
        self.assertTrue(any('未使用加成' in (h.name or '') for h in hits))
        self.assertTrue(any('再次打开' in (h.name or '') for h in hits))
        self.assert_ocr(task, '335', '^取消$', (0.34, 0.52, 0.50, 0.66))
        self.assert_ocr(task, '335', '^确认$', (0.50, 0.52, 0.66, 0.66))

    @requires_local_frames('335', '336')
    def test_lodge_mask_match_survives_fox_home_skin(self):
        """狐栖归处换肤底栏压裸模板分（336 实帧最低 0.501 < 0.7）：mask 遮掉会随
        换肤变色的深色板后两帧双高分命中，文案「阴阳寮」同帧兜底。走生产同款
        find_best_feature（find_one 的 limit=1 对掩膜 CCORR 会按空间序截断）。"""
        task = self.task(BaseBattleTask)
        for number in ('335', '336'):
            self.set_frame(number)
            hit = task.find_best_feature('YinYang_Lodge', threshold=0.93,
                                         box=task.box_of_screen(0.40, 0.81, 0.50, 0.95),
                                         mask_function=task._lodge_template_mask,
                                         match_method=cv2.TM_CCORR_NORMED)
            self.assertIsNotNone(hit, number)
        self.assert_ocr(task, '336', '阴阳寮', (0.38, 0.81, 0.52, 0.99))

    def test_team_invitation_tabs(self):
        task = self.task(SekijiTask)
        for number in ('52', '225'):
            self.assert_ocr(task, number, '^好友$', (0.25, 0.09, 0.62, 0.22))
            self.assert_ocr(task, number, '^跨区$', (0.25, 0.09, 0.62, 0.22))
            self.assert_ocr(task, number, '^最近$', (0.25, 0.09, 0.62, 0.22), expected=False)

    def test_store_lodge_and_encounter_card(self):
        task = self.task(BaseBattleTask)
        self.set_frame('136')
        task.sleep = Mock()
        self.assertTrue(task.in_store())
        self.assert_ocr(task, '90', '狩猎战', (0.00, 0.16, 0.26, 0.30))
        self.assert_ocr(task, '222', r'次数.*1/1', (0.37, 0.63, 0.67, 0.75))

    def test_game_rules_for_encounter_attempts(self):
        task = self.task(BaseBattleTask)
        # 230 和 231 的存档名互换，规则以画面中绿色标题和正文为准。
        for number, name, attempts in (('230', '经验妖怪', 2), ('231', '金币妖怪', 2),
                                       ('232', '石距', 2), ('233', '愤怒的石距', 1)):
            self.assert_ocr(task, number, rf'{name}副本挑战次数储存上限为{attempts}次', (0.02, 0.19, 0.97, 0.74))
        for number in ('230', '231'):
            self.assert_ocr(task, number, '限时150秒', (0.02, 0.46, 0.97, 0.61))
        self.assert_ocr(task, '230', '4个观战位', (0.02, 0.58, 0.97, 0.71))
        self.assert_ocr(task, '231', '血量为90%', (0.02, 0.58, 0.97, 0.71))
        self.assert_ocr(task, '232', '周一至周五开启', (0.02, 0.41, 0.97, 0.52))
        self.assert_ocr(task, '233', '周六.*周日开启', (0.02, 0.30, 0.97, 0.41))

    def test_raid_gathering_and_open_preset(self):
        task = self.task(BaseBattleTask)
        for number, opened in (('294', True), ('295', False)):
            self.assert_ocr(task, number, '首领退治', (0.32, 0.0, 0.68, 0.12))
            self.assert_ocr(task, number, '^出战$', (0.55, 0.67, 0.72, 0.81), expected=opened)

    def test_difficulty_buff_menus_and_sealed_cards(self):
        explore = self.task(ExplorationTask)
        for number, expected in (('212', False), ('213', True)):
            self.set_frame(number)
            self.assertEqual(explore._hard_tab_selected(), expected, number)
        for number in ('64', '170', '174', '176'):
            self.assert_ocr(explore, number, '经验', explore.HOME_BUFF_PANEL_BOX)
            self.assert_ocr(explore, number, '金币', explore.HOME_BUFF_PANEL_BOX)
        affairs = self.task(CourtyardAffairTask)
        self.assert_ocr(affairs, '177', '庭院事务', affairs.TITLE_BOX)
        self.assert_template(affairs, '177', 'Sign_Button', affairs.ONE_KEY_BOX)
        self.assert_ocr(affairs, '180', '领取成功', affairs.SUCCESS_BANNER_BOX)
        self.set_frame('58')
        explore.click_relative = Mock()
        explore._ensure_auto_rotation()
        explore.click_relative.assert_called_once_with(0.1, 0.93, after_sleep=0.5)
        wanted = self.task(WantedQuestsTask)
        self.set_frame('146')
        self.assertEqual([bool(wanted._card_is_sealed(slot)) for slot in wanted.CARD_ROWS.values()],
                         [True, True, False, False])
        self.set_frame('82')
        rows, conclusive, locked = wanted._parse_clue_rows()
        self.assertTrue(conclusive)
        self.assertFalse(locked)
        self.assertEqual([(row['type'], row['qty']) for row in rows],
                         [('式神碎片', 14), ('秘闻', 3), ('秘闻', 3), ('秘闻', 3)])

    def test_list_scrollbar_travel(self):
        task = self.task(SoulZonesTask)
        for ids, track in [(('241', '242', '243'), task.SHIKIGAMI_PRESET_SCROLLBAR),
                           (('244', '245', '246'), task.PANEL_SCROLLBAR),
                           (('256', '257', '258'), task.PREP_PANEL_SCROLLBAR),
                           (('247', '248', '249'), AreaBossTask._PRESET_SCROLLBAR),
                           (('250', '251', '252'), RealmRaidTask._PERSONAL_PRESET_SCROLLBAR)]:
            readings = []
            for number in ids:
                self.set_frame(number)
                ratio = task._scrollbar_thumb_ratio(*track)
                self.assertIsNotNone(ratio, number)
                readings.append(ratio)
            self.assertLessEqual(readings[0], task.AT_TOP_RATIO, ids)
            self.assertLess(readings[0], readings[1], ids)
            self.assertLess(readings[1], readings[2], ids)
            self.assertGreaterEqual(readings[2], task.AT_BOTTOM_RATIO, ids)

    def test_calibrated_page_scrollbars_at_small_resolutions(self):
        task = self.task(BaseBattleTask)
        for first, track in ((247, AreaBossTask._PRESET_SCROLLBAR), (250, RealmRaidTask._PERSONAL_PRESET_SCROLLBAR)):
            for number, endpoint in ((first, 0.0), (first + 2, 1.0)):
                self.set_frame(str(number))
                frame = self.executor.frame
                for width in (960, 1280, 1600, 2560):
                    with self.subTest(frame=number, width=width):
                        self.executor.frame = cv2.resize(frame, (width, width * 9 // 16),
                                                         interpolation=cv2.INTER_AREA)
                        ratio = task._scrollbar_thumb_ratio(*track)
                        self.assertIsNotNone(ratio)
                        self.assertAlmostEqual(ratio, endpoint, delta=0.05)

    @requires_local_frames('337')
    def test_trial_panel_preset_and_go_button(self):
        """罪狱试炼改版面板（337 实帧）：面板位置每期都挪，分组列/预设卡按特征识别，
        文字落在识别框内；「出战」按钮在宽容搜索带里。"""
        task = self.task(GameEventsBattleTask)
        self.set_frame('337')
        name_box, group_box, scrollbar = task._detect_panel_geometry(GameEventsBattleTask._PANEL_SEARCH_BOX)
        self.assertIsNotNone(name_box)
        self.assertIsNotNone(group_box)
        self.assertIsNotNone(scrollbar)
        self.assert_ocr(task, '337', '分组', group_box)
        self.assert_ocr(task, '337', '葛叶土单', name_box)
        self.assert_ocr(task, '337', '^出战$', task.PRESET_GO_BOX)

    @requires_local_frames('338')
    def test_refresh_confirm_dialog_buttons_in_row_box(self):
        """结界突破刷新确认弹窗（338 实帧）：取消/确定按钮行落在收紧框内，正文行在框外。"""
        task = self.task(RealmRaidTask)
        self.assert_ocr(task, '338', '^取消$', task._REFRESH_CONFIRM_BOX)
        self.assert_ocr(task, '338', '^确定$', task._REFRESH_CONFIRM_BOX)
        self.assert_ocr(task, '338', '进度将重置', task._REFRESH_CONFIRM_BOX, expected=False)

    @requires_local_frames('339')
    def test_win_reward_residue_tip_in_probe_box(self):
        """胜利奖励残留（339 实帧）：「点击屏幕继续」tip 落在探测条带内——
        Find_finish 关闭失败返回 3 时，超时分支靠同一 tip 探测清残留。"""
        task = self.task(RealmRaidTask)
        self.assert_ocr(task, '339', '点击屏幕继续', task.CONTINUE_TIP_BOX)

    def test_abyss_schedule_and_closed_selection(self):
        task = self.task(AbyssShadowsTask)
        for number in ('91', '259'):
            self.assert_ocr(task, number, '狭间暗域', task.BOARD_CARD_BOX)
        for number in ('263', '264'):
            self.set_frame(number)
            self.assertEqual(task.select_page_state(), 'closed', number)

    def test_ready_halo_crossing_text_does_not_hide_bright_drum(self):
        task = self.task(BaseBattleTask)
        for number, bright in (('313', False), ('316', True), ('317', True), ('317a', True)):
            self.set_frame(number)
            self.assertEqual(bool(task.ready_drum_button()), bright, number)
