import html
import re
from typing import List


_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+?)\*(?!\*)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


def _render_inline(raw_line: str) -> str:
    """Escape HTML and apply inline Markdown formatting safely."""
    # Temporarily shield inline code spans so bold/italic won't touch code contents
    code_tokens: List[str] = []

    def _stash_code(m: re.Match) -> str:
        idx = len(code_tokens)
        escaped = html.escape(m.group(1))
        code_tokens.append(
            f"<code style='background:#E2E8F0; color:#0F172A; font-family:Consolas,monospace; "
            f"padding:1px 4px; border-radius:3px; font-size:9pt;'>{escaped}</code>"
        )
        return f"\x00CODE{idx}\x00"

    s = _INLINE_CODE_RE.sub(_stash_code, raw_line)
    s = html.escape(s)
    s = _BOLD_RE.sub(r"<b>\1</b>", s)
    s = _ITALIC_RE.sub(r"<i>\1</i>", s)
    s = _LINK_RE.sub(r"<a href='\2' style='color:#1D4ED8;'>\1</a>", s)

    for idx, tok in enumerate(code_tokens):
        s = s.replace(f"\x00CODE{idx}\x00", tok)
    return s


def _render_code_block(lang: str, code_text: str) -> str:
    lbl = html.escape(lang.strip()) if lang.strip() else "code"
    body = html.escape(code_text.rstrip("\n"))
    return (
        "<div style='margin:6px 0; border:1px solid #334155; border-radius:5px; background:#0F172A;'>"
        f"<div style='background:#1E293B; color:#93C5FD; font-family:Consolas,monospace; font-size:8pt; "
        f"padding:3px 8px; border-bottom:1px solid #334155;'>{lbl}</div>"
        f"<pre style='margin:0; padding:7px 9px; color:#E2E8F0; font-family:Consolas,monospace; "
        f"font-size:8.8pt; white-space:pre-wrap;'>{body}</pre>"
        "</div>"
    )


def _render_md_table(table_lines: List[str]) -> str:
    rows: List[List[str]] = []
    for ln in table_lines:
        s = ln.strip().strip("|")
        cells = [c.strip() for c in s.split("|")]
        rows.append(cells)
    if len(rows) < 2:
        return "<br>".join(_render_inline(x) for x in table_lines)

    # Check if row 1 is a separator like --- | :---:
    sep_cells = rows[1]
    has_sep = all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in sep_cells if c)
    header = rows[0] if has_sep else None
    body_rows = rows[2:] if has_sep else rows

    html_parts = [
        "<table cellspacing='0' cellpadding='4' style='border-collapse:collapse; margin:6px 0; "
        "width:100%; border:1px solid #CBD5E1; font-size:9pt;'>"
    ]
    if header:
        html_parts.append("<tr>")
        for h in header:
            html_parts.append(
                f"<th style='background:#1B365D; color:#FFFFFF; text-align:left; border:1px solid #334155;'>"
                f"{_render_inline(h)}</th>"
            )
        html_parts.append("</tr>")
    for ri, r in enumerate(body_rows):
        bg = "#F8FAFC" if ri % 2 == 1 else "#FFFFFF"
        html_parts.append(f"<tr style='background:{bg};'>")
        for c in r:
            html_parts.append(
                f"<td style='border:1px solid #CBD5E1; color:#1E293B;'>{_render_inline(c)}</td>"
            )
        html_parts.append("</tr>")
    html_parts.append("</table>")
    return "".join(html_parts)


def markdown_to_html(text: str) -> str:
    """
    Convert Markdown (headings, bold/italic, inline code, fenced code blocks, tables, lists, rules)
    into clean Qt QTextBrowser HTML. Handles unclosed streaming code fences safely.
    """
    raw = (text or "").replace("\r\n", "\n")
    lines = raw.split("\n")
    out: List[str] = []

    in_code = False
    code_lang = ""
    code_buf: List[str] = []
    in_ul = False
    in_ol = False
    tbl_buf: List[str] = []

    def close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    def flush_table() -> None:
        nonlocal tbl_buf
        if tbl_buf:
            out.append(_render_md_table(tbl_buf))
            tbl_buf = []

    for ln in lines:
        stripped = ln.strip()

        # Fenced code toggle
        if stripped.startswith("```"):
            flush_table()
            close_lists()
            if not in_code:
                in_code = True
                code_lang = stripped[3:].strip()
                code_buf = []
            else:
                out.append(_render_code_block(code_lang, "\n".join(code_buf)))
                in_code = False
                code_lang = ""
                code_buf = []
            continue

        if in_code:
            code_buf.append(ln)
            continue

        # Markdown table detection
        if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
            close_lists()
            tbl_buf.append(ln)
            continue
        else:
            flush_table()

        if not stripped:
            close_lists()
            out.append("<div style='height:5px;'></div>")
            continue

        # Horizontal rule
        if re.fullmatch(r"[-*_]{3,}", stripped):
            close_lists()
            out.append("<hr style='border:none; border-top:1px solid #CBD5E1; margin:6px 0;'/>")
            continue

        # Headings (# .. ####)
        m_h = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if m_h:
            close_lists()
            lvl = len(m_h.group(1))
            sz = {1: "12pt", 2: "11pt", 3: "10.2pt", 4: "9.8pt"}[lvl]
            out.append(
                f"<div style='font-size:{sz}; font-weight:bold; color:#0F172A; "
                f"margin:6px 0 3px 0;'>{_render_inline(m_h.group(2))}</div>"
            )
            continue

        # Blockquote
        if stripped.startswith("> "):
            close_lists()
            out.append(
                f"<div style='border-left:3px solid #3B82F6; padding:2px 8px; margin:3px 0; "
                f"color:#334155; background:#F1F5F9;'>{_render_inline(stripped[2:])}</div>"
            )
            continue

        # Unordered list
        m_ul = re.match(r"^[-*•]\s+(.+)$", stripped)
        if m_ul:
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul style='margin:3px 0 3px 18px; padding:0;'>")
                in_ul = True
            out.append(f"<li style='margin:2px 0;'>{_render_inline(m_ul.group(1))}</li>")
            continue

        # Ordered list
        m_ol = re.match(r"^\d+\.\s+(.+)$", stripped)
        if m_ol:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol style='margin:3px 0 3px 20px; padding:0;'>")
                in_ol = True
            out.append(f"<li style='margin:2px 0;'>{_render_inline(m_ol.group(1))}</li>")
            continue

        close_lists()
        out.append(f"<div style='margin:2px 0; line-height:1.4;'>{_render_inline(ln)}</div>")

    flush_table()
    close_lists()
    if in_code:
        # Render in-progress streamed code block cleanly
        out.append(_render_code_block(code_lang, "\n".join(code_buf)))

    return "".join(out)
