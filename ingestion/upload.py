"""Live document ingestion: extract text from an uploaded file and index it into a domain's
Chroma collection so the agents can use it immediately — no full rebuild required.
"""

from pathlib import Path

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config import CHROMA_DIR, CHUNK_OVERLAP, CHUNK_SIZE, get_embeddings

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".txt"}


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


def index_file(domain: str, path: Path) -> int:
    """Chunk + embed one file into the domain's Chroma collection. Returns chunks added."""
    text = extract_text(path).strip()
    if not text:
        raise ValueError("No text could be extracted from the file.")

    doc = Document(page_content=text, metadata={"source": path.name, "domain": domain})
    splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
    chunks = splitter.split_documents([doc])

    vectordb = Chroma(
        collection_name=domain,
        embedding_function=get_embeddings(),
        persist_directory=str(CHROMA_DIR / domain),
    )
    vectordb.add_documents(chunks)
    return len(chunks)
