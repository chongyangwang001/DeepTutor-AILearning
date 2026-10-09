from __future__ import annotations

import asyncio
import base64
import json
import re
import zipfile
import io
import logging
import unicodedata
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from .db import CommercialDatabase, new_id, utcnow


def _key(value: str) -> str:
    """Return a conservative identity key for a knowledge point.

    Do not use substring matching with this key.  For example, ``方程`` and
    ``一元一次方程`` are different concepts even though one contains the
    other.
    """
    value = re.sub(r"[\s\u3000]+", "", (value or "").lower())
    value = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "", value)
    return value[:160]


def _scoped_key(name: str, subject: str, grade: str, term: str) -> str:
    """Avoid the database's legacy global canonical_key collision."""
    return _key(f"{subject}|{grade}|{term}|{name}") or new_id("key")


def _outline_from_pdf(data: bytes) -> list[dict[str, Any]]:
    """Read publisher bookmarks as the authoritative textbook outline."""
    if not data.startswith(b"%PDF"):
        return []
    try:
        import fitz
        with fitz.open(stream=data, filetype="pdf") as doc:
            return [{"level": int(level), "title": str(title).strip(), "page": max(1, int(page))} for level, title, page in doc.get_toc() if str(title).strip()]
    except Exception:
        logging.getLogger(__name__).exception("读取教材 PDF 目录失败")
        return []


def extract_document_outline(filename: str, data: bytes, text: str = "") -> list[dict[str, Any]]:
    """Prefer publisher PDF bookmarks and fall back to extracted headings."""
    outline = _outline_from_pdf(data) if Path(filename).suffix.lower() == ".pdf" else []
    return outline or _outline_from_text(text)


def _outline_from_text(text: str) -> list[dict[str, Any]]:
    """Recover chapter and section headings when a file has no bookmarks."""
    result: list[dict[str, Any]] = []
    patterns = (
        (1, re.compile(r"^第[一二三四五六七八九十百零\d]+章[\s　]*.+$")),
        (2, re.compile(r"^\*?\d{1,2}\.\d{1,2}(?:\.\d{1,2})?[\s　]*\S.+$")),
    )
    seen: set[str] = set()
    for raw in (text or "").splitlines():
        title = re.sub(r"\s+", " ", raw).strip()
        for level, pattern in patterns:
            key = _key(title)
            if pattern.match(title) and key not in seen:
                result.append({"level": level, "title": title, "page": 0})
                seen.add(key)
                break
    return result


def _page_texts(text: str) -> list[tuple[int, str]]:
    matches = list(re.finditer(r"【第(\d+)页】\n", text or ""))
    if not matches:
        return [(1, text or "")]
    pages = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        pages.append((int(match.group(1)), text[match.end():end]))
    return pages


def _chapter_documents(text: str, outline: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group every extracted page under its nearest chapter bookmark."""
    pages = _page_texts(text)
    chapters = [item for item in outline if int(item.get("level") or 1) == 1]
    if not chapters:
        return [{"title": "全书", "page_start": pages[0][0] if pages else 1, "page_end": pages[-1][0] if pages else 1, "text": text}]
    boundaries = sorted((int(item.get("page") or 1), item["title"]) for item in chapters)
    grouped: list[dict[str, Any]] = []
    for index, (start, title) in enumerate(boundaries):
        end = boundaries[index + 1][0] - 1 if index + 1 < len(boundaries) else (pages[-1][0] if pages else start)
        body = "\n".join(page for page_no, page in pages if start <= page_no <= end)
        grouped.append({"title": title, "page_start": start, "page_end": end, "text": body})
    return grouped


def _normal_relation_type(value: Any) -> str:
    aliases = {
        "prerequisite": "prerequisite", "前置": "prerequisite", "前置知识": "prerequisite", "先修": "prerequisite",
        "progression": "progression", "递进": "progression", "后续": "progression", "递进学习": "progression",
        "contains": "contains", "包含": "contains", "belongs_to": "contains", "属于": "contains",
        "application": "application", "应用": "application", "confusable": "confusable", "易混淆": "confusable",
    }
    raw = str(value or "").strip().lower()
    return aliases.get(raw, raw)


_POINT_REFERENCE_TABLES = ("student_knowledge_mastery", "material_questions", "student_knowledge_followups")


def drop_orphan_draft_points(conn, point_ids) -> None:
    """Delete draft knowledge points no longer used by any material or student data."""
    for point_id in dict.fromkeys(point_ids):
        if conn.execute("SELECT 1 FROM material_knowledge_points WHERE knowledge_point_id=? LIMIT 1", (point_id,)).fetchone():
            continue
        if any(conn.execute(f"SELECT 1 FROM {table} WHERE knowledge_point_id=? LIMIT 1", (point_id,)).fetchone() for table in _POINT_REFERENCE_TABLES):
            continue
        conn.execute("DELETE FROM knowledge_relations WHERE from_point_id=? OR to_point_id=?", (point_id, point_id))
        conn.execute("DELETE FROM knowledge_points WHERE id=? AND status='draft'", (point_id,))


def _json_from_text(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    if "```" in text:
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I | re.S).strip()
    raw = text
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        return _salvage_truncated_points(raw)


def _salvage_truncated_points(text: str) -> dict[str, Any]:
    """Recover complete knowledge-point objects from a truncated JSON reply.

    Long chapters can exceed the model's output limit. Instead of discarding
    the whole chunk, keep every object that was fully written.
    """
    marker = text.find('"knowledge_points"')
    if marker < 0:
        return {}
    position = text.find("[", marker)
    if position < 0:
        return {}
    decoder = json.JSONDecoder()
    items: list[dict[str, Any]] = []
    position += 1
    while position < len(text):
        while position < len(text) and text[position] in " \t\r\n,":
            position += 1
        if position >= len(text) or text[position] != "{":
            break
        try:
            value, position = decoder.raw_decode(text, position)
        except json.JSONDecodeError:
            break
        if isinstance(value, dict):
            items.append(value)
    return {"knowledge_points": items, "_truncated": True} if items else {}


def model_text(result: dict[str, Any]) -> str:
    choices = result.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):
        # Some OpenAI-compatible multimodal gateways return content blocks
        # instead of a plain string. Keep only textual blocks for JSON parsing.
        return "".join(
            str(block.get("text") or block.get("content") or "")
            for block in content
            if isinstance(block, dict)
        )
    return str(content or message.get("reasoning_content") or "")


def _merge_points(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        key = _key(name)
        if not key:
            continue
        current = merged.setdefault(key, {"name": name, "description": "", "chapter": "", "section": "", "prerequisites": [], "relations": []})
        if len(str(item.get("description") or "")) > len(str(current.get("description") or "")):
            current["description"] = str(item.get("description") or "")
        for field in ("chapter", "section"):
            value = str(item.get(field) or "").strip()
            if value and not current.get(field):
                current[field] = value
        for field in ("prerequisites", "relations"):
            values = item.get(field) or []
            if isinstance(values, list):
                current[field].extend(values)
    for item in merged.values():
        item["prerequisites"] = list(dict.fromkeys(str(value).strip() for value in item["prerequisites"] if str(value).strip()))
        unique_relations = []
        seen = set()
        for relation in item["relations"]:
            if not isinstance(relation, dict):
                continue
            marker = (str(relation.get("to") or "").strip(), str(relation.get("type") or "progression").lower())
            explanation = str(relation.get("explanation") or relation.get("reason") or "").strip()
            if marker[0] and marker not in seen:
                seen.add(marker)
                unique_relations.append({"to": marker[0], "type": marker[1], "explanation": explanation})
            elif marker in seen and explanation:
                for existing_relation in unique_relations:
                    if existing_relation["to"] == marker[0] and existing_relation["type"] == marker[1] and not existing_relation["explanation"]:
                        existing_relation["explanation"] = explanation
                        break
        item["relations"] = unique_relations
    return list(merged.values())


def _is_atomic_definition(name: str, description: str) -> bool:
    """Identify facts that belong in a concept description, not graph nodes."""
    title = re.sub(r"\s+", "", name).strip()
    body = re.sub(r"\s+", "", description).strip()
    if not title or len(title) > 22:
        return False
    core_markers = ("法则", "方法", "公式", "定理", "性质", "图像", "函数", "方程", "不等式", "数轴")
    if any(marker in title for marker in core_markers):
        return False
    atomic_markers = (
        "的定义", "定义", "的概念", "概念", "的表示", "表示方法", "读作",
        "相反数是", "绝对值是", "其中0", "零的", "记作", "写成", "称为",
    )
    if any(marker in title or marker in body[:90] for marker in atomic_markers):
        return True
    return bool(re.search(r"(?:^|[；。])\s*[0-9０-９]+[^。；]{0,18}(?:是|等于|记作)[^。；]{0,18}[0-9０-９]+", body))


def _compress_points(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep graph nodes at teachable/testable concept granularity.

    The extraction model is intentionally allowed to be exhaustive. Before
    persistence, atomic definitions and duplicate sub-facts are folded into
    the nearest substantial concept in the same section. Chapters and outline
    nodes remain separate graph nodes, so the graph still reflects textbook
    structure without turning every sentence into a node.
    """
    points = _merge_points(items)
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for point in points:
        grouped.setdefault((str(point.get("chapter") or ""), str(point.get("section") or "")), []).append(point)
    kept: list[dict[str, Any]] = []
    folded_into: dict[str, str] = {}
    for group in grouped.values():
        substantial = [point for point in group if not _is_atomic_definition(str(point.get("name") or ""), str(point.get("description") or ""))]
        if not substantial:
            substantial = group[:1]
        for point in group:
            if point in substantial:
                kept.append(point)
                continue
            target = min(substantial, key=lambda candidate: abs(len(str(candidate.get("name") or "")) - len(str(point.get("name") or ""))))
            detail = str(point.get("description") or point.get("name") or "").strip()
            if detail and detail not in str(target.get("description") or ""):
                target["description"] = f"{target.get('description', '').rstrip('。')}；{detail}"
            folded_into[_key(str(point.get("name") or ""))] = str(target.get("name") or "")
    for point in kept:
        values = point.get("prerequisites") or []
        point["prerequisites"] = [folded_into.get(_key(str(value)), str(value)) for value in values]
        for relation in point.get("relations") or []:
            if isinstance(relation, dict):
                target = str(relation.get("to") or "")
                relation["to"] = folded_into.get(_key(target), target)
    return _merge_points(kept)


def _header_key(line: str) -> str:
    """Identity of a running header/footer, ignoring its page number.

    Textbook headers look like "第七章 相交线与平行线 １３"; the page number
    (often full-width) differs on every page, so it is stripped here. NFKC is
    applied only to this key, never to the text sent to the model, because it
    would also rewrite maths symbols such as superscripts.
    """
    import unicodedata
    value = unicodedata.normalize("NFKC", line)
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"^\d{1,4}\s+|\s+\d{1,4}$", "", value)
    return value


def _clean_document_text(text: str) -> str:
    """Remove extraction noise while preserving headings and page content.

    Only short lines repeated at the top/bottom edge of many pages are
    treated as running headers/footers, and the first occurrence is kept.
    A chapter title such as "第六章 实数" therefore survives at the start of
    the chapter while its copies in page headers are dropped.
    """
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    parts = re.split(r"(【第\d+页】)\n?", normalized)
    pages: list[tuple[str, list[str]]] = []
    marker = ""
    for part in parts:
        if re.fullmatch(r"【第\d+页】", part or ""):
            marker = part
            continue
        lines = []
        for raw in (part or "").split("\n"):
            line = re.sub(r"[ \t]+", " ", raw).strip()
            if not line or re.fullmatch(r"[\-—_·. ]+", line):
                continue
            # Standalone page numbers are not knowledge points.
            if re.fullmatch(r"(?:第\s*)?\d{1,4}(?:\s*页)?", line):
                continue
            lines.append(line)
        if lines or marker:
            pages.append((marker, lines))
        marker = ""
    edge_counts: dict[str, int] = {}
    for _, lines in pages:
        edges = {_header_key(line) for line in lines[:2] + lines[-2:]}
        for key in edges:
            if key and len(key) <= 40:
                edge_counts[key] = edge_counts.get(key, 0) + 1
    threshold = max(3, len(pages) // 10)
    repeated = {key for key, count in edge_counts.items() if count >= threshold}
    seen: set[str] = set()
    output: list[str] = []
    for page_marker, lines in pages:
        if page_marker:
            output.append(page_marker)
        last = len(lines) - 1
        for position, line in enumerate(lines):
            at_edge = position < 2 or position > last - 2
            key = _header_key(line)
            if key in repeated and at_edge:
                if key in seen:
                    continue
                seen.add(key)
            output.append(line)
    return "\n".join(output).strip()


def _chunks(text: str, size: int = 8000, overlap: int = 500) -> list[str]:
    text = _clean_document_text(text)
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            split = max(text.rfind("\n", start, end), text.rfind("。", start, end))
            if split > start + size // 2:
                end = split + 1
        chunks.append(text[start:end].strip())
        # Keep a small overlap so a definition or heading split at a chunk
        # boundary is seen by both model calls. _merge_points removes repeats.
        next_start = end - overlap if end < len(text) else end
        start = max(start + 1, next_start)
    return chunks


def extract_document_text(filename: str, data: bytes, limit: int | None = None) -> str:
    """Extract the complete text; model input is bounded later by _chunks.

    The previous 240k character cap silently discarded the end of larger
    textbooks, which was the primary source of missing chapters.
    """
    def bounded(value: str) -> str:
        return value if not limit else value[:limit]

    ext = Path(filename).suffix.lower()
    if ext == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                xml = archive.read("word/document.xml")
            root = ElementTree.fromstring(xml)
            text = " ".join(node.text or "" for node in root.iter() if node.tag.endswith("}t"))
            return bounded(text)
        except Exception:
            return ""
    if ext in {".txt", ".md", ".csv", ".json", ".xml", ".html", ".htm"}:
        return bounded(data.decode("utf-8", errors="ignore"))
    if ext == ".xlsx":
        try:
            from openpyxl import load_workbook
            workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            values = []
            for sheet in workbook.worksheets:
                values.append(f"【{sheet.title}】")
                for row in sheet.iter_rows(values_only=True):
                    values.append(" | ".join(str(cell) for cell in row if cell is not None))
            return bounded("\n".join(values))
        except Exception:
            return ""
    if ext == ".pdf":
        return bounded(_extract_pdf_pages(data))
    return bounded(data.decode("utf-8", errors="ignore"))


def _extract_pdf_pages(data: bytes) -> str:
    """Extract a PDF page by page.

    PyMuPDF is by far the fastest and most tolerant parser for Chinese
    textbooks (a 200-page book takes a few seconds). pypdf/pdfplumber are
    kept as per-page fallbacks for pages that come back empty.
    """
    texts: list[str] = []
    try:
        import fitz  # PyMuPDF
        with fitz.open(stream=data, filetype="pdf") as doc:
            for page in doc:
                try:
                    texts.append(page.get_text("text") or "")
                except Exception:
                    texts.append("")
    except Exception:
        texts = []
    retry_pages = [i for i, value in enumerate(texts) if not value.strip()] if texts else []
    if not texts:
        try:
            from pypdf import PdfReader
            for page in PdfReader(io.BytesIO(data)).pages:
                try:
                    texts.append(page.extract_text() or "")
                except Exception:
                    texts.append("")
            retry_pages = [i for i, value in enumerate(texts) if not value.strip()]
        except Exception:
            texts = []
    if not texts or retry_pages:
        try:
            import pdfplumber
            # Suppress only pdfminer's noisy per-page colour warnings.
            pdfminer_logger = logging.getLogger("pdfminer")
            previous_level = pdfminer_logger.level
            pdfminer_logger.setLevel(logging.ERROR)
            try:
                with pdfplumber.open(io.BytesIO(data)) as pdf:
                    if not texts:
                        texts = [""] * len(pdf.pages)
                        retry_pages = list(range(len(pdf.pages)))
                    for index in retry_pages:
                        try:
                            texts[index] = pdf.pages[index].extract_text() or ""
                        except Exception:
                            pass
            finally:
                pdfminer_logger.setLevel(previous_level)
        except Exception:
            pass
    return "\n".join(f"【第{i}页】\n{value}" for i, value in enumerate(texts, 1))


def _render_pdf_pages(data: bytes) -> list[dict[str, Any]]:
    """Render every PDF page for the optional multimodal extraction pass.

    The image is deliberately kept below roughly 1600px wide so formulas and
    diagrams remain readable without sending full-resolution textbook scans to
    the gateway. Images are returned as data URLs and are released after the
    background material job finishes.
    """
    if not data.startswith(b"%PDF"):
        return []
    pages: list[dict[str, Any]] = []
    try:
        import fitz
        with fitz.open(stream=data, filetype="pdf") as doc:
            for index, page in enumerate(doc, 1):
                try:
                    width = max(float(page.rect.width), 1.0)
                    scale = min(1.35, 1200.0 / width)
                    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                    encoded = pixmap.tobytes("jpeg", jpg_quality=58)
                    pages.append({
                        "page": index,
                        "text": page.get_text("text") or "",
                        "data_url": "data:image/jpeg;base64," + base64.b64encode(encoded).decode("ascii"),
                    })
                except Exception:
                    logging.getLogger(__name__).exception("渲染教材第 %s 页失败", index)
    except Exception:
        logging.getLogger(__name__).exception("渲染 PDF 页面失败")
    return pages


async def process_material(
    db: CommercialDatabase,
    material_id: str,
    filename: str,
    subject: str,
    grade: str,
    term: str,
    version: str,
    document_text: str,
    call_model,
    model: str,
    outline: list[dict[str, Any]] | None = None,
    page_visuals: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    now = utcnow()
    with db.transaction() as conn:
        conn.execute("UPDATE learning_materials SET status='extracting',updated_at=? WHERE id=?", (now, material_id))
    try:
        document_text = _clean_document_text(document_text)
        # Text extraction is the canonical low-cost path. The optional page
        # image argument is intentionally ignored so old callers cannot
        # accidentally trigger one multimodal request per PDF page.
        page_visuals = []
        visual_issues: list[str] = []
        if page_visuals:
            # First understand each page visually. The resulting compact notes
            # are then used by the normal chapter-level knowledge extraction.
            visual_semaphore = asyncio.Semaphore(2)

            async def extract_visual_page(page_item: dict[str, Any]) -> tuple[int, str, str]:
                page_no = int(page_item.get("page") or 0)
                page_text = str(page_item.get("text") or "")[:7000]
                data_url = str(page_item.get("data_url") or "")
                prompt = f"""你是教材页面识别助手。请阅读第{page_no}页教材图片，并结合页面文字，提取后续知识点分析需要的信息。不要把零散定义或单个例题事实单独当作知识点。保留章节/小节标题、公式、图形含义、定理、方法、例题考查的核心技能。只返回紧凑 JSON：{{"page_summary":"","headings":[],"concepts":[],"formulas":[],"figure_notes":[],"important_facts":[]}}。不要输出 Markdown，不要臆造图片中没有的内容。页面文字：\n{page_text}"""
                if not data_url:
                    return page_no, page_text, "页面图片为空"
                async with visual_semaphore:
                    try:
                        result = await call_model(model, [{
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": data_url}},
                            ],
                        }], 1600, 0)
                        payload = _json_from_text(model_text(result))
                        if payload:
                            compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                            return page_no, compact, ""
                        last_error = "多模态模型返回为空或不是 JSON"
                    except Exception as exc:
                        last_error = str(exc)[:500]
                return page_no, page_text, last_error or "页面识别失败，已保留原始文字"

            # Consume pages as they finish so the admin UI can show real
            # progress during a long multimodal pass. Keeping the final list
            # ordered is still important because chapter grouping depends on
            # the original page order.
            visual_results: list[tuple[int, str, str]] = []
            visual_tasks = [asyncio.create_task(extract_visual_page(item)) for item in page_visuals]
            for completed_task in asyncio.as_completed(visual_tasks):
                visual_results.append(await completed_task)
                with db.transaction() as conn:
                    conn.execute(
                        "UPDATE ai_content_jobs SET detail=?,updated_at=? WHERE material_id=? AND job_type='material_pipeline' AND status='running'",
                        (json.dumps({
                            "stage": "visual_extraction",
                            "page_count": len(page_visuals),
                            "processed_page_count": len(visual_results),
                            "failed_page_count": sum(1 for _, _, error in visual_results if error),
                        }, ensure_ascii=False), utcnow(), material_id),
                    )
            visual_by_page = {page: (note, error) for page, note, error in visual_results}
            raw_pages = {page: text for page, text in _page_texts(document_text)}
            combined_pages: list[str] = []
            for item in page_visuals:
                page_no = int(item.get("page") or 0)
                note, error = visual_by_page.get(page_no, (str(item.get("text") or ""), ""))
                if error:
                    visual_issues.append(f"第 {page_no} 页多模态提取未完成：{error[:160]}")
                original = raw_pages.get(page_no) or str(item.get("text") or "")
                combined_pages.append(f"【第{page_no}页】\n{original}\n[页面视觉提取补充]\n{note}")
            if combined_pages:
                document_text = "\n".join(combined_pages)
            with db.transaction() as conn:
                conn.execute(
                    "UPDATE ai_content_jobs SET detail=?,updated_at=? WHERE material_id=? AND job_type='material_pipeline' AND status='running'",
                    (json.dumps({"stage": "visual_extraction", "page_count": len(page_visuals), "processed_page_count": len(visual_results), "failed_page_count": len(visual_issues)}, ensure_ascii=False), utcnow(), material_id),
                )
        if not document_text:
            raise ValueError("教材没有可识别的文字内容")
        outline = outline or _outline_from_text(document_text)
        chapters = _chapter_documents(document_text, outline)
        if not chapters or not any(str(chapter.get("text") or "").strip() for chapter in chapters):
            raise ValueError("教材目录或正文中没有可供分析的内容")
        page_blocks = re.findall(r"【第(\d+)页】\n(.*?)(?=【第\d+页】\n|$)", document_text or "", flags=re.S)
        page_count = len(page_blocks)
        empty_page_count = sum(1 for _, page_text in page_blocks if not page_text.strip())
        # The configured New API supports a large context window. Keep the
        # complete locally extracted textbook in one request so cross-chapter
        # prerequisites are visible without overlapping chunk requests.
        work_items = [{
            "chapter": "全书",
            "chapter_index": 1,
            "chapter_count": len(chapters),
            "chunk_index": 1,
            "chunk_count": 1,
            "text": document_text,
        }]
        with db.transaction() as conn:
            conn.execute(
                "UPDATE ai_content_jobs SET detail=?,updated_at=? WHERE material_id=? AND job_type='material_pipeline' AND status='running'",
                (json.dumps({"stage": "full_book_extraction", "analysis_mode": "full_book", "page_count": page_count, "char_count": len(document_text), "chunk_count": 1, "processed_chunk_count": 0}, ensure_ascii=False), utcnow(), material_id),
            )
        points: list[dict[str, Any]] = []
        issues: list[str] = []
        summaries: list[str] = []
        failed_chunks: list[dict[str, Any]] = []
        successful_chunks = 0
        outline_text = "\n".join("  " * max(0, int(item.get("level") or 1) - 1) + str(item.get("title") or "") for item in outline[:500])
        def build_prompt(item: dict[str, Any], full_book: bool) -> str:
            scope = "完整阅读整本教材的全部正文" if full_book else f"重点分析章节《{item['chapter']}》的全部正文"
            return f"""你是教材结构化专家。请{scope}，提取适合学生学习和测评的核心知识点。保留核心概念、性质、定理、公式、方法、典型题型和重要综合技能；不要把“0的相反数是0”、单个术语释义、读法、记号、单位长度或例题中的单个事实单独建点，应合并到所属核心知识点的 description。不要把一节压成一个点，也不要拆成逐句事实。每个点填写所属章、节标题，并依据教材内容说明关系。
学科：{subject}；年级：{grade}；学期：{term}；版本：{version}
当前目录位置：{item["chapter"]}
全书目录：
{outline_text}
这是整本教材的完整分析请求，不要只根据局部内容判断；如果当前是章节降级处理，则只对当前章节负责：
只返回 JSON：{{"knowledge_points":[{{"name":"","description":"","chapter":"所属章标题","section":"所属小节标题","prerequisites":["知识点名称"],"relations":[{{"to":"知识点名称","type":"prerequisite|progression|application|confusable","explanation":"教材支持该关系的简短依据"}}]}}],"graph_check":{{"issues":[],"summary":""}}}}
关系方向：prerequisite 表示 to 是当前知识点的前置，因此图边必须是 to→当前点；progression 表示当前点先于 to；不要把目录章节名伪装成知识点。无法确定关系时不填。教材内容：
{item["text"]}"""

        prompts = [build_prompt(item, True) for item in work_items]

        # Chunks are independent: run up to three model calls at once. This
        # keeps New API rate limits safe and cuts total time about threefold.
        semaphore = asyncio.Semaphore(2)

        async def extract_chunk(index: int, prompt: str, max_tokens: int = 8000) -> tuple[int, dict[str, Any], str]:
            last_error = ""
            async with semaphore:
                for _attempt in range(2):
                    try:
                        result = await call_model(model, [{"role": "user", "content": prompt}], max_tokens, 0)
                        payload = _json_from_text(model_text(result))
                        if isinstance(payload.get("knowledge_points"), list):
                            return index, payload, ""
                        last_error = "模型返回为空或不是 JSON"
                    except Exception as exc:
                        last_error = str(exc)[:300]
                        lower_error = last_error.lower()
                        if any(marker in lower_error for marker in (
                            "no available channel", "no available model", "model_not_found", "model not found",
                            "524", "timeout", "timed out", "time out", "connection reset",
                        )):
                            break
            return index, {}, last_error

        results = await asyncio.gather(*(extract_chunk(index, prompt) for index, prompt in enumerate(prompts, 1)))
        fallback_used = False
        timeout_markers = ("524", "timeout", "timed out", "time out", "connection reset", "socket hang up")
        if not any(payload for _, payload, _ in results) and any(any(marker in error.lower() for marker in timeout_markers) for _, _, error in results):
            # A large context window does not remove the upstream gateway's
            # response-time limit. Retry by chapter only after the preferred
            # full-book request timed out, keeping the normal path to one call.
            fallback_items = [
                {
                    "chapter": str(chapter.get("title") or "全书"),
                    "chapter_index": index,
                    "chapter_count": len(chapters),
                    "chunk_index": 1,
                    "chunk_count": 1,
                    "text": str(chapter.get("text") or "").strip(),
                }
                for index, chapter in enumerate(chapters, 1)
                if str(chapter.get("text") or "").strip()
            ]
            if fallback_items:
                fallback_used = True
                work_items = fallback_items
                prompts = [build_prompt(item, False) for item in work_items]
                results = await asyncio.gather(*(extract_chunk(index, prompt, 5000) for index, prompt in enumerate(prompts, 1)))
        for index, payload, last_error in sorted(results, key=lambda item: item[0]):
            if not payload:
                failed_chunks.append({"index": index, "error": last_error or "未知错误"})
                logging.getLogger(__name__).warning("教材内容 %s 提取失败: %s", index, last_error)
                continue
            successful_chunks += 1
            if payload.get("_truncated"):
                issues.append(f"第 {index} 个片段的模型输出过长被截断，已保留完整部分，建议抽查")
            for point in payload.get("knowledge_points") or []:
                if isinstance(point, dict):
                    point.setdefault("chapter", work_items[index - 1]["chapter"])
                    points.append(point)
            graph_check = payload.get("graph_check") if isinstance(payload.get("graph_check"), dict) else {}
            issues.extend(str(value) for value in graph_check.get("issues") or [])
            if graph_check.get("summary"):
                summaries.append(str(graph_check["summary"]))
        with db.transaction() as conn:
            conn.execute(
                "UPDATE ai_content_jobs SET detail=?,updated_at=? WHERE material_id=? AND job_type='material_pipeline' AND status='running'",
                (json.dumps({"stage": "full_book_extraction", "analysis_mode": "chapter_fallback" if fallback_used else "full_book", "chunk_count": len(work_items), "processed_chunk_count": successful_chunks, "failed_chunk_count": len(failed_chunks)}, ensure_ascii=False), utcnow(), material_id),
            )
        points = _compress_points(points)
        if not points:
            detail = next((str(item.get("error") or "") for item in failed_chunks if item.get("error")), "")
            if detail:
                raise ValueError(f"AI 未提取到有效知识点：{detail[:500]}")
            raise ValueError("AI 未提取到有效知识点，请检查模型/API 配置，或确认 PDF 不是扫描图片")
        # Add a small global pass so cross-section prerequisite and
        # progression edges are directional and explainable.
        relation_input = [{"name": point["name"], "chapter": point.get("chapter", ""), "section": point.get("section", ""), "description": point.get("description", "")[:180]} for point in points]
        try:
            point_by_name = {_key(str(point["name"])): point for point in points}
            global_count = 0
            # Relations are already requested in the single full-book call.
            # Do not make another model pass just to re-check the same list.
            relation_batches = []
            relation_semaphore = asyncio.Semaphore(2)

            async def check_relation_batch(batch: list[dict[str, Any]]) -> dict[str, Any]:
                prompt = f"""你是教材知识图谱校验专家。只根据下列同一本{subject}教材的核心知识点，判断明确的前置和递进关系，不要补造教材外关系。只返回 JSON：{{"relations":[{{"from":"前置/先学点","to":"后置/后学点","type":"prerequisite|progression|application|confusable","explanation":"不超过30字的依据"}}]}}。prerequisite 和 progression 方向统一为先学 -> 后学。只输出高置信、非传递性重复边。知识点：{json.dumps(batch, ensure_ascii=False)}"""
                async with relation_semaphore:
                    result = await call_model(model, [{"role": "user", "content": prompt}], 2600, 0)
                return _json_from_text(model_text(result))

            relation_payloads = await asyncio.gather(*(check_relation_batch(batch) for batch in relation_batches))
            for relation_payload in relation_payloads:
                for relation in relation_payload.get("relations") or []:
                    if not isinstance(relation, dict):
                        continue
                    source = point_by_name.get(_key(str(relation.get("from") or "")))
                    target = point_by_name.get(_key(str(relation.get("to") or "")))
                    relation_type = _normal_relation_type(relation.get("type"))
                    if not source or not target or source is target or relation_type not in {"prerequisite", "progression", "application", "confusable"}:
                        continue
                    owner = target if relation_type == "prerequisite" else source
                    owner.setdefault("relations", []).append({"to": source["name"] if relation_type == "prerequisite" else target["name"], "type": relation_type, "explanation": str(relation.get("explanation") or "").strip()})
                    global_count += 1
            if global_count:
                points = _merge_points(points)
            summaries.append("知识点关系由整本教材分析结果直接生成")
        except Exception as exc:
            issues.append(f"全书关系校验未完成：{str(exc)[:160]}")
        coverage = round(successful_chunks / len(work_items) * 100, 1)
        if failed_chunks:
            issues.append("整本教材未完成 AI 提取，请检查模型/API 配置后重新处理教材")
        graph_check = {
            "issues": list(dict.fromkeys(issues))[:30],
            "summary": "；".join(dict.fromkeys(summaries))[:1000],
            "analysis_mode": "chapter_fallback" if fallback_used else "full_book",
            "chunk_count": len(work_items),
            "chapter_count": len(chapters),
            "processed_chunk_count": successful_chunks,
            "failed_chunk_count": len(failed_chunks),
            "failed_chunks": failed_chunks[:50],
            "coverage_percent": coverage,
            "char_count": len(document_text or ""),
            "page_count": page_count,
            "empty_page_count": empty_page_count,
            "partial": bool(failed_chunks),
        }
        point_rows: list[dict[str, Any]] = []
        with db.transaction() as conn:
            if not conn.execute("SELECT 1 FROM learning_materials WHERE id=?", (material_id,)).fetchone():
                # The material was deleted while model calls were running.
                return {"status": "deleted", "material_id": material_id}
            # On retry, replace the previous run's mapping so stale nodes do
            # not survive and the matched/new counts stay accurate.
            previous_ids = [row["knowledge_point_id"] for row in conn.execute("SELECT knowledge_point_id FROM material_knowledge_points WHERE material_id=?", (material_id,)).fetchall()]
            conn.execute("DELETE FROM material_knowledge_points WHERE material_id=?", (material_id,))
            conn.execute("DELETE FROM material_outline_nodes WHERE material_id=?", (material_id,))
            drop_orphan_draft_points(conn, previous_ids)
            outline_stack: list[tuple[int, str]] = []
            for order_index, entry in enumerate(outline):
                level = max(1, int(entry.get("level") or 1))
                while outline_stack and outline_stack[-1][0] >= level:
                    outline_stack.pop()
                parent_id = outline_stack[-1][1] if outline_stack else ""
                node_id = new_id("outline")
                title = str(entry.get("title") or "").strip()
                if not title:
                    continue
                conn.execute(
                    "INSERT INTO material_outline_nodes (id,material_id,parent_id,title,outline_level,source_page,order_index,created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (node_id, material_id, parent_id, title, level, int(entry.get("page") or 0), order_index, now),
                )
                outline_stack.append((level, node_id))
            # Reuse is scoped to the same subject, grade and term. Cross-grade
            # prerequisites may be linked explicitly later, but must never
            # silently replace the current textbook's node.
            existing = [dict(row) for row in conn.execute("SELECT * FROM knowledge_points WHERE subject=? AND grade=? AND term=? ORDER BY name", (subject, grade, term)).fetchall()]
            existing_by_key = {_key(str(row["name"])): row for row in existing}
            for item in points:
                if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                    continue
                name = str(item["name"]).strip()
                key = _key(name)
                row = existing_by_key.get(key)
                match_type, confidence = "exact", 1.0
                if row is None:
                    match_type, confidence = "new", 0.0
                    pid = new_id("kp")
                    conn.execute("INSERT INTO knowledge_points (id,canonical_key,name,subject,grade,term,description,status,metadata,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)", (pid, _scoped_key(name, subject, grade, term), name, subject, grade, term, str(item.get("description") or ""), "draft", json.dumps(item, ensure_ascii=False), now, now))
                    row = {"id": pid, "name": name}
                    existing.append(row)
                    existing_by_key[key] = row
                metadata = json.loads(row.get("metadata") or "{}") if row.get("metadata") else {}
                metadata.update({"chapter": str(item.get("chapter") or ""), "section": str(item.get("section") or "")})
                conn.execute("UPDATE knowledge_points SET metadata=?,updated_at=? WHERE id=?", (json.dumps(metadata, ensure_ascii=False), now, row["id"]))
                conn.execute("INSERT OR REPLACE INTO material_knowledge_points VALUES (?,?,?,?,?)", (material_id, row["id"], name, match_type, confidence))
                point_rows.append({"id": row["id"], "name": name, "match_type": match_type, "confidence": confidence, "prerequisites": item.get("prerequisites") or [], "relations": item.get("relations") or []})
            # Resolve graph targets against this material first. Only exact
            # same-grade/term platform nodes are allowed as external targets;
            # this prevents a same-named node from another textbook replacing
            # the node just created for this material.
            by_name = {_key(str(p["name"])): p for p in point_rows}
            external_by_name = {_key(str(r["name"])): r for r in existing if r.get("name")}
            allowed_types = {"prerequisite", "progression", "application", "confusable"}
            for point in point_rows:
                for relation in point.get("relations") or []:
                    if not isinstance(relation, dict):
                        continue
                    target = by_name.get(_key(str(relation.get("to") or ""))) or external_by_name.get(_key(str(relation.get("to") or "")))
                    relation_type = str(relation.get("type") or "progression").lower()
                    if relation_type not in allowed_types or not target or target["id"] == point["id"]:
                        continue
                    # A prerequisite always points from prerequisite -> learner
                    # concept, regardless of how the model phrased the relation.
                    source_id, target_id = (target["id"], point["id"]) if relation_type == "prerequisite" else (point["id"], target["id"])
                    conn.execute("INSERT OR IGNORE INTO knowledge_relations (id,from_point_id,to_point_id,relation_type,confidence,source,status,explanation) VALUES (?,?,?,?,?,?,?,?)", (new_id("rel"), source_id, target_id, relation_type, 0.9, "ai", "draft", str(relation.get("explanation") or "")))
                for target_name in point.get("prerequisites") or []:
                    target = by_name.get(_key(str(target_name))) or external_by_name.get(_key(str(target_name)))
                    if target and target["id"] != point["id"]:
                        conn.execute("INSERT OR IGNORE INTO knowledge_relations (id,from_point_id,to_point_id,relation_type,confidence,source,status,explanation) VALUES (?,?,?,?,?,?,?,?)", (new_id("rel"), target["id"], point["id"], "prerequisite", 0.95, "ai", "draft", "教材内容将该知识作为本知识点的先修基础"))
            matched = sum(1 for p in point_rows if p["match_type"] != "new")
            created = len(point_rows) - matched
            report = {**graph_check, "point_count": len(point_rows), "matched_count": matched, "created_count": created, "requires_review": True}
            conn.execute("UPDATE learning_materials SET status='review',extracted_count=?,matched_count=?,created_count=?,graph_status='review',graph_report=?,updated_at=? WHERE id=?", (len(point_rows), matched, created, json.dumps(report, ensure_ascii=False), utcnow(), material_id))
            conn.execute("UPDATE ai_content_jobs SET status='completed',detail=?,updated_at=? WHERE material_id=? AND job_type='material_pipeline' AND status='running'", (json.dumps(report, ensure_ascii=False), utcnow(), material_id))
        return {"status": "review", "material_id": material_id, "extracted_count": len(point_rows), "matched_count": matched, "created_count": created, "graph_report": report}
    except Exception as exc:
        with db.transaction() as conn:
            conn.execute("UPDATE learning_materials SET status='failed',graph_status='failed',graph_report=?,updated_at=? WHERE id=?", (json.dumps({"error": str(exc)}, ensure_ascii=False), utcnow(), material_id))
            conn.execute("UPDATE ai_content_jobs SET status='failed',error=?,updated_at=? WHERE material_id=? AND job_type='material_pipeline' AND status='running'", (str(exc)[:1000], utcnow(), material_id))
        logging.getLogger(__name__).exception("教材处理失败: %s", material_id)
        # BackgroundTasks runs after the HTTP response. Never re-raise here:
        # a failed extraction must be visible in the admin list, not turn a
        # successful upload into an unhandled ASGI exception.
        return {"status": "failed", "material_id": material_id, "error": str(exc)}
