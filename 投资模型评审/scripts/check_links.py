# -*- coding: utf-8 -*-
"""检查仓库 Markdown 中的相对链接和旧路径残留。

用法（在任意目录）：
    python -B "投资模型评审/scripts/check_links.py"

- 相对链接：按所在文件解析，允许 URL 编码、锚点和 <...>；不检查 http(s)、mailto、纯锚点。
- 旧路径：列出 D:/Files/06_财报、a_share_finance、D:/AI/DSH-File 的残留位置，历史文档中属预期。
- 跳过：历史快照副本目录、输出目录、财报归档、.git 等。
退出码：存在失效相对链接时为 1，否则为 0。
"""
import os
import re
import sys
import urllib.parse
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKIP_DIRS = {"财报归档", ".git", "node_modules", "输出", "rebuild_test", "replay_v2", "snapshot", "out"}
OLD_RE = re.compile(r"(?:D:[/\\]Files[/\\]06_财报|a_share_finance|D:[/\\]AI[/\\]DSH-File)")


def main():
    root = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else ROOT
    broken = []
    oldpaths = []
    checked = 0
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in SKIP_DIRS and not d.startswith(".")]
        for f in fn:
            if not f.lower().endswith(".md"):
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, root).replace("\\", "/")
            try:
                with open(p, encoding="utf-8") as fh:
                    text = fh.read()
            except Exception as exc:
                print("READERR", rel, exc)
                continue
            checked += 1
            for m in re.finditer(r"\[[^\]]*\]\(([^)]+)\)", text):
                u = m.group(1).strip()
                if u.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                u = u.split("#")[0].strip()
                if not u:
                    continue
                u = u.split(' "')[0].strip("<>")
                u = urllib.parse.unquote(u)
                target = os.path.normpath(os.path.join(dp, u))
                if not os.path.exists(target):
                    line = text[: m.start()].count("\n") + 1
                    broken.append((rel, line, u))
            for m in OLD_RE.finditer(text):
                line = text[: m.start()].count("\n") + 1
                oldpaths.append((rel, line, text[max(0, m.start() - 25): m.start() + 45].replace("\n", " ")))
    print("checked markdown:", checked)
    print("== BROKEN", len(broken))
    for rel, line, u in broken:
        print("  %s:%s -> %s" % (rel, line, u))
    print("== OLD PATHS", len(oldpaths))
    for rel, n in Counter(r for r, _, _ in oldpaths).most_common():
        print("  %d  %s" % (n, rel))
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
