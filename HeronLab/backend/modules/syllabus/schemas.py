"""Pydantic schemas for the Syllabus Library module."""
from __future__ import annotations

from typing import Any, Literal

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


class PageRangeSchema(BaseModel):
    start_pdf_page: int
    end_pdf_page: int
    role: Literal["content", "glossary", "reference"] = "content"


class SyllabusPartInput(BaseModel):
    id: str = ""
    part_code: str
    title: str
    paper_codes: list[str] = Field(default_factory=list)
    requirement: Literal["compulsory", "optional", "shared_meta"] = "compulsory"
    option_group: str = ""
    requires_part_ids: list[str] = Field(default_factory=list)
    page_ranges: list[PageRangeSchema] = Field(default_factory=list)
    sort_order: int = 0


class SyllabusPartsSavePayload(BaseModel):
    exam_board: str = ""
    spec_code: str = ""
    spec_version: str = ""
    route_rules: dict[str, Any] = Field(default_factory=dict)
    parts: list[SyllabusPartInput]


class SyllabusAnalyzePartsPayload(BaseModel):
    llm_profile_id: str = ""
    use_llm: bool = True


class SyllabusRoutePayload(BaseModel):
    name: str
    part_ids: list[str]
    is_active: bool = False


class SyllabusExtractPartPayload(BaseModel):
    llm_profile_id: str = ""


class SyllabusPointDeletePayload(BaseModel):
    mode: Literal["unbind", "migrate"] = "unbind"
    target_point_id: str = ""


class SyllabusMaterialUnit(BaseModel):
    """A unit of a material source; ``workspace_id`` is its container."""

    module: str
    kind: str
    workspace_id: str
    key: str


class SyllabusReviewPayload(BaseModel):
    units: list[SyllabusMaterialUnit] = Field(default_factory=list)
    everything: bool = False
    route_id: str = ""


class SyllabusHomeChangePayload(BaseModel):
    action: Literal["approve", "remove", "set", "drop", "restore", "reopen"]
    numbers: list[int]
    cids: list[str] = Field(default_factory=list)
    cid: str = ""


class SyllabusMappingRunPayload(BaseModel):
    workspace_ids: list[str] = Field(default_factory=list)
    # What to ask about instead of whole books; what was asked before is left
    # out unless ``remap``.
    units: list[SyllabusMaterialUnit] = Field(default_factory=list)
    remap: bool = False
    mode: Literal["coarse", "refined", "both", "stale_only"] = "both"
    chapter_nos_by_workspace: dict[str, list[str]] = Field(default_factory=dict)
    llm_profile_id: str = ""
    route_id: str = ""


class SyllabusRecomputeStalePayload(BaseModel):
    workspace_ids: list[str] = Field(default_factory=list)
    llm_profile_id: str = ""


class SyllabusMappingStatusUpdatePayload(BaseModel):
    status: Literal["suggested", "confirmed", "stale", "rejected"]
    role: Literal["primary", "secondary", "example", "prerequisite"] | None = None


class SyllabusPublishOutlinePayload(BaseModel):
    route_id: str = ""
    workspace_ids: list[str] = Field(default_factory=list)
    include_unconfirmed: bool = True
