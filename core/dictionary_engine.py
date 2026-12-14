import csv
import json
import os
import re
import sqlite3
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.ai_providers import run_ai_request
from core.dictionary_data import BUILTIN_DICTIONARY_ENTRIES
from core.storage import get_data_dir


def get_dictionary_db_path() -> Path:
    return get_data_dir() / "dictionary.sqlite3"


def strip_vi_accents(text: str) -> str:
    """Normalize Vietnamese & English text to lowercase accent-free ASCII for instant forgiving search."""
    s = (text or "").strip().lower()
    s = s.replace("đ", "d").replace("Đ", "d")
    nfkd = unicodedata.normalize("NFKD", s)
    no_marks = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_marks).strip()


def has_vietnamese_diacritics(text: str) -> bool:
    return bool(re.search(r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]", (text or "").lower()))


class BilingualDictionaryEngine:
    """
    Fast Offline SQLite + FTS5 Bidirectional English <-> Vietnamese Dictionary & Translator.
    Preloaded with 580+ Maritime, Machinery, Software, and General English<->Vietnamese terms,
    plus bulk import for large external CSV / TSV / TXT / JSON / Excel wordlists.
    """

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = str(db_path or get_dictionary_db_path())
        self._init_db()
        self._seed_builtin_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    en TEXT NOT NULL,
                    vi TEXT NOT NULL,
                    pos TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'Chung (General)',
                    example TEXT NOT NULL DEFAULT '',
                    en_norm TEXT NOT NULL,
                    vi_norm TEXT NOT NULL,
                    is_custom INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                )
            """)
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_entries_en_norm ON entries(en_norm)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_entries_vi_norm ON entries(vi_norm)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_entries_cat ON entries(category)")
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS dict_fts USING fts5(
                    entry_id UNINDEXED,
                    en,
                    vi,
                    en_norm,
                    vi_norm,
                    example,
                    tokenize = 'unicode61'
                )
            """)
            conn.commit()

    def _seed_builtin_if_empty(self) -> None:
        with self._connect() as conn:
            cnt = int(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])
            if cnt > 0:
                return
            now_str = datetime.now().strftime("%d/%b/%y %H:%M")
            seen_en = set()
            rows_to_insert = []
            for en, pos, cat, vi, ex in BUILTIN_DICTIONARY_ENTRIES:
                en_clean = en.strip()
                en_n = strip_vi_accents(en_clean)
                if not en_n or en_n in seen_en:
                    continue
                seen_en.add(en_n)
                vi_clean = vi.strip()
                vi_n = strip_vi_accents(vi_clean)
                rows_to_insert.append((en_clean, vi_clean, pos.strip(), cat.strip(), ex.strip(), en_n, vi_n, 0, now_str))

            conn.executemany(
                """INSERT OR IGNORE INTO entries
                   (en, vi, pos, category, example, en_norm, vi_norm, is_custom, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows_to_insert,
            )
            self._rebuild_fts(conn)
            conn.commit()

    def _rebuild_fts(self, conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM dict_fts")
        conn.execute("""
            INSERT INTO dict_fts (entry_id, en, vi, en_norm, vi_norm, example)
            SELECT id, en, vi, en_norm, vi_norm, example FROM entries
        """)

    def get_stats(self) -> Dict[str, int]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS total, SUM(CASE WHEN is_custom=1 THEN 1 ELSE 0 END) AS custom_cnt FROM entries"
            ).fetchone()
            return {
                "total": int(row["total"] or 0),
                "custom": int(row["custom_cnt"] or 0),
            }

    def list_categories(self) -> List[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT DISTINCT category FROM entries ORDER BY category").fetchall()
            return [str(r["category"]) for r in rows if r["category"]]

    def search(
        self,
        query: str,
        direction: str = "auto",  # auto | en_vi | vi_en
        category: str = "",
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        q_raw = (query or "").strip()
        cat_filter = category if (category and category != "Tất cả (All)") else ""

        with self._connect() as conn:
            if not q_raw:
                sql = "SELECT id, en, vi, pos, category, example, is_custom FROM entries"
                params: List[Any] = []
                if cat_filter:
                    sql += " WHERE category = ?"
                    params.append(cat_filter)
                sql += " ORDER BY is_custom DESC, en_norm ASC LIMIT ?"
                params.append(limit)
                return [dict(r) for r in conn.execute(sql, tuple(params)).fetchall()]

            q_norm = strip_vi_accents(q_raw)
            eff_dir = direction
            if eff_dir == "auto":
                eff_dir = "vi_en" if has_vietnamese_diacritics(q_raw) else "both"

            results_map: Dict[int, Tuple[int, Dict[str, Any]]] = {}

            def add_rows(rows: List[sqlite3.Row], base_score: int) -> None:
                for r in rows:
                    rid = int(r["id"])
                    if rid not in results_map or base_score < results_map[rid][0]:
                        results_map[rid] = (base_score, dict(r))

            cat_sql = " AND category = ?" if cat_filter else ""
            cat_params = [cat_filter] if cat_filter else []

            # 1. Exact matches (rank 0)
            if eff_dir in ("en_vi", "both"):
                rows = conn.execute(
                    f"SELECT id, en, vi, pos, category, example, is_custom FROM entries WHERE en_norm = ?{cat_sql} LIMIT ?",
                    (q_norm, *cat_params, limit),
                ).fetchall()
                add_rows(rows, 0)
            if eff_dir in ("vi_en", "both"):
                rows = conn.execute(
                    f"SELECT id, en, vi, pos, category, example, is_custom FROM entries WHERE vi_norm = ?{cat_sql} LIMIT ?",
                    (q_norm, *cat_params, limit),
                ).fetchall()
                add_rows(rows, 0)

            # 2. Prefix matches (rank 10)
            like_prefix = f"{q_norm}%"
            if eff_dir in ("en_vi", "both"):
                rows = conn.execute(
                    f"SELECT id, en, vi, pos, category, example, is_custom FROM entries WHERE en_norm LIKE ?{cat_sql} ORDER BY LENGTH(en_norm) ASC LIMIT ?",
                    (like_prefix, *cat_params, limit),
                ).fetchall()
                add_rows(rows, 10)
            if eff_dir in ("vi_en", "both"):
                rows = conn.execute(
                    f"SELECT id, en, vi, pos, category, example, is_custom FROM entries WHERE vi_norm LIKE ?{cat_sql} ORDER BY LENGTH(vi_norm) ASC LIMIT ?",
                    (like_prefix, *cat_params, limit),
                ).fetchall()
                add_rows(rows, 11)

            # 3. Substring matches (rank 20)
            like_sub = f"%{q_norm}%"
            if eff_dir in ("en_vi", "both"):
                rows = conn.execute(
                    f"SELECT id, en, vi, pos, category, example, is_custom FROM entries WHERE en_norm LIKE ?{cat_sql} ORDER BY LENGTH(en_norm) ASC LIMIT ?",
                    (like_sub, *cat_params, limit),
                ).fetchall()
                add_rows(rows, 20)
            if eff_dir in ("vi_en", "both"):
                rows = conn.execute(
                    f"SELECT id, en, vi, pos, category, example, is_custom FROM entries WHERE vi_norm LIKE ?{cat_sql} ORDER BY LENGTH(vi_norm) ASC LIMIT ?",
                    (like_sub, *cat_params, limit),
                ).fetchall()
                add_rows(rows, 21)

            # 4. FTS5 multi-word ranked fallback (rank 30)
            if len(results_map) < limit:
                toks = [t for t in re.findall(r"[0-9a-zA-Z_]+", q_norm) if len(t) >= 2]
                if toks:
                    fts_q = " OR ".join(f'"{t}"*' for t in toks[:8])
                    try:
                        rows = conn.execute(
                            f"""SELECT e.id, e.en, e.vi, e.pos, e.category, e.example, e.is_custom
                                FROM dict_fts f
                                JOIN entries e ON e.id = f.entry_id
                                WHERE dict_fts MATCH ?{cat_sql}
                                ORDER BY bm25(dict_fts)
                                LIMIT ?""",
                            (fts_q, *cat_params, limit),
                        ).fetchall()
                        add_rows(rows, 30)
                    except sqlite3.OperationalError:
                        pass

            ranked = sorted(results_map.values(), key=lambda x: (x[0], len(x[1]["en"]), x[1]["en"].lower()))
            return [item[1] for item in ranked[:limit]]

    def add_or_update_entry(
        self,
        en: str,
        vi: str,
        pos: str = "",
        category: str = "Từ điển cá nhân",
        example: str = "",
        entry_id: Optional[int] = None,
    ) -> int:
        en_c = (en or "").strip()
        vi_c = (vi or "").strip()
        if not en_c or not vi_c:
            raise ValueError("Cần nhập đầy đủ cả từ Tiếng Anh (English) và nghĩa Tiếng Việt.")
        en_n = strip_vi_accents(en_c)
        vi_n = strip_vi_accents(vi_c)
        cat_c = (category or "Từ điển cá nhân").strip()
        pos_c = (pos or "").strip()
        ex_c = (example or "").strip()
        now_str = datetime.now().strftime("%d/%b/%y %H:%M")

        with self._connect() as conn:
            if entry_id is not None:
                conn.execute(
                    """UPDATE entries
                       SET en=?, vi=?, pos=?, category=?, example=?, en_norm=?, vi_norm=?, is_custom=1, updated_at=?
                       WHERE id=?""",
                    (en_c, vi_c, pos_c, cat_c, ex_c, en_n, vi_n, now_str, int(entry_id)),
                )
                rid = int(entry_id)
                conn.execute("DELETE FROM dict_fts WHERE entry_id = ?", (rid,))
            else:
                existing = conn.execute("SELECT id FROM entries WHERE en_norm = ?", (en_n,)).fetchone()
                if existing:
                    rid = int(existing["id"])
                    conn.execute(
                        """UPDATE entries
                           SET en=?, vi=?, pos=?, category=?, example=?, vi_norm=?, is_custom=1, updated_at=?
                           WHERE id=?""",
                        (en_c, vi_c, pos_c, cat_c, ex_c, vi_n, now_str, rid),
                    )
                    conn.execute("DELETE FROM dict_fts WHERE entry_id = ?", (rid,))
                else:
                    cur = conn.execute(
                        """INSERT INTO entries (en, vi, pos, category, example, en_norm, vi_norm, is_custom, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                        (en_c, vi_c, pos_c, cat_c, ex_c, en_n, vi_n, now_str),
                    )
                    rid = int(cur.lastrowid)

            conn.execute(
                "INSERT INTO dict_fts (entry_id, en, vi, en_norm, vi_norm, example) VALUES (?, ?, ?, ?, ?, ?)",
                (rid, en_c, vi_c, en_n, vi_n, ex_c),
            )
            conn.commit()
            return rid

    def delete_entry(self, entry_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM dict_fts WHERE entry_id = ?", (int(entry_id),))
            conn.execute("DELETE FROM entries WHERE id = ?", (int(entry_id),))
            conn.commit()

    # ----------------------------------------------------------
    # BULK IMPORT / EXPORT FOR EXTERNAL DICTIONARIES
    # ----------------------------------------------------------
    def import_dictionary_file(self, file_path: str, default_category: str = "Từ điển nhập ngoài") -> Dict[str, int]:
        """
        Bulk import English<->Vietnamese wordlists from .csv, .tsv, .txt, .json, or .xlsx.
        Handles large external wordlists (10,000 - 100,000+ rows) in a single SQLite transaction.
        """
        ext = os.path.splitext(file_path)[1].lower()
        parsed_rows: List[Tuple[str, str, str, str, str]] = []

        if ext in (".csv", ".tsv"):
            delim = "\t" if ext == ".tsv" else ","
            with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
                sample = f.read(2048)
                f.seek(0)
                if ext == ".csv" and "\t" in sample and "," not in sample:
                    delim = "\t"
                reader = csv.reader(f, delimiter=delim)
                for r_idx, row in enumerate(reader):
                    if len(row) < 2:
                        continue
                    en = row[0].strip()
                    vi = row[1].strip()
                    if r_idx == 0 and en.lower() in ("en", "english", "word", "term", "tu tieng anh"):
                        continue
                    pos = row[2].strip() if len(row) > 2 else ""
                    cat = row[3].strip() if len(row) > 3 and row[3].strip() else default_category
                    ex = row[4].strip() if len(row) > 4 else ""
                    if en and vi:
                        parsed_rows.append((en, vi, pos, cat, ex))

        elif ext == ".txt":
            with open(file_path, "r", encoding="utf-8-sig", errors="replace") as f:
                for ln in f:
                    line = ln.strip()
                    if not line or line.startswith("#"):
                        continue
                    en = vi = ""
                    if "\t" in line:
                        parts = line.split("\t", 1)
                        en, vi = parts[0].strip(), parts[1].strip()
                    elif " = " in line:
                        parts = line.split(" = ", 1)
                        en, vi = parts[0].strip(), parts[1].strip()
                    elif "=" in line:
                        parts = line.split("=", 1)
                        en, vi = parts[0].strip(), parts[1].strip()
                    elif " : " in line:
                        parts = line.split(" : ", 1)
                        en, vi = parts[0].strip(), parts[1].strip()
                    elif " - " in line:
                        parts = line.split(" - ", 1)
                        en, vi = parts[0].strip(), parts[1].strip()
                    if en and vi:
                        parsed_rows.append((en, vi, "", default_category, ""))

        elif ext == ".json":
            raw = json.loads(open(file_path, "r", encoding="utf-8-sig").read())
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if isinstance(v, str) and k.strip() and v.strip():
                        parsed_rows.append((k.strip(), v.strip(), "", default_category, ""))
            elif isinstance(raw, list):
                for item in raw:
                    if isinstance(item, dict):
                        en = str(item.get("en") or item.get("english") or item.get("word") or "").strip()
                        vi = str(item.get("vi") or item.get("vietnamese") or item.get("meaning") or "").strip()
                        pos = str(item.get("pos") or "").strip()
                        cat = str(item.get("category") or default_category).strip()
                        ex = str(item.get("example") or "").strip()
                        if en and vi:
                            parsed_rows.append((en, vi, pos, cat, ex))

        elif ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            try:
                ws = wb.active
                for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if not row or len(row) < 2:
                        continue
                    en = str(row[0] or "").strip()
                    vi = str(row[1] or "").strip()
                    if r_idx == 0 and en.lower() in ("en", "english", "word", "term"):
                        continue
                    pos = str(row[2] or "").strip() if len(row) > 2 else ""
                    cat = str(row[3] or "").strip() if len(row) > 3 and row[3] else default_category
                    ex = str(row[4] or "").strip() if len(row) > 4 else ""
                    if en and vi:
                        parsed_rows.append((en, vi, pos, cat, ex))
            finally:
                wb.close()
        else:
            raise ValueError(f"Định dạng từ điển chưa hỗ trợ: {ext}. Hỗ trợ .csv, .tsv, .txt, .json, .xlsx.")

        if not parsed_rows:
            raise ValueError("Không đọc được cặp từ Anh - Việt hợp lệ nào từ tệp này.")

        now_str = datetime.now().strftime("%d/%b/%y %H:%M")
        imported = 0
        with self._connect() as conn:
            batch = []
            for en, vi, pos, cat, ex in parsed_rows:
                en_n = strip_vi_accents(en)
                vi_n = strip_vi_accents(vi)
                if not en_n or not vi_n:
                    continue
                batch.append((en, vi, pos, cat, ex, en_n, vi_n, 1, now_str))

            conn.executemany(
                """INSERT INTO entries (en, vi, pos, category, example, en_norm, vi_norm, is_custom, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(en_norm) DO UPDATE SET
                     en=excluded.en, vi=excluded.vi, pos=excluded.pos,
                     category=excluded.category, example=excluded.example,
                     vi_norm=excluded.vi_norm, is_custom=1, updated_at=excluded.updated_at""",
                batch,
            )
            imported = len(batch)
            self._rebuild_fts(conn)
            conn.commit()

        return {"imported": imported, "total": self.get_stats()["total"]}

    def export_dictionary_csv(self, output_path: str) -> int:
        with self._connect() as conn:
            rows = conn.execute("SELECT en, vi, pos, category, example FROM entries ORDER BY en_norm ASC").fetchall()
        with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["English", "Vietnamese", "POS", "Category", "Example"])
            for r in rows:
                w.writerow([r["en"], r["vi"], r["pos"], r["category"], r["example"]])
        return len(rows)

    def export_dictionary_json(self, output_path: str) -> int:
        with self._connect() as conn:
            rows = conn.execute("SELECT en, vi, pos, category, example FROM entries ORDER BY en_norm ASC").fetchall()
        data = [dict(r) for r in rows]
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return len(data)

    # ----------------------------------------------------------
    # GLOSSARY EXTRACTION & HYBRID OFFLINE/AI TRANSLATOR
    # ----------------------------------------------------------
    def extract_matching_glossary(self, text: str, direction: str = "en_vi", max_terms: int = 25) -> List[Dict[str, str]]:
        """Scan a paragraph and extract matching dictionary terms (longest phrases first)."""
        norm_text = strip_vi_accents(text)
        if not norm_text:
            return []

        with self._connect() as conn:
            rows = conn.execute("SELECT en, vi, pos, category, en_norm, vi_norm FROM entries").fetchall()

        matched: List[Tuple[int, Dict[str, str]]] = []
        seen_keys = set()

        for r in rows:
            if direction == "en_vi":
                needle = r["en_norm"]
                if len(needle) < 3 or needle in seen_keys:
                    continue
                if re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", norm_text):
                    seen_keys.add(needle)
                    matched.append((len(needle), {"en": r["en"], "vi": r["vi"], "pos": r["pos"], "category": r["category"]}))
            else:
                # Match primary Vietnamese headword before '/' or '('
                vi_head = re.split(r"[/(\n]", r["vi_norm"])[0].strip()
                if len(vi_head) < 3 or vi_head in seen_keys:
                    continue
                if re.search(rf"(?<![a-z0-9]){re.escape(vi_head)}(?![a-z0-9])", norm_text):
                    seen_keys.add(vi_head)
                    matched.append((len(vi_head), {"en": r["en"], "vi": r["vi"], "pos": r["pos"], "category": r["category"]}))

        matched.sort(key=lambda x: -x[0])
        return [m[1] for m in matched[:max_terms]]

    def translate_offline_assisted(self, text: str, direction: str = "en_vi") -> Tuple[str, List[Dict[str, str]]]:
        """
        100% Offline dictionary-assisted translation & term extraction (zero internet, zero Ollama).
        Replaces matched multi-word phrases and words inline + returns a clean bilingual glossary.
        """
        src = (text or "").strip()
        if not src:
            return "", []
        glossary = self.extract_matching_glossary(src, direction=direction, max_terms=40)
        if not glossary:
            return (
                "[Chế độ Từ điển Offline] Chưa có cụm từ khớp trong từ điển cục bộ.\n"
                "Mẹo: Cài Ollama (gemma4) để dịch đoạn văn tự nhiên 100% Offline, hoặc kết nối Gemini / Claude / OpenAI API.",
                [],
            )

        out = src
        for item in glossary:
            if direction == "en_vi":
                vi_short = re.split(r"[/(\n]", item["vi"])[0].strip()
                pat = re.compile(rf"(?i)(?<![A-Za-z0-9]){re.escape(item['en'])}(?![A-Za-z0-9])")
                out = pat.sub(f"[{vi_short}]", out)
            else:
                vi_head_raw = re.split(r"[/(\n]", item["vi"])[0].strip()
                if vi_head_raw:
                    pat = re.compile(rf"(?i){re.escape(vi_head_raw)}")
                    out = pat.sub(f"[{item['en']}]", out)

        gloss_lines = [f"• {g['en']}  →  {g['vi']}" for g in glossary[:20]]
        result = (
            f"{out}\n\n"
            f"--- THUẬT NGỮ TRA CỨU TỪ ĐIỂN OFFLINE ({len(glossary)} mục khớp) ---\n"
            + "\n".join(gloss_lines)
        )
        return result, glossary

    def translate_text(
        self,
        text: str,
        direction: str,  # en_vi | vi_en
        settings: Dict[str, Any],
        provider_id: str = "auto",
    ) -> Dict[str, Any]:
        """
        Translate paragraph EN -> VI or VI -> EN:
        - Uses Dictionary Glossary + configured Cloud AI or Local Ollama when available.
        - Automatically falls back to Offline Dictionary-Assisted Translator when offline.
        """
        src = (text or "").strip()
        if not src:
            return {"translation": "", "provider_label": "Empty", "glossary": []}

        glossary = self.extract_matching_glossary(src, direction=direction, max_terms=20)
        if provider_id == "offline_builtin":
            off_txt, _ = self.translate_offline_assisted(src, direction=direction)
            return {
                "translation": off_txt,
                "provider_label": "Built-in Offline Dictionary Translator",
                "glossary": glossary,
            }

        dir_desc = "English to natural, accurate Vietnamese" if direction == "en_vi" else "Vietnamese to formal, accurate English"
        gloss_str = ""
        if glossary:
            gloss_str = (
                "\n\nVERIFIED TERMINOLOGY GLOSSARY (use these exact translations where applicable):\n"
                + "\n".join(f"- {g['en']} = {g['vi']}" for g in glossary)
            )

        prompt = (
            f"Translate the following text from {dir_desc}.\n"
            f"Preserve formatting, numbers, dates, units, and maritime/technical accuracy. "
            f"Output ONLY the clean translation (no preamble or explanation).{gloss_str}\n\n"
            f"TEXT TO TRANSLATE:\n{src}"
        )

        res = run_ai_request(
            provider_id=provider_id,
            prompt=prompt,
            settings=settings,
            work_mode="general_expert",
            chat_history=[],
            rag_context="",
        )
        # If run_ai_request fell back to Built-in Offline Assistant, give our proper Offline Dictionary translation instead
        if "Built-in Offline" in res.get("provider_label", ""):
            off_txt, _ = self.translate_offline_assisted(src, direction=direction)
            note = f"[{res['fallback_note']}]\n\n" if res.get("fallback_note") else ""
            return {
                "translation": note + off_txt,
                "provider_label": "Offline Dictionary Translator",
                "glossary": glossary,
            }

        return {
            "translation": res["text"],
            "provider_label": f"{res['provider_label']} + Dictionary Glossary",
            "glossary": glossary,
        }
