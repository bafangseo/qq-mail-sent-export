/*
 * 01-collect-list.js — 收「已发送」清单
 *
 * 用法：
 *   bsk evaluate --session <sid> --unverified --json --timeout 300s "$(cat scripts/01-collect-list.js)"
 *
 * 产出：window.__ACC = {email, nick, uin}
 *       window.__MAILS = [{list: <列表项>, mail: null}, ...]   // mail 由 02 填
 * 返回：{account, total, pages, dirid}
 *
 * 参数（按需改顶部常量）：
 *   DIRID  —— 文件夹编号，3 = 已发送，1 = 收件箱。不确定就先请求 /list/folderlist 看。
 *   PAGE   —— 单页条数，接口上限 50。
 */
(async () => {
  const DIRID = 3;
  const PAGE = 50;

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

  // 账号身份
  const home = await post('/home/home', '');
  window.__ACC = {
    email: (home.body && home.body.email) || '',
    nick: (home.body && home.body.nick) || '',
    uin: (home.body && home.body.uin) || ''
  };

  // 分页收清单
  let items = [];
  let total = null;
  for (let page = 0; page < 200; page++) {
    const j = await post('/list/maillist',
      'dir=' + DIRID + '&dirid=' + DIRID +
      '&page_now=' + page + '&page_size=' + PAGE +
      '&enable_topmail=false&func=1&sort_type=1&sort_direction=1');
    const list = (j.body && j.body.list) || [];
    if (total === null && j.body) total = j.body.total_num;
    items = items.concat(list);
    if (list.length < PAGE) break;
    await new Promise(r => setTimeout(r, 200));   // 别把接口打限流
  }

  window.__MAILS = items.map(it => ({ list: it, mail: null }));

  return {
    account: window.__ACC,
    dirid: DIRID,
    pages: Math.ceil(items.length / PAGE),
    total: items.length,
    reportedTotal: total,
    match: total === null ? null : items.length === total,
    newest: items[0] && items[0].totime,
    oldest: items[items.length - 1] && items[items.length - 1].totime
  };
})()
