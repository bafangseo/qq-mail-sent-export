#!/usr/bin/env python3
"""build_folder.py — 把 emails.json（+ 已下载的附件）拼成最终导出目录

产出：
    <dest>/
      ├── 说明.md              本包说明
      ├── 邮件索引.md          一页表格总览
      ├── 已发送邮件合集.md    全部正文
      ├── mails/001-*.md       每封一个文件
      ├── attachments/        附件（NNN-K-原名）
      └── emails.json         结构化数据（已清洗 sid）

用法：
    python build_folder.py --raw ./out --attachments ./attachments_raw --dest "D:/导出/QQ邮箱已发送"
"""

import argparse
import json
import os
import re
import shutil
import sys

SID_RE = re.compile(r"([?&])sid=[A-Za-z0-9_\-]+")


def scrub(text):
    """清掉会话令牌：任何落盘文件里 sid= 都必须是 0 次。"""
    if not text:
        return text
    t = SID_RE.sub(r"\1", text).replace("?&", "?").replace("&&", "&")
    return re.sub(r"[?&](?=[)\]\s]|$)", "", t)


def safe_name(s, n=60):
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", s).strip()
    return (re.sub(r"\s+", " ", s)[:n].strip() or "未命名")


def human_size(n):
    return "%.0f KB" % (n / 1024) if n < 1048576 else "%.1f MB" % (n / 1048576)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="./out", help="emails.json 所在目录")
    ap.add_argument("--attachments", default="./attachments_raw", help="att_map.json 所在目录")
    ap.add_argument("--dest", required=True)
    a = ap.parse_args()

    src = os.path.join(a.raw, "emails.json")
    data = json.load(open(src, encoding="utf-8"))
    mails = data["mails"]

    att_map = {}
    amp = os.path.join(a.attachments, "att_map.json")
    if os.path.isfile(amp):
        for r in json.load(open(amp, encoding="utf-8")):
            att_map[(r["mail_index"], r["seq"])] = r

    os.makedirs(a.dest, exist_ok=True)
    mdir, adir = os.path.join(a.dest, "mails"), os.path.join(a.dest, "attachments")
    for d in (mdir, adir):
        if os.path.isdir(d):
            shutil.rmtree(d)
        os.makedirs(d)

    copied = 0
    missing = []

    # 1) 正文清洗 + 附件落地
    for m in mails:
        m["content_md"] = scrub(m.get("content_md"))
        m["digest"] = scrub(m.get("digest"))
        m["images"] = [scrub(u) for u in (m.get("images") or [])]

        if not m["content_md"].strip():
            m["content_md"] = ("（正文为空）" if not m["attachments"]
                               else "（正文为空，该邮件仅含附件，见下方附件列表）")

        for att in m["attachments"]:
            att["download_url"] = scrub(att.get("download_url"))
            rec = att_map.get((m["index"], att.get("seq", 1)))
            if rec and rec.get("path") and os.path.isfile(rec["path"]):
                fn = "%03d-%d-%s" % (m["index"], att.get("seq", 1), safe_name(att["name"]))
                shutil.copyfile(rec["path"], os.path.join(adir, fn))
                att["local_file"] = "attachments/" + fn
                att["size"] = os.path.getsize(os.path.join(adir, fn))
                copied += 1
            else:
                att["local_file"] = None
                missing.append((m["index"], att["name"]))

    acc = data.get("account") or ""
    nick = data.get("nick") or ""
    span = "%s ~ %s" % (mails[-1]["date"], mails[0]["date"]) if mails else "-"
    att_total = sum(len(m["attachments"]) for m in mails)

    # 2) 说明.md
    open(os.path.join(a.dest, "说明.md"), "w", encoding="utf-8", newline="\n").write("\n".join([
        "# QQ 邮箱「已发送」导出包", "",
        "| 项 | 内容 |", "| --- | --- |",
        "| 账号 | %s（%s） |" % (acc, nick),
        "| 文件夹 | 已发送 |",
        "| 邮件数量 | %d 封 |" % len(mails),
        "| 时间跨度 | %s |" % span,
        "| 正文总量 | 约 %d 字 |" % sum(len(m["content_md"]) for m in mails),
        "| 附件 | %d 个，已下载 %d 个 |" % (att_total, copied),
        "| 导出时间 | %s |" % data.get("exported_at", "")[:19].replace("T", " "), "",
        "## 文件", "",
        "| 路径 | 用途 |", "| --- | --- |",
        "| `邮件索引.md` | 一页表格：序号/时间/主题/收件人/附件数/正文字数/链接 |",
        "| `已发送邮件合集.md` | 主文件：目录 + 全部正文 |",
        "| `mails/NNN-*.md` | 每封一个独立文件 |",
        "| `attachments/NNN-K-原名` | 真实附件，NNN 为邮件序号，K 为该邮件内第几个 |",
        "| `emails.json` | 结构化数据，附件含 `local_file` 本地路径 |", "",
        "## 给 AI 的用法", "",
        "1. 先读 `邮件索引.md` 建立全貌（最省 token）。",
        "2. 需要细节 → 打开 `mails/` 对应文件，或在合集里全文检索。",
        "3. 需要程序化处理 → 读 `emails.json`。", "",
        "> 所有 URL 中的 `sid` 会话参数已清除；导出物含个人通信内容，请自行保管。",
    ]) + "\n")

    # 3) 合集
    L = ["# %s「已发送」邮件导出" % acc, "",
         "- 账号：%s（%s）" % (acc, nick),
         "- 邮件总数：%d 封" % len(mails),
         "- 时间范围：%s" % span, "",
         "## 目录", ""]
    for m in mails:
        L.append("%d. %s ｜ %s ｜ 收件人：%s%s" % (
            m["index"], m["date"][:10], m["subject"].replace("\n", " "),
            m["to"] or "（无）",
            " ｜ 附件 %d" % len(m["attachments"]) if m["attachments"] else ""))
    L += ["", "---", ""]
    for m in mails:
        L += ["## %d. %s" % (m["index"], m["subject"].replace("\n", " ")), "",
              "- **时间**：%s（UTC+8）" % m["date"],
              "- **发件人**：%s" % (m["from"] or "（未知）"),
              "- **收件人**：%s" % (m["to"] or "（无）")]
        if m["cc"]:
            L.append("- **抄送**：%s" % m["cc"])
        L.append("- **大小**：%.0f KB" % (m["size_bytes"] / 1024))
        if m["attachments"]:
            L.append("- **附件**：")
            for att in m["attachments"]:
                if att.get("local_file"):
                    L.append("  - [`%s`](%s)（%s）" % (att["name"], att["local_file"], human_size(att["size"])))
                else:
                    L.append("  - `%s`（%s，未下载）" % (att["name"], human_size(att["size"])))
        else:
            L.append("- **附件**：无")
        L += ["", m["content_md"], "", "---", ""]
    open(os.path.join(a.dest, "已发送邮件合集.md"), "w", encoding="utf-8", newline="\n").write("\n".join(L))

    # 4) 索引 + 单封
    I = ["# 已发送邮件索引（%s）" % acc, "",
         "共 %d 封，按时间倒序（最新在前）。" % len(mails), "",
         "| # | 时间 | 主题 | 收件人 | 附件 | 正文字数 | 文件 |",
         "| --- | --- | --- | --- | --- | --- | --- |"]
    for m in mails:
        fn = "%03d-%s.md" % (m["index"], safe_name(m["subject"], 40))
        m["file"] = fn
        I.append("| %d | %s | %s | %s | %d | %d | [%s](mails/%s) |" % (
            m["index"], m["date"],
            m["subject"].replace("\n", " ").replace("|", "\\|"),
            (m["to"] or "").replace("|", "\\|"),
            len(m["attachments"]), len(m["content_md"]), fn, fn))

        P = ["# %s" % m["subject"].replace("\n", " "), "",
             "- 序号：%d" % m["index"],
             "- 时间：%s（UTC+8）" % m["date"],
             "- 发件人：%s" % (m["from"] or "（未知）"),
             "- 收件人：%s" % (m["to"] or "（无）")]
        if m["cc"]:
            P.append("- 抄送：%s" % m["cc"])
        P.append("- 大小：%.0f KB" % (m["size_bytes"] / 1024))
        if m["attachments"]:
            P.append("- 附件：")
            for att in m["attachments"]:
                if att.get("local_file"):
                    P.append("  - [%s](../%s)（%s）" % (att["name"], att["local_file"], human_size(att["size"])))
                else:
                    P.append("  - %s（%s，未下载）" % (att["name"], human_size(att["size"])))
        P += ["", "## 正文", "", m["content_md"] or "（空）"]
        if m["images"]:
            P += ["", "## 正文内嵌图片（外链）", ""] + ["- " + u for u in m["images"]]
        open(os.path.join(mdir, fn), "w", encoding="utf-8", newline="\n").write("\n".join(P) + "\n")

    open(os.path.join(a.dest, "邮件索引.md"), "w", encoding="utf-8", newline="\n").write("\n".join(I))

    # 5) 结构化数据（清洗后）
    json.dump(data, open(os.path.join(a.dest, "emails.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    print("done ->", a.dest)
    print("mails: %d | attachments copied: %d | missing: %d"
          % (len(mails), copied, len(missing)))
    if missing:
        print("未落地附件：", missing[:5], file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
