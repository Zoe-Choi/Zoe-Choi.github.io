#!/usr/bin/env python3
"""Build the notes section from markdown notes in the obsidian_public repo.

Usage:
  python scripts/build_notes.py                 # clone https://github.com/Zoe-Choi/obsidian_public into a temp dir
  python scripts/build_notes.py --src <dir>     # use an existing checkout instead of cloning

Rules:
  - Only notes whose frontmatter has `publish: true` are built. Everything else is ignored.
  - Category: `카테고리:` (one of CATEGORY_ORDER) wins; otherwise mapped from the `분류:` prefix.
  - `개념/*.md` and `문서/**/*.md` are scanned; `문서/` notes are listed as 가이드.
  - ```mermaid blocks render as diagrams via mermaid.js.
  - [[wikilinks]] to other published notes become links; others stay plain text.
  - Blog-only edits in the source note (hidden in Obsidian, applied here):
      <!-- blog:skip --> ... <!-- /blog:skip -->   dropped from the blog
      <!-- blog:only NEWLINE ... NEWLINE -->  shown only on the blog
    Other HTML comments and %%...%% comments are dropped.
  - publish_guard.py scans the text that will be published. Generic patterns plus a
    private local denylist (never committed) block the build; own-environment numbers
    print warnings. New or changed notes are listed and need confirmation (or --yes).
Outputs:
  notes/index.html, notes/<slug>.html, and the teaser block in index.html
  between <!-- notes:teaser:start --> and <!-- notes:teaser:end -->.
"""
import argparse, datetime, glob, html, io, os, re, shutil, subprocess, sys, tempfile, urllib.parse

from publish_guard import load_denylist, scan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_URL = 'https://github.com/Zoe-Choi/obsidian_public.git'
SITE_URL = 'https://zoe-choi.github.io'
SOURCES = [('개념', '개념'), ('문서', '가이드')]
MERMAID_JS = 'https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.esm.min.mjs'

# category by `분류` prefix; first match wins, else '기타'
CATEGORY_RULES = [
    ('Spark / YARN', 'Spark · YARN'),
    ('Spark / Trino / Airflow', 'Spark · YARN'),
    ('Spark / Iceberg', 'Iceberg · Lakehouse'),
    ('Lakehouse', 'Iceberg · Lakehouse'),
    ('Spark / Trino / Iceberg', 'Iceberg · Lakehouse'),
    ('모니터링', '운영 · 모니터링'),
    ('Python', 'Python · DB'),
    ('개발', '저장소 · 인프라'),
    ('work', '저장소 · 인프라'),
]
CATEGORY_ORDER = ['Spark · YARN', 'Iceberg · Lakehouse', '저장소 · 인프라', '운영 · 모니터링', 'CI/CD · 배포', '데이터 거버넌스', 'Python · DB', '기타']

def read(path):
    return io.open(path, encoding='utf-8').read()


def esc(s):
    return html.escape(s, quote=False)


# ---------------- minimal markdown -> html ----------------
# published note name -> slug, filled by load_notes before rendering
LINKS = {}


def wikilink(m):
    target = m.group(1).split('#')[0].strip()
    text = m.group(2) or m.group(1)
    slug = LINKS.get(target)
    return '<a href="%s.html">%s</a>' % (slug, text) if slug else text


def inline(s):
    s = esc(s)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])', r'<em>\1</em>', s)
    s = re.sub(r'!?\[\[([^\]|]+)(?:\|([^\]]+))?\]\]', wikilink, s)
    s = re.sub(r'\[([^\]]+)\]\((https?://[^)]+)\)', r'<a href="\2" target="_blank" rel="noopener">\1</a>', s)
    return s


def render_list(items):
    res, stack = [], []
    for ind, ordered, text in items:
        tag = 'ol' if ordered else 'ul'
        if not stack or ind > stack[-1][0]:
            if stack:
                res[-1] = res[-1][:-5]
            res.append('<%s>' % tag)
            stack.append((ind, tag))
            res.append('<li>%s</li>' % inline(text))
            continue
        while stack and ind < stack[-1][0]:
            res.append('</%s></li>' % stack.pop()[1])
        res.append('<li>%s</li>' % inline(text))
    while stack:
        res.append('</%s>' % stack.pop()[1])
    return ''.join(res)


def md_to_html(text):
    lines = text.split('\n')
    out, buf, i, n = [], [], 0, len(lines)

    def flush():
        if buf:
            out.append('<p>%s</p>' % inline(' '.join(buf)))
            del buf[:]

    while i < n:
        ln = lines[i]
        st = ln.strip()
        if st.startswith('```'):
            flush()
            lang = st[3:].strip()
            i += 1
            code = []
            while i < n and not lines[i].strip().startswith('```'):
                code.append(lines[i])
                i += 1
            i += 1
            if lang == 'mermaid':
                out.append('<pre class="mermaid">%s</pre>' % esc('\n'.join(code)))
                continue
            cls = ' class="lang-%s"' % esc(lang) if lang else ''
            out.append('<pre><code%s>%s</code></pre>' % (cls, esc('\n'.join(code))))
            continue
        m = re.match(r'^(#{1,6})\s+(.*)$', st)
        if m:
            flush()
            lvl = len(m.group(1))
            if lvl > 1:
                out.append('<h%d>%s</h%d>' % (lvl, inline(m.group(2)), lvl))
            i += 1
            continue
        if re.match(r'^(-{3,}|\*{3,})$', st):
            flush()
            out.append('<hr>')
            i += 1
            continue
        if st.startswith('|'):
            flush()
            rows = []
            while i < n and lines[i].strip().startswith('|'):
                rows.append([c.strip() for c in lines[i].strip().strip('|').split('|')])
                i += 1
            rows = [r for r in rows if not all(re.match(r'^:?-+:?$', c) for c in r)]
            if rows:
                head = ''.join('<th>%s</th>' % inline(c) for c in rows[0])
                body = ''.join('<tr>%s</tr>' % ''.join('<td>%s</td>' % inline(c) for c in r) for r in rows[1:])
                out.append('<div class="tbl"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (head, body))
            continue
        if st.startswith('>'):
            flush()
            q = []
            while i < n and lines[i].strip().startswith('>'):
                q.append(lines[i].strip()[1:].strip())
                i += 1
            out.append('<blockquote>%s</blockquote>' % inline(' '.join(q)))
            continue
        if re.match(r'^(\s*)([-*+]|\d+\.)\s+(.*)$', ln):
            flush()
            items = []
            while i < n:
                mm = re.match(r'^(\s*)([-*+]|\d+\.)\s+(.*)$', lines[i])
                if mm:
                    items.append((len(mm.group(1).expandtabs(4)), mm.group(2).endswith('.'), mm.group(3)))
                    i += 1
                elif lines[i].strip() and lines[i].startswith((' ', '\t')) and items:
                    d, o, t = items[-1]
                    items[-1] = (d, o, t + ' ' + lines[i].strip())
                    i += 1
                else:
                    break
            out.append(render_list(items))
            continue
        if not st:
            flush()
            i += 1
            continue
        buf.append(st)
        i += 1
    flush()
    return '\n'.join(out)


# ---------------- notes ----------------
def parse_frontmatter(raw):
    meta, body = {}, raw
    if raw.startswith('---'):
        end = raw.find('\n---', 3)
        if end > 0:
            for ln in raw[3:end].split('\n'):
                if ':' in ln:
                    k, v = ln.split(':', 1)
                    meta[k.strip()] = v.strip()
            body = raw[end + 4:]
    return meta, body


def category(meta):
    explicit = meta.get('카테고리', '').strip()
    if explicit in CATEGORY_ORDER:
        return explicit
    cls = meta.get('분류', '')
    for prefix, cat in CATEGORY_RULES:
        if cls.startswith(prefix):
            return cat
    return '기타'


def excerpt(body):
    m = re.search(r'^##\s+한 줄 정의\s*\n+(.+)$', body, re.M)
    ex = m.group(1) if m else ''
    if not ex:
        for ln in body.split('\n'):
            s = ln.strip()
            if s.startswith('>'):
                ex = s.lstrip('> ')
                break
            if s and not s.startswith(('#', '```', '|', '-', '*', '1')):
                ex = s
                break
    ex = re.sub(r'[`*>]', '', ex).strip()
    return ex[:108].rstrip() + '…' if len(ex) > 110 else ex


def blog_view(body):
    body = re.sub(r'<!--\s*blog:skip\s*-->.*?<!--\s*/blog:skip\s*-->\n?', '', body, flags=re.S)
    body = re.sub(r'<!--\s*blog:only[ \t]*\n(.*?)\n?-->', r'\1', body, flags=re.S)
    body = re.sub(r'<!--.*?-->\n?', '', body, flags=re.S)
    body = re.sub(r'%%.*?%%\n?', '', body, flags=re.S)
    return body


def load_notes(src, denylist):
    notes, blocks, warns = [], [], []
    for sub, kind in SOURCES:
        for path in sorted(glob.glob(os.path.join(src, sub, '**', '*.md'), recursive=True)):
            raw = read(path)
            meta, body = parse_frontmatter(raw)
            if meta.get('publish', '').lower() != 'true':
                continue
            body = blog_view(body)
            b, w = scan(os.path.basename(path), body, denylist)
            blocks += b
            warns += w
            name = os.path.splitext(os.path.basename(path))[0]
            m = re.search(r'^#\s+(.+)$', body, re.M)
            title = m.group(1).strip() if m else name
            dm = re.search(r'(\d{4}-\d{2}-\d{2})', meta.get('출처', '') + ' ' + meta.get('date', ''))
            date = dm.group(1) if dm else datetime.date.fromtimestamp(os.path.getmtime(path)).isoformat()
            slug = re.sub(r'[^\w가-힣]+', '-', name).strip('-').lower()
            notes.append(dict(title=title, date=date, cat=category(meta), kind=kind,
                              excerpt=excerpt(body), slug=slug, body=body))
            LINKS[name] = slug
    for nt in notes:
        nt['html'] = md_to_html(nt.pop('body'))
    notes.sort(key=lambda d: (d['date'], d['title']), reverse=True)
    return notes, blocks, warns


# ---------------- templates ----------------
LIST_DESC = '데이터 엔지니어링 개념과 기술 검토 기록. Spark, Iceberg, 저장소, CI/CD 정리'


def site_chrome(index):
    head = re.search(r'(<link rel="preconnect".*?<link rel="stylesheet" href="assets/style.css">)', index, re.S).group(1)
    icons = re.search(r'(<svg width="0" height="0".*?</defs></svg>)', index, re.S).group(1)
    nav = re.search(r'(<nav class="nav">.*?</nav>)', index, re.S).group(1)
    footer = re.search(r'(<footer class="foot">.*?</footer>)', index, re.S).group(1)
    head = head.replace('assets/style.css', '../assets/style.css')
    nav = nav.replace('href="#', 'href="../index.html#').replace('href="notes/index.html"', 'href="index.html"')
    nav = re.sub(r'<button class="brand" data-home type="button">(.*?)</button>', r'<a class="brand" href="../index.html">\1</a>', nav, count=1, flags=re.S)
    nav = re.sub(r'<div class="langtoggle".*?</div>', '', nav, flags=re.S)
    footer = footer.replace('href="notes/index.html"', 'href="index.html"')
    return head, icons, nav, footer


def note_url(path):
    return '%s/notes/%s' % (SITE_URL, urllib.parse.quote(path))


def page(chrome, title, body, desc, path, og_type='article'):
    head, icons, nav, footer = chrome
    if 'class="mermaid"' in body:
        body += ('\n<script type="module">import mermaid from "%s";'
                 'mermaid.initialize({startOnLoad:true,theme:"neutral"});</script>' % MERMAID_JS)
    return '''<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s · Zoe Choi</title>
<meta name="description" content="%s">
<link rel="canonical" href="%s">
<meta property="og:site_name" content="Zoe Choi">
<meta property="og:title" content="%s">
<meta property="og:description" content="%s">
<meta property="og:type" content="%s">
<meta property="og:url" content="%s">
<meta name="twitter:card" content="summary">
%s
</head>
<body class="notes-body">
%s
%s
%s
%s
<script>document.querySelectorAll('.rv').forEach(function(e){e.classList.add('in')});</script>
</body>
</html>
''' % (esc(title), html.escape(desc), note_url(path), esc(title), html.escape(desc), og_type,
       note_url(path), head, icons, nav, body, footer)


def row(nt):
    kind_cls = 'guide' if nt['kind'] == '가이드' else 'concept'
    return '''      <li class="note-row" data-cat="%s">
        <a href="%s.html">
          <span class="note-row__meta"><span class="note-row__date">%s</span><span class="note-row__kind note-row__kind--%s">%s</span><span class="note-row__cat">%s</span></span>
          <strong class="note-row__title">%s</strong>
          <span class="note-row__ex">%s</span>
        </a>
      </li>''' % (esc(nt['cat']), nt['slug'], nt['date'], kind_cls, nt['kind'], esc(nt['cat']), esc(nt['title']), esc(nt['excerpt']))


def list_body(notes):
    chips = '<button type="button" class="chip is-on" data-filter="*">전체 <i>%d</i></button>' % len(notes)
    for c in CATEGORY_ORDER:
        k = sum(1 for x in notes if x['cat'] == c)
        if k:
            chips += '<button type="button" class="chip" data-filter="%s">%s <i>%d</i></button>' % (esc(c), esc(c), k)
    rows = '\n'.join(row(n) for n in notes) if notes else '      <li class="note-empty">아직 올린 노트가 없습니다. 정리되는 대로 하나씩 추가합니다.</li>'
    return '''
<main class="notes-main">
  <section class="band band--white">
    <div class="wrap">
      <div class="notes-head rv">
        <span class="eyebrow">노트</span>
        <h1>개념 정리</h1>
        <p class="lead">데이터 엔지니어링 개념과 기술 검토 기록을 정리합니다.</p>
      </div>
      <div class="chips rv">%s</div>
      <ul class="note-list rv">
%s
      </ul>
    </div>
  </section>
</main>
<script>
(function(){
  var chips=document.querySelectorAll('.chip'), rows=document.querySelectorAll('.note-row');
  chips.forEach(function(c){c.addEventListener('click',function(){
    chips.forEach(function(x){x.classList.toggle('is-on',x===c)});
    var f=c.dataset.filter; rows.forEach(function(r){r.hidden=(f!=='*'&&r.dataset.cat!==f)});
  })});
})();
</script>''' % (chips, rows)


def note_body(nt):
    return '''
<main class="notes-main">
  <section class="band band--white">
    <div class="wrap">
      <a class="backlink" href="index.html"><svg viewBox="0 0 24 24"><use href="#i-arrow-left"/></svg>노트 목록</a>
      <div class="note-head rv">
        <span class="eyebrow">%s · %s</span>
        <h1>%s</h1>
        <div class="detail__meta"><span><b>정리</b> %s</span></div>
      </div>
      <article class="prose rv">
%s
      </article>
    </div>
  </section>
</main>''' % (esc(nt['cat']), nt['kind'], esc(nt['title']), nt['date'], nt['html'])


def teaser_block(notes):
    if not notes:
        return '  <!-- notes:teaser:start -->\n  <!-- notes:teaser:end -->'
    items = '\n'.join('''          <li><a href="notes/%s.html"><span class="teaser__cat">%s</span><strong>%s</strong><span class="teaser__ex">%s</span></a></li>''' % (
        n['slug'], esc(n['cat']), esc(n['title']), esc(n['excerpt'])) for n in notes[:3])
    return '''  <!-- notes:teaser:start -->
  <section class="band band--white" id="notes">
    <div class="wrap">
      <div class="teaser rv">
        <div class="teaser__head">
          <span class="eyebrow"><span class="ko">노트</span><span class="en">Notes</span></span>
          <h2><span class="ko">최근 개념 정리</span><span class="en">Recent notes</span></h2>
          <p><span class="ko">데이터 엔지니어링 개념을 짧게 정리합니다.</span><span class="en">Short write-ups of data engineering concepts.</span></p>
          <a class="teaser__more" href="notes/index.html"><span class="ko">전체 노트 %d개 보기</span><span class="en">All %d notes</span><svg viewBox="0 0 24 24"><use href="#i-arrow-right"/></svg></a>
        </div>
        <ul class="teaser__list">
%s
        </ul>
      </div>
    </div>
  </section>
  <!-- notes:teaser:end -->''' % (len(notes), len(notes), items)


def write_seo_files(notes):
    today = datetime.date.today().isoformat()
    urls = [(SITE_URL + '/', today), (note_url(''), notes[0]['date'] if notes else today)]
    urls += [(note_url(n['slug'] + '.html'), n['date']) for n in notes]
    body = ''.join('  <url><loc>%s</loc><lastmod>%s</lastmod></url>\n' % (html.escape(u), d) for u, d in urls)
    io.open(os.path.join(ROOT, 'sitemap.xml'), 'w', encoding='utf-8', newline='\n').write(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n%s</urlset>\n' % body)
    io.open(os.path.join(ROOT, 'robots.txt'), 'w', encoding='utf-8', newline='\n').write(
        'User-agent: *\nAllow: /\nSitemap: %s/sitemap.xml\n' % SITE_URL)


# ---------------- main ----------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', help='local checkout of obsidian_public (default: clone %s)' % REPO_URL)
    ap.add_argument('--yes', action='store_true', help='confirm warnings and changes without prompting')
    args = ap.parse_args()

    denylist = load_denylist()
    tmp = None
    src = args.src
    if not src:
        tmp = tempfile.mkdtemp(prefix='obsidian_public_')
        subprocess.run(['git', 'clone', '--depth', '1', '--quiet', REPO_URL, tmp], check=True)
        src = tmp
    try:
        notes, blocks, warns = load_notes(src, denylist)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)

    if blocks:
        print('ABORT: possible sensitive content in publishable notes:')
        for p in blocks:
            print('  ' + p)
        sys.exit(1)

    index_path = os.path.join(ROOT, 'index.html')
    index = io.open(index_path, encoding='utf-8', newline='').read()
    nl = '\r\n' if '\r\n' in index else '\n'

    teaser_re = re.compile(r'  <!-- notes:teaser:start -->.*?<!-- notes:teaser:end -->', re.S)
    if not teaser_re.search(index):
        print('ABORT: teaser markers missing in index.html')
        sys.exit(1)
    index = teaser_re.sub(lambda m: teaser_block(notes).replace('\n', nl), index)

    chrome = site_chrome(index.replace('\r\n', '\n'))
    out_dir = os.path.join(ROOT, 'notes')
    pages = {'index.html': page(chrome, '노트', list_body(notes), LIST_DESC, '', 'website').replace('\n', nl)}
    for nt in notes:
        pages[nt['slug'] + '.html'] = page(chrome, nt['title'], note_body(nt), nt['excerpt'] or nt['title'],
                                           nt['slug'] + '.html').replace('\n', nl)

    old = set(os.listdir(out_dir)) if os.path.isdir(out_dir) else set()
    changed = []
    for name, content in pages.items():
        path = os.path.join(out_dir, name)
        if name not in old:
            changed.append('new      ' + name)
        elif io.open(path, encoding='utf-8', newline='').read() != content:
            changed.append('changed  ' + name)
    changed += ['removed  ' + n for n in sorted(old - set(pages))]

    if warns:
        print('WARN: own-environment numbers, check they are generalized:')
        for w in warns:
            print('  ' + w)
    if not changed:
        print('no changes')
        return
    print('Pages to publish:')
    for c in changed:
        print('  ' + c)
    if not args.yes:
        try:
            ok = input('Write these pages? [y/N] ').strip().lower() == 'y'
        except EOFError:
            ok = False
        if not ok:
            sys.exit('ABORT: review the list above, then rerun with --yes')

    io.open(index_path, 'w', encoding='utf-8', newline='').write(index)
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)
    for name, content in pages.items():
        io.open(os.path.join(out_dir, name), 'w', encoding='utf-8', newline='').write(content)

    write_seo_files(notes)

    for nt in notes:
        print('%s  %-20s %-4s %s' % (nt['date'], nt['cat'], nt['kind'], nt['slug']))
    print('built %d notes -> notes/, teaser updated in index.html' % len(notes))


if __name__ == '__main__':
    main()
