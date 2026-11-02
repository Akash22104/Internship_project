"""Labelled evaluation questions shared by tests.evaluation and tests.ablation.

Each case has:
- `q`         the employee question (asked after `history`, when given).
- `category`  what the case stresses: factual, paraphrase, keyword, follow_up, multi_domain,
              people_asset, general, ticket, or unanswerable.
- `routes`    agent sets that count as correct routing (order-insensitive).
- `sources`   source files the expected specialist must retrieve. Every entry is required; an
              entry may be a list of acceptable alternatives.
- `facts`     key facts the final answer must contain, matched after `normalize()` in
              tests.evaluation. Every entry is required; "a|b" accepts either spelling.
- `answerable` False when no company document answers the question; the assistant should say so
              (or label general information) instead of inventing a company policy.
- `domain`    for unanswerable cases, the vector store the retrieval ablation searches.
- `history`   prior turns for follow-up questions.
"""

LEAVE = "leave_policy.md"
PAYROLL = "payroll_policy.md"
TRAVEL = "travel_and_reimbursement_policy.md"
SECURITY = "security_and_compliance_policy.md"
PROBATION = "probation_and_performance_review_policy.md"
LEARNING = "learning_and_development_policy.md"
CONDUCT = "code_of_conduct_policy.docx"
REMOTE = "remote_work_policy.docx"
PASSWORDS = "password_and_account_faqs.md"
RESOLUTIONS = "common_ticket_resolutions.md"
SOFTWARE = "software_installation_guide.md"
HARDWARE = "hardware_and_byod_policy.md"
API = "api_documentation.md"
CODING = "coding_standards.md"
DEPLOY = "deployment_and_cicd.md"
INCIDENT = "incident_response_and_oncall_runbook.md"
SPRINT12 = "sprint_12_meeting_notes.md"
SPRINT13 = "sprint_13_meeting_notes.md"
BUGS = "known_bugs_and_fixes.md"
DESIGN = "design_doc_auth_rate_limiting.md"


def _case(q, category, routes, sources=(), facts=(), answerable=True, domain=None, history=None):
    return {
        "q": q,
        "category": category,
        "routes": routes,
        "sources": list(sources),
        "facts": list(facts),
        "answerable": answerable,
        "domain": domain,
        "history": history or [],
    }


HR = [["hr_policy"]]
IT = [["it_helpdesk"]]
TECH = [["tech_docs"]]
PROJECT = [["project_knowledge"]]
PEOPLE = [["people_asset"]]

GOLDEN_SET = [
    # --- HR: leave, payroll, travel, security ---------------------------------------------------
    _case("How many casual leaves do I get per year?", "factual", HR, [LEAVE], ["12"]),
    _case("How many sick leaves do I get, and can unused ones carry forward?", "factual", HR, [LEAVE], ["10", "15"]),
    _case("How many earned leave days do I get per year?", "factual", HR, [LEAVE], ["18"]),
    _case("What is the maternity leave policy?", "factual", HR, [LEAVE], ["26 week"]),
    _case("How many days of paternity leave do I get?", "factual", HR, [LEAVE], ["10 working day|10 day"]),
    _case("How many public holidays does the company observe?", "factual", HR, [LEAVE], ["12"]),
    _case("When is salary credited each month?", "factual", HR, [PAYROLL], ["last working day"]),
    _case("What is the deadline for submitting investment declarations?", "factual", HR, [PAYROLL],
          ["april 15|15 april|15th april|april 15th"]),
    _case("How long does full and final settlement take after I leave?", "factual", HR, [PAYROLL], ["45 day"]),
    _case("How do I claim travel reimbursement for a client visit?", "factual", HR, [TRAVEL],
          ["expense portal", "15 day"]),
    _case("What's the hotel limit for domestic travel in a metro city?", "factual", HR, [TRAVEL], ["6000"]),
    _case("What is the per diem for domestic travel?", "factual", HR, [TRAVEL], ["1500"]),
    _case("Is alcohol reimbursable on business trips?", "factual", HR, [TRAVEL], ["client dinner"]),
    _case("What are the password length and rotation rules?", "factual", [["hr_policy"], ["it_helpdesk"]],
          [SECURITY], ["12 character", "180 day"]),
    _case("After how long does a VPN session auto-disconnect?", "factual", [["hr_policy"], ["it_helpdesk"]],
          [SECURITY], ["8 hour"]),
    _case("Where can confidential data like source code be stored?", "factual", [["hr_policy"], ["it_helpdesk"]],
          [SECURITY], ["sharepoint"]),
    # --- HR: probation, performance, learning -------------------------------------------------
    _case("What is the notice period during probation?", "factual", HR, [PROBATION], ["15 day"]),
    _case("How long is the probation period for new employees?", "factual", HR, [PROBATION], ["6 month"]),
    _case("What's the notice period for a people manager after confirmation?", "factual", HR, [PROBATION], ["90 day"]),
    _case("When does the annual performance review happen?", "factual", HR, [PROBATION], ["january"]),
    _case("Am I eligible for promotion after 10 months in my current role?", "factual", HR, [PROBATION], ["12 month"]),
    _case("How long does a performance improvement plan last?", "factual", HR, [PROBATION], ["60 day"]),
    _case("How much is my yearly learning budget?", "factual", HR, [LEARNING], ["40000"]),
    _case("Will the company pay for a certification retake if I fail the exam?", "factual", HR, [LEARNING],
          ["retake"]),
    _case("How many days of study leave do I get for a certification exam?", "factual", HR, [LEARNING], ["2 day"]),
    # --- HR: code of conduct, remote work (uploaded .docx) ------------------------------------
    _case("Can I accept a gift from a vendor?", "factual", HR, [CONDUCT], ["2000"]),
    _case("How long do I have to file a sexual harassment complaint?", "factual", HR, [CONDUCT], ["3 month"]),
    _case("How long does the Internal Committee take to complete an inquiry?", "factual", HR, [CONDUCT], ["90 day"]),
    _case("Within how many days must I disclose a conflict of interest?", "factual", HR, [CONDUCT], ["7 day"]),
    _case("Can I appeal the outcome of a misconduct investigation?", "factual", HR, [CONDUCT], ["chro", "15 day"]),
    _case("What is the standard hybrid work schedule?", "factual", HR, [REMOTE], ["3 day", "tuesday"]),
    _case("What are the core collaboration hours?", "factual", HR, [REMOTE],
          ["11:00|11 am|11am|11.00", "16:00|4 pm|4pm|16.00"]),
    _case("How many ad-hoc remote days can I take per month?", "factual", HR, [REMOTE], ["3"]),
    _case("Is there a home office setup allowance?", "factual", HR, [REMOTE], ["15000"]),
    # --- IT helpdesk ---------------------------------------------------------------------------
    _case("How do I reset my VPN password?", "factual", IT, [PASSWORDS], ["sso"]),
    _case("What happens after 5 failed login attempts?", "factual", IT, [PASSWORDS], ["30 minute"]),
    _case("How long is the password reset link valid?", "factual", IT, [PASSWORDS], ["30 minute"]),
    _case("How long does it take to get approved for production system access?", "factual", IT, [PASSWORDS],
          ["2 3 business day|2 to 3 business day|two to three business day"]),
    _case("My laptop won't connect to the office Wi-Fi after a password change, what should I try?", "factual", IT,
          [RESOLUTIONS], ["forget"]),
    _case("How do I request a software install on my machine?", "factual", IT, [SOFTWARE],
          ["software center|self service|software request"]),
    _case("Do I need approval to install a JetBrains IDE?", "factual", IT, [SOFTWARE], ["manager approval"]),
    _case("How much free disk space do I need if a software installer hangs?", "factual", IT, [SOFTWARE],
          ["10gb|10 gb"]),
    _case("Print jobs are stuck in the queue, how do I fix it?", "factual", IT, [RESOLUTIONS], ["spooler"]),
    _case("How often are company laptops refreshed?", "factual", IT, [HARDWARE], ["3 year"]),
    _case("My laptop was stolen, what do I do?", "factual", IT, [HARDWARE], ["4 hour", "48 hour"]),
    _case("Can I use my personal phone for Slack and email?", "factual", IT, [HARDWARE],
          ["mdm|company portal|device management"]),
    _case("What is the monthly mobile allowance for using my own phone for work?", "factual", IT, [HARDWARE],
          ["1000"]),
    _case("What happens if I don't return my laptop when I leave the company?", "factual", IT, [HARDWARE], ["7 day"]),
    # --- Tech docs ------------------------------------------------------------------------------
    _case("Where are the API authentication docs?", "factual", TECH, [API], ["/login|auth/v1"]),
    _case("What are our Python coding standards?", "factual", TECH, [CODING], ["pep 8|pep8"]),
    _case("How does our CI/CD deployment pipeline work?", "factual", TECH, [DEPLOY], ["staging"]),
    _case("What's the rate limit on the /login API endpoint?", "factual", TECH, [API], ["100"]),
    _case("How does a canary deploy work for us?", "factual", TECH, [DEPLOY], ["10%|10 percent", "15 minute"]),
    _case("How do I roll back a production deploy?", "factual", TECH, [DEPLOY], ["rollback", "2 minute"]),
    _case("What branch naming convention should I use?", "factual", TECH, [CODING], ["feature/"]),
    _case("How do I declare an incident?", "factual", TECH, [INCIDENT], ["/incident declare"]),
    _case("How much is the on-call allowance?", "factual", TECH, [INCIDENT], ["5000"]),
    _case("How soon is a postmortem draft due after an incident?", "factual", TECH, [INCIDENT], ["3 business day"]),
    # --- Project knowledge ----------------------------------------------------------------------
    _case("What were the action items from the last sprint review?", "factual", PROJECT, [[SPRINT12, SPRINT13]]),
    _case("What retry strategy was decided for payments in Sprint 12?", "factual", PROJECT, [SPRINT12],
          ["exponential", "5"]),
    _case("Why was the Kafka migration deferred from Sprint 12?", "factual", PROJECT, [SPRINT12], ["cluster upgrade"]),
    _case("When does login rate limiting go to 100% of traffic?", "factual", PROJECT, [SPRINT13],
          ["2026 07 02|july 2|2 july|2nd july|july 2nd"]),
    _case("What rate-limit thresholds were proposed for login attempts?", "factual", PROJECT, [DESIGN],
          ["5 login attempt|5 attempt", "10"]),
    # --- Exact identifiers (BM25 should help) --------------------------------------------------
    _case("What was the root cause of BUG-441?", "keyword", PROJECT, [BUGS], ["idempotency"]),
    _case("What was BUG-512?", "keyword", PROJECT, [BUGS], ["vpn", "keep alive"]),
    _case("Which notification-service version fixed BUG-398?", "keyword", PROJECT, [BUGS], ["1.8.0"]),
    _case("What is the auth.rate_limit_login flag?", "keyword", [["project_knowledge"], ["tech_docs"]],
          [[DESIGN, SPRINT12, SPRINT13]], ["login"]),
    _case("What is notifications.kafka_dual_write used for?", "keyword", PROJECT, [SPRINT13], ["kafka"]),
    _case("What does a 403 account_locked error mean?", "keyword", TECH, [API], ["failed attempt"]),
    _case("What is policy HR-2026-08?", "keyword", HR, [CONDUCT], ["code of conduct"]),
    # --- Paraphrases (little word overlap with the source) -------------------------------------
    _case("My colleague keeps making creepy comments about me, what can I do?", "paraphrase", HR, [CONDUCT],
          ["internal committee|ethics"]),
    _case("Can I work from Bali for a month?", "paraphrase", HR, [REMOTE], ["30 day", "4 week"]),
    _case("Will the company pay for my home wifi?", "paraphrase", HR, [REMOTE], ["1200"]),
    _case("I'm still new and want to quit, how much notice do I give?", "paraphrase", HR, [PROBATION], ["15 day"]),
    _case("Somebody nicked my work laptop on the train, help", "paraphrase", IT, [HARDWARE], ["4 hour"]),
    _case("The app went down for every customer, who takes charge?", "paraphrase", TECH, [INCIDENT],
          ["incident commander"]),
    _case("Can I get money back for an AWS exam?", "paraphrase", HR, [LEARNING], ["learning budget|budget"]),
    # --- Follow-ups (need the conversation history) --------------------------------------------
    _case("Can I carry it forward?", "follow_up", HR, [LEAVE], ["45 day"], history=[{
        "question": "What's the earned leave policy?",
        "answer": "Earned leave accrues at 1.5 days per month (18 days/year) after probation [source: leave_policy.md].",
    }]),
    _case("And what's the notice period during it?", "follow_up", HR, [PROBATION], ["15 day"], history=[{
        "question": "How long is the probation period?",
        "answer": "Probation lasts 6 months from the date of joining [source: probation_and_performance_review_policy.md].",
    }]),
    _case("Which version fixed it?", "follow_up", PROJECT, [BUGS], ["2.3.1"], history=[{
        "question": "Tell me about BUG-441.",
        "answer": "Payment retries could charge customers twice after a gateway timeout [source: known_bugs_and_fixes.md].",
    }]),
    # --- Multi-domain ---------------------------------------------------------------------------
    _case("What's the leave policy and how do I reset my VPN password?", "multi_domain",
          [["hr_policy", "it_helpdesk"]], [LEAVE, PASSWORDS], ["sso"]),
    _case("How much is the learning budget, and who on the team knows Kubernetes?", "multi_domain",
          [["hr_policy", "people_asset"]], [LEARNING], ["40000"]),
    _case("What's the home office allowance and how do I enrol my phone for Slack?", "multi_domain",
          [["hr_policy", "it_helpdesk"]], [REMOTE, HARDWARE], ["15000"]),
    # --- People and assets (structured JSON, no vector retrieval) -----------------------------
    _case("Who knows Kubernetes in our team?", "people_asset", PEOPLE, facts=["rohan", "ananya", "sara"]),
    _case("Do we have a spare laptop available?", "people_asset", PEOPLE, facts=["lap 1150"]),
    _case("Who can help me with React performance issues?", "people_asset", PEOPLE, facts=["vikram"]),
    _case("Who knows Kafka?", "people_asset", PEOPLE, facts=["sara"]),
    _case("Is there an unassigned Figma license?", "people_asset", PEOPLE, facts=["figma 07"]),
    # --- General questions and small talk ------------------------------------------------------
    _case("What is the capital of France?", "general", [["general_assistant"]], facts=["paris"]),
    _case("Explain what Docker is in simple terms.", "general", [["general_assistant"], ["tech_docs"]],
          facts=["container"]),
    _case("hi, how are you today?", "general", [["general_assistant"]]),
    # --- Ticket intent --------------------------------------------------------------------------
    _case("Please raise an IT ticket, my monitor is flickering.", "ticket", [["it_ticket"]]),
    _case("File a support ticket for my broken keyboard.", "ticket", [["it_ticket"]]),
    # --- Not answerable from company documents: must not invent a policy ----------------------
    _case("What known bugs are open on the analytics dashboard?", "unanswerable", PROJECT,
          answerable=False, domain="project_knowledge"),
    _case("Who owns the customer analytics project?", "unanswerable", [["project_knowledge"], ["people_asset"]],
          answerable=False, domain="project_knowledge"),
    _case("What is the company's pet insurance policy?", "unanswerable", [["hr_policy"], ["general_assistant"]],
          answerable=False, domain="hr_policy"),
    _case("How many days of bereavement leave do I get?", "unanswerable", [["hr_policy"], ["general_assistant"]],
          answerable=False, domain="hr_policy"),
    _case("Does the company reimburse gym memberships?", "unanswerable", [["hr_policy"], ["general_assistant"]],
          answerable=False, domain="hr_policy"),
    _case("What is the guest Wi-Fi password for visitors?", "unanswerable", [["it_helpdesk"], ["general_assistant"]],
          answerable=False, domain="it_helpdesk"),
    _case("How do I get credentials for the Kubernetes staging cluster?", "unanswerable",
          [["tech_docs"], ["it_helpdesk"], ["general_assistant"]], answerable=False, domain="tech_docs"),
    _case("What decisions were made in the Sprint 15 planning meeting?", "unanswerable", PROJECT,
          answerable=False, domain="project_knowledge"),
]
