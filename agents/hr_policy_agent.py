from agents.rag_base import make_rag_agent

answer = make_rag_agent(
    domain="hr_policy",
    description="HR, leave, payroll, travel, reimbursement, conduct, and performance policy",
)
