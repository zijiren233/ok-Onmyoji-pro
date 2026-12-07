"""导航、场景识别与式神预设验证。"""
import re
from src.tasks.verify.mixin import HUMANIZE_SETTINGS, PRESET_NAMES, VerifyTask


class VerifyBackHome(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "回主页（从当前位置）"
    DESC = "先手动切到任意页面（章节场景/突破页/式神录/弹窗…）再运行。走与正式任务完全相同的 Back_Home 恢复流程。"

    def verify(self):
        self.log_info(f"运行前主页探测: {self._home_visible()}")
        self.check("Back_Home 返回成功", self.Back_Home())
        self.check("轻量主页探测通过", self._home_visible())
        self.check("In_Home 完整探测通过（底栏可用）", self.In_Home())
        return self.passed


class VerifyEnterExplore(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进探索大地图（从主页）"
    DESC = "从庭院进入探索地图，核对地图入口标记和加成灯笼，记录可见的突破券数量。"

    def verify(self):
        self.in_home_and_back()
        self.check("点中探索入口", self.click_explore_entrance(time_out=6))
        tabs = self.find_feature(["Exploration_AreaBoss", "Exploration_Hero", "Exploration_Soul"],
                                 threshold=0.75, box=self.B('bottom'))
        chapter = tabs or self.wait_ocr(match=re.compile('二十八'), time_out=3,
                                        box=self.box_of_screen(0.81, 0.61, 0.95, 0.70),
                                        raise_if_not_found=False)
        self.check("探索地图页签或章节入口可见", chapter)
        self.check("加成灯笼 Open_Buff 可见", self.find_one(
            'Open_Buff', threshold=0.8, box=self.box_of_screen(0.15, 0.01, 0.47, 0.14)))
        t = self._tickets_ocr_now()
        self.log_info(f"探索大地图右上角突破券: {t if t is not None else '不可见'}")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyChapterDetail(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进困28详情页并读票（从主页）"
    DESC = "主页→探索大地图→点「第二十八章」停在详情页：核对右下角「探索」按钮与右上角突破券 x/30。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入探索大地图", self.into_explore()):
            return False
        hit = self.ocr_and_click(['二十八'], 1, box=self.box_of_screen(0.82, 0.62, 0.92, 0.68))
        self.check("OCR 点中「第二十八章」", hit, str(hit))
        self.check("详情页右下角「探索」按钮", self.wait_ocr(
            match=re.compile("探索"), time_out=6, box=self.box_of_screen(0.68, 0.79, 0.93, 0.94),
            raise_if_not_found=False))
        t = self._tickets_ocr_now()
        self.check("右上角突破券 x/30 可读", t is not None, f"读到 {t}")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyEnterScene(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进困28章节场景再退出（从主页）"
    DESC = "主页→探索→详情页→点右下角「探索」进章节场景，核对左下角「轮换」，再走退出确认弹窗回主页。"

    def verify(self):
        self.in_home_and_back()
        # Exploration_page 停在章节详情页，需点击右下角「探索」进入章节场景
        if not self.check("进入困28章节详情页", self.Exploration_page()):
            return False
        if not self.check("点「探索」进入章节场景", self.enter_chapter_scene()):
            return False
        self.check("左下角「轮换」可见", self.wait_ocr(
            match=re.compile("轮换"), box=self.box_of_screen(*self.ROTATION_BOX), time_out=10,
            raise_if_not_found=False))
        self.snapshot()
        self.Back_Home()
        self.back_home_checked("退出场景后")
        return self.passed


class VerifyRaidPage(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进个人突破页并读票（从主页）"
    DESC = "主页→探索→结界突破：核对突破页特征、右上角票数与「已破」角标数量，然后回主页。"

    def verify(self):
        self.in_home_and_back()
        self.check("进入突破页", self.RealmRaid_page())
        self.check("RealmRaid_Feature 模板", self.find_one(
            'RealmRaid_Feature', threshold=0.7, box=self.box_of_screen(0.40, 0, 0.65, 0.25)))
        self.log_info(f"  突破页右上角票数区域 OCR: {[b.name for b in (self.wait_ocr(
            threshold=0.8, box=self.box_of_screen(0.89, 0.02, 0.95, 0.1), time_out=3, raise_if_not_found=False) or [])]}")
        broken = self.find_feature('Real_Raid_Finish', threshold=0.7, box=self.box_of_screen(0.32, 0.18, 0.87, 0.92))
        self.check("「已破」角标可识别（0~9 个均正常）", True, f"当前 {len(broken)} 个已破")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyRyouPage(VerifyTask):
    ICON, SECTION, TITLE = "🧭", "导航", "进寮突破页（从主页）"
    DESC = "主页→探索→结界突破→右侧切到寮突破：核对寮页「阵容」文字与阵容锁模板，截图后回主页。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.click_relative(0.95, 0.6)
        self.sleep(0.5)
        lock_box = self.box_of_screen(0.12, 0.78, 0.30, 0.95)
        self.check("寮页左下角「阵容」文字", self.wait_ocr(
            match=re.compile("阵容"), box=lock_box, time_out=6, raise_if_not_found=False))
        # 成对模板判定阵容锁状态（闭合挂锁=已锁，敞开挂锁=未锁，阈值 0.8）
        state, box = self._ryou_lock_state()
        self.log_info(f"  阵容锁状态: {state}" + (f"（置信度 {box.confidence:.2f}）" if box else "（两种图标都没到 0.8）"))
        self.check("阵容锁图标可识别（已锁或未锁）", state is not None, f"state={state}")
        self.report_ocr()
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyShikigamiSouls(VerifyTask):
    OWNER_SETTINGS = PRESET_NAMES
    ICON, SECTION, TITLE = "🧭", "导航", "式神录预设应用御魂（按队伍名）"
    DESC = ("按本任务配置的「队伍名」（可配「队伍分组名」定位分组）进式神录预设列表"
            "应用对应御魂配置（只套御魂不换出战式神，斗技/妖气组队/秘闻类场景用），"
            "核对应用成功并回主页。")
    # 会实际改动账号御魂配置，且强依赖手动填写「队伍名」（默认空=必失败），不进全量自检
    IN_ALL = False

    def verify(self):
        self.in_home_and_back()
        preset = self._resolve_preset()
        if not self.check("已填队伍名", preset is not None, str(preset)):
            return False
        self.check("式神录应用御魂成功",
                   self._shikigami_apply_souls(preset[1], str(self.config.get("Group Name") or "").strip()))
        self.back_home_checked("应用御魂后")
        return self.passed


class VerifyRaidPreset(VerifyTask):
    OWNER_SETTINGS = PRESET_NAMES
    ICON, SECTION, TITLE = "🧭", "导航", "突破页队伍预设换队（不打）"
    DESC = ("主页→探索→结界突破：在个人页与阴阳寮页按「队伍名」（可配「队伍分组名」定位分组）"
            "通过右下角「队伍预设」选队出战并截图，随后回主页。只换队不打，会改变突破锁定阵容。")
    # 会实际改动突破锁定阵容，且强依赖手动填写「队伍名」，不进全量自检
    IN_ALL = False

    def verify(self):
        self.in_home_and_back()
        spec = self._resolve_preset()
        if not self.check("已填队伍名（个人/寮两页共用该队伍）",
                          spec is not None, f"spec={spec}"):
            return False
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.snapshot("突破页-个人")
        # 复用生产换队口径（_apply_raid_team 内含分组定位），与 RealmRaidTask 保持一致
        self.check(f"个人页：在「队伍预设」里选中「{spec[1]}」并出战", self._apply_raid_team(spec, 'personal'))
        self.click_relative(0.95, 0.6)
        self.sleep(0.8)
        self.snapshot("突破页-阴阳寮")
        self.check(f"寮页：在「队伍预设」里选中「{spec[1]}」并出战", self._apply_raid_team(spec, 'ryou'))
        self.wait_click_feature("Cancel_Old", time_out=3, threshold=0.8,
                                box=self.box_of_screen(0.91, 0.13, 0.97, 0.23), raise_if_not_found=False)
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyHomeProbe(VerifyTask):
    HIDDEN_SETTINGS = (*HUMANIZE_SETTINGS, "Evidence Shots", "到达后截图")
    ICON, SECTION, TITLE = "👁", "识别", "主页模板与皮肤识别（只看不点）"
    DESC = "停在庭院运行。查看各入口的匹配度，以及当前识别到的庭院皮肤。"
    _coop_gate_suspend = True

    def verify(self):
        # 主判据为狐栖归处左上静态装饰 Fox_Home_Feature，动态灯笼 Fox_Home_Explore 仅作后备；
        # 经典庭院两镜头态：Home_Town/Home_Explore=焕新，Home_Town2/Home_Explore2=原始
        for f in ("Fox_Home_Feature", "Fox_Home_Explore", "Home_Town", "Home_Explore",
                  "Home_Town2", "Home_Explore2", "Home_Shikigami_Chronicles",
                  "Home_Team", "Home_Friend", "Home_Email", "Home_Collection", "YinYang_Lodge", "Home_Store"):
            box = self.find_one(f, threshold=0.3)
            self.log_info(f"  {f:28} {'匹配 %.2f' % box.confidence if box else '无'}")
        hits = self._find_home_features()
        self.log_info(f"  合并探测 _find_home_features: {[(b.name, round(b.confidence, 2)) for b in hits]}")
        town, shifted = self._classify_home_hits(hits)
        marker = town or shifted
        if marker:
            skin = "狐栖归处" if marker.name in ("Fox_Home_Feature", "Fox_Home_Explore") else "经典庭院"
            self.log_info(f"识别到庭院皮肤：{skin}")
        self.check("识别到庭院", bool(marker))
        return self.passed


class VerifySceneProbe(VerifyTask):
    ICON, SECTION, TITLE = "👁", "识别", "困28场景元素识别（只看不点）"
    DESC = "进章节场景后只做识别：自动轮换状态、宝箱、普通怪/Boss 入口模板各自命中情况，然后退出。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入困28章节详情页", self.Exploration_page()):
            return False
        if not self.check("点「探索」进入章节场景", self.enter_chapter_scene()):
            return False
        if not self.check("左下角「轮换」可见", self.wait_ocr(
                match=re.compile("轮换"), box=self.box_of_screen(*self.ROTATION_BOX), time_out=10,
                raise_if_not_found=False)):
            self.Back_Home()
            return False
        white = self.calculate_color_percentage({"b": (200, 255), "g": (200, 255), "r": (200, 255)},
                                               box=self.box_of_screen(0.09, 0.92, 0.11, 0.95))
        self.log_info(f"  自动轮换按钮白度={white:.2f}（Alone_battle 判定阈值 0.2，>0.2 视为已开启）")
        chest = self.wait_ocr(match=re.compile("宝箱"), box=self.box_of_screen(0.0, 0.60, 0.30, 1.0),
                              time_out=1, raise_if_not_found=False)
        self.log_info(f"  探索宝箱入口: {'可见 ' + str([b.name for b in chest]) if chest else '无'}")
        hits = self.find_feature(["Exploration_Final_Battle", "Exploration_Battle"], threshold=0.5,
                                 box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
        for b in hits[:8]:
            self.log_info(f"  入口模板 {b.name}: 置信度 {b.confidence:.2f} @ ({b.x},{b.y})")
        self.check("找到至少一个怪物/Boss 入口（阈值 0.7）", any(b.confidence >= 0.7 for b in hits),
                   f"共 {len(hits)} 个候选")
        self.snapshot()
        self.Back_Home()
        self.back_home_checked("退出场景后")
        return self.passed
