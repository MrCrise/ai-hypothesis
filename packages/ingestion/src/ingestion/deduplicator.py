from common.schemas.paper import AccessStatus, PaperMetadata


def _merge_paper(existing: PaperMetadata, candidate: PaperMetadata) -> PaperMetadata:
    prefer_candidate = (
        candidate.access_status == AccessStatus.FULL_TEXT
        and existing.access_status != AccessStatus.FULL_TEXT
    )
    primary, secondary = (candidate, existing) if prefer_candidate else (existing, candidate)
    return primary.model_copy(
        update={
            "doi": primary.doi or secondary.doi,
            "abstract": primary.abstract or secondary.abstract,
            "pdf_url": primary.pdf_url or secondary.pdf_url,
            "authors": primary.authors or secondary.authors,
            "year": primary.year or secondary.year,
        }
    )


def deduplicate_papers(papers: list[PaperMetadata]) -> list[PaperMetadata]:
    """Удаляет дубликаты по DOI или нормализованному заголовку с приоритетом FULL_TEXT."""
    by_doi: dict[str, int] = {}
    by_title: dict[str, int] = {}
    unique: list[PaperMetadata] = []

    for paper in papers:
        norm_doi = paper.doi.strip().lower() if paper.doi else None
        norm_title = "".join(c.lower() for c in paper.title if c.isalnum())

        match_idx = by_doi.get(norm_doi) if norm_doi else None
        if match_idx is None and norm_title:
            match_idx = by_title.get(norm_title)

        if match_idx is not None:
            merged = _merge_paper(unique[match_idx], paper)
            unique[match_idx] = merged
            if merged.doi:
                by_doi.setdefault(merged.doi.strip().lower(), match_idx)
            continue

        idx = len(unique)
        unique.append(paper)
        if norm_doi:
            by_doi[norm_doi] = idx
        if norm_title:
            by_title[norm_title] = idx

    return unique
