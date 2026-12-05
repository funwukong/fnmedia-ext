# -*- coding: utf-8 -*-
"""发布文案脱敏：仅改 README.md / CHANGELOG.md，源码与软件不变。"""
import io, re, sys

def u(s):
    return bytes(s, "ascii").decode("unicode_escape")

MAP = [
    (u("AI\\u6210\\u4eba\\u77ed\\u5267"), u("AI**\\u77ed\\u5267")),
    (u("AI\\u6210\\u4eba\\u6f2b\\u5267"), u("AI**\\u6f2b\\u5267")),
    (u("\\u6210\\u4eba\\u5fae\\u77ed\\u5267"), u("**\\u5fae\\u77ed\\u5267")),
    (u("\\u6210\\u4eba\\u77ed\\u5267"), u("**\\u77ed\\u5267")),
    (u("\\u6210\\u4eba\\u6f2b\\u5267"), u("**\\u6f2b\\u5267")),
    (u("\\u65e5\\u97e9\\u6210\\u4eba"), u("\\u65e5\\u97e9**")),
    (u("\\u56fd\\u4ea7\\u6210\\u4eba"), u("\\u56fd\\u4ea7**")),
    (u("\\u4f26\\u7406\\u7247"), u("\\u4f26**\\u7247")),
    (u("\\u4f26\\u7406"), u("\\u4f26**")),
    (u("\\u4e71\\u4f26"), u("\\u4e71**")),
    (u("\\u6210\\u4eba"), u("**")),
]

def mask(text):
    n = 0
    for pat, rep in MAP:
        text, k = re.subn(re.escape(pat), rep, text)
        n += k
    return text, n

total = 0
for fn in ("README.md", "CHANGELOG.md"):
    with io.open(fn, "r", encoding="utf-8") as f:
        t = f.read()
    t2, k = mask(t)
    if k:
        with io.open(fn, "w", encoding="utf-8", newline="") as f:
            f.write(t2)
    print(fn, "replaced=", k)
    total += k
print("TOTAL=", total)
