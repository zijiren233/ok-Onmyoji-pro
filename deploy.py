#!/usr/bin/env python3
"""ok-Onmyoji 独立部署与版本切换工具（支持切换仓库 / 分支 / Tag，零外部依赖）。

用法示例：
  python deploy.py                                         # 进入交互式菜单
  python deploy.py --status                                # 查看当前部署状态
  python deploy.py --list-refs                             # 列出远程可用分支与 Tag
  python deploy.py --branch full-fixed                     # 更新到默认仓库的 full-fixed 分支
  python deploy.py --tag v1.5.0                            # 切换到指定 Tag
  python deploy.py --repo owner/ok-Onmyoji-pro --branch main   # 切换到其他仓库与分支
  python deploy.py --branch full-fixed --install-deps --china  # 更新代码并用国内镜像装依赖
"""
import argparse
import datetime
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

DEFAULT_REPO = "zijiren233/ok-Onmyoji-pro"
LEGACY_REPO = "zijiren233/ok-Onmyoji"
DEFAULT_BRANCH = "full-fixed"
STATE_FILE = ".deploy_state.json"
CHINA_PIP_INDEX = "https://mirrors.aliyun.com/pypi/simple"

# 更新/切换版本时严格保留的用户数据与运行时目录（永不覆盖删除）
# 注意 "ok" 不在保留列表：框架目录已 vendor 进仓库，随版本一起覆盖更新，
# 并对它做镜像清理，防止老安装里残留上游旧版框架文件
PRESERVE_TOP_LEVEL = {
    "configs",
    "logs",
    "screenshots",
    "verify_shots",
    "cache",
    "pyappify",
    ".git",
    ".venv",
    "venv",
    STATE_FILE,
}


def _configure_stdio():
    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "buffer"):
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")


def _app_root():
    return os.path.dirname(os.path.abspath(__file__))


def load_state(root):
    """读取部署位置。旧版或损坏的记录仍可打开版本页重新部署。"""
    default = {"repo": DEFAULT_REPO, "ref_type": "branch", "ref": DEFAULT_BRANCH, "commit": "", "updated_at": ""}
    try:
        with open(os.path.join(root, STATE_FILE), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        return default
    if not isinstance(state, dict):
        return default
    for key in ("repo", "ref"):
        if not isinstance(state.get(key), str) or not state[key].strip():
            return default
    ref_type = state.get("ref_type", "branch")
    if ref_type not in ("branch", "tag", "commit"):
        return default
    if _is_legacy_repo(state["repo"]):
        state["repo"] = DEFAULT_REPO
        try:
            _save_state(root, state)
        except OSError as e:
            print(f"[WARN] 无法保存新版仓库地址：{e}", file=sys.stderr)
    return {
        "repo": state["repo"], "ref_type": ref_type, "ref": state["ref"],
        "commit": state["commit"] if isinstance(state.get("commit"), str) else "",
        "updated_at": state["updated_at"] if isinstance(state.get("updated_at"), str) else "",
    }


_load_state = load_state  # 保留旧内部名兼容外部调用


def _write_json(path, data):
    # 临时文件 + os.replace 原子写：进程中途被杀也不会留下半截状态文件
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _save_state(root, state):
    _write_json(Path(root) / STATE_FILE, state)


def _normalize_repo(repo):
    repo = (repo or "").strip().rstrip("/")
    if repo.endswith(".git"):
        repo = repo[:-4]
    for prefix in ("https://github.com/", "http://github.com/", "github.com/"):
        if repo.lower().startswith(prefix):
            repo = repo[len(prefix):]
    if repo.count("/") != 1:
        raise ValueError(f"仓库格式无效（应为 owner/repo 或 GitHub URL）：{repo}")
    return repo


def _is_legacy_repo(value):
    try:
        return _normalize_repo(value).casefold() == LEGACY_REPO.casefold()
    except ValueError:
        return False


def migrate_launcher_repo(root):
    """升级既有 PyAppify 安装中仍指向原官方仓库的 profile。"""
    working = Path(root).resolve()
    if working.parts[-4:] != ("data", "apps", "ok-Onmyoji", "working"):
        return
    path = working.parent / "app.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("name") != "ok-Onmyoji":
            return
        profiles = data.get("profiles")
        if not isinstance(profiles, list):
            return
        changed = False
        for profile in profiles:
            if isinstance(profile, dict) and profile.get("git_url") == f"https://github.com/{LEGACY_REPO}.git":
                profile["git_url"] = f"https://github.com/{DEFAULT_REPO}.git"
                changed = True
        if changed:
            _write_json(path, data)
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        print(f"[WARN] 无法迁移启动器仓库设置：{e}", file=sys.stderr)


def _build_opener(proxy=None):
    """proxy 为空时使用 urllib 默认行为 = 跟随系统代理（环境变量 + Windows 系统代理设置）。"""
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    opener.addheaders = [("User-Agent", "ok-Onmyoji-Deploy/1.0")]
    return opener


def _fetch_json(url, proxy=None, timeout=20):
    opener = _build_opener(proxy)
    with opener.open(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def list_remote_refs(repo, proxy=None):
    repo = _normalize_repo(repo)
    branches, tags = [], []
    try:
        data = _fetch_json(f"https://api.github.com/repos/{repo}/branches?per_page=50", proxy=proxy)
        branches = [b["name"] for b in data if isinstance(b, dict) and "name" in b]
    except Exception as e:
        print(f"[WARN] 获取分支列表失败：{e}")
    try:
        data = _fetch_json(f"https://api.github.com/repos/{repo}/tags?per_page=50", proxy=proxy)
        tags = [t["name"] for t in data if isinstance(t, dict) and "name" in t]
    except Exception as e:
        print(f"[WARN] 获取 Tag 列表失败：{e}")
    return branches, tags


def _archive_url(repo, ref_type, ref, mirror=None):
    ref = urllib.parse.quote(ref, safe="/")
    if ref_type == "tag":
        raw = f"https://github.com/{repo}/archive/refs/tags/{ref}.zip"
    elif ref_type == "commit":
        raw = f"https://github.com/{repo}/archive/{ref}.zip"
    else:
        raw = f"https://github.com/{repo}/archive/refs/heads/{ref}.zip"
    if mirror:
        m = mirror.strip()
        if not m.endswith("/"):
            m += "/"
        return m + raw
    return raw


def get_remote_commit(repo, ref, proxy=None, mirror=None):
    """查询指定分支/Tag/Commit 对应的远程最新 commit SHA（失败返回空串，不阻断下载）。

    镜像前缀（gh-proxy 等）同样可以代理 api.github.com，拼在 API 地址前即可走镜像查询。"""
    url = f"https://api.github.com/repos/{repo}/commits/{urllib.parse.quote(ref, safe='')}"
    if mirror:
        m = mirror.strip()
        if m:
            if not m.endswith("/"):
                m += "/"
            url = m + url
    try:
        data = _fetch_json(url, proxy=proxy)
        return (data.get("sha") or "") if isinstance(data, dict) else ""
    except Exception:
        return ""


def resolve_ref(repo, ref_type, ref, proxy=None, mirror=None):
    """按分支、标签或提交查询 SHA。分支和标签可以同名。"""
    prefixes = {"branch": "refs/heads/", "tag": "refs/tags/", "commit": ""}
    return get_remote_commit(repo, prefixes[ref_type] + ref, proxy=proxy, mirror=mirror)


def _overlay_directory(src_dir, dst_dir):
    """将解压后的代码目录覆盖到目标目录，跳过 PRESERVE_TOP_LEVEL。"""
    copied = 0
    for entry in os.listdir(src_dir):
        if entry in PRESERVE_TOP_LEVEL:
            continue
        s = os.path.join(src_dir, entry)
        d = os.path.join(dst_dir, entry)
        if os.path.isdir(s):
            for dirpath, dirnames, filenames in os.walk(s):
                # 部署目录不需要字节码缓存，拷过去只会占空间且可能与旧 pyc 混杂
                dirnames[:] = [n for n in dirnames if n != "__pycache__"]
                rel = os.path.relpath(dirpath, s)
                target_dir = d if rel == "." else os.path.join(d, rel)
                os.makedirs(target_dir, exist_ok=True)
                for fn in filenames:
                    shutil.copy2(os.path.join(dirpath, fn), os.path.join(target_dir, fn))
                    copied += 1
        else:
            shutil.copy2(s, d)
            copied += 1
    return copied


def _mirror_delete_stale(src_dir, dst_dir, rel):
    """删除 dst 指定子目录里 src 已不存在的文件，返回删除数。
    只用于受控目录（assets/templates）：覆盖式部署不清理旧文件，换模板后旧 PNG 残留
    会让框架 FeatureSet 因「同前缀两枚模板」直接抛 TemplateFormatError、应用无法启动。"""
    s_root = os.path.join(src_dir, rel)
    d_root = os.path.join(dst_dir, rel)
    if not os.path.isdir(d_root):
        return 0
    if not os.path.isdir(s_root):
        shutil.rmtree(d_root)
        return 1
    removed = 0
    for entry in os.listdir(d_root):
        s = os.path.join(s_root, entry)
        d = os.path.join(d_root, entry)
        if os.path.isdir(d):
            removed += _mirror_delete_stale(src_dir, dst_dir, os.path.join(rel, entry))
        elif not os.path.exists(s):
            os.remove(d)
            removed += 1
    return removed


def _stamp_version(root, ref_type, ref):
    """将 src/config.py 中的 version 标记为当前部署的 tag 或 branch，便于窗口标题识别。"""
    cfg_path = os.path.join(root, "src", "config.py")
    if not os.path.exists(cfg_path):
        return
    if os.path.exists(os.path.join(root, ".git")):
        # git 工作树里改写 config.py 会弄脏工作区、干扰版本管理，跳过
        print("[INFO] 检测到 .git 工作树，跳过改写 src/config.py 的版本标记")
        return
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            txt = f.read()
        ver_label = ref if ref_type == "tag" else f"dev-{ref}"
        lines = txt.splitlines(keepends=True)
        changed = False
        for i, line in enumerate(lines):
            if line.startswith("version = "):
                lines[i] = f'version = {json.dumps(ver_label, ensure_ascii=False)}\n'
                changed = True
                break
        if changed:
            with open(cfg_path, "w", encoding="utf-8") as f:
                f.writelines(lines)
    except Exception as e:
        print(f"[WARN] 更新版本号标记失败：{e}")


def deploy_ref(root, repo, ref_type, ref, proxy=None, mirror=None, force=True):
    """返回 True 表示已部署，False 表示提交一致，None 表示未能查询远端版本。"""
    repo = _normalize_repo(repo)
    state = _load_state(root)
    remote_sha = resolve_ref(repo, ref_type, ref, proxy=proxy, mirror=mirror)
    if (not force and remote_sha
            and state.get("repo") == repo
            and state.get("ref_type") == ref_type
            and state.get("ref") == ref
            and state.get("commit") == remote_sha):
        print(f"已是最新版本（{repo} @ {ref_type}:{ref} [{remote_sha[:12]}]），无需下载")
        return False
    if not force and not remote_sha:
        # 无法判断远端版本（墙内直连失败/匿名限流）时视为「无法判断」而非需要更新：
        # --auto 直接跳过本次下载，避免每次启动都强制全量重下
        print(f"[WARN] 无法获取远端 commit（网络受限或接口限流），跳过本次检查：{repo} @ {ref_type}:{ref}")
        return None

    # 分支可能在查询版本与下载之间更新。按 SHA 下载可保证部署记录和文件一致。
    url = (_archive_url(repo, "commit", remote_sha, mirror=mirror) if remote_sha
           else _archive_url(repo, ref_type, ref, mirror=mirror))
    print(f"正在下载：{url}")
    opener = _build_opener(proxy)
    with tempfile.TemporaryDirectory(prefix="ok_omj_deploy_") as tmp:
        zip_path = os.path.join(tmp, "archive.zip")
        try:
            with opener.open(url, timeout=60) as resp, open(zip_path, "wb") as out:
                shutil.copyfileobj(resp, out)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"下载失败 (HTTP {e.code})：请检查仓库 {repo} 与 {ref_type} '{ref}' 是否存在") from e
        except Exception as e:
            raise RuntimeError(f"下载失败：{e}") from e

        extract_dir = os.path.join(tmp, "extracted")
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_dir)
        entries = [os.path.join(extract_dir, n) for n in os.listdir(extract_dir)]
        top_dirs = [p for p in entries if os.path.isdir(p)]
        if len(top_dirs) != 1:
            raise RuntimeError("压缩包结构异常，无法定位代码根目录")
        src_root = top_dirs[0]

        # 从第一次覆盖起文件可能混合两个版本。失败或中断后按原分支重试也需要重新下载。
        if state.get("commit"):
            _save_state(root, {**state, "commit": ""})
        copied = _overlay_directory(src_root, root)
        stale = _mirror_delete_stale(src_root, root, os.path.join("assets", "templates"))
        # ok/ 已 vendor 进仓库：随版本覆盖 + 镜像清理，老安装残留的上游旧框架文件一并清掉；
        # 代码目录同样按版本镜像（版本里删掉的文件不得留在安装副本，旧测试/死代码会误导复跑）
        stale += _mirror_delete_stale(src_root, root, "ok")
        for code_dir in ("src", "tests", "tools"):
            stale += _mirror_delete_stale(src_root, root, code_dir)
        _stamp_version(root, ref_type, ref)
        new_state = {
            "repo": repo,
            "ref_type": ref_type,
            "ref": ref,
            "commit": remote_sha,
            "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        _save_state(root, new_state)
        sha_txt = f" [{remote_sha[:12]}]" if remote_sha else ""
        print(f"部署完成：共更新 {copied} 个文件（用户配置/日志/截图已保留）")
        if stale:
            print(f"已清理 {stale} 个新版已删除的残留旧模板")
        print(f"当前版本：{repo} @ {ref_type}:{ref}{sha_txt}")
        return True


def install_deps(root, china=False, proxy=None):
    """安装 requirements.txt 依赖；pip 默认同样跟随系统代理，仅在显式指定自定义代理时透传 --proxy。"""
    req = os.path.join(root, "requirements.txt")
    if not os.path.exists(req):
        print("[WARN] 未找到 requirements.txt，跳过依赖安装")
        return
    cmd = [sys.executable, "-m", "pip", "install"]
    if proxy:
        cmd += ["--proxy", proxy]
    bundled_ok = os.path.isdir(os.path.join(root, "ok"))
    tmp_req = None
    if bundled_ok:
        # 已内联 ok/ 框架目录的环境（pyappify 打包部署）：过滤掉仓库版框架依赖
        # ok-script / pyappify，避免把 GitHub 版框架装进 bundled 解释器造成版本错乱
        with open(req, "r", encoding="utf-8") as f:
            lines = f.readlines()
        kept = []
        for ln in lines:
            s = ln.strip()
            if s and not s.startswith("#") and (s.startswith("ok-script") or s.startswith("pyappify")):
                print(f"[INFO] 检测到内置 ok/ 框架目录，跳过框架依赖：{s}")
                continue
            kept.append(ln)
        fd, tmp_req = tempfile.mkstemp(prefix="ok_req_", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(kept)
        cmd += ["-r", tmp_req]
    else:
        cmd += ["-r", req]
    if china:
        cmd += ["-i", CHINA_PIP_INDEX]
    print("正在安装/更新 Python 依赖：", " ".join(cmd))
    try:
        subprocess.check_call(cmd)
        print("依赖安装完成")
    finally:
        if tmp_req:
            try:
                os.remove(tmp_req)
            except OSError:
                pass


def _interactive_menu(root, proxy=None, mirror=None):
    while True:
        state = _load_state(root)
        print("\n================ ok-Onmyoji 部署与版本切换 ================")
        print(f"当前仓库：{state['repo']}")
        print(f"当前版本：{state['ref_type']}:{state['ref']}  (更新于: {state.get('updated_at') or '未记录'})")
        print("-----------------------------------------------------------")
        print("1. 更新当前分支/Tag 到最新")
        print("2. 切换分支 (Branch)")
        print("3. 切换版本标签 (Tag)")
        print("4. 切换 GitHub 仓库 (owner/repo)")
        print("5. 查看远程可用分支与 Tag")
        print("6. 安装/更新依赖 (官方 PyPI)")
        print("7. 安装/更新依赖 (阿里云国内镜像)")
        print("0. 退出")
        choice = input("请选择操作 [0-7]: ").strip()
        if choice == "0":
            return
        try:
            if choice == "1":
                deploy_ref(root, state["repo"], state["ref_type"], state["ref"], proxy=proxy, mirror=mirror)
            elif choice == "2":
                br = input(f"输入目标分支名 [默认 {DEFAULT_BRANCH}]: ").strip() or DEFAULT_BRANCH
                deploy_ref(root, state["repo"], "branch", br, proxy=proxy, mirror=mirror)
            elif choice == "3":
                tg = input("输入目标 Tag 名（如 v1.5.0）: ").strip()
                if tg:
                    deploy_ref(root, state["repo"], "tag", tg, proxy=proxy, mirror=mirror)
            elif choice == "4":
                rp = input(f"输入目标仓库（owner/repo 或 URL）[当前 {state['repo']}]: ").strip()
                if rp:
                    rp = _normalize_repo(rp)
                    br = input(f"输入该仓库的分支名 [默认 {DEFAULT_BRANCH}]: ").strip() or DEFAULT_BRANCH
                    deploy_ref(root, rp, "branch", br, proxy=proxy, mirror=mirror)
            elif choice == "5":
                branches, tags = list_remote_refs(state["repo"], proxy=proxy)
                print("可用分支:", ", ".join(branches) if branches else "(无)")
                print("可用 Tag:", ", ".join(tags) if tags else "(无)")
            elif choice == "6":
                install_deps(root, china=False)
            elif choice == "7":
                install_deps(root, china=True)
            else:
                print("无效选项，请重试")
        except Exception as e:
            print(f"[ERROR] {e}")


def main():
    _configure_stdio()
    parser = argparse.ArgumentParser(description="ok-Onmyoji 部署与仓库/分支/Tag 切换工具")
    parser.add_argument("--repo", help=f"GitHub 仓库（owner/repo 或 URL，默认沿用当前配置或 {DEFAULT_REPO}）")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--branch", help=f"切换到指定分支最新 commit（如 {DEFAULT_BRANCH} / master）")
    group.add_argument("--tag", help="切换到指定 Tag（如 v1.5.0）")
    group.add_argument("--commit", help="切换到指定 commit SHA")
    parser.add_argument("--auto", action="store_true", help="自动检查更新：仅在远程有新 commit 时下载覆盖")
    parser.add_argument("--launch", action="store_true", help="更新检查完成后自动启动 main.py")
    parser.add_argument("--status", action="store_true", help="查看当前部署状态")
    parser.add_argument("--list-refs", action="store_true", help="列出远程分支与 Tag")
    parser.add_argument("--install-deps", action="store_true", help="部署后安装/更新 requirements.txt 依赖")
    parser.add_argument("--china", action="store_true", help="安装依赖时使用阿里云国内 PyPI 镜像")
    parser.add_argument("--proxy", default=os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY"),
                        help="HTTP(S) 代理地址；不传时跟随系统代理（环境变量 + Windows 系统设置）")
    parser.add_argument("--mirror", default="", help="GitHub 下载加速前缀（如 https://gh-proxy.com/）")
    args = parser.parse_args()

    root = _app_root()
    migrate_launcher_repo(root)
    state = _load_state(root)
    repo = _normalize_repo(args.repo) if args.repo else state["repo"]

    if args.status:
        print(json.dumps(state, ensure_ascii=False, indent=2))
        others = [n for n in ("repo", "branch", "tag", "commit", "auto", "launch",
                              "list_refs", "install_deps") if getattr(args, n, None)]
        if others:
            print("[INFO] --status 只查看状态，其余参数已忽略：" + ", ".join(others))
        return

    # --repo 单独给出而没有 ref 时，旧 state 的 ref 会被拿到新仓库上查询（必然 404），
    # 直接报错要求补齐，而不是沿用旧 ref；--list-refs 只查列表，不需要 ref
    if args.repo and not (args.branch or args.tag or args.commit) and not args.list_refs:
        parser.error("--repo 需要配合 --branch / --tag / --commit 一起指定目标版本")

    if args.list_refs:
        branches, tags = list_remote_refs(repo, proxy=args.proxy)
        print(f"仓库：{repo}")
        print("Branches:", ", ".join(branches) if branches else "(无)")
        print("Tags:", ", ".join(tags) if tags else "(无)")
        return

    if (not args.repo and not args.branch and not args.tag and not args.commit
            and not args.auto and not args.launch and not args.install_deps):
        _interactive_menu(root, proxy=args.proxy, mirror=args.mirror)
        return

    force = not args.auto
    try:
        if args.branch:
            deploy_ref(root, repo, "branch", args.branch, proxy=args.proxy, mirror=args.mirror, force=force)
        elif args.tag:
            deploy_ref(root, repo, "tag", args.tag, proxy=args.proxy, mirror=args.mirror, force=force)
        elif args.commit:
            deploy_ref(root, repo, "commit", args.commit, proxy=args.proxy, mirror=args.mirror, force=force)
        elif args.auto or args.repo:
            deploy_ref(root, repo, state.get("ref_type", "branch"), state.get("ref", DEFAULT_BRANCH),
                       proxy=args.proxy, mirror=args.mirror, force=force)
    except Exception as e:
        if args.auto and args.launch:
            print(f"[WARN] 自动更新检查失败（继续启动本地版本）：{e}")
        else:
            raise

    if args.install_deps:
        install_deps(root, china=args.china, proxy=args.proxy)

    if args.launch:
        main_py = os.path.join(root, "main.py")
        if os.path.exists(main_py):
            print("正在启动 ok-Onmyoji ...")
            subprocess.Popen([sys.executable, main_py], cwd=root)
        else:
            print("[WARN] 未找到 main.py，无法启动")


if __name__ == "__main__":
    main()
