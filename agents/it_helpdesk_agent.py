from agents.rag_base import make_rag_agent

answer = make_rag_agent(
    domain="it_helpdesk",
    description="IT helpdesk: password/account issues, VPN and device security, hardware, software installation, and common ticket resolutions",
)
