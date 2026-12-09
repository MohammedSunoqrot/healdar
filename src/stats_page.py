"""
The owner's usage page, shown at ``?stats`` and protected by a password.

Reads the durable records in the private HuggingFace dataset (see analytics.py).
"""

from __future__ import annotations

import hmac

import pandas as pd
import streamlit as st

import analytics
import config


@st.cache_data(ttl=60, show_spinner="Loading usage records…")
def _rows() -> list[dict]:
    return analytics.load_remote_rows()


def _signed_in() -> bool:
    if st.session_state.get("stats_ok"):
        return True
    with st.form("stats_login"):
        entered = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in"):
            if hmac.compare_digest(entered.encode(), config.STATS_PASSWORD.encode()):
                st.session_state.stats_ok = True
                st.rerun()
            st.error("Wrong password.")
    return False


def render() -> None:
    st.title("Healdar usage")
    if not config.STATS_PASSWORD:
        st.info("This page is switched off. Set HEALDAR_STATS_PASSWORD to enable it.")
        return
    if not _signed_in():
        return
    if not analytics.remote_enabled():
        st.warning("No durable storage: set HEALDAR_ANALYTICS_DATASET and HEALDAR_HF_TOKEN.")
        return
    try:
        rows = _rows()
    except Exception as exc:
        st.error(f"Could not read the usage records: {exc}")
        return
    if not rows:
        st.info("No questions recorded yet.")
        return

    df = pd.DataFrame(rows)
    day = df["timestamp"].str[:10]

    total, arabic, empty, speed, helpful = st.columns(5)
    total.metric("Questions", len(df))
    arabic.metric("In Arabic", f"{(df['language'] == 'ar').mean():.0%}")
    empty.metric("Nothing found", f"{df['no_context'].mean():.0%}")
    seconds = df["response_ms"].mean() / 1000
    speed.metric("Average answer time", "–" if pd.isna(seconds) else f"{seconds:.1f} s")
    rated = df["feedback"].dropna() if "feedback" in df else pd.Series(dtype=float)
    helpful.metric("Rated helpful", f"{rated.mean():.0%}" if len(rated) else "–",
                   help=f"{len(rated)} rated answer(s); 👍 counts as helpful")

    st.subheader("Questions per day (UTC)")
    st.bar_chart(day.value_counts().sort_index())

    st.subheader("By jurisdiction")
    jurisdictions = pd.concat([df["jurisdiction"], df["jx_left"], df["jx_right"]])
    st.bar_chart(jurisdictions.dropna().value_counts())

    st.subheader("All records")
    newest = df.iloc[::-1]
    st.dataframe(newest, hide_index=True)
    st.download_button(
        "Download CSV", newest.to_csv(index=False).encode("utf-8-sig"),
        "healdar-usage.csv", "text/csv",
    )
