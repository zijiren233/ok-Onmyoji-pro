"""验证项声明表与动态验证类工厂。

声明表（类名即配置文件名，需保持稳定）：
  PAGE_ITEMS —— 调用页面导航方法，核对页标题 OCR（或页面特征）后截图并回主页
  STEP_ITEMS —— 执行步骤方法（可带前置页面），核对返回后回主页
  ONCE_ITEMS —— 以 AttackNumber=1、单人模式原样运行 OwnerTask.run()
  HOME_ITEMS —— 从主页点击各底栏入口，确认离开主页后回主页
"""
from src.tasks.AreaBossTask import AreaBossTask
from src.tasks.AwakeTask import AwakeTask
from src.tasks.BaseOmjTask import BaseOmjTask
from src.tasks.DailyTask import DailyTask
from src.tasks.DelegationTask import DelegationTask
from src.tasks.DuelTask import DuelTask
from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
from src.tasks.GoldYoukaiTask import GoldYoukaiTask
from src.tasks.GoryouRealmTask import GoryouRealmTask
from src.tasks.HeroTask import HeroTask
from src.tasks.HuntTask import HuntTask
from src.tasks.MailTask import MailTask
from src.tasks.OrchidsTask import OrchidsTask
from src.tasks.SecretTask import SecretTask
from src.tasks.SoulZonesTask import SoulZonesTask
from src.tasks.SougenbiTask import SougenbiTask
from src.tasks.UtilizeTask import UtilizeTask
from src.tasks.WantedQuestsTask import WantedQuestsTask
from src.tasks.verify.mixin import VerifyMixin

# 声明表里用名字引用正式任务类；显式映射，缺了就在导入时报 KeyError（绝不静默少一项）
OWNERS = {c.__name__: c for c in (
    AreaBossTask, AwakeTask, BaseOmjTask, DailyTask, DelegationTask, DuelTask, ExperienceYoukaiTask,
    GoldYoukaiTask, GoryouRealmTask, HeroTask, HuntTask, MailTask, OrchidsTask, SecretTask, SoulZonesTask,
    SougenbiTask, UtilizeTask, WantedQuestsTask)}

# 主页底栏一排入口特征：都不见了 = 已离开主页
HOME_BOTTOM = ['Home_Shikigami_Chronicles', 'Home_Team', 'Home_Friend', 'Home_Store', 'YinYang_Lodge',
               'Home_Collection']

# ═══════════════════ 声明表：页面导航 ═══════════════════
# (类名, 正式任务类, 页面方法, 标题, 到达特征列表, 到达 OCR 正则, OCR 框, 说明)
TOP_LEFT_TITLE = (0.025, 0, 0.25, 0.17)
PAGE_ITEMS = [
    ("VerifyPageAwake", "AwakeTask", "awake_page", "觉醒材料页", [], "觉醒材料|觉醒之塔",
     TOP_LEFT_TITLE, "进入觉醒副本，核对左上角标题。"),
    ("VerifyPageGoryou", "GoryouRealmTask", "GoryouRealm_page", "御灵页", [], "御灵",
     TOP_LEFT_TITLE, "进入所选御灵副本，核对左上角标题。"),
    ("VerifyPageHero", "HeroTask", "hero_page", "英杰试炼页", [], "英杰试炼",
     TOP_LEFT_TITLE, "进入英杰试炼，核对左上角标题。"),
    ("VerifyPageSecret", "SecretTask", "secret_page", "秘闻副本页", [], SecretTask._LAYER_STATUS_RE.pattern,
     SecretTask._LAYER_STATUS_BOX, "进入秘闻竞速层表，确认楼层的通关状态或完成用时。"),
    ("VerifyPageSoulZones", "SoulZonesTask", "SoulZones_page", "御魂副本页", [], "御魂",
     TOP_LEFT_TITLE, "进入御魂副本并选层，核对左上角标题。"),
    ("VerifyPageSougenbi", "SougenbiTask", "Sougenbi_page", "业原火页", [], "业原火",
     SougenbiTask.TITLE_BOX, "进入御魂页并切到业原火、选中所选之阵，核对右侧标题。"),
    ("VerifyPageYoukai", "GoldYoukaiTask", "youkai_page", "妖气探索页", [], "妖气|探索",
     (0.05, 0, 0.25, 0.12), "主页→探索→妖气探索（金币/经验妖怪共用入口）：核对左上角页标题。"),
    ("VerifyPageAreaBoss", "AreaBossTask", "AreaBoss_page", "地域鬼王页", [], "地域最强",
     (0.018, 0.742, 0.106, 0.841), "进入地域鬼王，确认左侧出现「地域最强」。"),
    ("VerifyPageWanted", "WantedQuestsTask", "wanted_page", "悬赏封印页", [], "悬赏|悬賞",
     (0.43, 0.05, 0.57, 0.14), "主页→悬赏封印：核对列表页标题（改版后标题为「悬賞封印」）。"),
    ("VerifyPageDuel", "DuelTask", "duel_page", "斗技页", ["Duel"], "斗技",
     (0, 0, 0.25, 0.25), "主页→町中→斗技：核对左上角「斗技」。"),
    ("VerifyPageHunt", "HuntTask", "hunt_page", "狩猎战页", [], "狩猎",
     (0.04, 0, 0.3, 0.14), "主页→阴阳寮→狩猎战：核对左上角「狩猎」。"),
    ("VerifyPageDelegation", "DelegationTask", "Delegation_page", "式神委派页", [], "式神委派",
     TOP_LEFT_TITLE, "进入式神委派，核对左上角标题。"),
    ("VerifyPageKekkai", "UtilizeTask", "Utilize_page", "结界卡（寄养）页", [], "[結结]界卡",
     (0.67, 0.36, 0.75, 0.59), "进入阴阳寮结界，确认右侧出现「结界卡」。"),
]

# ═══════════════════ 声明表：步骤 ═══════════════════
# (类名, 正式任务类, 前置方法列表, 步骤方法, 标题, SAFE, 首次提示, 说明, 进全量自检)
STEP_ITEMS = [
    ("VerifyStepDailySign", "DailyTask", [], "Sign", "签到", True, "",
     "主页→签到入口→一键完成→回主页。每日一次，重复运行无副作用。", True),
    ("VerifyStepDailyGift", "DailyTask", [], "Gift_Shop_Sign", "礼包屋签到", True, "",
     "主页→商店→礼包→每日礼包→回主页。每日一次。", True),
    ("VerifyStepKekkaiCollect", "UtilizeTask", ["Utilize_page"], "KekkaiActivation", "结界卡：收取并重新挂卡", True, "",
     "进结界卡页→收取奖励→重新挂卡。会改变当前挂着的卡。", False),
    ("VerifyStepKekkaiPlace", "UtilizeTask", ["Utilize_page"], "KekkaiUtilize", "结界卡：寄养放置", True, "",
     "进结界卡页→按配置搜索并放置寄养。会改变当前寄养状态。", False),
    ("VerifyStepDelegationFinish", "DelegationTask", ["Delegation_page"], "Finish_delegation", "式神委派：收取已完成", True, "",
     "进委派页→收取已完成的委派。", True),
    ("VerifyStepDelegationPost", "DelegationTask", ["Delegation_page"], "Delegation_select", "式神委派：发布委派", False,
     "此项会实际发布一条式神委派（消耗对应物品/卡片），确认继续？",
     "进委派页→按配置发布新委派。消耗物品。", False),
    ("VerifyStepOrchids", "OrchidsTask", [], "Orchids", "赠送同心之兰", False,
     "此项会实际赠送同心之兰（消耗 30 勾玉），确认继续？",
     "主页→好友→最近→配置的第一个队友名字→赠兰。需先配置第一个队友名字。", False),
]

# ═══════════════════ 声明表：完整跑一次（战斗类）═══════════════════
# (类名, 正式任务类, 标题, 说明)
ONCE_ITEMS = [
    ("VerifyOnceAwake", "AwakeTask", "觉醒材料打一场", "按正式「战斗-觉醒」任务单人模式打 1 场（挑战次数为 1）。消耗体力。"),
    ("VerifyOnceGoryou", "GoryouRealmTask", "御灵打一场", "按正式「战斗-御灵」任务单人模式打 1 场。消耗体力。"),
    ("VerifyOnceHero", "HeroTask", "英杰试炼打一场", "按正式「战斗-英杰试炼」任务单人模式打 1 场。消耗体力。"),
    # SecretTask.run 不受挑战次数限制，会逐个打未通关章节直到打完（最多 10 场）
    ("VerifyOnceSecret", "SecretTask", "秘闻副本：跑一遍未通关章节",
     "按正式「周常-秘闻竞速」任务跑一遍：正式任务不看挑战次数，会逐个打未通关章节直到打完（最多 10 场），消耗体力较多。"),
    ("VerifyOnceSoulZones", "SoulZonesTask", "八岐大蛇打一场", "按正式「战斗-八岐大蛇」任务单人模式打 1 场。消耗体力。"),
    ("VerifyOnceSougenbi", "SougenbiTask", "业原火打一场", "按正式「战斗-业原火」任务打 1 场。消耗所选之阵的之卷与体力。"),
    ("VerifyOnceGold", "GoldYoukaiTask", "金币妖怪打一场", "按正式「日常-战斗-金币妖怪」任务单人模式打 1 场。消耗体力/挑战券。"),
    ("VerifyOnceExp", "ExperienceYoukaiTask", "经验妖怪打一场", "按正式「日常-战斗-经验妖怪」任务单人模式打 1 场。消耗体力/挑战券。"),
    ("VerifyOnceDuel", "DuelTask", "斗技打一场", "按正式「周常-斗技」任务打 1 场（挑战次数为 1）。消耗斗技券。"),
    ("VerifyOnceHunt", "HuntTask", "狩猎战打一轮", "按正式「日常-寮内-狩猎战」任务跑一轮。"),
    ("VerifyOnceAreaBoss", "AreaBossTask", "地域鬼王打一只", "按正式「日常-战斗-地域鬼王」任务打 1 只（挑战次数为 1）。消耗体力。"),
]

# ═══════════════════ 声明表：主页各入口 ═══════════════════
# (类名, 入口特征, 标题)
HOME_ITEMS = [
    ("VerifyHomeShikigami", "Home_Shikigami_Chronicles", "式神录"),
    ("VerifyHomeLodge", "YinYang_Lodge", "阴阳寮"),
    ("VerifyHomeFriend", "Home_Friend", "好友"),
    ("VerifyHomeTeam", "Home_Team", "组队"),
    ("VerifyHomeStore", "Home_Store", "商店"),
    ("VerifyHomeEmail", "Home_Email", "邮件"),
    ("VerifyHomeCollection", "Home_Collection", "图鉴"),
]


def _page_verify(item):
    cls_name, owner, method, title, features, ocr, box, desc = item

    def verify(self):
        self.in_home_and_back()
        try:
            ret = getattr(self, method)()
            self.check(f"{method}() 执行", ret is not False, f"返回 {ret!r}")
            self.check(f"已到达{title}", self.arrived(features, ocr, box))
            self.report_ocr()
            self.snapshot()
        finally:
            # buff 主页化后 Exploration_page 不再处理加成（早开在任务开头庭院完成），
            # 收尾统一调用 close_buff_after_task 关闭；非战斗任务无该方法则跳过
            closer = getattr(self, "close_buff_after_task", None)
            if closer is not None:
                closer()
        self.back_home_checked()
        return self.passed
    return cls_name, owner, title, desc, verify, True, "", True


def _step_verify(item):
    cls_name, owner, pre, method, title, safe, alert, desc, in_all = item

    def verify(self):
        self.in_home_and_back()
        for m in pre:
            # 前置页面未进入时直接中止，避免在错误页面执行步骤
            if getattr(self, m)() is False:
                return self.check(f"前置页面 {m}() 失败，跳过步骤", False)
        ret = getattr(self, method)()
        self.check(f"{method}() 执行", ret is not False, f"返回 {ret!r}")
        self.snapshot()
        self.back_home_checked()
        return self.passed
    return cls_name, owner, title, desc, verify, safe, alert, in_all


def _once_verify(item):
    cls_name, owner, title, desc = item

    def verify(self):
        self.in_home_and_back()
        ret = self._run_owner()
        self.back_home_checked()
        return ret is not False and self.passed
    return cls_name, owner, title, desc, verify, False, f"此项会实际运行「{title}」（消耗资源），确认继续？", False


def _home_verify(item):
    cls_name, feature, title = item

    if feature == 'Home_Email':
        def verify_mail(self):
            if not self.check("回到庭院", self.in_home_and_back()):
                return False
            self.check("打开邮箱并确认标题", self._open_mail_page())
            self.report_ocr()
            self.snapshot()
            self.back_home_checked()
            return self.passed

        return cls_name, "MailTask", title, "从庭院打开邮箱，核对标题后返回。", verify_mail, True, "", True

    def verify(self):
        self.in_home_and_back()
        # 统一用底栏区域搜索：Home_Friend/Team/Collection 不在 BOX 表里，
        # self.B(feature) 会静默回退全屏匹配，易误点同画面其他元素
        self.check(f"点中主页「{title}」入口", self.wait_click_feature(
            feature, threshold=0.7, box=self.B('bottom'), raise_if_not_found=False, time_out=6, after_sleep=1))
        self.sleep(1.5)
        still_home = self.find_feature(HOME_BOTTOM, threshold=0.75, box=self.B('bottom'))
        self.check(f"离开主页进入了「{title}」", not still_home, "底栏入口仍全部可见，可能没点中")
        self.report_ocr()
        self.snapshot()
        self.Back_Home()
        self.back_home_checked()
        return self.passed
    return cls_name, "BaseOmjTask", title, f"从主页点「{title}」入口，确认离开主页并记录页面内容，再回主页。", verify, True, "", True


def _build(spec, section, icon):
    cls_name, owner_name, title, desc, verify, safe, alert, in_all = spec
    owner = OWNERS[owner_name]
    if section == "战斗":
        settings = None
    elif section == "页面导航":
        page_fields = {
            AwakeTask: ("Awake", "Awake Zones"), GoryouRealmTask: ("GoryouRealm",),
            HeroTask: ("Hero",), SoulZonesTask: ("Soul Zones",),
            SougenbiTask: (SougenbiTask.ZONE_KEY,),
        }
        settings = (*page_fields.get(owner, ()), "Buff Enable")
    else:
        settings = {
            "VerifyStepKekkaiCollect": ("Card Rule",),
            "VerifyStepKekkaiPlace": ("UtilizeConfig", "UtilizeTarget", "UtilizeRule"),
            "VerifyStepDelegationPost": tuple(DelegationTask.DELEGATION_MAP),
            "VerifyStepOrchids": ("First", "Friend 1"),
        }.get(cls_name, ())
    return type(cls_name, (VerifyMixin, owner), {
        "ICON": icon, "SECTION": section, "TITLE": title, "DESC": desc, "SAFE": safe, "ALERT": alert,
        "IN_ALL": safe and in_all, "OWNER_SETTINGS": settings, "verify": verify, "__module__": __name__})


def build_generated_classes():
    """按声明表批量生成验证类列表（保持固定分段顺序）。"""
    return (
        [_build(_home_verify(i), "主页入口", "🏠") for i in HOME_ITEMS]
        + [_build(_page_verify(i), "页面导航", "🧭") for i in PAGE_ITEMS]
        + [_build(_step_verify(i), "日常步骤", "📋") for i in STEP_ITEMS]
        + [_build(_once_verify(i), "战斗", "⚔️") for i in ONCE_ITEMS]
    )


GENERATED = build_generated_classes()

# 将动态生成的类绑定到当前模块命名空间，确保 __module__ 反查与热重载可定位到每个类
for _cls in GENERATED:
    globals()[_cls.__name__] = _cls
del _cls
