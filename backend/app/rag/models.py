import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.integrations.sourcing import is_valid_url

DocumentType = Literal["statute", "rules", "regulation", "guideline", "notification", "judgment", "portal_guidance", "other"]
Authority = Literal["official", "secondary"]


class DocumentMeta(BaseModel):
    """Provenance for one source document. All of it is supplied by the operator, none of it is generated."""

    doc_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{1,79}$")
    title: str = Field(min_length=3, max_length=300)
    instrument: str = Field(min_length=3, max_length=300)   # e.g. the Act or Rules name, as printed in the document
    source_url: str
    document_type: DocumentType
    jurisdiction: str = Field(min_length=2, max_length=40)  # e.g. "IN" for national; a state code or name otherwise
    authority: Authority                                    # official = the issuing body's own publication
    publication_date: date | None = None
    last_verified_date: date                                # when a person last compared the file with the source
    verified_by: str = Field(min_length=2, max_length=120)
    categories: list[str] = Field(default_factory=lambda: ["all"])  # complaint categories this applies to
    ecommerce_only: bool = False

    @field_validator("source_url")
    @classmethod
    def _url(cls, v: str) -> str:
        if not is_valid_url(v):
            raise ValueError("source_url must be an absolute http(s) URL")
        return v

    @field_validator("categories")
    @classmethod
    def _cats(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("categories must not be empty (use ['all'])")
        return v


class Chunk(BaseModel):
    chunk_id: str
    doc_id: str
    ordinal: int
    text: str
    page: int | None = None          # 1-based page of the chunk's first character, when the source has pages
    section_ref: str | None = None   # e.g. "Section 2(47)": taken from a heading found in the text, never invented

    def payload(self, meta: DocumentMeta) -> dict:
        return {
            "chunk_id": self.chunk_id, "doc_id": self.doc_id, "ordinal": self.ordinal, "text": self.text,
            "page": self.page, "section_ref": self.section_ref,
            "title": meta.title, "instrument": meta.instrument, "source_url": meta.source_url,
            "document_type": meta.document_type, "jurisdiction": meta.jurisdiction, "authority": meta.authority,
            "publication_date": meta.publication_date.isoformat() if meta.publication_date else None,
            "last_verified_date": meta.last_verified_date.isoformat(), "verified_by": meta.verified_by,
            "categories": meta.categories, "ecommerce_only": meta.ecommerce_only,
        }


class Passage(BaseModel):
    """A retrieved chunk with everything needed to cite it."""

    chunk_id: str
    score: float
    text: str
    title: str
    instrument: str
    source_url: str
    document_type: str
    jurisdiction: str
    authority: str
    section_ref: str | None
    page: int | None
    publication_date: date | None
    last_verified_date: date
    categories: list[str]
    ecommerce_only: bool

    @property
    def citation(self) -> str:
        parts = [self.instrument]
        if self.section_ref:
            parts.append(self.section_ref)
        if self.page is not None:
            parts.append(f"p. {self.page}")
        return ", ".join(parts)


_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(text: str) -> str:
    return _SLUG.sub("-", text.lower()).strip("-")
