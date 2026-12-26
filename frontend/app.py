import requests
import streamlit as st

API_URL = "http://127.0.0.1:8000/query"

st.set_page_config(page_title="FD Rate Agent", page_icon="🏦")
st.title("🏦 FD Rate Agent")
st.caption("Compare Indian bank FD rates, calculate maturity, and look up T&C policies.")

with st.sidebar:
    st.subheader("Try asking")
    examples = [
        "SBI's 1-year FD rate?",
        "Best rate for senior citizens, 2 years",
        "Maturity value of 2 lakh at 7.1% for 3 years?",
        "FD vs RD?",
        "HDFC's penalty for early withdrawal?",
    ]
    for ex in examples:
        st.code(ex, language=None)
    st.caption("Each question is answered independently (no chat memory).")

if "history" not in st.session_state:
    st.session_state.history = []

for role, content in st.session_state.history:
    with st.chat_message(role):
        st.markdown(content)

question = st.chat_input("Ask about FD rates, maturity, or bank policies...")

if question:
    st.session_state.history.append(("user", question))
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                resp = requests.post(API_URL, json={"question": question}, timeout=120)
                if resp.status_code == 200:
                    answer = resp.json()["answer"]
                else:
                    answer = f"⚠️ Backend error ({resp.status_code}): {resp.json().get('detail', resp.text)}"
            except requests.exceptions.ConnectionError:
                answer = "⚠️ Can't reach the backend. Is `uvicorn` running on port 8000?"
            except requests.exceptions.Timeout:
                answer = "⚠️ The request timed out. Try again in a moment."
        st.markdown(answer)
    st.session_state.history.append(("assistant", answer))