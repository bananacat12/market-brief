"""Build and validate static legal search index (site/legal-index.json).

Offline tool only — never called from the 10-minute RSS GitHub Actions cron.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = ROOT / "legal-sources.json"
DEFAULT_OUTPUT = ROOT / "site" / "legal-index.json"
ICT = timezone(timedelta(hours=7))

ALLOWED_VALIDITY_STATUSES = {
    "verified_in_range",
    "unverified",
    "conflict",
    "not_yet_effective",
    "expired",
}


def parse_iso_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or invalid ISO date for {field}")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as error:
        raise ValueError(f"Invalid ISO date '{value}' for {field}") from error


def validate_https_url(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing URL for {field}")
    parsed = urlsplit(value.strip())
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"URL for {field} must use https:// with a host: {value!r}")
    return value.strip()


def build_index(manifest: dict, *, strict_published: bool = True) -> dict:
    reviewed_at = parse_iso_date(manifest.get("reviewed_at"), "reviewed_at").isoformat()
    vrange = manifest.get("verified_date_range") or {}
    range_from = parse_iso_date(vrange.get("from"), "verified_date_range.from")
    range_to_excl = parse_iso_date(
        vrange.get("to_exclusive"), "verified_date_range.to_exclusive"
    )
    if range_to_excl <= range_from:
        raise ValueError("verified_date_range.to_exclusive must be after from")

    documents = manifest.get("documents") or []
    references = manifest.get("references") or []
    clauses = manifest.get("clauses") or []
    if not documents:
        raise ValueError("Manifest must contain at least one active document")

    doc_map: dict[str, dict] = {}
    for idx, doc in enumerate(documents):
        doc_id = (doc.get("doc_id") or "").strip()
        if not doc_id or doc_id in doc_map:
            raise ValueError(f"Duplicate or missing doc_id at documents[{idx}]: {doc_id!r}")
        eff_from = parse_iso_date(doc.get("effective_from"), f"documents[{idx}].effective_from")
        eff_to_raw = doc.get("effective_to_exclusive")
        eff_to = None
        if eff_to_raw is not None:
            eff_to = parse_iso_date(eff_to_raw, f"documents[{idx}].effective_to_exclusive")
            if eff_to <= eff_from:
                raise ValueError(f"documents[{idx}].effective_to_exclusive must be after effective_from")
        validate_https_url(doc.get("text_source_url"), f"documents[{idx}].text_source_url")
        validate_https_url(doc.get("validity_basis_url"), f"documents[{idx}].validity_basis_url")
        doc_map[doc_id] = {
            "doc_id": doc_id,
            "law_no": doc["law_no"],
            "title": doc["title"],
            "issued_date": parse_iso_date(doc["issued_date"], f"documents[{idx}].issued_date").isoformat(),
            "effective_from": eff_from.isoformat(),
            "effective_to_exclusive": eff_to.isoformat() if eff_to else None,
            "document_status": doc.get("document_status", "unverified"),
            "amended_by": list(doc.get("amended_by") or []),
            "text_source_url": doc["text_source_url"].strip(),
            "text_source_label": doc.get("text_source_label", doc["law_no"]),
            "validity_basis_url": doc["validity_basis_url"].strip(),
            "validity_basis_label": doc.get("validity_basis_label", doc["law_no"]),
            "notes": doc.get("notes", ""),
        }

    ref_ids = set()
    ref_out = []
    for idx, ref in enumerate(references):
        ref_id = (ref.get("ref_id") or "").strip()
        if not ref_id or ref_id in ref_ids or ref_id in doc_map:
            raise ValueError(f"Invalid or colliding ref_id at references[{idx}]: {ref_id!r}")
        ref_ids.add(ref_id)
        url = validate_https_url(ref.get("url"), f"references[{idx}].url")
        ref_out.append({
            "ref_id": ref_id,
            "law_no": ref["law_no"],
            "title": ref["title"],
            "issued_date": parse_iso_date(ref["issued_date"], f"references[{idx}].issued_date").isoformat(),
            "announced_effective_date": (
                parse_iso_date(ref["announced_effective_date"], f"references[{idx}].announced_effective_date").isoformat()
                if ref.get("announced_effective_date")
                else None
            ),
            "role": ref.get("role", "reference"),
            "url": url,
            "label": ref.get("label", ref["law_no"]),
            "notes": ref.get("notes", ""),
        })

    seen_chunks = set()
    chunks_out = []
    for idx, clause in enumerate(clauses):
        chunk_id = (clause.get("chunk_id") or "").strip()
        if not chunk_id or chunk_id in seen_chunks:
            raise ValueError(f"Duplicate or missing chunk_id at clauses[{idx}]: {chunk_id!r}")
        seen_chunks.add(chunk_id)

        doc_id = (clause.get("doc_id") or "").strip()
        if doc_id not in doc_map:
            raise ValueError(
                f"clauses[{idx}] references unknown or reference-only doc_id {doc_id!r}"
            )

        status = clause.get("validity_status", "unverified")
        if status not in ALLOWED_VALIDITY_STATUSES:
            raise ValueError(f"Invalid validity_status at clauses[{idx}]: {status!r}")

        text_url = validate_https_url(clause.get("text_source_url"), f"clauses[{idx}].text_source_url")
        basis_url = validate_https_url(clause.get("validity_basis_url"), f"clauses[{idx}].validity_basis_url")

        eff_from = parse_iso_date(clause.get("effective_from"), f"clauses[{idx}].effective_from")
        eff_to_raw = clause.get("effective_to_exclusive")
        eff_to = None
        if eff_to_raw is not None:
            eff_to = parse_iso_date(eff_to_raw, f"clauses[{idx}].effective_to_exclusive")
            if eff_to <= eff_from:
                raise ValueError(f"clauses[{idx}].effective_to_exclusive must be after effective_from")

        verbatim = (clause.get("verbatim_text") or "").strip()
        if not verbatim:
            raise ValueError(f"Missing verbatim_text at clauses[{idx}]")

        chunk_reviewed = parse_iso_date(clause.get("reviewed_at") or reviewed_at, f"clauses[{idx}].reviewed_at")

        # Per Codex review: never publish clauses without verified wording/source.
        if strict_published and status == "unverified":
            raise ValueError(
                f"Refusing to publish unverified clause {chunk_id!r} in strict mode"
            )

        chunks_out.append({
            "chunk_id": chunk_id,
            "doc_id": doc_id,
            "chapter": clause.get("chapter"),
            "article": str(clause["article"]).strip(),
            "clause": str(clause["clause"]).strip() if clause.get("clause") is not None else None,
            "point": str(clause["point"]).strip() if clause.get("point") is not None else None,
            "heading": (clause.get("heading") or "").strip(),
            "text": verbatim,
            "effective_from": eff_from.isoformat(),
            "effective_to_exclusive": eff_to.isoformat() if eff_to else None,
            "validity_status": status,
            "text_source_url": text_url,
            "text_source_label": (clause.get("text_source_label") or "").strip(),
            "validity_basis_url": basis_url,
            "validity_basis_label": (clause.get("validity_basis_label") or "").strip(),
            "anchor_type": clause.get("anchor_type", "document"),
            "reviewed_at": chunk_reviewed.isoformat(),
            "transition_notes": (clause.get("transition_notes") or "").strip(),
            "verification_note": (clause.get("verification_note") or "").strip(),
        })

    generated_at = datetime.now(ICT).replace(microsecond=0).isoformat()
    return {
        "schema_version": 1,
        "scope": manifest.get("scope", "vn_securities_law"),
        "generated_at": generated_at,
        "reviewed_at": reviewed_at,
        "verified_date_range": {
            "from": range_from.isoformat(),
            "to_exclusive": range_to_excl.isoformat(),
            "note": vrange.get("note", ""),
        },
        "documents": list(doc_map.values()),
        "references": ref_out,
        "chunks": chunks_out,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build static legal search index.")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--check", action="store_true", help="Validate without writing output.")
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
    index = build_index(manifest, strict_published=True)

    if args.check:
        print(
            f"OK: {len(index['documents'])} documents, "
            f"{len(index['references'])} references, "
            f"{len(index['chunks'])} verified chunks."
        )
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"Wrote {args.output} ({len(index['documents'])} documents, "
        f"{len(index['references'])} references, "
        f"{len(index['chunks'])} verified chunks)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
