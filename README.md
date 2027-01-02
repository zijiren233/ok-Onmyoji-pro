# ok-Onmyoji

《阴阳师》Windows 自动化工具，支持日常、副本和活动任务。可保存任务配置、定时运行、按顺序执行多个任务，也可为不同账号开独立窗口。项目基于 [ok-script](https://github.com/ok-oldking/ok-script)。

## 安装

在 [GitHub Releases](https://github.com/zijiren233/ok-Onmyoji-pro/releases) 下载 Windows 安装程序。国内可选 `ok-Onmyoji-win32-china-setup.exe`，也有使用国际源的完整安装包和需要联网下载依赖的在线安装包。

使用源码运行需要 Windows 10 或 11 和 Python 3.12。

```powershell
git clone -b full-fixed https://github.com/zijiren233/ok-Onmyoji-pro.git
cd ok-Onmyoji-pro
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

## 开始使用

1. 打开游戏 PC 客户端或 MuMu 模拟器。游戏画面保持 16:9，分辨率至少为 1280×720。
2. 启动 ok-Onmyoji，在连接设置中选择游戏窗口。
3. 在「任务」中选一个任务，按「设置」填写参数，然后启动。任务的「流程」页提供所需的准备工作和执行步骤。

Windows Graphics Capture 与 PostMessage 支持后台截图和点击。游戏窗口可以被遮挡，请保持窗口在屏幕内且处于非最小化状态。

使用多个账号时，从「多开助手」为每个账号新建独立窗口。窗口标题显示为「工具箱 · 窗口名」。默认打开的「工具箱」就是总控窗：全部窗口作为真 Tab 跑在同一个窗口里（同进程嵌入），Tab 可拖出成独立浮窗、拖回；「多开助手」页里可以新建、切换、停止和删除窗口，窗口改名即时生效。关闭总控窗会按序停掉全部运行中的窗口。

[使用指南](docs/index.md) · [开发指南](docs/development.md) · [问题反馈](https://github.com/zijiren233/ok-Onmyoji-pro/issues) · [界面素材库](https://github.com/zijiren233/ok-Onmyoji-assest)

本项目免费提供，供个人学习和交流使用。使用风险由使用者自行承担。
