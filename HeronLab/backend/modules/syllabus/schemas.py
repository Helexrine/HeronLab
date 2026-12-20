"""Pydantic schemas for the Syllabus Library module."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SyllabusLocalDigitizePayload(BaseModel):
    file_path: str = Field(..., min_length=1)
    page_offset: int = 0
    ocr_profile_id: str = ""


class SyllabusImportPayload(BaseModel):
    file_path: str = Field(..., min_length=1)
    title: str = ""
    subject: str = ""
    ocr_profile_id: str = ""
    bind_workspace_id: str = ""


class SyllabusLibraryUpdate(BaseModel):
    title: str = ""
    subject: str = ""
    points: list[dict[str, Any]]


class SyllabusCreatePayload(BaseModel):
    title: str = Field(..., min_length=1)
    subject: str = "General"


class SyllabusSlicePayload(BaseModel):
    sections: list[dict[str, Any]]


class SyllabusExtractPayload(BaseModel):
    llm_profile_id: str = ""
