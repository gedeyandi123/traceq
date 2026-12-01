"""URS to requirements with values: the LLM reads and cites, code decides what is kept.

1. Segmentation: one call per page of the current URS revision lists its requirements. A
   requirement whose number the page does not print (a URS in prose or unnumbered tables)
   gets a system id from its document, page and place on the page (``system_id``).
2. Extraction: one call per requirement reads its required value with a quote.
3. Citation check: a requirement or value whose quote is not on the cited page, or does not
   state the value, is dropped and listed in ``dropped`` for the run metadata.
4. Evidence and Coverage (``traceability.evidence``): facts from the vendor documents, the
   Vendor Assessment (``traceability.assessment``), the links the LLM proposes, and the
   decision table.

Only the current URS revision is read, so a value a later revision superseded (S8) is never
claimed: a quote of the old value is not on the current page.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from traceq.ai import LLM, Request
from traceq.ai.port import sha256
from traceq.documents import Corpus, CorpusDocument
from traceq.traceability.assessment import Assessment, read_vendor_assessment
from traceq.traceability.citations import Citation, verified
from traceq.traceability.completeness import UrsCompleteness, check
from traceq.traceability.evidence import Dropped, Linked, VendorFacts, link, read_vendor_facts
from traceq.traceability.prompts import EXTRACT, SEGMENT
from traceq.traceability.requirement_text import clean_requirement_text, has_kritis_column
from traceq.traceability.values import Number, OneOf, Present, Range, Text, Value

PIPELINE_VERSION = "0.3.0"
"""Part of every recording key: bump it when a change outside the prompts alters requests."""


@dataclass(frozen=True)
class Requirement:
    id: str
    text: str
    citation: Citation
    """Verified: the requirement as printed in the URS."""
    printed: bool
    """Whether the id is the number the URS prints, not one ``system_id`` made up."""
    shown: str | None = None
    """The text for output (id and Kritis cell dropped); ``text`` stays the LLM input."""


@dataclass(frozen=True)
class ValueClaim:
    value: Value
    citation: Citation
    """Verified: the quote is on the page and states the value."""


@dataclass
class Traceability:
    requirements: list[Requirement] = field(default_factory=list[Requirement])
    values: dict[str, ValueClaim] = field(default_factory=dict[str, ValueClaim])
    dropped: list[Dropped] = field(default_factory=list[Dropped])
    vendor: VendorFacts = field(default_factory=VendorFacts)
    assessment: Assessment | None = None
    """The verified Vendor Assessment; ``None`` when the corpus holds none."""
    linked: dict[str, Linked] = field(default_factory=dict[str, Linked])
    completeness: list[UrsCompleteness] = field(default_factory=list[UrsCompleteness])
    """Per URS read: printed numbers that did not become a requirement, and unquoted text."""


class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Segment(_Answer):
    id: str | None
    text: str
    quote: str


class _Segments(_Answer):
    requirements: list[_Segment]


class _Extracted(_Answer):
    kind: Literal["range", "number", "one_of", "text", "present", "none"]
    min: float | None
    max: float | None
    number: float | None
    unit: str | None
    allowed: list[str]
    text: str | None
    quote: str


def system_id(doc_id: str, page: int, n: int) -> str:
    """The id of the ``n``-th unnumbered requirement the model lists on ``page``: the same
    answer always gives the same id, and a printed id never looks like it."""
    return f"{doc_id}-p{page}-{n:02d}"


def _page_prompt(doc: CorpusDocument, page: int, text: str) -> str:
    return f"Document {doc.doc_id}, revision {doc.rev}, page {page}.\n\n<page>\n{text}\n</page>"


def segment_request(doc: CorpusDocument, page: int, text: str) -> Request:
    """Builds the URS segmentation ``Request`` for one page of ``doc``."""
    return Request(SEGMENT, _page_prompt(doc, page, text), doc.sha256)


def _value(a: _Extracted) -> Value | None:
    """The claimed value, or ``None`` when the answer claims none. Raises ``ValueError``
    when the answer is incomplete for its kind."""
    match a.kind:
        case "none":
            return None
        case "range":
            return Range(min=a.min, max=a.max, unit=a.unit or "")
        case "number":
            if a.number is None:
                raise ValueError("number without a value")
            return Number(value=a.number, unit=a.unit or "")
        case "one_of":
            return OneOf(allowed=tuple(a.allowed))
        case "text":
            if not a.text:
                raise ValueError("text without a value")
            return Text(value=a.text)
        case "present":
            return Present()


def trace(corpus: Corpus, llm: LLM) -> Traceability:
    out = Traceability()
    urs = corpus.current("urs")
    returned: dict[str, list[Requirement]] = {}
    """Per URS, every requirement the model listed, kept or dropped."""
    for doc in urs:
        pages = corpus.pages(doc)
        segment_answers = llm.complete(
            [
                Request(SEGMENT, _page_prompt(doc, n, text), doc.sha256)
                for n, text in enumerate(pages, 1)
            ]
        )
        kritis = has_kritis_column(pages)
        found: list[Requirement] = []
        for n, answer in enumerate(segment_answers, 1):
            try:
                segments = _Segments.model_validate_json(answer.text).requirements
            except ValidationError:
                out.dropped.append(Dropped("requirement", f"{doc.doc_id} p{n}", "bad answer"))
                continue
            unnumbered = 0
            for s in segments:
                rid = (s.id or "").strip()
                printed = bool(rid)
                if not printed:
                    unnumbered += 1
                    rid = system_id(doc.doc_id, n, unnumbered)
                c = Citation(doc.doc_id, doc.rev, n, s.quote)
                shown = clean_requirement_text(s.text, rid if printed else None, kritis)
                r = Requirement(rid, s.text, c, printed=printed, shown=shown)
                returned.setdefault(doc.doc_id, []).append(r)
                if any(k.id == rid for k in [*out.requirements, *found]):
                    out.dropped.append(Dropped("requirement", rid, "duplicate id"))
                elif not verified(c, pages):
                    out.dropped.append(Dropped("requirement", rid, "quote not on page"))
                else:
                    found.append(r)
        out.requirements += found

        extract_answers = llm.complete(
            [
                Request(
                    EXTRACT,
                    json.dumps({"id": r.id, "requirement": r.text}, ensure_ascii=False)
                    + "\n\n"
                    + _page_prompt(doc, r.citation.page, pages[r.citation.page - 1]),
                    doc.sha256,
                )
                for r in found
            ]
        )
        for r, answer in zip(found, extract_answers, strict=True):
            try:
                a = _Extracted.model_validate_json(answer.text)
                value = _value(a)
            except (ValidationError, ValueError):
                out.dropped.append(Dropped("value", r.id, "bad answer"))
                continue
            if value is None:
                continue
            c = Citation(doc.doc_id, doc.rev, r.citation.page, a.quote)
            if verified(c, pages, value):
                out.values[r.id] = ValueClaim(value, c)
            else:
                out.dropped.append(Dropped("value", r.id, "quote not on page or value not in it"))

    out.completeness = [
        _completeness(corpus, doc, out, returned.get(doc.doc_id, [])) for doc in urs
    ]
    out.vendor = read_vendor_facts(corpus, llm, out.dropped)
    out.assessment = read_vendor_assessment(corpus, llm, out.dropped)
    requirements = [(r.id, r.text, _claimed(out, r.id)) for r in out.requirements]
    if requirements:
        key = sha256(",".join(sorted(d.sha256 for d in urs)))
        out.linked = link(requirements, out.vendor, key, llm, out.dropped, out.assessment)
    return out


def _completeness(
    corpus: Corpus, doc: CorpusDocument, t: Traceability, returned: list[Requirement]
) -> UrsCompleteness:
    """The shape of a number is learned from the ids the model returned as printed, also
    those the citation check dropped; a made-up id never teaches it."""
    kept = [r for r in t.requirements if r.citation.doc == doc.doc_id]
    quotes = [r.citation for r in kept] + [
        v.citation for r in kept if (v := t.values.get(r.id)) is not None
    ]
    return check(
        doc.doc_id,
        doc.rev,
        corpus.pages(doc),
        printed=[r.id for r in returned if r.printed],
        kept=[r.id for r in t.requirements],
        quotes=quotes,
    )


def _claimed(t: Traceability, rid: str) -> Value | None:
    claim = t.values.get(rid)
    return None if claim is None else claim.value
