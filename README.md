# 让 AI 全自动导出 QQ 邮箱发件箱的邮件内容

> 一份**写给 AI 读的 SOP**：把 QQ 邮箱「已发送」里的全部邮件（正文 + 附件 + 收发件人 + 时间），
> 用浏览器自动化一次性导出成 AI 好读的文件（Markdown / JSON / 原始附件）。
>
> 只导出**你自己账号**的邮件。所有请求都发生在你自己浏览器的登录态里，数据不经任何第三方服务器。

- 适用对象：能操控浏览器（CDP / 扩展）的 AI agent，或愿意照步骤自己点的人。
- 实测规模：单个文件夹 **180+ 封、25 万字正文、30 个附件（10 MB）**，单轮 3～6 分钟跑完。
- 输出形态：`邮件索引.md`（一页总览）+ `已发送邮件合集.md`（全文）+ `mails/*.md`（单封）+ `emails.json`（结构化）+ `attachments/*`（真实附件）。

---

## 0. 给 AI 的执行摘要（TL;DR）

如果你是有浏览器控制权的 AI，按这个顺序做：

```text
前置：用户的 Chrome 已登录 QQ 邮箱（wx.mail.qq.com），browser-skill(bsk) 扩展已连接。

1. BSK_AUTO_START=0 bsk status --json                 # 取 browsers[0].instance_id
2. BSK_AUTO_START=0 bsk session start --browser <id> --json        # 取 session_id
3. bsk tab list --session <sid> --json                # 从用户已开的邮箱标签页 URL 里读 sid
4. bsk navigate "https://wx.mail.qq.com/home/index?sid=<SID>#/list/3" --session <sid>
5. evaluate scripts/01-collect-list.js                # → window.__MAILS（全部邮件的元信息）
6. evaluate scripts/02-fetch-mails.js                 # → 逐封补正文到 window.__MAILS[i].mail
7. evaluate scripts/03-build-files.js                 # → window.__FILES = {emails.json}（单一数据源）
8. python scripts/pull_files.py                       # 分块把 __FILES 取回本地（不要用 bsk download）
9. python scripts/fetch_attachments.py                # 附件的字节走 fetch + base64，不用下载通道
10. python scripts/build_folder.py                    # 从 JSON 拼索引/合集/单封/附件，并清掉 sid
11. bsk session stop <sid>
```

硬性验收（不满足就不要说“导完了”）：

- `window.__MAILS.length` == 列表接口返回的 `body.total_num`。
- `window.__MAILS` 里 `mail === null` 的条数 == 0（若不为 0，先跑补抓，见 §6 限流）。
- 每个附件落地后 `文件字节数 == 接口给的 size`。
- 导出文本里 `sid=` 出现 **0 次**（会话令牌不能落盘）。
- 正文为空的邮件必须逐条标注原因（纯附件 / 纯图片），不能悄悄留空。

---

## 1. 先排除三条看起来可行、实际走不通的路

| 做法 | 结果 |
| --- | --- |
| 逐封点开邮件、复制页面文字 | 一封一封点，180 封要点 180 次，且复制会丢表格结构。 |
| 用邮箱自带的「导出邮件」功能 | 只能导单封 `.eml`，且要手工勾选；批量场景不可用。 |
| 拿浏览器 Cookie 在本地 `curl` 接口 | 拿不到：接口要求页面上下文的 `sid` + 同源 Cookie，本地拼不齐。 |
| `bsk download` 点下载链接取附件 | **会造成重复下载同一个文件**（§5 有完整说明），不要走。 |

**真正有效的一条**：在页面上下文里 `fetch` 邮箱的**内部 JSON 接口**（§4），
一次循环取完列表和正文；附件字节用 `fetch → base64 → 分块回传`（§5）。

---

## 2. 环境

### 2.1 必需

1. **Chrome / Edge**，且**已登录你要导出的那个 QQ 邮箱账号**（能正常打开「已发送」列表）。
2. **browser-skill (bsk) CLI + 浏览器扩展** —— 让 AI 借用你的登录态操作页面。
   - 项目与安装说明：<https://github.com/Tencent/BrowserSkill>
   - CLI 默认在 `~/.local/bin/bsk`（Windows 为 `bsk.exe`）；装完确认 `bsk --version`。
   - 扩展装好后要能连上：`bsk status --json` 的 `browsers` 数组非空。
3. **Python 3.8+**（只用标准库，不需要 pip 装东西）。
4. 一个能读文件、能跑 shell 的 AI agent（把本仓库的 `scripts/*` 喂给浏览器）。

### 2.2 可选替代

没有 bsk 也行，只要满足「在已登录的页面上下文里执行 JS」：

- Playwright：`connect_over_cdp` 连上你自己的 Chrome，`page.evaluate(js)`。
- Puppeteer / 任何 CDP 客户端同理。
- 手工作业：F12 打开邮箱 → Console 里粘贴 `scripts/*.js` → 逐个执行。

> 关键不是工具，而是**在 `wx.mail.qq.com` 的页面上下文里 `fetch`**：
> 这样 Cookie、同源、`sid` 全部天然满足。

### 2.3 守护进程的坑（Windows / 会被回收的宿主）

从 agent 的 shell 里启动 Chrome 会被宿主回收，浏览器窗口只能用户自己开。
bsk 守护进程要用后台任务常驻，之后每次调用都带 `BSK_AUTO_START=0`：

```bash
BSK_AUTO_START=0 bsk daemon start --foreground     # 放在不会被杀的后台任务里
BSK_AUTO_START=0 bsk status --json                 # 另一个终端里验证
```

---

## 3. 全流程（逐阶段）

### Phase 1 · 建会话

```bash
BSK_AUTO_START=0 bsk status --json                        # 记下 browsers[0].instance_id
BSK_AUTO_START=0 bsk session start --browser <id> --json   # 记下 session_id
```

> **不要用 `tab borrow` 借用户已经开着的标签页**：它要用户在弹窗里点确认，实测极易超时。
> 自己 `navigate` 一个 agent 标签页即可 —— 同一个浏览器 profile 共享 Cookie。

### Phase 2 · 拿到 sid，打开「已发送」

QQ 邮箱网页版**每个会话都有一个 `sid`，藏在 URL 里**，接口请求必须带它。
最省事的取法：让用户把邮箱页开在那儿，然后

```bash
BSK_AUTO_START=0 bsk tab list --session <sid> --json
# 找到 "QQ邮箱" 那条 → 从 url 里截出 sid=XXXXXXXX
```

```bash
BSK_AUTO_START=0 bsk navigate "https://wx.mail.qq.com/home/index?sid=<SID>#/list/3" --session <sid>
```

- `#/list/3` 就是「已发送」；`#/list/1` 是收件箱。文件夹编号见 §4.1。
- 直接访问 `/home/index`（不带 `sid`）会被重定向到 `login_jump.html`，看起来像掉登录，其实只是少了 sid。

### Phase 3 · 收清单（`scripts/01-collect-list.js`）

```bash
BSK_AUTO_START=0 bsk evaluate --session <sid> --unverified --json --timeout 300s \
  "$(cat scripts/01-collect-list.js)"
```

脚本会：先 `POST /home/home` 拿账号身份（email / nick / uin），再翻页 `POST /list/maillist`
把全部邮件元信息收进 `window.__MAILS`，最后返回 `{account, total, pages}`。

> **`--unverified` 的用法**：邮箱页面 DOM 一直在变，严格观察（每次 `evaluate` 都要新的
> `cooperate sync` 观察 ID）会频繁报 `permission_denied` / `control_held_by_human`。
> 用 `--unverified` 让脚本自查前置条件，稳定得多。只有在需要点按钮时，才回到严格观察。

### Phase 4 · 抓正文（`scripts/02-fetch-mails.js`）

```bash
BSK_AUTO_START=0 bsk evaluate --session <sid> --unverified --json --timeout 900s \
  "$(cat scripts/02-fetch-mails.js)"
```

对每封邮件 `POST /read/readmail` 取完整内容（HTML 正文、收发件人、抄送、日期、附件清单）。

**必须节制请求频率**：邮箱有软限流，返回 `head.ret = -20003`。脚本内置 220ms 间隔 +
失败退避重试；如果仍有残留，再跑一遍同一个脚本即可（它只补 `mail === null` 的）。

返回体只报统计（成功数 / 失败数 / 剩余数），**正文一律不回传给 AI**。

### Phase 5 · 拼文件（`scripts/03-build-files.js`）

```bash
BSK_AUTO_START=0 bsk evaluate --session <sid> --unverified --json --timeout 300s \
  "$(cat scripts/03-build-files.js)"
```

在浏览器里把 HTML 正文转成 Markdown（表格转 Markdown 表格、链接保留原始 URL、图片保留外链），
生成 `window.__FILES = {"emails.json": "..."}` —— **只产出一份 JSON 作为单一数据源**，
索引 / 合集 / 单封 Markdown 交给 `build_folder.py` 从 JSON 生成，避免同一套拼装逻辑维护两遍。
**正文始终留在浏览器里，不经过 AI 的上下文。**

### Phase 6 · 落盘（`scripts/pull_files.py`）

```bash
python scripts/pull_files.py --session <sid> --out ./out
```

不要用 `bsk download` 落 `.md/.json`（§5 说明）。这里按 16 万字符一块
`evaluate` 取 `window.__FILES[i].substr(...)`，本地拼回文件、校验长度。

### Phase 7 · 附件（`scripts/fetch_attachments.py`）

```bash
python scripts/fetch_attachments.py --session <sid> --manifest att_manifest.json --out ./attachments_raw
```

清单来自 `emails.json` 里每封的 `attachments[]`。脚本在页面内 `fetch` 附件 URL，
转 base64 分块回传，本地解码写入，**逐个校验字节数 == 接口 size**，再抽查文件头（§5.3）。

### Phase 8 · 拼最终目录 + 收尾（`scripts/build_folder.py`）

```bash
python scripts/build_folder.py --raw ./out --attachments ./attachments_raw --dest "D:/导出/QQ邮箱已发送"
BSK_AUTO_START=0 bsk session stop <sid>
```

产出结构与验收见 §7、§8。

---

## 4. 关键事实（已逆向确认，省得重新试）

### 4.1 文件夹编号

```text
POST https://wx.mail.qq.com/list/folderlist     → body 里是各文件夹（收件箱/已发送/草稿…）的 id
```

常见值：`1` 收件箱、`3` 已发送。**别硬编码**，先用这个接口确认，再填 `dir=` / `dirid=`。

### 4.2 拿账号身份

```text
POST https://wx.mail.qq.com/home/home
body: language=zh&r=<随机数>&sid=<SID>
→ body.email / body.nick / body.uin
```

`/info/getuserinfo` 需要参数、`/ftn/userinfo` 会报 `bizid error`，都别用。

### 4.3 列表（分页）

```text
POST https://wx.mail.qq.com/list/maillist
Content-Type: application/x-www-form-urlencoded

dir=3&dirid=3&page_now=0&page_size=50&enable_topmail=false
&func=1&sort_type=1&sort_direction=1&language=zh&r=<随机数>&sid=<SID>
```

- 返回 `body.list[]`，每项含：`emailid`、`totime`、`subject`、`senders`、`receivers`、
  `size`、`maildigest`、`messageid`，**部分账号**还带 `normal_attach`（附件清单）。
- `body.total_num` 是总数，`body.unread_num` 是未读数。
- `page_now` 从 0 开始，单页最多 50；返回不足 50 条即到末尾。
- `sort_direction=1` 是**最新在前**；要正序就改成 `0`。

### 4.4 正文

```text
POST https://wx.mail.qq.com/read/readmail
body: mailid=<emailid>&func=1&language=zh&r=<随机数>&sid=<SID>
→ body.item
```

`body.item` 关键字段：

| 字段 | 说明 |
| --- | --- |
| `subject` | 主题（比列表里的可靠） |
| `from` | `{nick, email}` |
| `to.item[]` / `cc.item[]` | 收件人 / 抄送，每项 `{nick, email}` |
| `date.tdate` | 秒级时间戳（**时区按东八区**换算） |
| `content` | 正文 HTML；可能为空字符串或只有 `<div><br/></div>`（纯附件邮件） |
| `normal_attach[]` | 附件：`{name, size, type, download_url, fileid}`，`download_url` 是相对路径且带 sid |

注意：

- `func` 只认 `1`。`func=2` 返回空，`func=3` 报错。
- 有的账号附件清单在**列表项**里（`list[].normal_attach`），有的在**正文项**里（`item.normal_attach`）。
  代码里两边都读一次，取非空的那个。
- 附件下载地址：`POST/GET https://wx.mail.qq.com/attach/download?mailid=<emailid>&fileid=<fileid>&name=<urlencoded name>&sid=<SID>`
  （`fileid` 可能为空，仍能下）。

### 4.5 sid 会过期

`sid` 绑在当前浏览器会话上。用户重新登录、长时间不用、或换窗口后，旧 `sid` 就失效
（接口返回非 0 的 `head.ret`）。此时**重新走 Phase 2**，从用户当前标签页的 URL 里取新 `sid`，
不需要让用户重新登录。

---

## 5. 附件：为什么必须绕开浏览器下载通道

### 5.1 症状

用 `bsk download --selector "#某个<a>锚点"` 逐封点下载，会出现：

- **一直下载同一个文件**：把锚点的 `href` 改成第 2、第 3 个附件后，下回来的仍然是第 1 个（MD5 完全相同）；
- 文件大小和接口给的 `size` 对不上；
- 带重试逻辑时更糟：每失败一次就再点一次，浏览器下载列表里堆一堆同名文件，
  看起来就是「不停下载、反复删重复文件」。

### 5.2 根因

`bsk download` 是**按目标元素触发一次点击并捕获下载事件**。在同一个锚点上反复改 `href` 再点，
元素引用/事件捕获会和上一次点击错位，于是重复落同一份响应；
用它做「一个循环里下 30 个文件」本身就超出了它的设计场景。

### 5.3 正确做法：fetch 字节 + base64 回传

在页面里把附件当普通二进制取回来，再分块交给本地：

```js
// 页面上下文
const r = await fetch(url, { credentials: 'include' });
const buf = new Uint8Array(await r.arrayBuffer());
let s = '';
const C = 32768;
for (let k = 0; k < buf.length; k += C) {
  s += String.fromCharCode.apply(null, buf.subarray(k, Math.min(k + C, buf.length)));
}
window.__B64[i] = btoa(s);          // 之后按 16 万字符一块 substr 取回
```

本地：

```python
raw = base64.b64decode("".join(chunks))
assert len(raw) == expected_size     # 大小必须逐字节对上
```

- 10 MB 附件集 ≈ 85 次分块调用，30 秒跑完，比点下载稳定得多。
- 校验两道：**字节数** + **文件头**（doc `D0CF11E0`、pdf `%PDF`、zip/apk `PK\x03\x04`、
  jpg `FFD8`、png `89504E47`、php `<?php`）。
- 多个同名同大小的附件可能是**真实重复**（同一份简历发给不同人），不是下载 bug，别去重。

---

## 6. 常见失败与处理

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| navigate 到 `/home/index` 跳 `login_jump.html` | URL 少了 `sid` | 从用户标签页 URL 里取 `sid` 再拼回去 |
| `permission_denied: requires an unused strict observation` | 每封 evaluate 都要新观察 ID，用一次即失效 | 改用 `--unverified`，或在每次 evaluate 前 `cooperate sync` 取**顶层** `observation_id` |
| `permission_denied: User activity revoked this action` | 用户正在同一标签页操作 | `bsk cooperate wait` 等交回控制权，再 `bsk sync` 重新对齐 |
| `mutating action blocked: prior tool.evaluate … uncertain side effect` | 上一次动作被中断，WAL 里有悬空记录 | 先跑 `bsk sync`（注意不是 `cooperate sync`）结掉，再继续 |
| 大量 `head.ret = -20003` | 请求太快触发软限流 | 加 200ms+ 间隔与退避重试；只补 `mail === null` 的，可反复跑 |
| 附件全下成同一个文件 / 大小不对 | 走了 `bsk download` 锚点通道 | 改 fetch + base64（§5） |
| 正文全空 | 该邮件本身只有附件，或正文只有一张图 | 读 `content` 里有没有 `<img>`；在导出里标注原因，别当成抓取失败 |
| 正文里的中文变问号 | 本地写入没指定 UTF-8 | 一律 `open(..., encoding="utf-8", newline="\n")` |
| 导出文本带 `sid=...` | 直接把页面里的 URL 落了盘 | 落盘前正则清掉 `[?&]sid=[^&#]*`（会话令牌不该进文件） |
| 时间差 8 小时 | 拿 `tdate` 当本地时间 | `tdate` 是秒级时间戳，按 `UTC+8` 换算 |
| 在浏览器里转 Markdown 直接爆栈 | HTML 嵌套极深 | 递归带深度上限（如 60 层），超出退化为取 `textContent` |

更多细节见 [`references/internals.md`](references/internals.md) 与
[`references/troubleshooting.md`](references/troubleshooting.md)。

---

## 7. 验收清单

- [ ] `window.__MAILS.length` == `body.total_num`。
- [ ] `mail === null` 条数为 0；不为 0 先补抓并说明原因。
- [ ] `emails.json` 能被 `json.load` 解析，`total` 与数组长度一致。
- [ ] `mails/` 下文件数 == 邮件数；`邮件索引.md` 行数 == 邮件数。
- [ ] 每个附件落地字节数 == 接口 `size`；文件头抽查通过。
- [ ] 全部导出文件 `sid=` 出现次数为 0。
- [ ] 正文为空的邮件在文件里有明确标注。

---

## 8. 仓库结构

```text
.
├── README.md                     # 本文（人 + AI 都能读的主 SOP）
├── AGENTS.md                     # 给 AI 的精简执行契约
├── scripts/
│   ├── 01-collect-list.js        # 账号身份 + 翻页收清单 → window.__MAILS
│   ├── 02-fetch-mails.js         # 逐封取正文（限流退避）→ window.__MAILS[i].mail
│   ├── 03-build-files.js         # HTML→Markdown + 结构化 JSON → window.__FILES
│   ├── pull_files.py             # 分块取回 __FILES 并落盘
│   ├── fetch_attachments.py      # 附件 fetch + base64 分块回传、校验落地
│   └── build_folder.py           # 拼索引/合集/单封/附件目录，清洗 sid
└── references/
    ├── internals.md              # 接口与字段速查
    └── troubleshooting.md        # 失败模式与修复
```

`scripts/01~03*.js` 都是**自包含的 evaluate 表达式**（async IIFE，最后一句即返回值），
可以整段丢给 `bsk evaluate` 或 CDP 的 `Runtime.evaluate`。

---

## 9. 边界与隐私

- **只对本人账号有效**：整个流程依赖你浏览器里的登录态，导不到别人的邮箱。
- **数据不出本机**：抓取、拼接、落盘全在你自己的浏览器与本机磁盘完成；仓库没有服务端。
- **AI 不必看到正文**：按本 SOP 走，正文只在浏览器与本机文件之间流转，AI 只拿到统计。
- **会话令牌不入库**：`sid` 只用于当次请求，落盘前必须清除。
- **导出物请当隐私资料保管**：仓库 `.gitignore` 已排除 `out/`、`attachments_raw/` 等导出目录。
- **接口非官方**：邮箱随时可能改版或调整参数，失效属正常，按 §4 的结构重新定位即可。
