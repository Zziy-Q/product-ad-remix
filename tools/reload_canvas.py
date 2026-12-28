"""重新加载本机画布送审规则。只在无运行中任务时替换同一入口的独立进程。"""
import argparse
from collections import Counter
import json
from pathlib import Path
import os
import signal
import subprocess
import time
from urllib.request import build_opener, ProxyHandler

ADDRESS = "http://127.0.0.1:41874/review/list"
IDLE = {"ready", "completed", "failed", "blocked", "superseded", "simulated"}


def listener():
    result = subprocess.run(["/usr/sbin/lsof", "-nP", "-t", "-iTCP:41874", "-sTCP:LISTEN"],
                            text=True, capture_output=True)
    if result.returncode == 1 and not result.stdout and not result.stderr:
        return None
    result.check_returncode()
    pid, = result.stdout.split()
    return int(pid)


def inventory():
    with build_opener(ProxyHandler({})).open(ADDRESS, timeout=5) as response:
        rows = json.load(response)["items"]
    return {r["id"]: r["status"] for r in rows}


def reload(target, apply):
    server = target / "视频工具链/无限画布送审/画布服务.py"
    if not server.is_file() or server.resolve() != server:
        raise ValueError("请使用画布实际仓根")
    pid = listener()
    if not pid:
        print("当前没有画布进程。下次启动时加载新规则。")
        return
    command = subprocess.check_output(["ps", "-p", str(pid), "-o", "args="], text=True).strip()
    if not command.endswith(" -B " + str(server)):
        raise ValueError("当前端口的启动方式不同，未切换服务")
    before = inventory()
    print("切换前", dict(Counter(before.values())))
    if not set(before.values()) <= IDLE:
        raise ValueError("存在正在确认、生成或跟踪的任务，未切换服务")
    if not apply:
        print("仅预演。切换时临时确认凭证会失效，已保存的记录保留。")
        return
    if listener() != pid or inventory() != before:
        raise ValueError("服务或记录发生变化，请重新核对")
    os.kill(pid, signal.SIGTERM)
    for _ in range(50):
        if not listener():
            break
        time.sleep(.1)
    else:
        raise RuntimeError("端口尚未释放，未启动第二个进程")
    logdir = target.parent / "商品换款版本备份"
    logdir.mkdir(exist_ok=True)
    with (logdir / "画布运行.log").open("ab") as log:
        proc = subprocess.Popen(["/usr/bin/python3", "-B", str(server)], cwd=target,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    for _ in range(50):
        if proc.poll() is not None:
            raise RuntimeError("画布启动失败，请查看画布运行日志并按版本记录恢复")
        if listener() == proc.pid:
            after = inventory()
            if set(before) != set(after):
                raise RuntimeError("记录清单发生变化，请核对")
            print("切换后", dict(Counter(after.values())))
            return
        time.sleep(.1)
    raise RuntimeError("请核对本机画布监听状态")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    reload(args.target, args.apply)
