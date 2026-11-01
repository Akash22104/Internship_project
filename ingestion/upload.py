"""Safely extract and index one approved knowledge-base document."""

import hashlib
from pathlib import Path

from langchain_chroma import Chroma
from langchain_core.documents import Document

from config import CHROMA_DIR, MAX_EXTRACTED_TEXT_CHARS, MAX_UPLOAD_BYTES, get_embeddings
from ingestion import kb_version
from ingestion.chunking import chunk_documents, load_parents, save_parents

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".txt"}


def validate_upload(upload, suffix: str) -> None:
    """Reject oversized files and obvious content-type mismatches before saving them.

    File extensions and browser-provided MIME types are not trustworthy. This light-weight
    signature check is intentionally not an antivirus substitute, but prevents accidentally
    feeding binary data to the text extractors.
    """
    if upload.size > MAX_UPLOAD_BYTES:
        raise ValueError(f"File is too large. The maximum upload size is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")

    header = upload.read(4096)
    upload.seek(0)
    if not header:
        raise ValueError("The uploaded file is empty.")
    if suffix == ".pdf" and not header.startswith(b"%PDF-"):
        raise ValueError("The file does not appear to be a valid PDF.")
    if suffix == ".docx" and not header.startswith(b"PK\\x03\\x04"):
        raise ValueError("The file does not appear to be a valid DOCX file.")
    if suffix in {".md", ".txt"} and b"\x00" in header:
        raise ValueError("Text uploads must not contain binary data.")


def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".md", ".txt"}:
        return path.read_text(encoding="utf-8", errors="ignore")
    if suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)
    if suffix == ".docx":
        import docx2txt

        return docx2txt.process(str(path)) or ""
    raise ValueError(f"Unsupported file type: {suffix}")


def index_file(domain: str, path: Path, source_name: str | None = None) -> int:
    """Replace a document's chunks in one domain and return the number added.

    New vectors are written before stale ones are removed. An interrupted re-upload can
    temporarily leave duplicate candidates, but it cannot erase the previous searchable
    document before the replacement has been stored.
    """
    try:
        text = extract_text(path).strip()
    except Exception as exc:
        raise ValueError("The file could not be read as the selected document type.") from exc
    if not text:
        raise ValueError("No text could be extracted from the file.")
    if len(text) > MAX_EXTRACTED_TEXT_CHARS:
        raise ValueError("The extracted text is too large to index safely.")

    source = source_name or path.name
    doc = Document(page_content=text, metadata={"source": source, "domain": domain})
    parents, children = chunk_documents([doc])

    vectordb = Chroma(
        collection_name=domain,
        embedding_function=get_embeddings(),
        persist_directory=str(CHROMA_DIR / domain),
    )
    old_ids = vectordb.get(where={"source": source}).get("ids") or []
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    new_ids = [f"{source}:{digest}:{index}" for index in range(len(children))]
    vectordb.add_documents(children, ids=new_ids)

    # Keep the parent store aligned with the newest version of this source.
    current_parents = {key: value for key, value in load_parents(domain).items() if value["source"] != source}
    current_parents.update(parents)
    save_parents(domain, current_parents)

    stale_ids = list(set(old_ids) - set(new_ids))
    if stale_ids:
        vectordb.delete(ids=stale_ids)
    kb_version.bump(domain)  # tell every other process to reload this domain's indexes
    return len(children)
