#!/usr/bin/env python3
"""fetch_attachments.py — 取回邮件附件（不走浏览器下载通道）

原理：
    在页面上下文里 fetch 附件 URL（带浏览器 Cookie），把 ArrayBuffer 转 base64，
    再按块 evaluate 取回，本地 base64 解码写盘。

    为什么不用 `bsk download`：在同一个锚点上反复触发下载会重复拿到同一份响应
    （表现为"一直下同一个文件"），详见 README §5。

用法：
    python fetch_attachments.py --session <sid> --json ./out/emails.json --out ./attachments_raw

产出：
    <out>/a000.doc …        原始附件（临时 ASCII 名）
    <out>/att_map.json      索引：{idx, mail_index, seq, name, size, path, state, header}
"""

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time

BSK = os.environ.get("BSK", "bsk")
ENV = dict(os.environ, BSK_AUTO_START="0")
CHUNK = 160000

MAGIC = [
    (b"\xd0\xcf\x11\xe0", "doc/xls/ppt (OLE2)"),
    (b"PK\x03\x04", "zip/docx/xlsx/apk"),
    (b"%PDF", "pdf"),
    (b"\xff\xd8", "jpeg"),
    (b"\x89PNG", "png"),
    (b"GIF8", "gif"),
    (b"<?ph", "php"),
    (b"Rar!", "rar"),
    (b"7z\xbc\xaf", "7z"),
]


def guess_header(path):
    try:
        head = open(path, "rb").read(8)
    except OSError:
        return ""
    for sig, name in MAGIC:
        if head.startswith(sig):
            return name
    if all(32 <= b < 127 or b in (9, 10, 13) for b in head):
        return "text"
    return "unknown"


def run(args, timeout=300):
    try:
        p = subprocess.run([BSK] + args, capture_output=True, text=True, env=ENV,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return p.stdout
    except subprocess.TimeoutExpired:
        return '{"code":"timeout"}'


def ev(session, expr, timeout="180s", tries=3):
    last = ""
    for _ in range(tries):
        d = json.loads(run(["evaluate", expr, "--session", session, "--unverified",
                            "--json", "--timeout", timeout]))
        if d.get("ok"):
            return d["value"]
        last = json.dumps(d, ensure_ascii=False)[:300]
        run(["sync", "--session", session, "--json"], 120)
        time.sleep(2)
    raise RuntimeError("evaluate failed: " + last)


FETCH_TPL = (
    "(async()=>{const url=__URL__;"
    "const r=await fetch(url,{credentials:'include'});"
    "const b=new Uint8Array(await r.arrayBuffer());"
    "let s='';const C=32768;"
    "for(let k=0;k<b.length;k+=C){s+=String.fromCharCode.apply(null,b.subarray(k,Math.min(k+C,b.length)));}"
    "window.__B64=window.__B64||{};window.__B64[__IDX__]=btoa(s);"
    "return {size:b.length,b64:window.__B64[__IDX__].length,ct:r.headers.get('content-type')||''}})()"
)


def fetch_one(session, idx, url):
    meta = ev(session, FETCH_TPL
              .replace("__URL__", json.dumps(url, ensure_ascii=False))
              .replace("__IDX__", str(idx)))
    parts, start = [], 0
    while start < meta["b64"]:
        s = ev(session, "window.__B64[%d].substr(%d,%d)" % (idx, start, CHUNK))
        if not s:
            break
        parts.append(s)
        start += len(s)
    raw = base64.b64decode("".join(parts))
    return raw, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--json", default="./out/emails.json")
    ap.add_argument("--out", default="./attachments_raw")
    ap.add_argument("--limit", type=int, default=0, help="只下前 N 个（调试用）")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    data = json.load(open(a.json, encoding="utf-8"))

    todo = []
    for m in data["mails"]:
        for att in m.get("attachments") or []:
            todo.append((m["index"], att))
    if a.limit:
        todo = todo[:a.limit]

    if not todo:
        print("没有附件")
        return 0

    results = []
    for i, (mi, att) in enumerate(todo):
        ext = os.path.splitext(att["name"])[1]
        if not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", ext or ""):
            ext = ".bin"
        dest = os.path.join(a.out, "a%03d%s" % (i, ext))

        state, got = "failed", None
        if os.path.isfile(dest) and os.path.getsize(dest) == att["size"]:
            state, got = "cached", att["size"]
        else:
            url = att.get("download_url") or ""
            if url.startswith("/"):
                # 相对地址必须拼成同源绝对地址
                url = "https://wx.mail.qq.com" + url
            try:
                raw, meta = fetch_one(a.session, i, url)
                if len(raw) != att["size"]:
                    raise RuntimeError("size %d != %d" % (len(raw), att["size"]))
                with open(dest, "wb") as f:
                    f.write(raw)
                state, got = "ok", len(raw)
            except Exception as e:
                print("  [%d] %s 失败: %s" % (i, att["name"][:30], str(e)[:120]), file=sys.stderr)

        results.append({
            "idx": i, "mail_index": mi, "seq": att.get("seq", 1),
            "name": att["name"], "size": att["size"],
            "path": dest if got else None, "state": state,
            "header": guess_header(dest) if got else ""
        })
        print("[%d] %s %s %s" % (i, att["name"][:36], att["size"], state), flush=True)

    json.dump(results, open(os.path.join(a.out, "att_map.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    ok = sum(1 for r in results if r["state"] in ("ok", "cached"))
    bad = [r for r in results if r["state"] == "failed"]
    print("DONE ok=%d failed=%d total=%d" % (ok, len(bad), len(results)))
    if bad:
        print("失败清单：", [(r["mail_index"], r["name"]) for r in bad], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
