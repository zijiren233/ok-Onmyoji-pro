"""总控窗 ADS（Qt Advanced Docking System）的 kit 主题化样式。

ADS 自带的默认样式与应用的观感脱节（灰白 Tab、原生分割条），这里用 ok kit 的
主题令牌生成 QSS：圆角 Tab、活动 Tab 用强调色下划线、分割线一根发丝、区域
标题栏融入侧栏配色。明暗模式或强调色变化后需重新调用 apply（壳监听
theme.changed）。按钮图标沿用 ADS 自带资源（:/ads/images/*.svg）——覆盖内部
样式表后图标声明也要跟着重写，否则按钮会变空白。
"""


def apply(manager) -> None:
    """给 DockManager 套上当前主题的样式；主题变化后再次调用即可。"""
    manager.setStyleSheet(stylesheet())


def stylesheet() -> str:
    from ok.ui.qt.kit.theme import theme

    def c(name: str) -> str:
        return theme.color(name).name()

    return f"""
CDockManager, CDockContainerWidget {{
    background: {c('window')};
}}
CDockWidget {{
    background: {c('window')};
    border: none;
}}
CDockAreaWidget {{
    background: {c('window')};
    border: none;
}}
CDockAreaTitleBar {{
    background: {c('sidebar')};
    border-bottom: 1px solid {c('separator')};
    padding: 2px 6px 0px 6px;
}}
CDockAreaTabBar {{
    background: transparent;
}}
CDockWidgetTab {{
    background: transparent;
    border-radius: 8px 8px 0px 0px;
    padding: 4px 12px 6px 12px;
    margin: 4px 2px 0px 2px;
    color: {c('text_secondary')};
    font-weight: 500;
}}
CDockWidgetTab:hover {{
    background: {c('control_hover')};
}}
CDockWidgetTab[activeTab="true"] {{
    background: {c('surface')};
    border-bottom: 2px solid {c('accent')};
    color: {c('text')};
    font-weight: 600;
}}
CDockWidgetTab QLabel {{
    background: transparent;
    color: {c('text_secondary')};
    border: none;
    padding: 0px;
}}
CDockWidgetTab[activeTab="true"] QLabel {{
    color: {c('text')};
}}
CDockAreaTitleBar QPushButton {{
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 0px;
    margin: 2px 1px;
    qproperty-iconSize: 16px 16px;
}}
CDockAreaTitleBar QPushButton:hover {{
    background: {c('control_hover')};
}}
CDockAreaTitleBar QPushButton:pressed {{
    background: {c('control_pressed')};
}}
#tabsMenuButton, #dockAreaTabsMenuButton {{
    qproperty-icon: url(:/ads/images/tabs-menu-button.svg);
}}
#detachGroupButton, #dockAreaUndockButton {{
    qproperty-icon: url(:/ads/images/detach-button.svg);
}}
#dockAreaCloseButton {{
    qproperty-icon: url(:/ads/images/close-button.svg);
}}
CDockSplitter::handle {{
    background: {c('separator')};
}}
CDockSplitter::handle:horizontal {{
    width: 1px;
}}
CDockSplitter::handle:vertical {{
    height: 1px;
}}
QScrollArea#dockWidgetScrollArea {{
    background: transparent;
    border: none;
}}
"""
