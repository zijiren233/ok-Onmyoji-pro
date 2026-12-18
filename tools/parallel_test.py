"""并行跑全量测试：按模块分片给 N 个 worker 子进程，片内用 unittest 串行执行。

- 并行单元是测试模块：worker 只 import 一次框架（ok/PySide6 等重依赖的导入成本按片摊销）；
- 分片按上一轮的每模块耗时做 LPT 贪心（重模块先派、派给累计最轻的 worker），耗时缓存在
  系统临时目录、不入仓库；首跑无缓存时退化为按名轮转，跑完即建立缓存；
- 结果落盘：汇总报告写入 logs/parallel_test_report.txt（每次运行覆盖，终端滚屏/会话
  中断后仍可查）；每个 worker 的完整输出同步写入 logs/parallel_test_shard<i>.log，
  中断（Ctrl+C）时已产出内容也留在盘上；
- 结束后打印总耗时与每模块耗时排行（定位慢模块，便于后续拆分/优化），失败的 worker
  完整回放其输出；
- 用法：python tools/parallel_test.py [-j 8] [模块名子串...]；-j 1 即单 worker 全量（仍分模块计时）。
"""
import argparse
import glob
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS_DIR = os.path.join(ROOT, 'logs')
REPORT_PATH = os.path.join(LOGS_DIR, 'parallel_test_report.txt')
# 耗时缓存：随仓库路径区分（多仓库共用临时目录），改测试内容导致的偏差随下轮自动覆盖
TIMINGS_PATH = os.path.join(os.environ.get('TEMP', tempfile.gettempdir()),
                            f'omj_test_timings_{hashlib.md5(ROOT.encode()).hexdigest()[:12]}.json')


class _Tee:
    """同时写终端 stderr 与分片日志文件（ok 框架日志走 stdout，不进来）。"""

    def __init__(self, *streams):
        self.streams = streams

    def write(self, s):
        for stream in self.streams:
            stream.write(s)
        return len(s)

    def flush(self):
        for stream in self.streams:
            stream.flush()


def worker_main(mods, out_path, log_path):
    """跑完分到的模块，计时 JSON 写到 out_path、完整输出同步落盘 log_path，退出码=是否有失败。"""
    # 脚本方式启动时 sys.path[0] 是 tools/，补仓库根让 tests 包可导入
    sys.path.insert(0, ROOT)
    import unittest
    rows = []
    failed = False
    with open(log_path, 'w', encoding='utf-8', errors='replace') as log:
        stream = _Tee(sys.stderr, log)
        for mod in mods:
            t0 = time.perf_counter()
            suite = unittest.defaultTestLoader.loadTestsFromName(mod)
            result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
            rows.append({'mod': mod, 'secs': round(time.perf_counter() - t0, 2),
                         'tests': result.testsRun, 'failed': not result.wasSuccessful()})
            failed |= not result.wasSuccessful()
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(rows, f)
    return 1 if failed else 0


def lpt_shards(mods, jobs):
    """按上一轮耗时做 LPT 贪心：重模块先派、派给累计最轻的 worker；无缓存按名轮转。"""
    shards = [[] for _ in range(jobs)]
    loads = [0.0] * jobs
    try:
        with open(TIMINGS_PATH, encoding='utf-8') as f:
            cached = json.load(f)
    except (OSError, ValueError):
        cached = {}
    order = sorted(mods, key=lambda m: (m not in cached, -cached.get(m, 0.0), m))
    for mod in order:
        i = loads.index(min(loads))
        shards[i].append(mod)
        loads[i] += cached.get(mod, 1.0)   # 新增模块无历史耗时按轻量估计
    return shards


def save_timings(rows):
    """本轮每模块耗时并入缓存，供下轮 LPT 分片平衡负载。"""
    try:
        with open(TIMINGS_PATH, encoding='utf-8') as f:
            cached = json.load(f)
    except (OSError, ValueError):
        cached = {}
    cached.update({r['mod']: r['secs'] for r in rows})
    try:
        with open(TIMINGS_PATH, 'w', encoding='utf-8') as f:
            json.dump(cached, f)
    except OSError:
        pass   # 缓存写失败不影响测试结果，下轮退化为轮转分片


def write_report(text):
    """汇总报告落盘 logs/parallel_test_report.txt（会话中断/终端滚屏丢失后仍可查）。"""
    try:
        os.makedirs(LOGS_DIR, exist_ok=True)
        with open(REPORT_PATH, 'w', encoding='utf-8', errors='replace') as f:
            f.write(text)
    except OSError:
        pass   # 报告写失败不影响测试结果本身


def main():
    ap = argparse.ArgumentParser(description='按模块并行执行 tests/ 全量测试')
    ap.add_argument('-j', '--jobs', type=int, default=min(os.cpu_count() or 4, 12),
                    help='worker 进程数（默认 CPU 数与 12 取小）')
    ap.add_argument('patterns', nargs='*', help='只跑模块名含这些子串的测试模块')
    args = ap.parse_args()

    mods = sorted('tests.' + os.path.basename(p)[:-3]
                  for p in glob.glob(os.path.join(ROOT, 'tests', 'test_*.py')))
    if args.patterns:
        mods = [m for m in mods if any(pat in m for pat in args.patterns)]
    if not mods:
        print('没有匹配的测试模块', file=sys.stderr)
        return 2
    jobs = min(max(1, args.jobs), len(mods))
    shards = lpt_shards(mods, jobs)

    t0 = time.perf_counter()
    handles = []
    for _ in shards:
        fd, path = tempfile.mkstemp(prefix='omj_test_')
        os.close(fd)   # Windows 下不关句柄会导致父进程无法删除该文件
        handles.append((fd, path))
    os.makedirs(LOGS_DIR, exist_ok=True)
    shard_logs = [os.path.join(LOGS_DIR, f'parallel_test_shard{i}.log') for i in range(len(shards))]
    procs = [subprocess.Popen([sys.executable, os.path.abspath(__file__), '--worker',
                               '--out', path, '--log', log, *shard],
                              cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
             for shard, (_, path), log in zip(shards, handles, shard_logs, strict=True)]
    rows, failed_outputs = [], []
    try:
        for shard, (_, path), proc in zip(shards, handles, procs, strict=True):
            _, err = proc.communicate()
            if proc.returncode != 0:
                failed_outputs.append((shard[0], err.decode(errors='replace')))
            with open(path, encoding='utf-8') as f:
                rows.extend(json.load(f))
            os.remove(path)
    except KeyboardInterrupt:
        for proc in procs:
            proc.terminate()
        write_report(f"并行测试被中断 {time.strftime('%Y-%m-%d %H:%M:%S')}（-j {jobs}）\n"
                     f"已产出分片输出见 logs/parallel_test_shard*.log\n")
        raise
    wall = time.perf_counter() - t0
    save_timings(rows)

    failed = [r for r in rows if r['failed']]
    lines = [f"时间 {time.strftime('%Y-%m-%d %H:%M:%S')}  parallel_test -j {jobs}"
             f"{' ' + ' '.join(args.patterns) if args.patterns else ''}",
             '=' * 60]
    for mod, secs in sorted(((r['mod'], r['secs']) for r in rows), key=lambda kv: -kv[1]):
        mark = 'FAIL' if any(f['mod'] == mod for f in failed) else '    '
        lines.append(f"{mark}  {secs:6.1f}s  {mod}")
    lines += ['=' * 60,
              f"{len(rows)} 个模块 / {sum(r['tests'] for r in rows)} 个用例，"
              f"并行 wall {wall:.1f}s（-j {len(shards)}），失败模块 {len(failed)} 个"]
    for head, output in failed_outputs:
        lines += [f"\n----- 失败 worker（首个模块 {head}）输出 -----", output]
    report = '\n'.join(lines) + '\n'
    print(f"\n{report}")
    write_report(report)
    print(f"结果已写入 {REPORT_PATH}（分片完整输出 logs/parallel_test_shard*.log）")
    return 1 if failed or failed_outputs else 0


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--worker':
        out_at = sys.argv.index('--out')
        log_at = sys.argv.index('--log')
        skip = {out_at, out_at + 1, log_at, log_at + 1}
        out_path = sys.argv[out_at + 1]
        log_path = sys.argv[log_at + 1]
        mods = [a for i, a in enumerate(sys.argv) if i >= 2 and i not in skip]
        sys.exit(worker_main(mods, out_path, log_path))
    sys.exit(main())
