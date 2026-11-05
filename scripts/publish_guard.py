"""Publish guard shared by build_notes.py and the pre-push hook.

Company-specific identifiers never live in this public repo. They are read from a
local denylist file outside any repo:
  $BLOG_DENYLIST, default ~/.config/blog-publish/denylist.txt
Each non-empty, non-# line is `regex<TAB>label` (label optional). Missing file aborts.
"""
import io, os, re, sys

DENYLIST_PATH = os.environ.get('BLOG_DENYLIST') or os.path.join(
    os.path.expanduser('~'), '.config', 'blog-publish', 'denylist.txt')

# Generic patterns: block the build.
BLOCK_PATTERNS = [
    (r'\b(?!0\.0\.0\.0\b|127\.0\.0\.1\b)(?:\d{1,3}\.){3}\d{1,3}\b', 'IP address'),
    (r'\.co\.kr\b', 'Korean company domain'),
    (r'[\w.+-]+@[\w-]+\.[\w.-]+', 'email address'),
    (r'\b01[016789]-?\d{3,4}-?\d{4}\b', 'phone number'),
    (r'\b\d{6}-?[1-4]\d{6}\b', 'resident registration number'),
    (r'\b(?:\d{4}[- ]){3}\d{4}\b', 'card number'),
    (r'(?i)\b(password|passwd|secret_key|access_key|api_key|token)\s*[:=]\s*\S+', 'credential assignment'),
    (r'AKIA[0-9A-Z]{16}', 'AWS access key id'),
    (r'(?i)-----BEGIN [A-Z ]*PRIVATE KEY-----', 'private key'),
    (r'(?i)/(?:home|Users)/[a-z][\w.-]+', 'user home path'),
    (r'면접', 'interview content'),
]

# Own-environment wording next to a sized number: needs explicit confirmation.
WARN_CONTEXT = re.compile(r'우리|사내|현재|운영 서버|운영 하둡|실측|측정값')
WARN_NUMBER = re.compile(r'\d[\d.,]*\s*(?:대|TB|GB|GiB|MB|%|코어|core)', re.I)

# Allowed placeholders that look like matches, e.g. `git@github.com` in docs.
ALLOW = re.compile(r'git@github\.com|actions/checkout@|noreply@')


def load_denylist():
    if not os.path.isfile(DENYLIST_PATH):
        sys.exit('ABORT: private denylist not found: %s\n'
                 '  Create it (regex<TAB>label per line) or set BLOG_DENYLIST.' % DENYLIST_PATH)
    pats = []
    for ln in io.open(DENYLIST_PATH, encoding='utf-8'):
        ln = ln.rstrip('\n')
        if not ln.strip() or ln.lstrip().startswith('#'):
            continue
        pat, _, label = ln.partition('\t')
        pats.append((pat, label.strip() or 'private denylist'))
    if not pats:
        sys.exit('ABORT: private denylist is empty: %s' % DENYLIST_PATH)
    return pats


def scan(name, text, denylist):
    """Return (blocks, warns) as printable strings."""
    blocks, warns = [], []
    for pat, label in BLOCK_PATTERNS + denylist:
        for m in re.finditer(pat, text):
            if ALLOW.search(text[max(0, m.start() - 20):m.end() + 20]):
                continue
            line = text.count('\n', 0, m.start()) + 1
            blocks.append('%s:%d  %s  %r' % (name, line, label, m.group(0)[:40]))
    for i, ln in enumerate(text.split('\n'), 1):
        if WARN_CONTEXT.search(ln) and WARN_NUMBER.search(ln):
            warns.append('%s:%d  %s' % (name, i, ln.strip()[:120]))
    return blocks, warns
