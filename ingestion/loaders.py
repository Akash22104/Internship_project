"""Per-domain document loaders.

Each function returns a list of langchain `Document` objects for one domain, sourced from local
mock data. To integrate a real system (SharePoint, Confluence, Jira, GitHub, Slack...), replace the
body of the relevant `load_<domain>()` function with an API-backed loader — the rest of the
pipeline (chunking, embedding, agents) doesn't need to change since it only depends on the
`Document` interface (`.page_content`, `.metadata["source"]`).
"""

from pathlib import Path

from langchain_core.documents import Document

from config import DATA_DIR


def _load_markdown_dir(domain: str) -> list[Document]:
    """Load the domain's bundled markdown plus every staff upload in `<domain>/uploads/`.

    Rebuilds drop and recreate the whole collection, so uploads must be read here too or a
    rebuild would silently remove them from search.
    """
    from ingestion.upload import SUPPORTED_EXTENSIONS, extract_text

    domain_dir = DATA_DIR / domain
    docs = []
    for path in sorted(domain_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        docs.append(Document(page_content=text, metadata={"source": path.name, "domain": domain}))
    for path in sorted((domain_dir / "uploads").glob("*")):
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS or path.name.startswith("."):
            continue
        text = extract_text(path).strip()
        if text:
            docs.append(Document(page_content=text, metadata={"source": path.name, "domain": domain}))
    return docs


def load_hr_policy() -> list[Document]:
    return _load_markdown_dir("hr_policy")


def load_it_helpdesk() -> list[Document]:
    return _load_markdown_dir("it_helpdesk")


def load_tech_docs() -> list[Document]:
    return _load_markdown_dir("tech_docs")


def load_project_knowledge() -> list[Document]:
    return _load_markdown_dir("project_knowledge")


DOMAIN_LOADERS = {
    "hr_policy": load_hr_policy,
    "it_helpdesk": load_it_helpdesk,
    "tech_docs": load_tech_docs,
    "project_knowledge": load_project_knowledge,
}
