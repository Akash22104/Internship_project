from agents.rag_base import make_rag_agent

answer = make_rag_agent(
    domain="tech_docs",
    description="technical documentation: API docs, coding standards, architecture, and deployment/CI-CD procedures",
)
