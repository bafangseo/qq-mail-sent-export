#!/usr/bin/env python3
"""pull_files.py — 把页面里的 window.__FILES 分块取回本地

为什么不用 `bsk download`：
    在同一个锚点上反复触发下载会重复拿到同一份响应（详见 README §5），
    而且正文/JSON 这类文本本来就有更简单的通道 —— 分块读字符串。

用法：
    python pull_files.py --session <sid> --out ./out

依赖：bsk（路径可用环境变量 BSK 覆盖），只用标准库。
"""

import argparse
import json
import os
import subprocess
import sys
import time

BSK = os.environ.get("BSK", "bsk")
CHUNK = 160000          # 单个 evaluate 回传的字符数，16 万实测稳定
ENV = dict(os.environ, BSK_AUTO_START="0")


def run(args, timeout=600):
    try:
        p = subprocess.run([BSK] + args, capture_output=True, text=True, env=ENV,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return p.stdout
    except subprocess.TimeoutExpired:
        return '{"code":"timeout"}'


def ev(session, expr, timeout="180s", tries=4):
    last = ""
    for _ in range(tries):
        d = json.loads(run(["evaluate", expr, "--session", session, "--unverified",
                            "--json", "--timeout", timeout]))
        if d.get("ok"):
            return d["value"]
        last = json.dumps(d, ensure_ascii=False)[:300]
        # 上一次动作被中断会在 WAL 里留悬空记录，先 sync 结掉
        run(["sync", "--session", session, "--json"], 120)
        time.sleep(2)
    raise RuntimeError("evaluate failed: " + last)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--out", default="./out")
    ap.add_argument("--chunk", type=int, default=CHUNK)
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)

    idx = 0
    while True:
        meta = ev(a.session, "(()=>{const k=Object.keys(window.__FILES||{});"
                              "return {name:k[%d]||null,len:(window.__FILES[k[%d]]||'').length}})()" % (idx, idx))
        if not meta["name"]:
            break
        name, total = meta["name"], meta["len"]

        parts, start = [], 0
        while start < total:
            v = ev(a.session, "(()=>{const n=window.__FILES[Object.keys(window.__FILES)[%d]];"
                              "const s=n.substr(%d,%d);return {s:s,len:s.length}})()"
                   % (idx, start, a.chunk))
            parts.append(v["s"])
            start += v["len"]
            if v["len"] == 0:
                break

        text = "".join(parts)
        if len(text) != total:
            print("WARN 长度不符 %s: %d != %d" % (name, len(text), total), file=sys.stderr)

        path = os.path.join(a.out, name)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print("wrote", path, len(text), "chars")
        idx += 1

    if idx == 0:
        print("没有取到任何文件：确认 03-build-files.js 已经跑过（window.__FILES 存在）", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
