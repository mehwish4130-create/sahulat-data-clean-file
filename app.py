"""Read-only explorer for the customers / bookings / payments CSV files.

Nothing in this app writes to disk or modifies the source files. Tables are
shown exactly as they are stored in the CSVs. Where a filter or a total needs a
number or a date, a separate in-memory copy is converted for that purpose only.

Run:  streamlit run app.py
"""
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Data Explorer (read-only)", layout="wide")

DATA_DIR = Path(__file__).parent
FILES = {
    "customers": "customers_messy.csv",
    "bookings": "bookings_messy.csv",
    "payments": "payments_messy.csv",
}


# ---------------------------------------------------------------- loading
@st.cache_data(show_spinner=False)
def read_csv_bytes(name: str, content: bytes) -> pd.DataFrame:
    import io
    return pd.read_csv(io.BytesIO(content))


@st.cache_data(show_spinner=False)
def read_csv_path(path: str) -> pd.DataFrame:
    return pd.read_csv(path)


def load_tables():
    """Use files next to app.py; sidebar uploads override them (in memory only)."""
    tables = {}
    with st.sidebar.expander("Data files", expanded=False):
        for key, fname in FILES.items():
            up = st.file_uploader(f"{key} CSV", type="csv", key=f"up_{key}")
            if up is not None:
                tables[key] = read_csv_bytes(key, up.getvalue())
            elif (DATA_DIR / fname).exists():
                tables[key] = read_csv_path(str(DATA_DIR / fname))
            else:
                tables[key] = None
                st.warning(f"{fname} not found")
    return tables


def typed_copy(df: pd.DataFrame, kind: str) -> pd.DataFrame:
    """In-memory copy with numbers/dates parsed, used only for filtering/totals."""
    t = df.copy()
    if kind == "customers":
        t["signup_date"] = pd.to_datetime(t["signup_date"], errors="coerce", format="mixed")
    elif kind == "bookings":
        t["booked_at"] = pd.to_datetime(t["booked_at"], errors="coerce", format="mixed")
        t["scheduled_for"] = pd.to_datetime(t["scheduled_for"], errors="coerce", format="mixed")
        t["quoted_price_pkr"] = pd.to_numeric(t["quoted_price_pkr"], errors="coerce")
    elif kind == "payments":
        t["amount_pkr"] = pd.to_numeric(
            t["amount_pkr"].astype(str).str.replace(" PKR", "", regex=False), errors="coerce"
        )
        t["paid_at"] = pd.to_datetime(t["paid_at"], errors="coerce", format="mixed")
    return t


def multiselect_filter(label, series, container=st.sidebar):
    opts = sorted(series.dropna().astype(str).unique())
    return container.multiselect(label, opts)


def date_filter(label, series, container=st.sidebar):
    s = series.dropna()
    if s.empty:
        return None
    lo, hi = s.min().date(), s.max().date()
    rng = container.date_input(label, (lo, hi), min_value=lo, max_value=hi)
    return rng if isinstance(rng, tuple) and len(rng) == 2 else None


def show_table(raw: pd.DataFrame, mask: pd.Series, name: str):
    view = raw[mask]
    st.caption(f"{len(view):,} of {len(raw):,} rows")
    st.dataframe(view, width="stretch", hide_index=True)
    st.download_button(
        "Download this view as CSV (a copy; the source file is untouched)",
        view.to_csv(index=False).encode(),
        file_name=f"{name}_view.csv",
        mime="text/csv",
    )


# ------------------------------------------------------------------ pages
def page_overview(T, R):
    st.header("Overview")
    c = st.columns(3)
    for col, key in zip(c, ["customers", "bookings", "payments"]):
        col.metric(f"{key.title()} rows", f"{len(R[key]):,}" if R[key] is not None else "–")

    if T["payments"] is not None:
        p = T["payments"]
        c = st.columns(3)
        c[0].metric("Total paid (PKR)", f"{p.amount_pkr.sum():,.0f}")
        c[1].metric("Average payment (PKR)", f"{p.amount_pkr.mean():,.0f}")
        c[2].metric("Flagged as fraud", f"{int(p.is_flagged_fraud.sum()):,}")
        st.subheader("Revenue by payment method (PKR)")
        st.bar_chart(p.groupby("method").amount_pkr.sum())
    if T["bookings"] is not None:
        b = T["bookings"]
        l, r = st.columns(2)
        l.subheader("Bookings by status")
        l.bar_chart(b.status.value_counts())
        r.subheader("Bookings by channel")
        r.bar_chart(b.channel.value_counts())


def page_customers(T, R):
    st.header("Customers")
    t, raw = T["customers"], R["customers"]
    mask = pd.Series(True, index=raw.index)
    q = st.text_input("Search name, email, phone or ID")
    if q:
        hay = raw.astype(str).agg(" ".join, axis=1).str.contains(q, case=False, regex=False)
        mask &= hay
    sel = multiselect_filter("Area", t["area"].str.strip().str.upper())
    if sel:
        mask &= t["area"].str.strip().str.upper().isin(sel)
    sel = multiselect_filter("Preferred language", t["preferred_language"])
    if sel:
        mask &= t["preferred_language"].isin(sel)
    sel = multiselect_filter("Gender", t["gender"])
    if sel:
        mask &= t["gender"].isin(sel)
    rng = date_filter("Signup date", t["signup_date"])
    if rng:
        mask &= t["signup_date"].between(pd.Timestamp(rng[0]), pd.Timestamp(rng[1]) + pd.Timedelta(days=1))
    show_table(raw, mask, "customers")
    st.subheader("Customers per area")
    st.bar_chart(t[mask].area.str.strip().str.upper().value_counts())


def page_bookings(T, R):
    st.header("Bookings")
    t, raw = T["bookings"], R["bookings"]
    mask = pd.Series(True, index=raw.index)
    q = st.text_input("Search booking, customer, provider or service ID")
    if q:
        mask &= raw[["booking_id", "customer_id", "provider_id", "service_id"]].astype(str).agg(
            " ".join, axis=1).str.contains(q, case=False, regex=False)
    for label, col in [("Status", "status"), ("Channel", "channel"), ("Area", "area")]:
        sel = multiselect_filter(label, t[col])
        if sel:
            mask &= t[col].astype(str).isin(sel)
    rng = date_filter("Booked date", t["booked_at"])
    if rng:
        mask &= t["booked_at"].between(pd.Timestamp(rng[0]), pd.Timestamp(rng[1]) + pd.Timedelta(days=1))
    show_table(raw, mask, "bookings")
    v = t[mask]
    l, r = st.columns(2)
    l.subheader("Bookings per month")
    l.line_chart(v.groupby(v.booked_at.dt.to_period("M").astype(str)).size())
    r.subheader("Bookings by status")
    r.bar_chart(v.status.value_counts())


def page_payments(T, R):
    st.header("Payments")
    t, raw = T["payments"], R["payments"]
    mask = pd.Series(True, index=raw.index)
    q = st.text_input("Search payment or booking ID")
    if q:
        mask &= raw[["payment_id", "booking_id"]].astype(str).agg(
            " ".join, axis=1).str.contains(q, case=False, regex=False)
    sel = multiselect_filter("Method", t["method"])
    if sel:
        mask &= t["method"].astype(str).isin(sel)
    if st.sidebar.checkbox("Only fraud-flagged"):
        mask &= t["is_flagged_fraud"] == 1
    rng = date_filter("Paid date", t["paid_at"])
    if rng:
        mask &= t["paid_at"].between(pd.Timestamp(rng[0]), pd.Timestamp(rng[1]) + pd.Timedelta(days=1))
    show_table(raw, mask, "payments")
    v = t[mask]
    c = st.columns(3)
    c[0].metric("Total (PKR)", f"{v.amount_pkr.sum():,.0f}")
    c[1].metric("Average (PKR)", f"{v.amount_pkr.mean():,.0f}" if len(v) else "–")
    c[2].metric("Flagged", f"{int(v.is_flagged_fraud.sum()):,}")
    l, r = st.columns(2)
    l.subheader("Revenue per month (PKR)")
    l.line_chart(v.groupby(v.paid_at.dt.to_period("M").astype(str)).amount_pkr.sum())
    r.subheader("Revenue by method (PKR)")
    r.bar_chart(v.groupby("method").amount_pkr.sum())


def page_lookup(T, R):
    st.header("Customer lookup")
    if any(R[k] is None for k in R):
        st.info("Needs all three files.")
        return
    cid = st.text_input("Customer ID (e.g. C00116)").strip()
    if not cid:
        return
    cust = R["customers"][R["customers"].customer_id == cid]
    if cust.empty:
        st.warning("No customer with that ID.")
        return
    st.subheader("Customer")
    st.dataframe(cust, width="stretch", hide_index=True)
    bk = R["bookings"][R["bookings"].customer_id == cid]
    st.subheader(f"Bookings ({len(bk)})")
    st.dataframe(bk, width="stretch", hide_index=True)
    pay = R["payments"][R["payments"].booking_id.isin(bk.booking_id)]
    st.subheader(f"Payments ({len(pay)})")
    st.dataframe(pay, width="stretch", hide_index=True)


# ------------------------------------------------------------------- main
def main():
    st.title("Data Explorer")
    st.caption("Read-only: the CSV files are never modified.")
    R = load_tables()
    T = {k: (typed_copy(v, k) if v is not None else None) for k, v in R.items()}

    pages = {
        "Overview": (page_overview, []),
        "Customers": (page_customers, ["customers"]),
        "Bookings": (page_bookings, ["bookings"]),
        "Payments": (page_payments, ["payments"]),
        "Customer lookup": (page_lookup, []),
    }
    choice = st.sidebar.radio("Page", list(pages))
    fn, needs = pages[choice]
    missing = [n for n in needs if R[n] is None]
    if missing:
        st.error(f"Missing file(s): {', '.join(FILES[m] for m in missing)}. "
                 "Put them next to app.py or upload them under 'Data files' in the sidebar.")
        return
    fn(T, R)


main()
