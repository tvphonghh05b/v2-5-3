import hashlib
import html as html_lib
import json
import os
import re
import sqlite3
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.storage import get_kb_db_path


DEFAULT_CATEGORIES: List[str] = [
    "Chung (General)",
    "Kỹ thuật & Máy móc",
    "Hàng hải & IMO / LOP",
    "Lập trình & Mã nguồn",
    "Tài liệu Công ty / Quy trình",
    "Hỏi - Đáp chuẩn (Q&A)",
]

SUPPORTED_TEXT_EXTS = {
    ".txt", ".md", ".csv", ".json", ".xml", ".yml", ".yaml", ".ini", ".cfg", ".log",
    ".py", ".cs", ".js", ".ts", ".jsx", ".tsx", ".html", ".htm", ".css", ".sql",
    ".kt", ".java", ".c", ".cpp", ".h", ".hpp", ".bat", ".ps1", ".sh", ".iss", ".spec",
}
SUPPORTED_OFFICE_EXTS = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx"}
SUPPORTED_ARCHIVE_EXTS = {".zip"}
SUPPORTED_ALL_EXTS = SUPPORTED_TEXT_EXTS | SUPPORTED_OFFICE_EXTS | SUPPORTED_ARCHIVE_EXTS


def _extract_pdf_segments(file_path: str) -> List[Tuple[str, str]]:
    segments: List[Tuple[str, str]] = []
    try:
        import pdfplumber
        with pdfplumber.open(file_path) as pdf:
            for idx, page in enumerate(pdf.pages, start=1):
                parts: List[str] = []
                txt = (page.extract_text() or "").strip()
                if txt:
                    parts.append(txt)
                try:
                    tables = page.extract_tables() or []
                    for ti, tbl in enumerate(tables, start=1):
                        t_rows = []
                        for row in tbl:
                            if not row:
                                continue
                            cells = [str(c or "").replace("\n", " ").strip() for c in row]
                            if any(cells):
                                t_rows.append(" | ".join(cells))
                        if t_rows:
                            parts.append(f"[PDF Table {ti}]\n" + "\n".join(t_rows))
                except Exception:
                    pass
                combined = "\n\n".join(parts).strip()
                if combined:
                    segments.append((f"Page {idx}", combined))
        if segments:
            return segments
    except Exception:
        pass

    from pypdf import PdfReader
    reader = PdfReader(file_path)
    for idx, page in enumerate(reader.pages, start=1):
        try:
            txt = (page.extract_text() or "").strip()
        except Exception:
            txt = ""
        if txt:
            segments.append((f"Page {idx}", txt))
    return segments


def _extract_xlsx_segments(file_path: str) -> List[Tuple[str, str]]:
    import openpyxl
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    segments: List[Tuple[str, str]] = []
    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            lines: List[str] = []
            for r_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if r_idx > 5000:
                    lines.append("... (truncated after 5000 rows)")
                    break
                vals = [str(v).replace("\n", " ").strip() if v is not None else "" for v in row]
                while vals and vals[-1] == "":
                    vals.pop()
                if any(vals):
                    lines.append(" | ".join(vals))
            if lines:
                segments.append((f"Sheet: {sheet_name}", "\n".join(lines)))
    finally:
        wb.close()
    return segments


def _extract_pptx_segments(file_path: str) -> List[Tuple[str, str]]:
    """Extract text from PowerPoint .pptx slides using stdlib zipfile + XML."""
    segments: List[Tuple[str, str]] = []
    with zipfile.ZipFile(file_path, "r") as zf:
        slide_names = sorted(
            [n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.findall(r"\d+", s)[-1]),
        )
        for idx, sname in enumerate(slide_names, start=1):
            try:
                root = ET.fromstring(zf.read(sname))
                texts = [el.text.strip() for el in root.iter() if el.tag.endswith("}t") and el.text and el.text.strip()]
                if texts:
                    segments.append((f"Slide {idx}", "\n".join(texts)))
            except Exception:
                continue
    return segments


def extract_document_segments(file_path: str) -> List[Tuple[str, str]]:
    """Extract (location_tag, text) segments from PDF, DOCX, XLSX/XLSM, PPTX, TXT, CSV, or Source Code."""
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".pdf":
        return _extract_pdf_segments(file_path)
    if ext in (".xlsx", ".xlsm"):
        return _extract_xlsx_segments(file_path)
    if ext == ".pptx":
        return _extract_pptx_segments(file_path)
    if ext == ".docx":
        from docx import Document
        doc = Document(file_path)
        buf: List[str] = []
        for p in doc.paragraphs:
            t = p.text.strip()
            if t:
                buf.append(t)
        for ti, tbl in enumerate(doc.tables, start=1):
            rows_txt = []
            for row in tbl.rows:
                vals = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(vals):
                    rows_txt.append(" | ".join(vals))
            if rows_txt:
                buf.append(f"[Table {ti}]\n" + "\n".join(rows_txt))
        full = "\n".join(buf).strip()
        return [("Document", full)] if full else []
    if ext in SUPPORTED_TEXT_EXTS:
        raw = open(file_path, "r", encoding="utf-8", errors="replace").read().strip()
        return [("Text/Code", raw)] if raw else []
    raise ValueError(f"Định dạng chưa hỗ trợ: {ext}")


def chunk_segments(
    segments: List[Tuple[str, str]],
    chunk_size: int = 1200,
    overlap: int = 180,
) -> List[Tuple[str, str]]:
    """Split extracted segments into overlapping searchable chunks."""
    chunks: List[Tuple[str, str]] = []
    for loc, text in segments:
        clean = re.sub(r"\r\n?", "\n", text)
        clean = re.sub(r"[ \t]+", " ", clean)
        clean = re.sub(r"\n{3,}", "\n\n", clean).strip()
        if len(clean) <= chunk_size:
            if clean:
                chunks.append((loc, clean))
            continue
        start = 0
        part = 1
        n = len(clean)
        while start < n:
            end = min(n, start + chunk_size)
            if end < n:
                nl = clean.rfind("\n", start + chunk_size // 2, end)
                if nl > start:
                    end = nl
                else:
                    sp = clean.rfind(" ", start + chunk_size // 2, end)
                    if sp > start:
                        end = sp
            piece = clean[start:end].strip()
            if piece:
                chunks.append((f"{loc} (Part {part})", piece))
                part += 1
            if end >= n:
                break
            start = max(start + 1, end - overlap)
    return chunks


def _strip_html_to_text(raw_html: str) -> Tuple[str, str]:
    """Extract page <title> and clean readable text from HTML without external dependencies."""
    m_title = re.search(r"<title[^>]*>(.*?)</title>", raw_html, flags=re.IGNORECASE | re.DOTALL)
    title = html_lib.unescape(re.sub(r"\s+", " ", m_title.group(1))).strip() if m_title else ""

    cleaned = re.sub(r"<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", raw_html, flags=re.IGNORECASE | re.DOTALL)
    cleaned = re.sub(r"<(br|p|div|li|tr|h[1-6])[^>]*>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in cleaned.splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    return title, text


class LocalKnowledgeBase:
    """
    Offline SQLite FTS5 Big Data Knowledge Base & AI Training Hub.
    Supports PDF, Excel (.xlsx/.xlsm), Word (.docx), PowerPoint (.pptx), ZIP archives,
    Source Code, Pasted Knowledge Notes, Custom Q&A Teaching Pairs, and Web URLs.
    """

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = str(db_path or get_kb_db_path())
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    filepath TEXT NOT NULL UNIQUE,
                    file_hash TEXT NOT NULL,
                    ext TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    chunk_count INTEGER NOT NULL,
                    added_at TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'Chung (General)',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    source_type TEXT NOT NULL DEFAULT 'file'
                )
            """)
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(documents)").fetchall()}
            if "category" not in cols:
                conn.execute("ALTER TABLE documents ADD COLUMN category TEXT NOT NULL DEFAULT 'Chung (General)'")
            if "enabled" not in cols:
                conn.execute("ALTER TABLE documents ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")
            if "source_type" not in cols:
                conn.execute("ALTER TABLE documents ADD COLUMN source_type TEXT NOT NULL DEFAULT 'file'")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS qa_pairs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    doc_id INTEGER NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'Hỏi - Đáp chuẩn (Q&A)',
                    added_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    doc_id UNINDEXED,
                    filename,
                    location,
                    content,
                    tokenize = 'unicode61'
                )
            """)
            conn.commit()

    def _hash_bytes(self, data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()[:16]

    def _file_hash(self, file_path: str) -> str:
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            while True:
                blk = f.read(65536)
                if not blk:
                    break
                h.update(blk)
        return h.hexdigest()[:16]

    def _upsert_document(
        self,
        filename: str,
        unique_key: str,
        fhash: str,
        ext: str,
        size_bytes: int,
        chunks: List[Tuple[str, str]],
        category: str = "Chung (General)",
        source_type: str = "file",
    ) -> int:
        now_str = datetime.now().strftime("%d/%b/%y %H:%M")
        cat = (category or "Chung (General)").strip()
        with self._connect() as conn:
            cur = conn.execute("SELECT id FROM documents WHERE filepath = ?", (unique_key,))
            existing = cur.fetchone()
            if existing:
                doc_id = int(existing["id"])
                conn.execute("DELETE FROM chunks_fts WHERE doc_id = ?", (doc_id,))
                conn.execute(
                    """UPDATE documents
                       SET filename=?, file_hash=?, ext=?, size_bytes=?, chunk_count=?, added_at=?, category=?, source_type=?
                       WHERE id=?""",
                    (filename, fhash, ext, size_bytes, len(chunks), now_str, cat, source_type, doc_id),
                )
            else:
                cur = conn.execute(
                    """INSERT INTO documents
                       (filename, filepath, file_hash, ext, size_bytes, chunk_count, added_at, category, enabled, source_type)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                    (filename, unique_key, fhash, ext, size_bytes, len(chunks), now_str, cat, source_type),
                )
                doc_id = int(cur.lastrowid)

            conn.executemany(
                "INSERT INTO chunks_fts (doc_id, filename, location, content) VALUES (?, ?, ?, ?)",
                [(doc_id, filename, loc, txt) for loc, txt in chunks],
            )
            conn.commit()
        return doc_id

    # ----------------------------------------------------------
    # INGESTION METHODS (FILE, ZIP, FOLDER, NOTE, Q&A, WEB URL)
    # ----------------------------------------------------------
    def ingest_file(
        self,
        file_path: str,
        category: str = "Chung (General)",
        display_name_override: str = "",
        unique_key_override: str = "",
    ) -> Dict[str, Any]:
        abs_path = os.path.abspath(file_path)
        if not os.path.isfile(abs_path):
            raise FileNotFoundError(f"Không tìm thấy tệp: {abs_path}")

        ext = os.path.splitext(abs_path)[1].lower()
        if ext == ".zip":
            return self.ingest_zip(abs_path, category=category)

        fname = display_name_override or os.path.basename(abs_path)
        unique_key = unique_key_override or abs_path
        size_b = os.path.getsize(abs_path)
        fhash = self._file_hash(abs_path)

        segments = extract_document_segments(abs_path)
        chunks = chunk_segments(segments)
        if not chunks:
            raise ValueError(f"Không trích xuất được văn bản từ '{fname}' (PDF dạng ảnh scan chưa OCR?).")

        doc_id = self._upsert_document(
            filename=fname,
            unique_key=unique_key,
            fhash=fhash,
            ext=ext,
            size_bytes=size_b,
            chunks=chunks,
            category=category,
            source_type="file",
        )
        return {
            "doc_id": doc_id,
            "filename": fname,
            "files_indexed": 1,
            "chunks": len(chunks),
            "chunks_indexed": len(chunks),
            "skipped": [],
        }

    def ingest_zip(
        self,
        zip_path: str,
        category: str = "Chung (General)",
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> Dict[str, Any]:
        """Extract supported files from a .zip archive and index each one into SQLite FTS5."""
        abs_zip = os.path.abspath(zip_path)
        zip_name = os.path.basename(abs_zip)
        added = 0
        total_chunks = 0
        skipped: List[str] = []

        with zipfile.ZipFile(abs_zip, "r") as zf:
            members = [
                info for info in zf.infolist()
                if not info.is_dir()
                and not info.filename.startswith("__MACOSX/")
                and os.path.splitext(info.filename)[1].lower() in (SUPPORTED_TEXT_EXTS | SUPPORTED_OFFICE_EXTS)
            ]
            total = len(members)
            with tempfile.TemporaryDirectory() as tmp:
                for idx, info in enumerate(members, start=1):
                    if progress_cb:
                        progress_cb(idx, total, f"{zip_name} → {info.filename}")
                    ext = os.path.splitext(info.filename)[1].lower()
                    tmp_file = os.path.join(tmp, f"item_{idx}{ext}")
                    try:
                        with open(tmp_file, "wb") as f:
                            f.write(zf.read(info.filename))
                        res = self.ingest_file(
                            tmp_file,
                            category=category,
                            display_name_override=f"[{zip_name}] {info.filename}",
                            unique_key_override=f"zip://{abs_zip}::{info.filename}",
                        )
                        added += 1
                        total_chunks += res["chunks"]
                    except Exception as exc:
                        skipped.append(f"{info.filename}: {exc}")

        return {"files_indexed": added, "chunks_indexed": total_chunks, "chunks": total_chunks, "skipped": skipped}

    def ingest_folder(
        self,
        folder_path: str,
        category: str = "Chung (General)",
        max_files: int = 800,
        progress_cb: Optional[Callable[[int, int, str], None]] = None,
    ) -> Dict[str, Any]:
        skip_dirs = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build", "bin", "obj"}
        candidates: List[str] = []
        for root, dirs, files in os.walk(folder_path):
            dirs[:] = [d for d in dirs if d not in skip_dirs]
            for fn in sorted(files):
                if len(candidates) >= max_files:
                    break
                ext = os.path.splitext(fn)[1].lower()
                if ext in SUPPORTED_ALL_EXTS:
                    candidates.append(os.path.join(root, fn))

        added = 0
        total_chunks = 0
        skipped: List[str] = []
        total = len(candidates)
        for idx, fp in enumerate(candidates, start=1):
            if progress_cb:
                progress_cb(idx, total, os.path.basename(fp))
            try:
                info = self.ingest_file(fp, category=category)
                added += int(info.get("files_indexed", 1))
                total_chunks += int(info.get("chunks_indexed", info.get("chunks", 0)))
                skipped.extend(info.get("skipped") or [])
            except Exception as exc:
                skipped.append(f"{os.path.basename(fp)}: {exc}")
        return {"files_indexed": added, "chunks_indexed": total_chunks, "skipped": skipped}

    def ingest_text_note(
        self,
        title: str,
        content: str,
        category: str = "Tài liệu Công ty / Quy trình",
    ) -> Dict[str, Any]:
        """Directly load pasted text / notes / procedures into the AI Knowledge Base."""
        clean_title = (title or "").strip()
        clean_text = (content or "").strip()
        if not clean_title:
            raise ValueError("Vui lòng nhập tiêu đề cho kiến thức.")
        if not clean_text:
            raise ValueError("Nội dung kiến thức không được để trống.")

        raw_bytes = clean_text.encode("utf-8")
        slug = re.sub(r"[^0-9A-Za-z\u00C0-\u1EF9]+", "_", clean_title).strip("_")[:48]
        unique_key = f"note://{slug}_{self._hash_bytes(raw_bytes)[:8]}"
        chunks = chunk_segments([("Note", clean_text)])

        doc_id = self._upsert_document(
            filename=clean_title,
            unique_key=unique_key,
            fhash=self._hash_bytes(raw_bytes),
            ext=".note",
            size_bytes=len(raw_bytes),
            chunks=chunks,
            category=category,
            source_type="note",
        )
        return {"doc_id": doc_id, "filename": clean_title, "chunks": len(chunks)}

    def ingest_qa_pair(
        self,
        question: str,
        answer: str,
        category: str = "Hỏi - Đáp chuẩn (Q&A)",
    ) -> Dict[str, Any]:
        """Teach the AI an exact Question -> Answer pair (highest priority during RAG retrieval)."""
        q = (question or "").strip()
        a = (answer or "").strip()
        if not q or not a:
            raise ValueError("Cần nhập đầy đủ cả Câu hỏi và Câu trả lời chuẩn.")

        combined = f"QUESTION: {q}\nSTANDARD ANSWER:\n{a}"
        raw_bytes = combined.encode("utf-8")
        short_name = f"Q&A: {q[:68]}"
        unique_key = f"qa://{self._hash_bytes(raw_bytes)}"
        chunks = [("Custom Q&A", combined)]

        doc_id = self._upsert_document(
            filename=short_name,
            unique_key=unique_key,
            fhash=self._hash_bytes(raw_bytes),
            ext=".qa",
            size_bytes=len(raw_bytes),
            chunks=chunks,
            category=category,
            source_type="qa",
        )
        now_str = datetime.now().strftime("%d/%b/%y %H:%M")
        with self._connect() as conn:
            conn.execute("DELETE FROM qa_pairs WHERE doc_id = ?", (doc_id,))
            conn.execute(
                "INSERT INTO qa_pairs (doc_id, question, answer, category, added_at) VALUES (?, ?, ?, ?, ?)",
                (doc_id, q, a, category, now_str),
            )
            conn.commit()
        return {"doc_id": doc_id, "filename": short_name, "chunks": 1}

    def ingest_url(
        self,
        url: str,
        category: str = "Chung (General)",
        timeout: int = 15,
    ) -> Dict[str, Any]:
        """Fetch an online webpage, strip HTML cleanly, and index it into the Offline KB."""
        u = (url or "").strip()
        if not (u.startswith("http://") or u.startswith("https://")):
            raise ValueError("Vui lòng nhập đường dẫn bắt đầu bằng http:// hoặc https://")

        req = urllib.request.Request(u, headers={"User-Agent": "PersonalAIStudio/1.1"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")

        page_title, clean_text = _strip_html_to_text(raw)
        if not clean_text or len(clean_text) < 20:
            raise ValueError("Không đọc được nội dung văn bản từ trang web này.")

        display = f"[Web] {page_title[:65]}" if page_title else f"[Web] {u[:65]}"
        raw_bytes = clean_text.encode("utf-8")
        chunks = chunk_segments([(f"URL: {u}", clean_text)])

        doc_id = self._upsert_document(
            filename=display,
            unique_key=u,
            fhash=self._hash_bytes(raw_bytes),
            ext=".web",
            size_bytes=len(raw_bytes),
            chunks=chunks,
            category=category,
            source_type="web",
        )
        return {"doc_id": doc_id, "filename": display, "chunks": len(chunks)}

    # ----------------------------------------------------------
    # MANAGEMENT, PREVIEW & EXPORT
    # ----------------------------------------------------------
    def list_documents(self, category_filter: str = "") -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if category_filter and category_filter != "Tất cả (All)":
                rows = conn.execute(
                    "SELECT id, filename, filepath, ext, size_bytes, chunk_count, added_at, category, enabled, source_type "
                    "FROM documents WHERE category = ? ORDER BY id DESC",
                    (category_filter,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, filename, filepath, ext, size_bytes, chunk_count, added_at, category, enabled, source_type "
                    "FROM documents ORDER BY id DESC"
                ).fetchall()
            return [dict(r) for r in rows]

    def list_categories(self) -> List[str]:
        cats = list(DEFAULT_CATEGORIES)
        with self._connect() as conn:
            rows = conn.execute("SELECT DISTINCT category FROM documents").fetchall()
            for r in rows:
                c = str(r["category"] or "").strip()
                if c and c not in cats:
                    cats.append(c)
        return cats

    def get_stats(self) -> Dict[str, int]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS docs, "
                "SUM(CASE WHEN enabled=1 THEN 1 ELSE 0 END) AS active_docs, "
                "COALESCE(SUM(chunk_count), 0) AS chunks, "
                "COALESCE(SUM(size_bytes), 0) AS total_bytes FROM documents"
            ).fetchone()
            qa_row = conn.execute("SELECT COUNT(*) AS qas FROM qa_pairs").fetchone()
            return {
                "docs": int(row["docs"] or 0),
                "active_docs": int(row["active_docs"] or 0),
                "chunks": int(row["chunks"] or 0),
                "total_bytes": int(row["total_bytes"] or 0),
                "qas": int(qa_row["qas"] or 0),
            }

    def set_document_enabled(self, doc_id: int, enabled: bool) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE documents SET enabled = ? WHERE id = ?", (1 if enabled else 0, int(doc_id)))
            conn.commit()

    def set_document_category(self, doc_id: int, category: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE documents SET category = ? WHERE id = ?", (category.strip(), int(doc_id)))
            conn.execute("UPDATE qa_pairs SET category = ? WHERE doc_id = ?", (category.strip(), int(doc_id)))
            conn.commit()

    def get_document_preview(self, doc_id: int, max_chunks: int = 8) -> str:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT location, content FROM chunks_fts WHERE doc_id = ? LIMIT ?",
                (int(doc_id), max_chunks),
            ).fetchall()
        if not rows:
            return "(Không có nội dung)"
        return "\n\n====================\n\n".join(f"[{r['location']}]\n{r['content']}" for r in rows)

    def delete_document(self, doc_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM chunks_fts WHERE doc_id = ?", (int(doc_id),))
            conn.execute("DELETE FROM qa_pairs WHERE doc_id = ?", (int(doc_id),))
            conn.execute("DELETE FROM documents WHERE id = ?", (int(doc_id),))
            conn.commit()

    def clear_all(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM chunks_fts")
            conn.execute("DELETE FROM qa_pairs")
            conn.execute("DELETE FROM documents")
            conn.commit()

    # ----------------------------------------------------------
    # SEARCH & RAG RETRIEVAL (ONLY ENABLED DOCS, Q&A PRIORITIZED)
    # ----------------------------------------------------------
    def search(self, query: str, top_k: int = 6, category_filter: str = "") -> List[Dict[str, Any]]:
        tokens = [
            t for t in re.findall(r"[0-9A-Za-z\u00C0-\u1EF9_]+", (query or "").strip())
            if len(t) >= 2
        ]
        if not tokens:
            return []

        seen: List[str] = []
        for tok in tokens:
            low = tok.lower()
            if low not in seen:
                seen.append(low)
        fts_expr = " OR ".join(f'"{t}"' for t in seen[:14])

        sql = """
            SELECT c.doc_id, c.filename, c.location, c.content, d.category, d.source_type,
                   bm25(chunks_fts) AS rank
            FROM chunks_fts c
            JOIN documents d ON d.id = c.doc_id
            WHERE chunks_fts MATCH ? AND d.enabled = 1
        """
        params: List[Any] = [fts_expr]
        if category_filter and category_filter != "Tất cả (All)":
            sql += " AND d.category = ?"
            params.append(category_filter)

        sql += " ORDER BY (CASE WHEN d.source_type = 'qa' THEN 0 ELSE 1 END), rank LIMIT ?"
        params.append(max(1, int(top_k)))

        with self._connect() as conn:
            try:
                rows = conn.execute(sql, tuple(params)).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.OperationalError:
                return []

    def build_rag_context(
        self,
        query: str,
        top_k: int = 6,
        max_chars: int = 6000,
        category_filter: str = "",
    ) -> Tuple[str, List[Dict[str, Any]]]:
        hits = self.search(query, top_k=top_k, category_filter=category_filter)
        if not hits:
            return "", []
        parts: List[str] = []
        used = 0
        kept: List[Dict[str, Any]] = []
        for idx, h in enumerate(hits, start=1):
            snippet = h["content"].strip()
            tag = "CUSTOM Q&A (PRIORITY)" if h.get("source_type") == "qa" else h.get("category", "")
            block = f"[Source {idx}: {h['filename']} — {h['location']} | {tag}]\n{snippet}"
            if used + len(block) > max_chars and kept:
                break
            parts.append(block)
            used += len(block)
            kept.append(h)
        return "\n\n---\n\n".join(parts), kept

    # ----------------------------------------------------------
    # EXPORT TRAINING DATASETS (.JSONL & OLLAMA MODELFILE)
    # ----------------------------------------------------------
    def export_training_jsonl(self, output_path: str) -> int:
        """Export all enabled Q&A pairs and knowledge chunks into Chat JSONL fine-tuning format."""
        count = 0
        with self._connect() as conn, open(output_path, "w", encoding="utf-8") as f:
            qa_rows = conn.execute(
                """SELECT q.question, q.answer, q.category
                   FROM qa_pairs q JOIN documents d ON d.id = q.doc_id
                   WHERE d.enabled = 1 ORDER BY q.id"""
            ).fetchall()
            for r in qa_rows:
                rec = {
                    "messages": [
                        {"role": "system", "content": f"You are a knowledgeable assistant specialized in {r['category']}."},
                        {"role": "user", "content": r["question"]},
                        {"role": "assistant", "content": r["answer"]},
                    ]
                }
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                count += 1

            ch_rows = conn.execute(
                """SELECT c.filename, c.location, c.content, d.category
                   FROM chunks_fts c JOIN documents d ON d.id = c.doc_id
                   WHERE d.enabled = 1 AND d.source_type != 'qa'"""
            ).fetchall()
            for r in ch_rows:
                rec = {
                    "messages": [
                        {"role": "system", "content": f"Reference material ({r['category']}): {r['filename']} — {r['location']}."},
                        {"role": "user", "content": f"Summarize and recall the technical facts from {r['filename']} ({r['location']})."},
                        {"role": "assistant", "content": r["content"]},
                    ]
                }
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                count += 1
        return count

    def export_ollama_modelfile(self, output_path: str, base_model: str = "gemma4") -> int:
        """Export a ready-to-run Ollama Modelfile embedding your custom Q&A rules."""
        with self._connect() as conn:
            qa_rows = conn.execute(
                """SELECT q.question, q.answer
                   FROM qa_pairs q JOIN documents d ON d.id = q.doc_id
                   WHERE d.enabled = 1 ORDER BY q.id LIMIT 40"""
            ).fetchall()

        sys_lines = [
            "You are the user's Personal AI Assistant, expert in coding, software building, and technical engineering.",
            "Always follow these custom verified knowledge rules provided by your owner:",
        ]
        for idx, r in enumerate(qa_rows, start=1):
            sys_lines.append(f"{idx}. When asked: {r['question']} -> Answer: {r['answer']}")

        triple_q = chr(34) * 3
        sys_block = "\n".join(sys_lines).replace(triple_q, "---")
        modelfile = (
            f"FROM {base_model}\n"
            f"PARAMETER temperature 0.25\n"
            f"SYSTEM {triple_q}\n{sys_block}\n{triple_q}\n"
        )
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(modelfile)
        return len(qa_rows)
