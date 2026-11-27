/*
 * 02-fetch-mails.js — 逐封取完整内容
 *
 * 用法：
 *   bsk evaluate --session <sid> --unverified --json --timeout 900s "$(cat scripts/02-fetch-mails.js)"
 *
 * 前置：先跑过 01-collect-list.js（需要 window.__MAILS）。
 * 产出：window.__MAILS[i].mail = <readmail 的 body.item>
 * 返回：{before, recovered, remaining, errSample}
 *
 * 特性：
 *   - 只处理 mail === null 的条目，可以反复跑（断点续抓）。
 *   - 每封之间 220ms，失败按 800ms×(尝试次数) 退避重试 3 次。
 *   - ret = -20003 是软限流，不是邮件不存在；重跑一般就过了。
 */
(async () => {
  const sid = new URLSearchParams(location.search).get('sid') || '';
  const post = async (path, body) => {
    const r = await fetch(path, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: (body ? body + '&' : '') + 'language=zh&r=' + Math.random() + '&sid=' + sid
    });
    return await r.json();
  };

  const d = window.__MAILS || [];
  const todo = [];
  d.forEach((o, i) => { if (!o.mail) todo.push(i); });

  let recovered = 0;
  const errs = [];

  for (const i of todo) {
    const it = d[i].list;
    let done = false;
    for (let attempt = 0; attempt < 3 && !done; attempt++) {
      try {
        const j = await post('/read/readmail',
          'mailid=' + encodeURIComponent(it.emailid) + '&func=1');
        const item = j.body && j.body.item;
        if (item && item.ret === 0) {
          d[i].mail = item;
          recovered++; done = true;
        } else {
          errs.push({ index: i + 1, ret: (j.head && j.head.ret) || null, attempt });
          await new Promise(r => setTimeout(r, 800 * (attempt + 1)));
        }
      } catch (e) {
        errs.push({ index: i + 1, err: String(e).slice(0, 60), attempt });
        await new Promise(r => setTimeout(r, 800 * (attempt + 1)));
      }
    }
    await new Promise(r => setTimeout(r, 220));
  }

  return {
    before: todo.length,
    recovered,
    remaining: d.filter(o => !o.mail).length,
    errSample: errs.slice(0, 8)
  };
})()
