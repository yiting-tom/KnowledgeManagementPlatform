#!/usr/bin/env python3
"""產生 explorer-docs.js：讓 explorer.html 在 file:// 下也能在頁內閱讀文件、列出 drawio 的頁。

輸出兩個全域變數（路徑一律相對於 repo 根目錄）：
  window.KMP_DOCS   = {路徑: {title, cat, desc, text, headings: [{level, text, id}]}}
  window.KMP_DRAWIO = {drawio 路徑: [{page, name, png, note}]}   page 從 1 起算；png 對不到時為 null

文件或圖改動後重跑：python3 docs/architecture/gen_explorer_docs.py
只用標準函式庫；不論從哪個目錄執行，都以本檔位置推出 repo 根目錄。
"""
import glob
import html
import json
import os
import re

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
OUT = os.path.join('docs', 'architecture', 'explorer-docs.js')

DOC_FILES = sorted(glob.glob('docs/**/*.md', root_dir=ROOT, recursive=True)) + ['spec/A1-contract-and-interfaces.md']
DRAWIO_FILES = ['docs/architecture/architecture.drawio', 'docs/architecture/behavior.drawio',
                'docs/architecture/artifact-system.drawio', 'docs/data-model/er-diagram.drawio',
                'docs/data-model/er-by-component.drawio']

# docs/README.md 沒有列到的檔案的一句話說明
EXTRA_DESC = {
    'docs/README.md': '文件總索引：依讀者的閱讀路徑、投影片、名詞、各檔說明',
    'spec/A1-contract-and-interfaces.md': '共用契約與介面規範：record、出處、審核、撤回、成品版本、存取層的規則（docs 之外，各文件的依據）',
}

# architecture.drawio 的頁與 PNG 沒有共同命名規則，用對照表（見 architecture/README.md 第 6 節）
ARCH_PNG = ['diagrams/c4/c4-1-context.png', 'diagrams/c4/c4-2-container.png', 'diagrams/c4/dfd-trust-boundaries.png',
            'diagrams/c4/c4-3-component-pipeline.png', 'diagrams/c4/c4-3-component-agent-proxy.png',
            'diagrams/c4/c4-3-component-extract.png']
NOTES = {('docs/architecture/architecture.drawio', 5): '已停止維護，PNG 不再重匯'}



PRIVATE_IP = re.compile(r'(?<![\w.])(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})(?![.\d]*\d)')


def redact(s, hosts):
    """不把內部主機位址帶進產生的檔案（原文件裡的寫法不動）：私有 IPv4 位址，以及文件裡它的末兩段簡寫（例如 a.b.c.d 寫成 c.d）。"""
    s = PRIVATE_IP.sub('〈內部主機〉', s)
    for h in hosts:
        s = re.sub(r'(?<![\w.])' + re.escape('.'.join(h.split('.')[-2:])) + r'(?![.\d]*\d)', '〈內部主機〉', s)
    return s


def plain(md):
    """標題的純文字：去掉行內 Markdown 符號。"""
    md = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', md)
    md = re.sub(r'`([^`]*)`', r'\1', md)
    md = re.sub(r'(\*\*|__|\*|_)(\S.*?\S|\S)\1', r'\2', md)
    return md.strip()


def slug(text, seen):
    """GitHub 式錨點：小寫、去掉標點（保留文字、數字、底線、連字號）、空白換成連字號；重複的加 -1、-2。"""
    base = re.sub(r'[^\w\- ]', '', text.lower()).replace(' ', '-')
    s, n = base, 0
    while s in seen:
        n += 1
        s = f'{base}-{n}'
    seen.add(s)
    return s


def headings(text):
    """標題清單。規則要與 explorer.html 的顯示器一致：``` 圍住的區塊裡不算，只認 ATX 標題（# 開頭）。"""
    out, seen, fence = [], set(), False
    for line in text.split('\n'):
        if re.match(r'^\s*```', line):
            fence = not fence
            continue
        m = None if fence else re.match(r'^(#{1,6})\s+(.*?)\s*#*\s*$', line)
        if m:
            t = plain(m.group(2))
            out.append({'level': len(m.group(1)), 'text': t, 'id': slug(t, seen)})
    return out


def readme_desc():
    """docs/README.md「各檔」表格的說明欄：{路徑: 一句話}。"""
    out, sub = {}, ''
    for line in open(os.path.join(ROOT, 'docs/README.md'), encoding='utf-8'):
        m = re.match(r'^### (\S+)/', line)
        if m:
            sub = m.group(1) + '/'
        m = re.match(r'^\| \[[^\]]+\]\(([^)]+\.md)\) \| (.+?) \|\s*$', line)
        if m:
            out['docs/' + os.path.normpath(m.group(1) if '/' in m.group(1) else sub + m.group(1))] = plain(m.group(2))
    return out


def category(path):
    p = path.split('/')
    return p[1] if p[0] == 'docs' and len(p) > 2 else ('spec' if p[0] == 'spec' else 'index')


def drawio_pages(path):
    s = open(os.path.join(ROOT, path), encoding='utf-8').read()
    names = [html.unescape(n) for n in re.findall(r'<diagram\b[^>]*?\bname="([^"]*)"', s)]
    d = os.path.dirname(path)
    out = []
    for i, name in enumerate(names, 1):
        if path.endswith('architecture.drawio'):
            cand = [ARCH_PNG[i - 1]] if i <= len(ARCH_PNG) else []
        else:
            kind = {'泳道': 'swimlane', '序列': 'sequence', '狀態': 'state'}
            m = re.match(r'(泳道|序列|狀態) (\d+)', name)
            pat = (f'diagrams/behavior/{kind[m.group(1)]}-{m.group(2)}-*.png' if path.endswith('behavior.drawio') and m else
                   f'diagrams/artifact/artifact-{i}-*.png' if path.endswith('artifact-system.drawio') else
                   f'er/er-{i}-*.png' if path.endswith('er-diagram.drawio') else
                   f'er/er-c-{i:02d}-*.png' if path.endswith('er-by-component.drawio') else None)
            cand = sorted(glob.glob(pat, root_dir=os.path.join(ROOT, d))) if pat else []
        png = os.path.join(d, cand[0]) if len(cand) == 1 and os.path.exists(os.path.join(ROOT, d, cand[0])) else None
        out.append({'page': i, 'name': name, 'png': png, 'note': NOTES.get((path, i))})
    return out


def main():
    desc = readme_desc()
    docs = {}
    raw = {p: open(os.path.join(ROOT, p), encoding='utf-8').read() for p in DOC_FILES}
    hosts = {h for t in raw.values() for h in PRIVATE_IP.findall(t)}
    for p in DOC_FILES:
        text = redact(raw[p], hosts)
        hs = headings(text)
        title = next((h['text'] for h in hs if h['level'] == 1), os.path.basename(p))
        docs[p] = {'title': title, 'cat': category(p), 'desc': desc.get(p) or EXTRA_DESC.get(p, ''),
                   'text': text, 'headings': hs}
    drawio = {p: drawio_pages(p) for p in DRAWIO_FILES}
    js = ('/* 由 gen_explorer_docs.py 產生，不要手改。文件改動後重跑：python3 docs/architecture/gen_explorer_docs.py */\n'
          'window.KMP_DOCS=' + json.dumps(docs, ensure_ascii=False) + ';\n'
          'window.KMP_DRAWIO=' + json.dumps(drawio, ensure_ascii=False, indent=0) + ';\n')
    with open(os.path.join(ROOT, OUT), 'w', encoding='utf-8') as f:
        f.write(js)
    miss = [f"{p} 第 {x['page']} 頁「{x['name']}」" for p, v in drawio.items() for x in v if not x['png']]
    print(f'{OUT}: {len(docs)} 份文件、{sum(len(v) for v in drawio.values())} 個 drawio 頁，{len(js.encode()) // 1024} KB')
    for m in miss:
        print('  沒有對應 PNG：', m)


if __name__ == '__main__':
    main()
