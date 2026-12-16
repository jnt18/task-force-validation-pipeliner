"""Break points in inline code: a name breaks between its parts, not mid-word.

The theme lets inline code break anywhere, so a name in a narrow table column was split
letter by letter (``test_d|efiniti|on``), and browsers also break after every hyphen
(``-|his``). Here each inline code word is cut after ".", "_", "/", "," and "(" where a
name continues (``tfvp.|search.|base``, ``Database(|attributes=[...])``); the parts are
kept whole (``tables.css``) with ``<wbr>`` between them. Code blocks are untouched:
inline code is the only HTML Sphinx writes as ``<span class="pre">``.
"""

import re

PRE = re.compile(r'<span class="pre">([^<]*)</span>')
BREAK = re.compile(r"(?<=[._/,(])(?=[\w{\"'<-])")  # after these, where a name continues


def with_breaks(match: re.Match) -> str:
    parts = BREAK.split(match[1])
    if len(parts) == 1:
        return f'<span class="pre nobr">{match[1]}</span>'
    return '<span class="pre">' + "<wbr>".join(f'<span class="nobr">{p}</span>' for p in parts) + "</span>"


def add_breaks(app, pagename, templatename, context, doctree) -> None:
    if "body" in context:
        context["body"] = PRE.sub(with_breaks, context["body"])


def setup(app):
    app.connect("html-page-context", add_breaks)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
