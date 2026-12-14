"""Pluggable OCR providers: Local MinerU API, Vision LLM OCR, and Existing MD/middle_json import."""
from __future__ import annotations

import asyncio
import io
import json
import os
import re
import shutil
import time
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

from .llm_client import LLMClient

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
    # Support both MinerU v2+ `lines/spans` and `content` block layouts
    if "lines" in block and isinstance(block["lines"], list):
        line_texts = []
        for ln in block["lines"]:
            if isinstance(ln, dict):
                line_texts.append(_render_spans(ln.get("spans") or []))
        return "\n".join(t for t in line_texts if t.strip()).strip()
    content = block.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return _render_spans(content).strip()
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


def render_middle_json_to_markdown(
    middle_data: dict[str, Any] | list[Any],
    page_offset: int = 0,
    skip_types: set[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Render MinerU middle_json into page-anchored & block-anchored Markdown."""
    skip = skip_types or {"header", "footer", "page_number", "page_footnote"}
    pages = (
        middle_data.get("pdf_info")
        if isinstance(middle_data, dict) and isinstance(middle_data.get("pdf_info"), list)
        else middle_data
        if isinstance(middle_data, list)
        else []
    )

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
            if btype == "title":
                rendered = f"{prefix}## {text}" if text else ""
            elif btype in ("interline_equation", "equation", "equation_block"):
                clean_eq = text.strip().strip("$").strip()
                rendered = f"{prefix}$$\n{clean_eq}\n$$" if clean_eq else ""
            elif btype == "table":
                html_raw = str(blk.get("html") or text)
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


def check_mineru_health(host: str, port: int, timeout_s: float = 3.0) -> dict[str, Any]:
    base = f"http://{host}:{port}"
    try:
        req = urllib.request.Request(f"{base}/v1/health", method="GET")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8") or "{}")
        return {"online": True, "base_url": base, "detail": payload}
    except Exception as exc:
        return {"online": False, "base_url": base, "error": str(exc)}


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


async def run_mineru_local_ocr(
    pdf_path: Path,
    out_dir: Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    tier: str = "standard",
    ocr_mode: str = "auto",
    page_range: str = "",
    page_offset: int = 0,
    log: Callable[[str], None] = lambda _m: None,
) -> tuple[str, dict[str, Any]]:
    """Call local mineru-kit api-server, extract zip, and render anchored Markdown."""
    base = f"http://{host}:{port}"
    health = check_mineru_health(host, port)
    if not health.get("online"):
        raise RuntimeError(
            f"Local MinerU service is unreachable at {base}. "
            f"Please start mineru-kit api-server first (e.g. mineru-kit.exe api-server --host {host} --port {port} --tier {tier})."
        )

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
        log(f"[MinerU] Created task {task_id} (tier={tier}, pages={page_range or 'all'})")

        _mineru_req(
            base,
            "PUT",
            upload_url,
            data=pdf_path.read_bytes(),
            headers={"Content-Type": "application/octet-stream"},
        )
        log(f"[MinerU] Uploaded {pdf_path.name} ({pdf_path.stat().st_size / 1e6:.2f} MB)")

        t0 = time.time()
        detail: dict[str, Any] = {}
        while time.time() - t0 < 2400:
            detail = _mineru_req(base, "GET", f"/v1/tasks/{task_id}")
            files = detail.get("files") or []
            fst = (files[0].get("status") if files else "") or ""
            st = detail.get("status") or ""
            if fst in DONE_STATUSES or st in DONE_STATUSES:
                break
            if fst in BAD_STATUSES or st in BAD_STATUSES:
                raise RuntimeError(f"MinerU task {task_id} failed: {json.dumps(detail)[:400]}")
            time.sleep(2.0)

        f0 = (detail.get("files") or [{}])[0]
        result_url = f0.get("result_url")
        if not result_url:
            raise RuntimeError(f"MinerU task {task_id} finished without result_url")
        blob = _mineru_req(base, "GET", result_url, raw=True)
        os.makedirs(out_dir, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            zf.extractall(out_dir)
        log(f"[MinerU] Extracted result to {out_dir}")
        return out_dir

    extracted_dir = await asyncio.to_thread(_sync_call)

    # Locate middle_json.json (or middle.json)
    middle_candidates = list(extracted_dir.rglob("*middle*.json"))
    if middle_candidates:
        middle_data = json.loads(middle_candidates[0].read_text(encoding="utf-8"))
        md_text, meta = render_middle_json_to_markdown(middle_data, page_offset=page_offset)
        meta["middle_json_path"] = str(middle_candidates[0])
        # Copy images folder if present
        img_dirs = [p for p in extracted_dir.rglob("images") if p.is_dir()]
        if img_dirs:
            meta["images_dir"] = str(img_dirs[0])
        return md_text, meta

    # Fallback: direct .md inside zip
    md_candidates = list(extracted_dir.rglob("*.md"))
    if md_candidates:
        raw_md = md_candidates[0].read_text(encoding="utf-8")
        return ensure_page_anchors(raw_md), {"page_count": 0, "source": "mineru_md"}

    raise RuntimeError(f"MinerU output in {extracted_dir} contained neither middle_json nor .md")


async def run_vlm_ocr(
    pdf_path: Path,
    out_dir: Path,
    llm_client: LLMClient,
    profile_id: str,
    dpi: int = 180,
    page_offset: int = 0,
    max_pages: int | None = None,
    log: Callable[[str], None] = lambda _m: None,
) -> tuple[str, dict[str, Any]]:
    """Render PDF pages with PyMuPDF and transcribe each page to Markdown + LaTeX via Vision LLM."""
    import pymupdf

    os.makedirs(out_dir, exist_ok=True)
    doc = pymupdf.open(str(pdf_path))
    total = len(doc) if max_pages is None else min(len(doc), max_pages)
    log(f"[VLM OCR] Rendering {total} pages at {dpi} DPI using profile {profile_id}")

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
    doc.close()

    async def _ocr_one(idx: int, png_bytes: bytes) -> tuple[int, str]:
        text = await llm_client.vision_ocr_page(profile_id, png_bytes, prompt)
        log(f"[VLM OCR] Transcribed page {idx + 1}/{total}")
        return idx, text.strip()

    results = await asyncio.gather(*(_ocr_one(idx, b) for idx, b in page_images))
    results.sort(key=lambda x: x[0])

    chunks: list[str] = []
    page_meta: list[dict[str, Any]] = []
    for idx, text in results:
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
    (out_dir / "vlm_ocr.md").write_text(md_text, encoding="utf-8")
    return md_text, {"page_count": len(page_meta), "pages": page_meta, "source": "vlm_api"}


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
