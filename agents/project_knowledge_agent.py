from agents.rag_base import make_rag_agent

answer = make_rag_agent(
    domain="project_knowledge",
    description="project knowledge: meeting notes, design docs, action items, and known bugs/fixes",
)
