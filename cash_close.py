Python
from datetime import date
import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials

DENOMS = [1000, 500, 100, 50, 10, 5, 1]
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]
DAILY_HEADER = [
    "biz_date",
    "year_month",
    "open_total",
    "close_total",
    "cash_sales",
    "line_pay_sales",
    "total_sales",
    "bank_name",
    "bank_transfer",
    "petty_open",
    "petty_transfer",
    "petty_spent",
    "petty_close",
    "deposit_detail",
    "petty_usage_summary",
    "note",
    "updated_by",
]
DENOM_HEADER = ["biz_date", "denom", "open_qty", "close_qty", "deposit_qty"]
PETTY_HEADER = ["biz_date", "seq", "item", "amount", "updated_by"]


def to_int(val, default=0):
    if val is None or val == "":
        return default
    try:
        return int(float(str(val).replace(",", "")))
    except ValueError:
        return default


@st.cache_resource
def get_gsheet_client():
    creds = Credentials.from_service_account_info(
        st.secrets["gcp_service_account"], scopes=SCOPES
    )
    return gspread.authorize(creds)


def get_worksheets():
    gc = get_gsheet_client()
    sh = gc.open_by_key(st.secrets["SHEET_ID"])
    ws_daily = sh.worksheet("daily_close")
    ws_denom = sh.worksheet("denom_counts")
    try:
        ws_petty = sh.worksheet("petty_cash_logs")
    except gspread.WorksheetNotFound:
        ws_petty = sh.add_worksheet(title="petty_cash_logs", rows=1000, cols=5)
        ws_petty.append_row(PETTY_HEADER)
    return ws_daily, ws_denom, ws_petty


@st.cache_data(ttl=15)
def load_data():
    ws_daily, ws_denom, ws_petty = get_worksheets()
    df_daily = pd.DataFrame(ws_daily.get_all_records())
    df_denom = pd.DataFrame(ws_denom.get_all_records())
    df_petty = pd.DataFrame(ws_petty.get_all_records())
    return df_daily, df_denom, df_petty


def get_prev_closing(df_daily: pd.DataFrame, df_denom: pd.DataFrame, biz_date_str: str):
    if df_daily.empty or "biz_date" not in df_daily.columns:
        return {}, 0
    df = df_daily.copy()
    df["biz_date"] = df["biz_date"].astype(str)
    prev = df[df["biz_date"] < biz_date_str].sort_values("biz_date", ascending=False)
    if prev.empty:
        return {}, 0

    prev_row = prev.iloc[0]
    prev_date = prev_row["biz_date"]
    prev_petty_close = to_int(prev_row.get("petty_close"), 0)

    next_open = {}
    if not df_denom.empty and "biz_date" in df_denom.columns:
        d_df = df_denom.copy()
        d_df["biz_date"] = d_df["biz_date"].astype(str)
        d_rows = d_df[d_df["biz_date"] == prev_date]
        for _, r in d_rows.iterrows():
            denom = to_int(r.get("denom"))
            close_qty = to_int(r.get("close_qty"))
            dep_qty = to_int(r.get("deposit_qty"))
            next_open[denom] = max(0, close_qty - dep_qty)
    return next_open, prev_petty_close


def replace_date_rows(ws, biz_date_str: str, new_rows: list, header: list):
    all_vals = ws.get_all_values()
    body = all_vals[1:] if len(all_vals) > 1 else []
    kept = [r for r in body if r and str(r[0]) != biz_date_str]
    ws.clear()
    ws.append_rows([header] + kept + new_rows, value_input_option="USER_ENTERED")


def upsert_daily_close(row_data: list, denom_rows: list, petty_rows: list, biz_date_str: str):
    ws_daily, ws_denom, ws_petty = get_worksheets()

    dates = ws_daily.col_values(1)
    if biz_date_str in dates:
        row_idx = dates.index(biz_date_str) + 1
        ws_daily.update(f"A{row_idx}:Q{row_idx}", [row_data], value_input_option="USER_ENTERED")
    else:
        ws_daily.append_row(row_data, value_input_option="USER_ENTERED")

    replace_date_rows(ws_denom, biz_date_str, denom_rows, DENOM_HEADER)
    replace_date_rows(ws_petty, biz_date_str, petty_rows, PETTY_HEADER)
    st.cache_data.clear()


st.set_page_config(page_title="安泰穗每日現金結帳", layout="centered")
st.title("安泰穗咖啡商行｜每日結帳系統")

if st.button("重新同步雲端資料"):
    st.cache_data.clear()
    st.rerun()

df_daily, df_denom, df_petty = load_data()

tab_close, tab_history, tab_month = st.tabs(["今日結帳", "歷史查詢", "整月總覽"])

# ---------------- Tab 1: 今日結帳 ----------------
with tab_close:
    col_top1, col_top2 = st.columns(2)
    biz_date = col_top1.date_input("結帳日期", value=date.today())
    updated_by = col_top2.selectbox("盤點人", ["岱蓉", "俊安"])
    biz_date_str = biz_date.strftime("%Y%m%d")
    ym_str = biz_date.strftime("%Y%m")

    existing_dates = set(df_daily["biz_date"].astype(str)) if (not df_daily.empty and "biz_date" in df_daily.columns) else set()
    is_update = biz_date_str in existing_dates
    if is_update:
        st.info(f"{biz_date_str} 已有結帳紀錄；若要修改請勾選下方確認覆蓋。")

    prev_open_denoms, prev_petty_close = get_prev_closing(df_daily, df_denom, biz_date_str)

    st.subheader("1. 櫃台面額盤點（期初／結帳／轉存）")
    h1, h2, h3, h4 = st.columns([1.0, 1.4, 1.4, 1.4])
    h1.markdown("**面額**")
    h2.markdown("**期初**")
    h3.markdown("**結帳**")
    h4.markdown("**轉存**")

    denom_rows = []
    open_total = 0
    close_total = 0
    bank_transfer = 0
    deposit_parts = []

    for d in DENOMS:
        default_open = prev_open_denoms.get(d, 0)
        c1, c2, c3, c4 = st.columns([1.0, 1.4, 1.4, 1.4])
        c1.markdown(f"**{d}**")
        o_qty = c2.number_input(f"o_{d}_{biz_date_str}", min_value=0, step=1, value=int(default_open), label_visibility="collapsed")
        c_qty = c3.number_input(f"c_{d}_{biz_date_str}", min_value=0, step=1, value=int(default_open), label_visibility="collapsed")
        dep_qty = c4.number_input(f"d_{d}_{biz_date_str}", min_value=0, step=1, value=0, label_visibility="collapsed")

        if dep_qty > c_qty:
            st.warning(f"{d} 元轉存數量（{dep_qty}）大於結帳數量（{c_qty}）。")

        open_total += int(o_qty) * d
        close_total += int(c_qty) * d
        bank_transfer += int(dep_qty) * d
        if dep_qty > 0:
            deposit_parts.append(f"{int(dep_qty)}*{d}")
        denom_rows.append([biz_date_str, d, int(o_qty), int(c_qty), int(dep_qty)])

    deposit_detail = "+".join(deposit_parts) + (f"={bank_transfer}" if deposit_parts else "")

    st.subheader("2. LINE Pay、轉存與零用金結算")
    col_p1, col_p2 = st.columns(2)
    line_pay_sales = col_p1.number_input("LINE Pay 收入", min_value=0, step=10, value=0)
    bank_name = col_p2.text_input("轉存帳戶", value="台新")

    col_k1, col_k2 = st.columns(2)
    petty_open = col_k1.number_input("期初零用金", min_value=0, step=100, value=int(prev_petty_close))
    petty_transfer = col_k2.number_input("轉入零用金", min_value=0, step=100, value=0)

    st.markdown("**今日零用金使用紀錄內容**")
    default_petty_df = pd.DataFrame(columns=["項目／用途", "金額"])
    if not df_petty.empty and "biz_date" in df_petty.columns:
        p_sub = df_petty[df_petty["biz_date"].astype(str) == biz_date_str]
        if not p_sub.empty:
            default_petty_df = pd.DataFrame({
                "項目／用途": p_sub["item"].astype(str),
                "金額": p_sub["amount"].apply(lambda x: to_int(x, 0)),
            })

    edited_petty = st.data_editor(
        default_petty_df,
        num_rows="dynamic",
        use_container_width=True,
        column_config={
            "項目／用途": st.column_config.TextColumn("項目／用途", required=True),
            "金額": st.column_config.NumberColumn("金額", min_value=0, step=10, required=True),
        },
        key=f"petty_editor_{biz_date_str}",
    )

    petty_rows = []
    petty_summary_parts = []
    petty_spent = 0
    seq = 1
    if edited_petty is not None and not edited_petty.empty:
        for _, r in edited_petty.iterrows():
            item = str(r.get("項目／用途") or "").strip()
            amt = to_int(r.get("金額"), 0)
            if item or amt > 0:
                petty_spent += amt
                petty_summary_parts.append(f"{item or '未填項目'} {amt}")
                petty_rows.append([biz_date_str, seq, item, amt, updated_by])
                seq += 1

    petty_usage_summary = "；".join(petty_summary_parts)
    petty_close = int(petty_open) + int(petty_transfer) - int(petty_spent)

    cash_sales = close_total - open_total
    total_sales = cash_sales + int(line_pay_sales)
    expected_next_open = close_total - bank_transfer - int(petty_transfer)

    if petty_close < 0:
        st.warning("今日零用金結算為負數，請確認期初、轉入與支出明細。")
    if bank_transfer + int(petty_transfer) > close_total:
        st.warning("「轉入存款 + 轉入零用金」大於櫃台結帳總額。")

    st.divider()
    m1, m2, m3 = st.columns(3)
    m1.metric("現金收入", f"${cash_sales:,}")
    m2.metric("LINE Pay 收入", f"${int(line_pay_sales):,}")
    m3.metric("當日總營收", f"${total_sales:,}")

    m4, m5, m6 = st.columns(3)
    m4.metric("轉入存款總額", f"${bank_transfer:,}")
    m5.metric("扣轉存／零用金留存", f"${expected_next_open:,}")
    m6.metric("今日零用金結算", f"${petty_close:,}")

    if deposit_detail:
        st.caption(f"轉存明細：`{deposit_detail} 存入{bank_name}`")

    note = st.text_input("櫃台備註（例如找零、換鈔、店休）", value="")
    confirm_overwrite = st.checkbox("確認覆蓋此日期既有紀錄", value=False) if is_update else True

    if st.button("儲存並同步到 Google Sheets", type="primary", use_container_width=True):
        if not confirm_overwrite:
            st.error("請先勾選「確認覆蓋此日期既有紀錄」。")
        else:
            row_data = [
                biz_date_str,
                ym_str,
                open_total,
                close_total,
                cash_sales,
                int(line_pay_sales),
                total_sales,
                bank_name,
                bank_transfer,
                int(petty_open),
                int(petty_transfer),
                int(petty_spent),
                petty_close,
                deposit_detail,
                petty_usage_summary,
                note,
                updated_by,
            ]
            upsert_daily_close(row_data, denom_rows, petty_rows, biz_date_str)
            st.success(f"已同步 {biz_date_str}（{updated_by}）")

# ---------------- Tab 2: 歷史查詢 ----------------
with tab_history:
    if df_daily.empty:
        st.info("目前尚無歷史紀錄。")
    else:
        hist = df_daily.copy()
        hist["biz_date"] = hist["biz_date"].astype(str)
        hist = hist.sort_values("biz_date", ascending=False)

        c1, c2 = st.columns(2)
        selected_date = c1.selectbox("檢視單日明細", hist["biz_date"].tolist())
        keyword = c2.text_input("關鍵字搜尋", placeholder="杯蓋、台新、店休")

        date_range = st.date_input("查詢區間", value=(date.today().replace(day=1), date.today()))
        if isinstance(date_range, tuple) and len(date_range) == 2:
            s_str = date_range[0].strftime("%Y%m%d")
            e_str = date_range[1].strftime("%Y%m%d")
            sub = hist[(hist["biz_date"] >= s_str) & (hist["biz_date"] <= e_str)].copy()
        else:
            sub = hist.copy()

        if keyword.strip():
            kw = keyword.strip()
            mask = pd.Series(False, index=sub.index)
            for col in ["petty_usage_summary", "note", "bank_name", "updated_by"]:
                if col in sub.columns:
                    mask = mask | sub[col].astype(str).str.contains(kw, case=False, na=False)
            sub = sub[mask]

        st.dataframe(sub, use_container_width=True)
        st.download_button(
            "下載篩選結果 CSV",
            data=sub.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"cash_history_{selected_date}.csv",
            mime="text/csv",
        )

        st.markdown(f"**{selected_date} 面額明細**")
        if not df_denom.empty:
            st.dataframe(df_denom[df_denom["biz_date"].astype(str) == selected_date], use_container_width=True)

        st.markdown(f"**{selected_date} 零用金逐筆明細**")
        if not df_petty.empty:
            st.dataframe(df_petty[df_petty["biz_date"].astype(str) == selected_date], use_container_width=True)

# ---------------- Tab 3: 整月總覽 ----------------
with tab_month:
    if df_daily.empty:
        st.info("目前尚無月結資料。")
    else:
        m_all = df_daily.copy()
        m_all["biz_date"] = m_all["biz_date"].astype(str)
        m_all["year_month"] = (
            m_all["year_month"].astype(str)
            if "year_month" in m_all.columns
            else m_all["biz_date"].str[:6]
        )
        months = sorted(m_all["year_month"].unique().tolist(), reverse=True)
        sel_ym = st.selectbox("選擇月份（YYYYMM）", months)

        m_df = m_all[m_all["year_month"] == sel_ym].copy()
        for col in ["cash_sales", "line_pay_sales", "total_sales", "bank_transfer", "petty_transfer", "petty_spent"]:
            m_df[col] = m_df[col].apply(lambda x: to_int(x, 0)) if col in m_df.columns else 0

        a1, a2, a3, a4 = st.columns(4)
        a1.metric("本月現金", f"${m_df['cash_sales'].sum():,}")
        a2.metric("LINE Pay", f"${m_df['line_pay_sales'].sum():,}")
        a3.metric("總營收", f"${m_df['total_sales'].sum():,}")
        a4.metric("轉存合計", f"${m_df['bank_transfer'].sum():,}")

        b1, b2, b3 = st.columns(3)
        b1.metric("轉入零用金", f"${m_df['petty_transfer'].sum():,}")
        b2.metric("零用金支出", f"${m_df['petty_spent'].sum():,}")
        b3.metric("記帳天數", f"{m_df['biz_date'].nunique()} 天")

        m_view = m_df.sort_values("biz_date")
        st.dataframe(m_view, use_container_width=True)
        st.download_button(
            f"下載 {sel_ym} 整月 CSV",
            data=m_view.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"antaisui_cash_{sel_ym}.csv",
            mime="text/csv",
        )

        if not df_petty.empty and "biz_date" in df_petty.columns:
            p_month = df_petty[df_petty["biz_date"].astype(str).str.startswith(sel_ym)]
            if not p_month.empty:
                with st.expander(f"{sel_ym} 零用金逐筆明細（{len(p_month)} 筆）"):
                    st.dataframe(p_month, use_container_width=True)
