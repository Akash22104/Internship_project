import streamlit as st

from config import GROQ_API_KEY

st.set_page_config(page_title="Employee Assistant", page_icon="💼")
st.title("💼 Multi-Agent RAG Employee Assistant")
st.caption("Ask about HR policy, IT helpdesk, tech docs, project knowledge, or find an expert/asset.")

if not GROQ_API_KEY:
    st.error("GROQ_API_KEY is not set. Copy .env.example to .env and add your key, then restart.")
    st.stop()

from agents.orchestrator import ask  # noqa: E402  (imported after the key check so app.py can start without crashing)

if "messages" not in st.session_state:
    st.session_state.messages = []
if "qa_history" not in st.session_state:
    st.session_state.qa_history = []  # [{"question": ..., "answer": ...}, ...] passed to ask() for follow-ups

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

question = st.chat_input("Ask a question...")
if question:
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        with st.spinner("Routing to the right specialist agent(s)..."):
            result = ask(question, history=st.session_state.qa_history)
        if result["standalone_question"] != question:
            st.caption(f"Resolved to: {result['standalone_question']}")
        if result["route"]:
            st.caption(f"Routed to: {', '.join(result['route'])}")
        st.markdown(result["final_answer"])

    st.session_state.messages.append({"role": "assistant", "content": result["final_answer"]})
    st.session_state.qa_history.append({"question": question, "answer": result["final_answer"]})
