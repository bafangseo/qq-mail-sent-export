# 接口与字段速查

所有请求都发生在 `https://wx.mail.qq.com` 页面上下文（`fetch` + `credentials:'include'`）。

## 通用约定

- 方法：`POST`，`Content-Type: application/x-www-form-urlencoded`
- 每个请求都要带：`language=zh`、`r=<随机数>`（防缓存）、`sid=<当前会话 sid>`
- 返回统一包一层：`{head:{ret,cgi,time,msg}, param:{...}, body:{...}}`
  - `head.ret === 0` 才算成功
  - `-20003` 是软限流（不是邮件不存在）
- `sid` 在页面 URL 里：`https://wx.mail.qq.com/home/index?sid=XXXXXXXX#/list/3`

## 1. 账号身份

```text
POST /home/home
body: language=zh&r=<rand>&sid=<sid>
→ body.email / body.nick / body.uin
```

其它看似可用的接口都别用：`/info/getuserinfo` 缺参数报 `-5002`，`/ftn/userinfo` 报 `bizid error`。

## 2. 文件夹编号

```text
POST /list/folderlist
body: language=zh&r=<rand>&sid=<sid>
→ body 里各文件夹的 id
```

常见：`1` 收件箱、`3` 已发送。代码里默认 `3`，换文件夹时改 `DIRID`。

## 3. 列表（分页）

```text
POST /list/maillist
body: dir=3&dirid=3&page_now=0&page_size=50&enable_topmail=false
      &func=1&sort_type=1&sort_direction=1&language=zh&r=<rand>&sid=<sid>
```

| 项 | 说明 |
| --- | --- |
| `page_now` | 从 0 开始 |
| `page_size` | 上限 50；返回不足 50 条即到末尾 |
| `sort_direction` | `1` 最新在前；`0` 正序 |
| `body.total_num` | 邮件总数（验收用） |
| `body.list[]` | 每条含 `emailid` `totime` `subject` `senders` `receivers` `size` `maildigest` `messageid` |
| `body.list[].normal_attach` | 附件清单，**部分账号有、部分没有** |

## 4. 正文

```text
POST /read/readmail
body: mailid=<emailid>&func=1&language=zh&r=<rand>&sid=<sid>
→ body.item
```

| 字段 | 说明 |
| --- | --- |
| `ret` | 0 成功 |
| `subject` | 主题（比列表里的可靠） |
| `from` | `{nick, email, avatar, domain}` |
| `to.item[]` `cc.item[]` | `{nick, email}` |
| `date.tdate` | 秒级时间戳（东八区换算） |
| `content` | 正文 HTML |
| `normal_attach[]` | `{name, size, type, fileid, download_url, preview_url}` |

### 已知行为

- `func` 只有 `1` 有效：`func=2` 返回空、`func=3` 直接报错。
- **附件清单位置不固定**：有的账号在 `list[].normal_attach`，有的在 `readmail.normal_attach`。
  两边都读，取非空的那个（`03-build-files.js` 已处理）。
- `content` 可能为空，三种情况：
  1. 该邮件只有附件（转发附件时常见）；
  2. 正文只有一张截图，`content` 里仅有一个 `<img src="/read/viewfile?...">`；
  3. 极少数邮件正文确实为空。
  三者都要在导出里如实标注，不要当成抓取失败。
- `content` 的 HTML 可能**嵌套极深**，在浏览器里做递归转 Markdown 必须带深度上限，
  否则 `RangeError: Maximum call stack size exceeded`。

## 5. 附件下载

```text
GET/POST /attach/download?mailid=<emailid>&fileid=<fileid>&name=<urlencoded>&sid=<sid>
```

- `download_url` 是**相对路径**且自带 `sid`；拼成绝对地址时用 `https://wx.mail.qq.com` + path。
- `fileid` 可能为空字符串，仍然能下。
- 响应是原始字节（非 JSON），只能按二进制处理 → 见下。

## 6. 取二进制的方式（关键）

不要用浏览器下载通道，用 `fetch` + base64：

```js
const r = await fetch(url, { credentials: 'include' });
const b = new Uint8Array(await r.arrayBuffer());
let s = '';
const C = 32768;
for (let k = 0; k < b.length; k += C) {
  s += String.fromCharCode.apply(null, b.subarray(k, Math.min(k + C, b.length)));
}
window.__B64[i] = btoa(s);
```

再按 16 万字符一块 `substr` 取回，本地 `base64.b64decode` 写盘。
`String.fromCharCode.apply` 一次别超过 ~65535 个参数，`32768` 是安全值。

## 7. 时间

`tdate` / `totime` 都是 **秒级 Unix 时间戳**，展示时按 `UTC+8`：

```python
from datetime import datetime, timezone, timedelta
datetime.fromtimestamp(ts, timezone(timedelta(hours=8)))
```
