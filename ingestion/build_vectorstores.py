"""Build (or rebuild) the Chroma vector store for every vector-backed domain.

Run with: `python -m ingestion.build_vectorstores`
"""

from langchain_chroma import Chroma

from config import CHROMA_DIR, VECTOR_DOMAINS, get_embeddings
from ingestion import kb_version
from ingestion.chunking import chunk_documents, save_parents
from ingestion.loaders import DOMAIN_LOADERS


def build_domain_store(domain: str, embeddings) -> None:
    docs = DOMAIN_LOADERS[domain]()
    parents, children = chunk_documents(docs)

    persist_dir = str(CHROMA_DIR / domain)

    # Chroma.from_documents() appends to an existing collection rather than replacing it, so drop
    # any prior collection first to keep rebuilds idempotent (no duplicate chunks on re-run).
    existing = Chroma(collection_name=domain, embedding_function=embeddings, persist_directory=persist_dir)
    existing.delete_collection()

    Chroma.from_documents(
        documents=children,
        embedding=embeddings,
        persist_directory=persist_dir,
        collection_name=domain,
    )
    save_parents(domain, parents)
    kb_version.bump(domain)
    print(f"[{domain}] indexed {len(docs)} docs -> {len(parents)} parents / {len(children)} children -> {persist_dir}")


def main() -> None:
    embeddings = get_embeddings()
    for domain in VECTOR_DOMAINS:
        build_domain_store(domain, embeddings)


if __name__ == "__main__":
    main()
