"""Two-level (parent/child) chunking shared by the bulk builder and live uploads.

- Parents: large chunks split at natural boundaries (markdown headers, paragraphs,
  sentences). These are what the LLM ultimately reads, so they stay coherent.
- Children: small overlapping chunks of each parent. These are what gets embedded and
  keyword-indexed — small chunks give sharper vector/BM25 matches. Each child records
  its parent_id and its (start, end) character offsets inside the parent so retrieval
  can expand a hit into a sentence window or the whole parent.
"""

import json
from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config import (
    CHILD_CHUNK_OVERLAP,
    CHILD_CHUNK_SIZE,
    CHROMA_DIR,
    NATURAL_SEPARATORS,
    PARENT_CHUNK_SIZE,
)

_parent_splitter = RecursiveCharacterTextSplitter(
    chunk_size=PARENT_CHUNK_SIZE,
    chunk_overlap=0,  # parents partition the doc; overlap lives at the child level
    separators=NATURAL_SEPARATORS,
)

_child_splitter = RecursiveCharacterTextSplitter(
    chunk_size=CHILD_CHUNK_SIZE,
    chunk_overlap=CHILD_CHUNK_OVERLAP,
    separators=NATURAL_SEPARATORS,
)


def chunk_documents(docs: list[Document]) -> tuple[dict, list[Document]]:
    """Split docs into (parents, children).

    Returns:
        parents:  {parent_id: {"text": str, "source": str}}
        children: Documents with metadata {source, domain, parent_id, start, end}
    """
    parents: dict[str, dict] = {}
    children: list[Document] = []

    for doc in docs:
        source = doc.metadata.get("source", "unknown")
        domain = doc.metadata.get("domain", "")

        for p_idx, parent_text in enumerate(_parent_splitter.split_text(doc.page_content)):
            parent_id = f"{source}::p{p_idx}"
            parents[parent_id] = {"text": parent_text, "source": source}

            search_from = 0
            for child_text in _child_splitter.split_text(parent_text):
                # locate the child inside its parent so retrieval can slice windows
                start = parent_text.find(child_text, search_from)
                if start == -1:
                    start = parent_text.find(child_text)
                if start == -1:
                    start = 0
                end = start + len(child_text)
                search_from = start + 1  # children overlap, so advance minimally

                children.append(
                    Document(
                        page_content=child_text,
                        metadata={
                            "source": source,
                            "domain": domain,
                            "parent_id": parent_id,
                            "start": start,
                            "end": end,
                        },
                    )
                )

    return parents, children


def parents_path(domain: str) -> Path:
    return CHROMA_DIR / domain / "parents.json"


def load_parents(domain: str) -> dict:
    path = parents_path(domain)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_parents(domain: str, parents: dict, merge: bool = False) -> None:
    path = parents_path(domain)
    path.parent.mkdir(parents=True, exist_ok=True)
    if merge:
        existing = load_parents(domain)
        existing.update(parents)
        parents = existing
    path.write_text(json.dumps(parents, ensure_ascii=False), encoding="utf-8")
