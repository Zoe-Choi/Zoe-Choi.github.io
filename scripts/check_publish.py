#!/usr/bin/env python3
"""Final gate on the built HTML in notes/. Run by .githooks/pre-push.

Scans visible text of every notes/*.html with publish_guard block patterns and the
private denylist. Any hit fails the push.
"""
import glob, html, io, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from publish_guard import load_denylist, scan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def visible_text(raw):
    raw = re.sub(r'<(script|style|svg)\b.*?</\1>', '', raw, flags=re.S | re.I)
    raw = re.sub(r'<head>.*?</head>', '', raw, flags=re.S | re.I)
    return html.unescape(re.sub(r'<[^>]+>', '', raw))


def main():
    denylist = load_denylist()
    blocks = []
    for path in sorted(glob.glob(os.path.join(ROOT, 'notes', '*.html'))):
        text = visible_text(io.open(path, encoding='utf-8').read())
        blocks += scan(os.path.relpath(path, ROOT), text, denylist)[0]
    if blocks:
        print('BLOCKED: possible sensitive content in notes/:')
        for b in blocks:
            print('  ' + b)
        sys.exit(1)
    print('publish check passed')


if __name__ == '__main__':
    main()
