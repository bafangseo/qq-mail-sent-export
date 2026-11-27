/*
 * 03-build-files.js — HTML 正文转 Markdown + 生成结构化 JSON
 *
 * 用法：
 *   bsk evaluate --session <sid> --unverified --json --timeout 300s "$(cat scripts/03-build-files.js)"
 *
 * 前置：01 + 02 都跑完，且 window.__MAILS 里 mail 齐全。
 * 产出：window.__FILES = {"emails.json": "<字符串>"}   // 单一大文件，交给 pull_files.py 分块取回
 * 返回：{sizes, count, dateRange, attachTotal, emptyBody, withImages}
 *
 * 注意：这里只生成一份 JSON（单一数据源）。索引 / 合集 / 单封 .md 由 build_folder.py 从 JSON 生成，
 *       避免同一套拼装逻辑在 JS 和 Python 里维护两遍。
 */
(() => {
  const data = window.__MAILS || [];
  const ACC = window.__ACC || {};

  const SKIP = new Set(['style', 'script', 'noscript', 'head', 'title', 'meta', 'link', 'xml', 'iframe', 'object']);
  const BLOCK = new Set(['p', 'div', 'section', 'article', 'header', 'footer', 'center', 'td', 'th',
    'li', 'ul', 'ol', 'blockquote', 'pre', 'table', 'tr',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'figure', 'figcaption', 'address', 'form']);

  // 关键：所有递归都从 childNodes 走，绝不在分支里再对同一个节点调 ser()，否则会自递归爆栈
  function kids(n, dep) { return [...n.childNodes].map(c => ser(c, dep + 1)).join(''); }

  function ser(n, dep) {
    dep = dep || 0;
    if (n.nodeType === 3) return n.nodeValue.replace(/\u00a0/g, ' ');
    if (n.nodeType !== 1) return '';
    if (dep > 60) return ' ' + (n.textContent || '').replace(/\s+/g, ' ') + ' ';  // 深嵌套兜底

    const t = n.tagName.toLowerCase();
    if (SKIP.has(t)) return '';
    if (t === 'br') return '\n';
    if (t === 'hr') return '\n\n---\n\n';

    if (t === 'img') {
      let src = n.getAttribute('src') || '';
      const alt = (n.getAttribute('alt') || '图片').trim() || '图片';
      if (src.startsWith('/')) src = location.origin + src;
      return /^https?:/i.test(src) ? '![' + alt + '](' + src + ')' : '[图片]';
    }

    if (t === 'table') {
      const rows = [...n.querySelectorAll('tr')].map(tr =>
        [...tr.children]
          .filter(c => ['td', 'th'].includes(c.tagName.toLowerCase()))
          .map(c => ser(c, 5).replace(/\s+/g, ' ').replace(/\|/g, '\\|').trim())
      ).filter(r => r.length && r.some(c => c !== ''));
      if (!rows.length) return '';
      const width = Math.max(...rows.map(r => r.length));
      const pad = r => { const a = r.slice(); while (a.length < width) a.push(''); return a; };
      let md = '\n\n';
      rows.forEach((r, i) => {
        md += '| ' + pad(r).join(' | ') + ' |\n';
        if (i === 0) md += '|' + ' --- |'.repeat(width) + '\n';
      });
      return md + '\n';
    }

    if (t === 'a') {
      const href = n.getAttribute('href') || '';
      const txt = kids(n, dep).replace(/\s+/g, ' ').trim();
      if (!txt) return /^https?:/i.test(href) ? href : '';
      if (!href || /^(javascript|#|mailto:)/i.test(href)) return txt;
      if (txt === href) return href;
      return '[' + txt + '](' + href.replace(/\)/g, '%29') + ')';
    }

    if (t === 'b' || t === 'strong') { const s = kids(n, dep).trim(); return s ? '**' + s + '**' : ''; }
    if (t === 'i' || t === 'em') { const s = kids(n, dep).trim(); return s ? '*' + s + '*' : ''; }

    if (/^h[1-6]$/.test(t)) {
      const s = kids(n, dep).replace(/\s+/g, ' ').trim();
      return s ? '\n\n' + '#'.repeat(+t[1] + 1) + ' ' + s + '\n\n' : '';
    }
    if (t === 'blockquote') {
      const s = kids(n, dep).trim();
      return s ? '\n\n' + s.split('\n').map(l => '> ' + l).join('\n') + '\n\n' : '';
    }
    if (t === 'li') {
      const s = kids(n, dep).replace(/\s+/g, ' ').trim();
      return s ? '\n- ' + s : '';
    }

    const inner = kids(n, dep);
    return BLOCK.has(t) ? '\n' + inner + '\n' : inner;
  }

  const tidy = s => s.replace(/\r/g, '')
    .replace(/[ \t]+$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .replace(/^\s+|\s+$/g, '');

  const htmlToMd = html => {
    if (!html) return '';
    const doc = new DOMParser().parseFromString(String(html), 'text/html');
    return tidy([...doc.body.childNodes].map(c => ser(c, 0)).join(''));
  };

  // tdate / totime 都是秒级时间戳，按东八区显示
  const fmt = ts => {
    if (!ts) return '';
    const d = new Date((ts + 28800) * 1000);
    const p = n => String(n).padStart(2, '0');
    return d.getUTCFullYear() + '-' + p(d.getUTCMonth() + 1) + '-' + p(d.getUTCDate()) +
      ' ' + p(d.getUTCHours()) + ':' + p(d.getUTCMinutes()) + ':' + p(d.getUTCSeconds());
  };
  const iso = ts => ts ? new Date((ts + 28800) * 1000).toISOString().replace('Z', '+08:00') : '';

  const addrs = obj => {
    if (!obj) return [];
    const arr = obj.item ? (Array.isArray(obj.item) ? obj.item : [obj.item])
      : (Array.isArray(obj) ? obj : []);
    return arr.filter(Boolean).map(a => ({ nick: a.nick || '', email: a.email || '' }));
  };
  const addrText = a => a.length
    ? a.map(x => (x.nick ? x.nick + ' <' + x.email + '>' : x.email)).join('; ') : '';

  const recs = data.map((d, i) => {
    const it = d.list || {};
    const m = d.mail || {};
    const info = m.info || {};
    const ts = (m.date && m.date.tdate) || it.totime;
    // 附件的两个位置都读一次：有的账号在列表项，有的在正文项
    const rawAtt = (m.normal_attach && m.normal_attach.length)
      ? m.normal_attach : (it.normal_attach || []);

    return {
      index: i + 1,
      emailid: it.emailid,
      messageid: info.messageid || it.messageid || '',
      date: fmt(ts),
      timestamp: ts,
      iso: iso(ts),
      subject: m.subject || it.subject || '(无主题)',
      from: addrText(addrs(m.from ? { item: [m.from] } : null)),
      from_email: (m.from && m.from.email) || '',
      to: addrText(addrs(m.to)),
      cc: addrText(addrs(m.cc)),
      size_bytes: it.size || info.size || 0,
      attachments: rawAtt.map((a, k) => ({
        seq: k + 1, name: a.name, size: a.size, type: a.type, download_url: a.download_url
      })),
      content_md: htmlToMd(m.content || ''),
      images: [...String(m.content || '').matchAll(/<img[^>]+src=["']([^"']+)["']/gi)]
        .map(x => x[1].startsWith('/') ? location.origin + x[1] : x[1])
        .filter(u => !/^data:/i.test(u)),
      digest: it.maildigest || ''
    };
  });

  window.__FILES = {
    'emails.json': JSON.stringify({
      exported_at: new Date().toISOString(),
      account: ACC.email || '',
      nick: ACC.nick || '',
      folder: '已发送',
      total: recs.length,
      mails: recs
    }, null, 1)
  };

  const sizes = {};
  Object.keys(window.__FILES).forEach(k => { sizes[k] = window.__FILES[k].length; });

  return {
    sizes,
    count: recs.length,
    dateRange: recs.length ? [recs[recs.length - 1].date, recs[0].date] : [],
    attachMails: recs.filter(r => r.attachments.length).length,
    attachTotal: recs.reduce((a, r) => a + r.attachments.length, 0),
    emptyBody: recs.filter(r => !r.content_md.trim()).length,
    withImages: recs.filter(r => r.images.length).length,
    bodyChars: recs.reduce((a, r) => a + r.content_md.length, 0)
  };
})()
