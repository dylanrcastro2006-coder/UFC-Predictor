import pandas as pd
import streamlit as st
import ufc_predictor as ufc


@st.cache_resource(ttl=86400, show_spinner="Loading fights and training the model...")
def load():
    X, y, dates, state, bio = ufc.build()
    return ufc.train(X, y), state, bio, dates.max()


st.title("UFC Fight Predictor")
model, state, bio, latest = load()
st.caption(f"Fight data through {latest:%b %d, %Y}. Estimates only, not betting advice.")

names = sorted(state)
left, right = st.columns(2)
a = left.selectbox("Fighter one", names, index=None)
b = right.selectbox("Fighter two", names, index=None)

if a and b:
    if a == b:
        st.warning("Pick two different fighters.")
    else:
        today = pd.Timestamp.today()
        x = ufc.diff(ufc.snapshot(a, state[a], bio, today),
                     ufc.snapshot(b, state[b], bio, today))
        p = model.predict_proba([x])[0, 1]
        left.metric(a, f"{p:.0%}")
        right.metric(b, f"{1 - p:.0%}")
        if min(state[a]["fights"], state[b]["fights"]) < 3:
            st.info("A fighter has under 3 UFC bouts, so treat this as a rough guess.")
