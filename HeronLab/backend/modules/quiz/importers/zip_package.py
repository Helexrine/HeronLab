"""A deck as one zip: a single JSON payload beside an ``assets/`` folder of pictures.

The pictures are read into the payload here and then go through the ordinary
ingestion gate, so validation and rollback are the same as for a JSON file.
"""
from __future__ import annotations

import base64
import io
import json
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from typing import IO, Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.core.db import get_db

from .. import sources
from ..drafts import _raise_http_for_quiz_error
from ..ingestion import ingest_payload
from ..schema import (
    MAX_INLINE_ASSET_BYTES,
    QuizError,
    QuizValidationError,
    validate_relative_asset_ref,
)

MAX_ZIP_BYTES = 300 * 1024 * 1024
MAX_UNPACKED_BYTES = 400 * 1024 * 1024
MAX_ZIP_ENTRIES = 20_000
MAX_ZIP_JSON_BYTES = 30 * 1024 * 1024
PICTURE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")

zip_router = APIRouter()


def _read(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    """At most ``limit`` bytes, whatever size the archive claims."""
    with archive.open(info) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise QuizValidationError(f"File in zip is too large: {info.filename}")
    return data


def read_zip_payload(source: str | Path | IO[bytes]) -> dict[str, Any]:
    """The payload of a deck zip with its pictures inlined. Writes nothing."""
    try:
        with zipfile.ZipFile(source) as archive:
            entries = [i for i in archive.infolist() if not i.is_dir()]
            if len(entries) > MAX_ZIP_ENTRIES:
                raise QuizValidationError(f"Too many files in zip (limit {MAX_ZIP_ENTRIES})")
            documents = [i for i in entries if i.filename.lower().endswith(".json")]
            if len(documents) != 1:
                raise QuizValidationError("The zip must hold exactly one .json file")
            base = PurePosixPath(documents[0].filename).parent
            payload = json.loads(
                _read(archive, documents[0], MAX_ZIP_JSON_BYTES).decode("utf-8-sig")
            )
            if not isinstance(payload, dict) or not isinstance(payload.get("assets", []), list):
                raise QuizValidationError("JSON root must be an object with a list of assets")
            assets = list(payload.get("assets") or [])
            total = 0
            seen: set[str] = set()
            for info in entries:
                if info is documents[0]:
                    continue
                try:
                    ref = PurePosixPath(info.filename).relative_to(base).as_posix()
                    scope, rel = validate_relative_asset_ref(ref)
                except ValueError as exc:
                    raise QuizValidationError(f"Illegal path in zip: {info.filename}") from exc
                if (
                    scope != "deck"
                    or not ref.startswith("assets/")
                    or not ref.lower().endswith(PICTURE_SUFFIXES)
                ):
                    raise QuizValidationError(
                        f"Only pictures under assets/ may accompany the JSON: {info.filename}"
                    )
                ref = f"assets/{rel}"
                if ref.lower() in seen:
                    raise QuizValidationError(f"Duplicate file in zip: {info.filename}")
                seen.add(ref.lower())
                data = _read(archive, info, MAX_INLINE_ASSET_BYTES)
                total += len(data)
                if total > MAX_UNPACKED_BYTES:
                    raise QuizValidationError("The zip unpacks to too much data")
                assets.append({"ref": ref, "content_base64": base64.b64encode(data).decode()})
    except QuizValidationError:
        raise
    except (zipfile.BadZipFile, zlib.error, OSError, ValueError, RuntimeError, NotImplementedError) as exc:
        raise QuizValidationError(f"Cannot read the zip: {exc}") from exc
    payload["assets"] = assets
    return payload


def _import(source: str | Path | IO[bytes], conflict_policy: str) -> dict[str, Any]:
    db = get_db()
    sources.require_enabled_http(db, sources.JSON)
    try:
        return ingest_payload(
            db, read_zip_payload(source), mode="commit", conflict_policy=conflict_policy
        ).model_dump()
    except QuizError as exc:
        _raise_http_for_quiz_error(exc)


class LocalZipRequest(BaseModel):
    path: str = Field(..., min_length=1)
    conflict_policy: str = "reject"


@zip_router.post("/importers/zip/local")
def api_import_local_zip(body: LocalZipRequest) -> dict[str, Any]:
    target = Path(body.path.strip())
    if "\x00" in body.path or target.suffix.lower() != ".zip":
        raise HTTPException(status_code=400, detail="Only .zip files are supported")
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"Local file not found: {body.path}")
    if target.stat().st_size > MAX_ZIP_BYTES:
        raise HTTPException(status_code=413, detail="Zip file is too large")
    return _import(target, body.conflict_policy)


@zip_router.post("/importers/zip/upload")
def api_import_uploaded_zip(
    file: UploadFile = File(...), conflict_policy: str = Form("reject")
) -> dict[str, Any]:
    data = file.file.read(MAX_ZIP_BYTES + 1)
    if len(data) > MAX_ZIP_BYTES:
        raise HTTPException(status_code=413, detail="Zip file is too large")
    return _import(io.BytesIO(data), conflict_policy)
