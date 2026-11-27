# AGENTS.md · 执行契约

给 AI agent 的精简版。完整说明见 `README.md`。

## 目标

把用户 QQ 邮箱「已发送」文件夹里的全部邮件（正文 + 附件 + 收发件人 + 时间）
导出成本地文件：`邮件索引.md`、`已发送邮件合集.md`、`mails/*.md`、`emails.json`、`attachments/*`。

## 硬性约束

1. **只动用户自己的账号**。所有请求必须在 `wx.mail.qq.com` 页面上下文里 `fetch`（带 `credentials:'include'`）。
2. **不要用 `bsk download` 落 `.md/.json`，也不要用它批量下附件**。它会在同一个锚点上重复下同一个文件。
   文件内容用 `evaluate` 分块取字符串；附件用 `fetch → base64 → 分块`。
3. **`sid` 只用于当次请求**。任何落盘文件里 `sid=` 必须为 0 次。
4. **正文不要回传给 AI 的对话**。页面里拼好，只把统计（数量/大小/失败列表）返回。
5. 请求要有间隔（≥200ms）。看到 `head.ret = -20003` 是软限流，退避重试，不要当成邮件不存在。

## 执行顺序

```bash
BSK_AUTO_START=0 bsk status --json                                  # instance_id
BSK_AUTO_START=0 bsk session start --browser <id> --json            # session_id
BSK_AUTO_START=0 bsk tab list --session <sid> --json                # 从用户标签页 URL 取 sid
BSK_AUTO_START=0 bsk navigate "https://wx.mail.qq.com/home/index?sid=<SID>#/list/3" --session <sid>

BSK_AUTO_START=0 bsk evaluate --session <sid> --unverified --json --timeout 300s "$(cat scripts/01-collect-list.js)"
BSK_AUTO_START=0 bsk evaluate --session <sid> --unverified --json --timeout 900s "$(cat scripts/02-fetch-mails.js)"
BSK_AUTO_START=0 bsk evaluate --session <sid> --unverified --json --timeout 300s "$(cat scripts/03-build-files.js)"

python scripts/pull_files.py --session <sid> --out ./out
python scripts/fetch_attachments.py --session <sid> --json ./out/emails.json --out ./attachments_raw
python scripts/build_folder.py --raw ./out --attachments ./attachments_raw --dest "<目标目录>"

BSK_AUTO_START=0 bsk session stop <sid>
```

## 验收（不满足不许收工）

- `window.__MAILS.length == body.total_num`
- `mail === null` 的条数 == 0
- 每个附件 `实际字节数 == 接口 size`
- 导出文件里 `sid=` 出现 0 次
- 正文为空的邮件在导出里标注了原因

## 出错时的动作

| 报错 | 动作 |
| --- | --- |
| `requires an unused strict observation` | 用 `--unverified`，或每次 evaluate 前 `cooperate sync` 取顶层 `observation_id` |
| `User activity revoked this action` | `bsk cooperate wait` 等用户交回控制权 |
| `mutating action blocked … uncertain side effect` | 先 `bsk sync`（不是 `cooperate sync`）结掉悬空动作 |
| 大量 `ret = -20003` | 重跑 `02-fetch-mails.js`（只补缺失的），加大间隔 |
| 附件大小对不上 | 检查是不是走了 `bsk download`，改 `fetch_attachments.py` |
