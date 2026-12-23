"""Pluggable OCR providers: Local MinerU API, Vision LLM OCR, and Existing MD/middle_json import."""
from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

from . import process_tree
from .llm_client import LLMClient
from .mineru_manager import check_mineru_health, mineru_manager

DONE_STATUSES = {"completed", "done", "succeeded"}
BAD_STATUSES = {"failed", "error", "canceled", "cancelled"}


class _HTMLTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] = []
        self._cell: list[str] | None = None
        self._colspan = 1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th"):
            self._cell = []
            self._colspan = 1
            for k, v in attrs:
                if k == "colspan" and v and v.isdigit():
                    self._colspan = int(v)
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None:
            text = re.sub(r"\s+", " ", "".join(self._cell)).strip()
            self._row.append(text)
            self._row.extend([""] * (self._colspan - 1))
            self._cell = None
        elif tag == "tr" and self._row:
            self.rows.append(self._row)
            self._row = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def html_table_to_gfm(raw: str) -> str:
    if not raw or "<table" not in raw.lower():
        return ""
    parser = _HTMLTableParser()
    try:
        parser.feed(raw)
    except Exception:
        return ""
    rows = [r for r in parser.rows if any(c.strip() for c in r)]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = [
        "| " + " | ".join(rows[0]) + " |",
        "|" + "|".join([" --- "] * width) + "|",
    ]
    for r in rows[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _render_spans(spans: Any) -> str:
    if isinstance(spans, str):
        return spans
    parts: list[str] = []
    for sp in spans or []:
        if not isinstance(sp, dict):
            parts.append(str(sp))
            continue
        t = sp.get("type", "")
        c = sp.get("content")
        if isinstance(c, list):
            parts.append(_render_spans(c))
            continue
        text = str(c or "")
        if t in ("equation_inline", "inline_equation"):
            parts.append(f"${text.strip()}$" if text.strip() else "")
        else:
            parts.append(text)
    return "".join(parts)


def _extract_block_text(block: dict[str, Any]) -> str:
    # Support MinerU v2+ `lines/spans`, `content`, and nested `blocks` layouts
    if "lines" in block and isinstance(block["lines"], list):
        line_texts = []
        for ln in block["lines"]:
            if isinstance(ln, dict):
                line_texts.append(_render_spans(ln.get("spans") or []))
        joined = "\n".join(t for t in line_texts if t.strip()).strip()
        if joined:
            return joined
    content = block.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()
    if isinstance(content, list):
        rendered = _render_spans(content).strip()
        if rendered:
            return rendered
    if isinstance(block.get("blocks"), list):
        sub_texts = [_extract_block_text(sub) for sub in block["blocks"] if isinstance(sub, dict)]
        joined = "\n".join(t for t in sub_texts if t.strip()).strip()
        if joined:
            return joined
    return ""


def _extract_table_html(block: dict[str, Any]) -> str:
    if isinstance(block.get("html"), str) and "<table" in block["html"].lower():
        return block["html"]
    content = block.get("content")
    if isinstance(content, str) and "<table" in content.lower():
        return content
    for ln in block.get("lines") or []:
        if not isinstance(ln, dict):
            continue
        for sp in ln.get("spans") or []:
            if not isinstance(sp, dict):
                continue
            for key in ("html", "content"):
                val = sp.get(key)
                if isinstance(val, str) and "<table" in val.lower():
                    return val
    for sub in block.get("blocks") or []:
        if isinstance(sub, dict):
            found = _extract_table_html(sub)
            if found:
                return found
    return ""


def _collect_image_paths(block: dict[str, Any]) -> list[str]:
    paths: list[str] = []
    if block.get("image_path"):
        paths.append(str(block["image_path"]))
    for key in ("content", "blocks", "lines"):
        for sub in block.get(key) or []:
            if isinstance(sub, dict):
                if sub.get("image_path"):
                    paths.append(str(sub["image_path"]))
                for sp in sub.get("spans") or []:
                    if isinstance(sp, dict) and sp.get("image_path"):
                        paths.append(str(sp["image_path"]))
    return paths


def _resolve_middle_pages(middle_data: dict[str, Any] | list[Any]) -> list[Any]:
    if isinstance(middle_data, list):
        return middle_data
    if isinstance(middle_data, dict):
        if isinstance(middle_data.get("pdf_info"), list):
            return middle_data["pdf_info"]
        if isinstance(middle_data.get("pages"), list):
            return middle_data["pages"]
        ext = middle_data.get("extensions")
        if isinstance(ext, dict):
            dv = ext.get("docvortex_layout")
            if isinstance(dv, dict) and isinstance(dv.get("pages"), list):
                return dv["pages"]
    return []


def render_middle_json_to_markdown(
    middle_data: dict[str, Any] | list[Any],
    page_offset: int = 0,
    skip_types: set[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Render MinerU middle_json into page-anchored & block-anchored Markdown."""
    skip = skip_types or {"header", "footer", "page_number", "page_footnote"}
    pages = _resolve_middle_pages(middle_data)

    chunks: list[str] = []
    page_meta: list[dict[str, Any]] = []
    image_files: list[str] = []

    for i, page in enumerate(pages):
        if not isinstance(page, dict):
            continue
        pdf_page_idx = int(page.get("page_idx", i))
        pdf_page_1based = pdf_page_idx + 1
        printed_page = pdf_page_1based - page_offset
        tag_num = printed_page if printed_page > 0 else pdf_page_1based
        page_tag = f"{tag_num:04d}"

        blocks = page.get("para_blocks") or page.get("blocks") or []
        page_lines = [f'<a id="p{page_tag}"></a>', f"<!-- pdf_page {pdf_page_1based} printed_page {printed_page} -->"]
        rendered_block_count = 0

        for b_idx, blk in enumerate(blocks):
            if not isinstance(blk, dict):
                continue
            btype = str(blk.get("type") or "text").lower()
            if btype in skip:
                continue

            bid = f"b{page_tag}-{b_idx}"
            prefix = f"<!-- blk {bid} -->\n"
            text = _extract_block_text(blk)
            imgs = _collect_image_paths(blk)
            image_files.extend(imgs)

            rendered = ""
            if btype == "doc_title":
                rendered = f"{prefix}# {text}" if text else ""
            elif btype == "paragraph_title":
                lvl = blk.get("level")
                hashes = "#" * min(6, max(2, int(lvl) + 1)) if isinstance(lvl, int) and lvl >= 1 else "##"
                rendered = f"{prefix}{hashes} {text}" if text else ""
            elif btype == "title":
                rendered = f"{prefix}## {text}" if text else ""
            elif btype in ("interline_equation", "equation", "equation_block"):
                clean_eq = text.strip().strip("$").strip()
                rendered = f"{prefix}$$\n{clean_eq}\n$$" if clean_eq else ""
            elif btype == "table":
                html_raw = _extract_table_html(blk) or text
                gfm = html_table_to_gfm(html_raw)
                rendered = f"{prefix}{gfm or text}" if (gfm or text) else ""
            elif btype in ("image", "figure"):
                img_md = "\n".join(f"![](images/{Path(p).name})" for p in imgs)
                cap = f"\n*{text}*" if text else ""
                rendered = f"{prefix}{img_md}{cap}".strip() if (img_md or cap) else ""
            else:
                if text:
                    rendered = f"{prefix}{text}"
                elif imgs:
                    rendered = prefix + "\n".join(f"![](images/{Path(p).name})" for p in imgs)

            if rendered:
                page_lines.append(rendered)
                rendered_block_count += 1

        chunks.append("\n\n".join(page_lines))
        page_meta.append(
            {
                "pdf_page": pdf_page_1based,
                "printed_page": printed_page,
                "anchor": f"p{page_tag}",
                "block_count": rendered_block_count,
            }
        )

    return "\n\n".join(chunks) + "\n", {
        "page_count": len(page_meta),
        "pages": page_meta,
        "images": sorted(set(Path(p).name for p in image_files)),
    }


Report = Callable[..., None]  # report(message, progress=None, stage=None, indeterminate=None, current=None, total=None, unit=None)


def _noop_report(
    _m: str,
    progress: float | None = None,
    stage: str | None = None,
    indeterminate: bool | None = None,
    current: int | None = None,
    total: int | None = None,
    unit: str | None = None,
) -> None:
    return None


def _emit_report(
    report: Report,
    message: str,
    progress: float | None = None,
    stage: str | None = None,
    *,
    indeterminate: bool | None = None,
    current: int | None = None,
    total: int | None = None,
    unit: str | None = None,
) -> None:
    try:
        report(
            message,
            progress,
            stage,
            indeterminate=indeterminate,
            current=current,
            total=total,
            unit=unit,
        )
    except TypeError:
        report(message, progress, stage)


def _mineru_req(
    base_url: str,
    method: str,
    path: str,
    data: Any = None,
    headers: dict[str, str] | None = None,
    raw: bool = False,
    timeout: int = 120,
) -> Any:
    url = path if path.startswith("http") else base_url.rstrip("/") + path
    hdrs = {"User-Agent": "heron-mineru/1"}
    if headers:
        hdrs.update(headers)
    body = None
    if data is not None:
        if isinstance(data, (dict, list)):
            body = json.dumps(data).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        else:
            body = data
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        payload = r.read()
        if raw:
            return payload
        return json.loads(payload.decode("utf-8")) if payload else {}


def _render_structured_content_fallback(sc_path: Path, page_offset: int = 0) -> tuple[str, dict[str, Any]] | None:
    try:
        data = json.loads(sc_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if isinstance(data, dict) and (_resolve_middle_pages(data)):
        md_text, meta = render_middle_json_to_markdown(data, page_offset=page_offset)
        if md_text.strip() and meta.get("page_count", 0) > 0:
            meta["source"] = "structured_content"
            return md_text, meta
    items = data if isinstance(data, list) else (data.get("content") if isinstance(data, dict) else None)
    if isinstance(items, list) and items:
        parts: list[str] = []
        for it in items:
            if isinstance(it, dict):
                txt = _extract_block_text(it) or str(it.get("text") or it.get("html") or "").strip()
                if "<table" in txt.lower():
                    txt = html_table_to_gfm(txt) or txt
                if txt:
                    parts.append(txt)
            elif isinstance(it, str) and it.strip():
                parts.append(it.strip())
        joined = "\n\n".join(parts).strip()
        if joined:
            return ensure_page_anchors(joined) + "\n", {"page_count": 1, "source": "structured_content"}
    return None


def load_ocr_output_dir(out_dir: Path, page_offset: int = 0) -> tuple[str, dict[str, Any]]:
    """Locate middle_json (preferred), structured_content.json, or a Markdown file inside an OCR output directory."""
    img_dirs = [p for p in out_dir.rglob("images") if p.is_dir()]
    middle_candidates = list(out_dir.rglob("*middle*.json"))
    if middle_candidates:
        middle_data = json.loads(middle_candidates[0].read_text(encoding="utf-8"))
        md_text, meta = render_middle_json_to_markdown(middle_data, page_offset=page_offset)
        if md_text.strip() and meta.get("page_count", 0) > 0:
            meta["middle_json_path"] = str(middle_candidates[0])
            if img_dirs:
                meta["images_dir"] = str(img_dirs[0])
            return md_text, meta

    sc_candidates = list(out_dir.rglob("*structured_content*.json"))
    if sc_candidates:
        rendered = _render_structured_content_fallback(sc_candidates[0], page_offset=page_offset)
        if rendered:
            md_text, meta = rendered
            if img_dirs:
                meta["images_dir"] = str(img_dirs[0])
            return md_text, meta

    md_candidates = sorted(
        out_dir.rglob("*.md"),
        key=lambda p: (0 if p.name.lower() == "markdown.md" else 1, len(p.parts)),
    )
    for md_path in md_candidates:
        raw_md = md_path.read_text(encoding="utf-8")
        if raw_md.strip():
            meta = {"page_count": 0, "source": "ocr_md", "md_path": str(md_path)}
            if img_dirs:
                meta["images_dir"] = str(img_dirs[0])
            return ensure_page_anchors(raw_md), meta

    raise RuntimeError(f"OCR output in {out_dir} contained no renderable middle_json, structured_content, or .md")


async def run_mineru_local_ocr(
    pdf_path: Path,
    out_dir: Path,
    exe: str = "",
    host: str = "127.0.0.1",
    port: int = 8765,
    tier: str = "standard",
    ocr_mode: str = "auto",
    page_range: str = "",
    page_offset: int = 0,
    report: Report = _noop_report,
) -> tuple[str, dict[str, Any]]:
    """Ensure the local mineru-kit api-server is running (auto-start), process the PDF, and render anchored Markdown."""
    base = f"http://{host}:{port}"

    def _ensure() -> None:
        def _on(msg: str, _frac: float) -> None:
            _emit_report(report, f"[MinerU] {msg}", None, "starting_service", indeterminate=True)

        mineru_manager.ensure_running(exe, host, port, tier, on_progress=_on)

    await asyncio.to_thread(_ensure)

    def _sync_call() -> Path:
        task = _mineru_req(
            base,
            "POST",
            "/v1/tasks",
            {
                "tier": tier,
                "ocr_mode": ocr_mode,
                "page_range": page_range,
                "output_formats": ["default"],
                "files": [{"file_name": pdf_path.name, "bytes": pdf_path.stat().st_size}],
            },
        )
        task_id = task["task_id"]
        upload_url = task["files"][0]["upload"]["url"]
        _emit_report(
            report,
            f"[MinerU] Created task {task_id} (tier={tier}, pages={page_range or 'all'})",
            None,
            "uploading",
            indeterminate=True,
        )

        _mineru_req(
            base,
            "PUT",
            upload_url,
            data=pdf_path.read_bytes(),
            headers={"Content-Type": "application/octet-stream"},
        )
        _emit_report(
            report,
            f"[MinerU] Uploaded {pdf_path.name} ({pdf_path.stat().st_size / 1e6:.2f} MB)",
            None,
            "recognizing",
            indeterminate=True,
        )

        t0 = time.time()
        detail: dict[str, Any] = {}
        last_bucket = -1
        while time.time() - t0 < 2400:
            detail = _mineru_req(base, "GET", f"/v1/tasks/{task_id}")
            files = detail.get("files") or []
            fst = (files[0].get("status") if files else "") or ""
            st = detail.get("status") or ""
            if fst in DONE_STATUSES or st in DONE_STATUSES:
                break
            if fst in BAD_STATUSES or st in BAD_STATUSES:
                raise RuntimeError(f"MinerU task {task_id} failed: {json.dumps(detail)[:400]}")
            elapsed = time.time() - t0
            bucket = int(elapsed // 10)
            if bucket != last_bucket:
                last_bucket = bucket
                _emit_report(
                    report,
                    f"[MinerU] Recognizing... {int(elapsed)}s elapsed (status: {fst or st or 'pending'})",
                    None,
                    "recognizing",
                    indeterminate=True,
                )
            time.sleep(2.0)

        f0 = (detail.get("files") or [{}])[0]
        result_url = f0.get("result_url")
        if not result_url:
            raise RuntimeError(f"MinerU task {task_id} finished without result_url")
        _emit_report(report, "[MinerU] Downloading result package...", None, "extracting", indeterminate=True)
        blob = _mineru_req(base, "GET", result_url, raw=True)
        os.makedirs(out_dir, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            zf.extractall(out_dir)
        _emit_report(report, f"[MinerU] Extracted result to {out_dir}", None, "extracting", indeterminate=True)
        return out_dir

    extracted_dir = await asyncio.to_thread(_sync_call)
    return load_ocr_output_dir(extracted_dir, page_offset)


async def run_vlm_ocr(
    pdf_path: Path,
    out_dir: Path,
    llm_client: LLMClient,
    profile_id: str,
    dpi: int = 180,
    page_offset: int = 0,
    max_pages: int | None = None,
    report: Report = _noop_report,
) -> tuple[str, dict[str, Any]]:
    """Render PDF pages with PyMuPDF and transcribe each page to Markdown + LaTeX via Vision LLM."""
    import pymupdf

    os.makedirs(out_dir, exist_ok=True)
    doc = pymupdf.open(str(pdf_path))
    total = len(doc) if max_pages is None else min(len(doc), max_pages)
    _emit_report(
        report,
        f"[VLM OCR] Rendering {total} pages at {dpi} DPI",
        None,
        "rendering",
        indeterminate=False if total > 0 else True,
        current=0,
        total=total,
        unit="pages",
    )

    prompt = (
        "Transcribe this textbook/syllabus page accurately into clean Markdown with LaTeX math "
        "($...$ for inline math, $$...$$ for display equations). Preserve headings, theorem/definition "
        "labels, tables (as GitHub-flavored Markdown tables), and worked examples. Do NOT add commentary "
        "or wrap the output in outer markdown code fences."
    )

    page_images: list[tuple[int, bytes]] = []
    for idx in range(total):
        pix = doc[idx].get_pixmap(dpi=dpi)
        page_images.append((idx, pix.tobytes("png")))
        _emit_report(
            report,
            f"[VLM OCR] Rendered page {idx + 1}/{total}",
            None,
            "rendering",
            indeterminate=False,
            current=idx + 1,
            total=total,
            unit="pages",
        )
    doc.close()

    done_count = 0
    _emit_report(
        report,
        f"[VLM OCR] Transcribing {total} pages...",
        None,
        "recognizing",
        indeterminate=False if total > 0 else True,
        current=0,
        total=total,
        unit="pages",
    )

    async def _ocr_one(idx: int, png_bytes: bytes) -> tuple[int, str]:
        nonlocal done_count
        text = await llm_client.vision_ocr_page(profile_id, png_bytes, prompt)
        done_count += 1
        _emit_report(
            report,
            f"[VLM OCR] Transcribed page {done_count}/{total}",
            None,
            "recognizing",
            indeterminate=False,
            current=done_count,
            total=total,
            unit="pages",
        )
        return idx, text.strip()

    results = await asyncio.gather(*(_ocr_one(idx, b) for idx, b in page_images))
    results.sort(key=lambda x: x[0])
    return _assemble_pages([t for _, t in results], out_dir / "vlm_ocr.md", page_offset, "vlm_api")


def _assemble_pages(
    page_texts: list[str], md_path: Path, page_offset: int, source: str
) -> tuple[str, dict[str, Any]]:
    chunks: list[str] = []
    page_meta: list[dict[str, Any]] = []
    for idx, text in enumerate(page_texts):
        pdf_page = idx + 1
        printed = pdf_page - page_offset
        tag_num = printed if printed > 0 else pdf_page
        tag = f"{tag_num:04d}"
        chunks.append(
            f'<a id="p{tag}"></a>\n<!-- pdf_page {pdf_page} printed_page {printed} -->\n\n'
            f"<!-- blk b{tag}-0 -->\n{text}"
        )
        page_meta.append({"pdf_page": pdf_page, "printed_page": printed, "anchor": f"p{tag}"})
    md_text = "\n\n".join(chunks) + "\n"
    os.makedirs(md_path.parent, exist_ok=True)
    md_path.write_text(md_text, encoding="utf-8")
    return md_text, {"page_count": len(page_meta), "pages": page_meta, "source": source}


def _multipart_body(fields: dict[str, str], file_field: str, file_name: str, file_bytes: bytes) -> tuple[bytes, str]:
    boundary = f"----heron{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8")
        )
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{file_name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _extract_markdown_from_response(payload: Any) -> tuple[str, list[str]]:
    """Return (markdown, per_page_texts) from a flexible OCR HTTP response."""
    if isinstance(payload, str):
        return payload, []
    if isinstance(payload, list):
        pages = [str(p.get("markdown") or p.get("text") or p) if isinstance(p, dict) else str(p) for p in payload]
        return "", pages
    if isinstance(payload, dict):
        pages_raw = payload.get("pages")
        if isinstance(pages_raw, list) and pages_raw:
            return _extract_markdown_from_response(pages_raw)
        for key in ("markdown", "md", "text", "content", "result", "data", "output"):
            if key in payload and payload[key]:
                return _extract_markdown_from_response(payload[key])
    return "", []


async def run_custom_http_ocr(
    src_path: Path,
    out_dir: Path,
    config: dict[str, Any],
    page_offset: int = 0,
    report: Report = _noop_report,
) -> tuple[str, dict[str, Any]]:
    """Generic HTTP OCR adapter: multipart PDF upload, JSON base64, or OpenAI-style per-page images."""
    import base64

    endpoint = str(config.get("endpoint_url") or "").strip()
    if not endpoint:
        raise ValueError("Custom HTTP OCR profile has no endpoint_url.")
    fmt = str(config.get("request_format") or "multipart_pdf")
    api_key = str(config.get("api_key") or "").strip()
    model = str(config.get("model") or "").strip()
    timeout = int(config.get("timeout") or 600)
    headers = {"User-Agent": "heron-ocr/1"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    os.makedirs(out_dir, exist_ok=True)

    def _post(body: bytes, content_type: str) -> Any:
        req = urllib.request.Request(
            endpoint, data=body, headers={**headers, "Content-Type": content_type}, method="POST"
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", errors="replace")
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw

    def _run() -> tuple[str, dict[str, Any]]:
        if fmt == "openai_ocr":
            import pymupdf

            doc = pymupdf.open(str(src_path))
            total = len(doc)
            texts: list[str] = []
            for idx in range(total):
                png = doc[idx].get_pixmap(dpi=int(config.get("dpi") or 150)).tobytes("png")
                b64 = base64.b64encode(png).decode("ascii")
                body = json.dumps(
                    {
                        "model": model,
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": "Transcribe this page to Markdown with LaTeX math."},
                                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                                ],
                            }
                        ],
                    }
                ).encode("utf-8")
                resp = _post(body, "application/json")
                try:
                    texts.append(str(resp["choices"][0]["message"]["content"]).strip())
                except Exception:
                    texts.append(_extract_markdown_from_response(resp)[0])
                _emit_report(
                    report,
                    f"[HTTP OCR] Transcribed page {idx + 1}/{total}",
                    None,
                    "recognizing",
                    indeterminate=False,
                    current=idx + 1,
                    total=total,
                    unit="pages",
                )
            doc.close()
            return _assemble_pages(texts, out_dir / "http_ocr.md", page_offset, "custom_http")

        _emit_report(
            report,
            f"[HTTP OCR] Sending {src_path.name} to {endpoint}",
            None,
            "uploading",
            indeterminate=True,
        )
        data = src_path.read_bytes()
        if fmt == "json_base64":
            body = json.dumps(
                {"model": model, "file_name": src_path.name, "file_base64": base64.b64encode(data).decode("ascii")}
            ).encode("utf-8")
            resp = _post(body, "application/json")
        else:
            fields = {"model": model} if model else {}
            body, ctype = _multipart_body(fields, "file", src_path.name, data)
            resp = _post(body, ctype)
        _emit_report(
            report,
            "[HTTP OCR] Response received, assembling Markdown...",
            None,
            "extracting",
            indeterminate=True,
        )
        md, pages = _extract_markdown_from_response(resp)
        if pages:
            return _assemble_pages(pages, out_dir / "http_ocr.md", page_offset, "custom_http")
        if not md.strip():
            raise RuntimeError("Custom HTTP OCR returned no recognizable Markdown/text content.")
        md = ensure_page_anchors(md)
        (out_dir / "http_ocr.md").write_text(md, encoding="utf-8")
        return md, {"page_count": 0, "source": "custom_http"}

    return await asyncio.to_thread(_run)


def _fill_cli_template(template: str, mapping: dict[str, str]) -> str:
    cmd = template
    for key, value in mapping.items():
        quoted = subprocess.list2cmdline([value])
        for q in ('"', "'"):
            cmd = cmd.replace(f"{q}{{{key}}}{q}", quoted)
        cmd = cmd.replace(f"{{{key}}}", quoted)
    return cmd


async def run_local_cli_ocr(
    src_path: Path,
    out_dir: Path,
    config: dict[str, Any],
    page_offset: int = 0,
    report: Report = _noop_report,
) -> tuple[str, dict[str, Any]]:
    """Run a user-defined CLI command template ({input}, {output_dir}) and import its middle_json/Markdown output."""
    template = str(config.get("command") or "").strip()
    if not template:
        raise ValueError("Local CLI OCR profile has no command template.")
    timeout = int(config.get("timeout") or 3600)
    os.makedirs(out_dir, exist_ok=True)
    cmd = _fill_cli_template(template, {"input": str(src_path), "output_dir": str(out_dir)})
    _emit_report(report, f"[CLI OCR] Running: {cmd}", None, "recognizing", indeterminate=True)

    def _run() -> None:
        proc = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "")[-400:]
            raise RuntimeError(f"CLI OCR exited with code {proc.returncode}: {tail}")

    await asyncio.to_thread(_run)
    _emit_report(report, "[CLI OCR] Command finished, importing output...", None, "extracting", indeterminate=True)
    return load_ocr_output_dir(out_dir, page_offset)


PADDLE_VL_ROOT = "D:/Tools/paddleocr-vl"
PADDLE_WORKER = Path(__file__).with_name("paddle_vl_worker.py")


def paddle_python(root: str) -> Path:
    venv = Path(root) / "venv"
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _clean_paddle_markdown(text: str) -> str:
    """Tables become Markdown tables; references to cut-out pictures are dropped."""
    text = re.sub(
        r"<table[\s\S]*?</table>",
        lambda m: "\n" + (html_table_to_gfm(m.group(0)) or m.group(0)) + "\n",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"<img[^>]*>|!\[[^\]]*\]\([^)]*\)", "", text)
    return re.sub(r"</?div[^>]*>", "", text).strip()


def assemble_paddle_pages(out_dir: Path, page_offset: int) -> tuple[str, dict[str, Any]]:
    """Page-anchored Markdown from the worker's output; keeps where each block stands."""
    pages = json.loads((out_dir / "paddle_pages.json").read_text(encoding="utf-8"))
    if not pages:
        raise RuntimeError("PaddleOCR-VL returned no pages.")
    layout = {
        str(number): {"width": p["width"], "height": p["height"], "blocks": p["blocks"]}
        for number, p in enumerate(pages, start=1)
    }
    (out_dir / "paddle_layout.json").write_text(
        json.dumps(layout, ensure_ascii=False), encoding="utf-8"
    )
    texts = [_clean_paddle_markdown(str(p.get("markdown") or "")) for p in pages]
    return _assemble_pages(texts, out_dir / "paddle_vl.md", page_offset, "paddle_vl")


async def run_paddle_vl_ocr(
    src_path: Path,
    out_dir: Path,
    config: dict[str, Any],
    page_offset: int = 0,
    report: Report = _noop_report,
) -> tuple[str, dict[str, Any]]:
    """PaddleOCR-VL installed on this computer, run by its own Python."""
    root = str(config.get("root") or PADDLE_VL_ROOT)
    python = paddle_python(root)
    if not python.is_file():
        raise ValueError(f"PaddleOCR-VL was not found: {python}")
    os.makedirs(out_dir, exist_ok=True)
    (out_dir / "paddle_pages.json").unlink(missing_ok=True)
    _emit_report(report, "[PaddleOCR-VL] Loading the model...", None, "starting_service", indeterminate=True)

    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    cmd = [python, PADDLE_WORKER, "--root", root, "--input", src_path, "--output", out_dir]
    proc = process_tree.spawn(cmd, env)

    def _run() -> None:
        tail: list[str] = []
        errors: list[bytes] = []
        drain = threading.Thread(target=lambda: errors.append(proc.stderr.read()), daemon=True)
        drain.start()
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("HERON "):
                tail[:] = (tail + [line])[-5:]
                continue
            data = json.loads(line[6:])
            if data.get("stage") == "page":
                _emit_report(
                    report,
                    f"[PaddleOCR-VL] Page {data['current']}/{data['total']}",
                    None,
                    "recognizing",
                    indeterminate=False,
                    current=data["current"],
                    total=data["total"],
                    unit="pages",
                )
        proc.wait()
        drain.join(5)
        if proc.returncode != 0:
            detail = b"".join(errors).decode("utf-8", "replace").strip() or "\n".join(tail)
            raise RuntimeError(f"PaddleOCR-VL failed ({proc.returncode}): {detail[-600:]}")

    try:
        await asyncio.to_thread(_run)
    finally:
        process_tree.kill_tree(proc)
        process_tree.release(proc)
    return assemble_paddle_pages(out_dir, page_offset)


async def run_ocr_with_profile(
    profile: dict[str, Any],
    src_path: Path,
    out_dir: Path,
    page_offset: int = 0,
    report: Report = _noop_report,
) -> tuple[str, dict[str, Any]]:
    """Unified OCR entrypoint: import existing .md/.json directly, otherwise dispatch by provider_type."""
    if src_path.suffix.lower() in (".md", ".txt", ".json"):
        _emit_report(
            report,
            f"Importing existing source {src_path.name}...",
            None,
            "importing",
            indeterminate=True,
        )
        return import_existing_source(src_path, out_dir, page_offset=page_offset)

    ptype = profile.get("provider_type")
    cfg = profile.get("config") or {}
    if ptype == "mineru_local":
        return await run_mineru_local_ocr(
            pdf_path=src_path,
            out_dir=out_dir,
            exe=str(cfg.get("exe") or ""),
            host=str(cfg.get("host") or "127.0.0.1"),
            port=int(cfg.get("port") or 8765),
            tier=str(cfg.get("tier") or "standard"),
            ocr_mode=str(cfg.get("ocr_mode") or "auto"),
            page_offset=page_offset,
            report=report,
        )
    if ptype == "vlm_api":
        llm_pid = str(cfg.get("llm_profile_id") or "").strip()
        if not llm_pid:
            raise ValueError("VLM OCR profile has no vision LLM profile bound.")
        return await run_vlm_ocr(
            pdf_path=src_path,
            out_dir=out_dir,
            llm_client=LLMClient(),
            profile_id=llm_pid,
            dpi=int(cfg.get("dpi") or 180),
            page_offset=page_offset,
            report=report,
        )
    if ptype == "paddle_vl":
        return await run_paddle_vl_ocr(src_path, out_dir, cfg, page_offset, report)
    if ptype == "custom_http":
        return await run_custom_http_ocr(src_path, out_dir, cfg, page_offset, report)
    if ptype == "local_cli":
        return await run_local_cli_ocr(src_path, out_dir, cfg, page_offset, report)
    raise ValueError(f"Unsupported OCR provider type: {ptype}")


async def test_ocr_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Lightweight connectivity/config check per adapter type."""
    ptype = profile.get("provider_type")
    cfg = profile.get("config") or {}
    try:
        if ptype == "mineru_local":
            health = await asyncio.to_thread(
                check_mineru_health, str(cfg.get("host") or "127.0.0.1"), int(cfg.get("port") or 8765)
            )
            exe = str(cfg.get("exe") or "")
            exe_ok = bool(exe) and Path(exe).exists()
            return {
                "ok": bool(health.get("online")) or exe_ok,
                "online": bool(health.get("online")),
                "exe_found": exe_ok,
                "detail": (
                    "Service online."
                    if health.get("online")
                    else ("Service offline, executable found (auto-start available)." if exe_ok else "Service offline and executable not found.")
                ),
            }
        if ptype == "vlm_api":
            pid = str(cfg.get("llm_profile_id") or "")
            if not pid:
                return {"ok": False, "detail": "No vision LLM profile bound."}
            res = await LLMClient().test_profile(pid)
            return {"ok": bool(res.get("ok")), "detail": res.get("reply") or res.get("error") or ""}
        if ptype == "paddle_vl":
            python = paddle_python(str(cfg.get("root") or PADDLE_VL_ROOT))
            found = python.is_file()
            return {"ok": found, "detail": f"{python} {'found' if found else 'not found'}."}
        if ptype == "custom_http":
            endpoint = str(cfg.get("endpoint_url") or "").strip()
            if not endpoint.startswith(("http://", "https://")):
                return {"ok": False, "detail": "endpoint_url must start with http(s)://"}

            def _probe() -> str:
                req = urllib.request.Request(endpoint, method="OPTIONS", headers={"User-Agent": "heron-ocr/1"})
                try:
                    with urllib.request.urlopen(req, timeout=6) as r:
                        return f"HTTP {r.status}"
                except urllib.error.HTTPError as exc:  # reachable server, even if method not allowed
                    return f"HTTP {exc.code}"

            return {"ok": True, "detail": await asyncio.to_thread(_probe)}
        if ptype == "local_cli":
            cmd = str(cfg.get("command") or "").strip()
            if not cmd:
                return {"ok": False, "detail": "Command template is empty."}
            first = shlex.split(cmd, posix=False)[0].strip('"') if cmd else ""
            found = bool(first) and (Path(first).exists() or shutil.which(first) is not None)
            return {"ok": found, "detail": f"Executable '{first}' {'found' if found else 'not found'}."}
        return {"ok": False, "detail": f"Unsupported provider type: {ptype}"}
    except Exception as exc:
        return {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}


def import_existing_source(
    source_path: Path,
    dest_dir: Path,
    page_offset: int = 0,
) -> tuple[str, dict[str, Any]]:
    """Import an existing .md file or MinerU middle_json.json (plus sibling images/ if present)."""
    if not source_path.exists():
        raise FileNotFoundError(f"Source file not found: {source_path}")
    os.makedirs(dest_dir, exist_ok=True)

    if source_path.suffix.lower() == ".json":
        middle_data = json.loads(source_path.read_text(encoding="utf-8"))
        md_text, meta = render_middle_json_to_markdown(middle_data, page_offset=page_offset)
        sibling_images = source_path.parent / "images"
        if sibling_images.is_dir():
            target_imgs = dest_dir / "images"
            shutil.copytree(sibling_images, target_imgs, dirs_exist_ok=True)
            meta["images_dir"] = str(target_imgs)
        meta["imported_from"] = str(source_path)
        return md_text, meta

    raw_md = source_path.read_text(encoding="utf-8")
    anchored_md = ensure_page_anchors(raw_md)
    sibling_images = source_path.parent / "images"
    meta: dict[str, Any] = {"imported_from": str(source_path), "source": "existing_md"}
    if sibling_images.is_dir():
        target_imgs = dest_dir / "images"
        shutil.copytree(sibling_images, target_imgs, dirs_exist_ok=True)
        meta["images_dir"] = str(target_imgs)
    return anchored_md, meta


def ensure_page_anchors(md_text: str) -> str:
    """If imported Markdown lacks <a id='pNNNN'></a> anchors, add a default p0001 anchor."""
    if '<a id="p' in md_text or "<a id='p" in md_text:
        return md_text
    return '<a id="p0001"></a>\n<!-- blk b0001-0 -->\n\n' + md_text
