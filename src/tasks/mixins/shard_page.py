"""章节页「式神碎片」页签里的式神挑战页：页面量取与开打动作，悬赏封印与式神碎片任务共用。"""
import re

CHAPTER_RE = re.compile(r'第?([一二三四五六七八九十两]+)章')
_DIGITS = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9}
_CHALLENGE_RE = re.compile(r'^挑战$')
_COST_RE = re.compile(r'[×xX]\s*(\d+)')
_ROW_RE = re.compile(r'(\d+)\s*级|[未末]发现')


def chapter_number(text):
    """章节名「第十八章」里的序号；不是章节名返回 None。"""
    match = CHAPTER_RE.search(text or '')
    if not match:
        return None
    tens, _, ones = match.group(1).partition('十')
    if not _:
        return _DIGITS.get(tens)
    if (tens and tens not in _DIGITS) or (ones and ones not in _DIGITS):
        return None
    return _DIGITS.get(tens, 1) * 10 + _DIGITS.get(ones, 0)


class ShardPageMixin:
    """式神挑战页（章节页左栏「挑战」组点「式神碎片」进来）：右侧是本章可挑战的式神
    （每行右侧写等级，没发现的写「未发现」），左侧竖条写选中式神的名字（上面的数字是它
    的等级，和位置无关），右下
    「挑战」每场消耗挑战券。悬赏封印从线索行「前往」直达章节页，式神碎片任务自己翻
    章节列表进来，两边都在这里点页签、选式神、开打。"""

    SHARD_TITLE_BOX = (0.10, 0.005, 0.26, 0.08)      # 页首章节名；探索地图这一格没有文字
    SHARD_TAB_BOX = (0.01, 0.58, 0.17, 0.67)         # 左栏「挑战」组里的「式神碎片」页签
    SHARD_CHALLENGE_BOX = (0.83, 0.79, 0.94, 0.90)   # 右下菱形「挑战」；探索页签在这一格是「探索」「组队」
    SHARD_CHALLENGE_RECT = (0.83, 0.80, 0.93, 0.89)
    SHARD_COST_BOX = (0.84, 0.86, 0.92, 0.945)       # 「挑战」右下角的「×1」：每场消耗的挑战券
    SHARD_LOCK_BOX = (0.82, 0.66, 0.96, 0.8)         # 右侧「阵容」前面的阵容锁
    SHARD_TICKET_BOX = (0.47, 0.005, 0.545, 0.075)   # 页首挑战券余量（章节页各页签同一版式）
    SHARD_ROW_BOX = (0.855, 0.14, 0.96, 0.60)        # 右侧式神列表各行右端的等级或「未发现」
    SHARD_ROW_CLICK = (0.77, 0.83)                   # 点行落在行中部空白处，避开左端头像和右端等级
    SHARD_BANNER_BOX = (0.215, 0.15, 0.265, 0.33)    # 左侧竖条：数字（等级）在上、名字竖排在下
    # 碎片页底部的「阴阳术」「队伍预设」「式神录」可能被 OCR 合成一行。
    _PRESET_ENTRY_BOX = (0.60, 0.92, 0.88, 1.0)      # 底部图标行整排文字
    _PRESET_ENTRY_POINT = (0.742, 0.90)              # 入口图标中心（OCR 框偏低，点图标不点文字框）
    # 面板实测占 y 0.306~0.84：这两框的滚动贴边余量（顶 +0.06、底 -0.08）必须留在面板里，
    # 起手滑到面板外，面板对触摸外部即收起（实机：滚动一次都没成功、面板先被关掉）。
    # 84 帧实测：分组列 x 0.438-0.519（文字 0.453-0.508 / 0.330-0.780）、卡片列 x 0.542-0.835
    # （队名文字 0.577-0.643 / 0.315-0.747）
    _PRESET_GROUP_BOX = (0.438, 0.311, 0.519, 0.829)  # 面板左栏分组列（默认分组~分组7 整列）
    _PRESET_NAME_BOX = (0.542, 0.310, 0.835, 0.752)   # 预设卡片整列（右界含卡上的 ×6/菜单图标列）
    _PRESET_GO_BOX = (0.66, 0.765, 0.75, 0.845)       # 面板底部「出战」按钮
    # 卡列右缘滑槽：暗红轨道 cx 0.8495（用户裁片定 x），螺母（滑块）中心 0.363、
    # 槽到 0.752，行程下锚=槽尾-半螺母 0.727
    _PRESET_SCROLLBAR = (0.844, 0.855, 0.363, 0.73)

    def shard_chapter(self, frame=None):
        """页首的章节序号；不在章节页返回 None。"""
        hits = self.ocr(match=CHAPTER_RE, box=self.box_of_screen(*self.SHARD_TITLE_BOX), frame=frame) or []
        return next((n for n in map(chapter_number, (hit.name for hit in hits)) if n), None)

    def shard_challenge_button(self, frame=None):
        """右下角的「挑战」按钮；不在式神碎片页签返回 None。"""
        hits = self.ocr(match=_CHALLENGE_RE, box=self.box_of_screen(*self.SHARD_CHALLENGE_BOX), frame=frame)
        return hits[0] if hits else None

    def open_shard_tab(self):
        """在章节页点左栏「式神碎片」页签，等到右下角出现「挑战」。左栏读不到这个页签就按失败
        返回（有的章节不开放式神挑战），不在这一页上空点。"""
        tab, box = re.compile('式神碎片'), self.box_of_screen(*self.SHARD_TAB_BOX)
        if not (self.shard_challenge_button()
                or self.wait_ocr(match=tab, box=box, raise_if_not_found=False, time_out=2)):
            self.log_warning("章节页左栏没有读到「式神碎片」页签", screenshot=True)
            return False

        def click_tab():
            self.wait_click_ocr(match=tab, box=box, raise_if_not_found=False, time_out=2, after_sleep=1)

        return self.click_entry_confirm(click_tab, lambda: bool(self.shard_challenge_button()),
                                        window=4, attempts=3)

    def shard_tickets(self, frame=None):
        """页首的挑战券余量；读不到返回 None。"""
        hits = self.ocr(box=self.box_of_screen(*self.SHARD_TICKET_BOX), frame=frame) or []
        return self._first_int(' '.join(hit.name for hit in hits))

    def shard_cost(self, frame=None):
        """「挑战」右下角标出的每场挑战券消耗；读不到按 1 张。"""
        hits = self.ocr(box=self.box_of_screen(*self.SHARD_COST_BOX), frame=frame) or []
        found = next((m for m in (_COST_RE.search(hit.name) for hit in hits) if m), None)
        return int(found.group(1)) if found else 1

    def shard_rows(self, frame=None):
        """右侧式神列表，按上下次序：[(行中心 y, 是否已发现)]。"""
        height = self.frame.shape[0]
        rows = []
        for hit in self.ocr(box=self.box_of_screen(*self.SHARD_ROW_BOX), frame=frame) or []:
            if match := _ROW_RE.search(hit.name):
                rows.append(((hit.y + hit.height / 2) / height, bool(match.group(1))))
        return sorted(rows)

    def shard_banner(self, frame=None):
        """左侧竖条上竖排的式神名；竖条不在或读不出时返回 None。竖条上的数字是选中式神的
        等级，和它在列表里的位置无关，不参与核对。"""
        hits = self.ocr(box=self.box_of_screen(*self.SHARD_BANNER_BOX), frame=frame) or []
        name = ''.join(hit.name for hit in hits if re.search(r'[\u4e00-\u9fff]', hit.name))
        return name or None

    def shard_undiscovered_toast(self, frame=None):
        """点了「未发现」式神的「挑战」后游戏给的提示。"""
        return bool(self.ocr(match=re.compile('[未末]发现可挑战'),
                             box=self.box_of_screen(0.25, 0.29, 0.76, 0.37), frame=frame))

    def select_shard_row(self, index, name=None):
        """点右侧列表的第 index 行选中它。返回 'undiscovered'（这一行还没发现，什么都不点）、
        False（行数不够，或式神名模式核对不上）或 True。式神名模式传 name：竖条上的名字
        已经是它就不再点；点完竖条上的名字偶尔认错一两个字，只要有对得上的字就放行，一个
        字都对不上就再点一次，还不行写明原因按核对失败处理（表里的章节或位置记错了）。
        竖条上的数字是等级，和位置无关，不参与核对。"""
        rows = self.shard_rows()
        if len(rows) < index:
            self.log_warning(f"这一章的式神列表只有 {len(rows)} 行，没有第 {index} 个", screenshot=True)
            return False
        y, discovered = rows[index - 1]
        if not discovered:
            return 'undiscovered'

        def banner_matches(shown):
            if name and shown and not set(name) & set(shown):
                self.log_warning(f"竖条上的式神名读作「{shown}」，与「{name}」对不上", screenshot=True)
                return False
            return True

        if name and banner_matches(self.shard_banner()):
            return True
        for attempt in range(2):
            self.click_rect_random((self.SHARD_ROW_CLICK[0], y - 0.03, self.SHARD_ROW_CLICK[1], y + 0.03),
                                   after_sleep=1)
            if banner_matches(self.shard_banner()):
                return True
            if attempt == 0:
                self.log_info(f"点了第 {index} 行，竖条上的名字还不是「{name}」，再点一次")
        return False

    def shard_preset_swap(self):
        """开启预设换队并填了队伍名时，在页面底部「队伍预设」面板换队（队伍和御魂一起换）。
        返回 None 表示不换队；换队失败返回 False。"""
        team_name = self._preset_swap_team()
        if not team_name:
            return None
        group_name = str(self.config.get("Group Name") or "").strip()
        if not self.switch_team_by_page_preset(team_name, group_name=group_name,
                                               scrollbar=self._PRESET_SCROLLBAR):
            self.log_warning("挑战页「队伍预设」面板换队失败（找不到队伍或面板未响应）", screenshot=True)
            return False
        return True

    def start_shard_battle(self, *, what="式神碎片"):
        """锁好阵容点「挑战」，等到开战或准备页。没打成返回 None（「挑战」点了两下按钮还在，
        或游戏提示这个式神还没发现），否则返回 prepare_battle 的状态。"""
        # 换队当场可能重置锁态：面板换过队后这一场会重认一次锁，等它翻到锁定再点「挑战」
        self.ensure_lineup_locked(self.SHARD_LOCK_BOX, scope='式神碎片')
        for attempt in range(2):
            self.sleep(1)
            self.click_rect_random(self.SHARD_CHALLENGE_RECT)
            state = self.prepare_battle(first_battle=self.trigger_count == 1)
            if state:
                return state
            if self.shard_undiscovered_toast():
                self.log_warning("游戏提示「未发现可挑战的妖怪」，这个式神还没发现，打不了", screenshot=True)
                return None
            if not self.shard_challenge_button():
                if not state:
                    self.log_warning(f"点了{what}的「挑战」后既不在挑战页、也没进战斗或准备页", screenshot=True)
                return state
            if attempt == 0:
                self.log_info("「挑战」点了没反应，再点一次")
        self.log_warning(f"{what}「挑战」点击未生效（按钮仍在）", screenshot=True)
        return None
