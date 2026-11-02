"""Short per-domain summaries of the knowledge base, used to describe agents to the router."""

import re

from ingestion import kb_version
from ingestion.chunking import load_parents

_HEADING_RE = re.compile(r"^#{2,3}\s+(.+?)\s*$", re.MULTILINE)
MAX_HEADINGS_PER_DOCUMENT = 8
MAX_HEADING_CHARS = 60
_cache: dict[str, tuple[str, str]] = {}


def domain_topics(domain: str) -> str:
    """Document titles and section headings in a domain's knowledge base.

    Rebuilt whenever the domain's kb_version stamp changes, so uploads become routable.
    """
    version = kb_version.read(domain)
    cached = _cache.get(domain)
    if cached and cached[0] == version:
        return cached[1]

    headings_by_source: dict[str, list[str]] = {}
    for parent in load_parents(domain).values():
        headings = headings_by_source.setdefault(parent["source"], [])
        for heading in _HEADING_RE.findall(parent["text"]):
            heading = heading[:MAX_HEADING_CHARS]
            if heading not in headings:
                headings.append(heading)

    documents = []
    for source, headings in headings_by_source.items():
        title = source.rsplit(".", 1)[0].replace("_", " ")
        shown = headings[:MAX_HEADINGS_PER_DOCUMENT]
        documents.append(f"{title} ({'; '.join(shown)})" if shown else title)
    topics = " | ".join(documents)
    _cache[domain] = (version, topics)
    return topics
