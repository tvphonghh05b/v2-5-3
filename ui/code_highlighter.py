import os
import re
from typing import List, Tuple

from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat


def _make_fmt(color_hex: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(color_hex))
    if bold:
        fmt.setFontWeight(QFont.Weight.Bold)
    if italic:
        fmt.setFontItalic(True)
    return fmt


_PY_KW = (
    "False None True and as assert async await break class continue def del elif else except "
    "finally for from global if import in is lambda nonlocal not or pass raise return try while with yield"
).split()

_CS_KW = (
    "abstract as base bool break byte case catch char checked class const continue decimal default "
    "delegate do double else enum event explicit extern false finally fixed float for foreach goto "
    "if implicit in int interface internal is lock long namespace new null object operator out override "
    "params private protected public readonly ref return sbyte sealed short sizeof stackalloc static "
    "string struct switch this throw true try typeof uint ulong unchecked unsafe ushort using var virtual void volatile while async await"
).split()

_JS_KW = (
    "async await break case catch class const continue debugger default delete do else export extends "
    "false finally for from function if import in instanceof let new null return super switch this throw "
    "true try typeof undefined var void while with yield"
).split()

_SQL_KW = (
    "SELECT FROM WHERE INSERT INTO UPDATE DELETE CREATE TABLE DROP ALTER INDEX VIEW JOIN LEFT RIGHT INNER "
    "OUTER ON GROUP BY ORDER ASC DESC LIMIT AND OR NOT NULL AS DISTINCT VALUES SET PRIMARY KEY FOREIGN UNIQUE"
).split()


class CodeSyntaxHighlighter(QSyntaxHighlighter):
    """Lightweight multi-language syntax highlighter tuned for the dark (#0F172A) Studio IDE."""

    def __init__(self, document):
        super().__init__(document)
        self._lang = "python"
        self._rules: List[Tuple[re.Pattern, QTextCharFormat]] = []

        # Palette (Slate/Sky/Violet/Emerald/Amber dark theme)
        self.f_kw = _make_fmt("#C084FC", bold=True)        # Violet keywords
        self.f_type = _make_fmt("#38BDF8", bold=True)      # Sky classes / sections / tags
        self.f_func = _make_fmt("#60A5FA")                 # Blue function names
        self.f_str = _make_fmt("#34D399")                  # Emerald strings
        self.f_num = _make_fmt("#FBBF24")                  # Amber numbers
        self.f_cmt = _make_fmt("#64748B", italic=True)     # Muted slate comments
        self.f_dec = _make_fmt("#F472B6")                  # Pink decorators / keys

        self.set_language_by_filename("app.py")

    def set_language_by_filename(self, filename: str) -> None:
        ext = os.path.splitext(filename or "")[1].lower()
        if ext in (".py", ".spec"):
            lang = "python"
        elif ext in (".cs", ".java", ".kt", ".kts", ".c", ".cpp", ".h"):
            lang = "csharp"
        elif ext in (".js", ".ts", ".jsx", ".tsx"):
            lang = "javascript"
        elif ext in (".html", ".htm", ".xml", ".csproj"):
            lang = "xml"
        elif ext in (".yml", ".yaml"):
            lang = "yaml"
        elif ext == ".json":
            lang = "json"
        elif ext == ".sql":
            lang = "sql"
        elif ext in (".iss", ".ini", ".cfg"):
            lang = "ini"
        elif ext == ".css":
            lang = "css"
        else:
            lang = "plain"

        if lang == self._lang and self._rules:
            return
        self._lang = lang
        self._build_rules()
        self.rehighlight()

    def _build_rules(self) -> None:
        r: List[Tuple[re.Pattern, QTextCharFormat]] = []
        lang = self._lang

        if lang == "python":
            kw_pat = r"\b(?:" + "|".join(_PY_KW) + r")\b"
            r.append((re.compile(kw_pat), self.f_kw))
            r.append((re.compile(r"\b(?:self|cls|int|str|float|bool|list|dict|set|tuple|Any|Dict|List|Optional|Tuple)\b"), self.f_type))
            r.append((re.compile(r"@\w+(?:\.\w+)*"), self.f_dec))
            r.append((re.compile(r"\bdef\s+(\w+)"), self.f_func))
            r.append((re.compile(r"\bclass\s+(\w+)"), self.f_type))
            r.append((re.compile(r"\b\d+(?:\.\d+)?\b"), self.f_num))
            r.append((re.compile(r'(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')'), self.f_str))
            r.append((re.compile(r"#[^\n]*"), self.f_cmt))

        elif lang == "csharp":
            kw_pat = r"\b(?:" + "|".join(_CS_KW) + r")\b"
            r.append((re.compile(kw_pat), self.f_kw))
            r.append((re.compile(r"\b[A-Z][A-Za-z0-9_]*\b"), self.f_type))
            r.append((re.compile(r"\b\d+(?:\.\d+)?[fFdDmM]?\b"), self.f_num))
            r.append((re.compile(r'"(?:\\.|[^"\\])*"'), self.f_str))
            r.append((re.compile(r"//[^\n]*"), self.f_cmt))

        elif lang == "javascript":
            kw_pat = r"\b(?:" + "|".join(_JS_KW) + r")\b"
            r.append((re.compile(kw_pat), self.f_kw))
            r.append((re.compile(r"\b(?:document|window|console|localStorage|JSON|Array|Object|Promise|Math)\b"), self.f_type))
            r.append((re.compile(r"\b\d+(?:\.\d+)?\b"), self.f_num))
            r.append((re.compile(r'(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`)'), self.f_str))
            r.append((re.compile(r"//[^\n]*"), self.f_cmt))

        elif lang == "xml":
            r.append((re.compile(r"</?[A-Za-z0-9_:\-]+"), self.f_type))
            r.append((re.compile(r"/?>"), self.f_type))
            r.append((re.compile(r"\b[A-Za-z0-9_:\-]+(?=\s*=)"), self.f_dec))
            r.append((re.compile(r'"[^"]*"|\'[^\']*\''), self.f_str))
            r.append((re.compile(r"<!--.*?-->"), self.f_cmt))

        elif lang == "yaml":
            r.append((re.compile(r"^\s*[A-Za-z0-9_.\-]+(?=\s*:)"), self.f_dec))
            r.append((re.compile(r"\b(?:true|false|yes|no|null)\b", re.IGNORECASE), self.f_kw))
            r.append((re.compile(r"\b\d+(?:\.\d+)?\b"), self.f_num))
            r.append((re.compile(r'(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')'), self.f_str))
            r.append((re.compile(r"#[^\n]*"), self.f_cmt))

        elif lang == "json":
            r.append((re.compile(r'"(?:\\.|[^"\\])*"(?=\s*:)'), self.f_dec))
            r.append((re.compile(r'(?<=:)\s*"(?:\\.|[^"\\])*"'), self.f_str))
            r.append((re.compile(r"\b(?:true|false|null)\b"), self.f_kw))
            r.append((re.compile(r"\b-?\d+(?:\.\d+)?\b"), self.f_num))

        elif lang == "sql":
            kw_pat = r"\b(?:" + "|".join(_SQL_KW) + r")\b"
            r.append((re.compile(kw_pat, re.IGNORECASE), self.f_kw))
            r.append((re.compile(r"\b\d+(?:\.\d+)?\b"), self.f_num))
            r.append((re.compile(r"'(?:''|[^'])*'"), self.f_str))
            r.append((re.compile(r"--[^\n]*"), self.f_cmt))

        elif lang == "ini":
            r.append((re.compile(r"^\s*\[[^\]]+\]"), self.f_type))
            r.append((re.compile(r"^\s*#define\b"), self.f_kw))
            r.append((re.compile(r"^\s*[A-Za-z0-9_]+(?=\s*=)"), self.f_dec))
            r.append((re.compile(r'"[^"]*"'), self.f_str))
            r.append((re.compile(r";[^\n]*"), self.f_cmt))

        elif lang == "css":
            r.append((re.compile(r"[.#]?[A-Za-z0-9_\-]+(?=\s*\{)"), self.f_type))
            r.append((re.compile(r"[A-Za-z\-]+(?=\s*:)"), self.f_dec))
            r.append((re.compile(r"#[0-9A-Fa-f]{3,6}\b|\b\d+(?:px|pt|em|rem|%)?\b"), self.f_num))
            r.append((re.compile(r"/\*.*?\*/"), self.f_cmt))

        self._rules = r

    def highlightBlock(self, text: str) -> None:
        for pat, fmt in self._rules:
            for m in pat.finditer(text):
                start = m.start()
                length = m.end() - start
                if length > 0:
                    self.setFormat(start, length, fmt)
