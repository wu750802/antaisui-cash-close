import json
import re
from datetime import date, datetime

import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

DAILY_HEADERS = [
    "date",
    "shift_operator",
    "pos_cash",
    "line_pay",
    "other_revenue",
    "total_revenue",
    "petty_cash_spent",
    "expected_cash",
    "counted_cash",
    "cash_diff",
    "keep_cash",
    "expected_deposit",
    "deposit_total",
    "deposit_detail",
    "deposit_taishin",
    "deposit_ctbc",
    "notes",
    "updated_at",
]

DENOM_HEADERS = [
    "date",
    "denom_1000",
    "denom_500",
    "denom_100",
    "denom_50",
    "denom_20",
    "denom_10",
    "denom_5",
    "denom_1",
    "denom_total",
    "updated_at",
]

PETTY_HEADERS = [
    "date",
    "category",
    "item",
    "amount",
    "account",
    "operator",
    "notes",
    "created_at",
]

DENOMINATIONS = [1000, 500, 100, 50, 20, 10, 5, 1]


def _normalize_private_key(raw_key: str) -> str:
    """清理常見的 TOML/PEM 貼上問題，避免 MalformedFraming 或 Invalid symbol 61。"""
    key = str(raw_key or "").strip()

    # 若誤貼成 JSON 片段（例如包含 "private_key": "..."）
    if key.startswith('"private_key"'):
        try:
            wrapped = "{" + key.rstrip(",") + "}"
            parsed = json.loads(wrapped)
            key = str(parsed.get("private_key", "")).strip()
        except Exception:
            pass

    # 移除外層多餘引號或尾端逗號
    if (key.startswith('"') and key.endswith('"')) or (
        key.startswith("'") and key.endswith("'")
    ):
        key = key[1:-1]

    # 還原字面 \n / \r\n 為真實換行
    key = key.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\r\n", "\n").strip()

    # 抽取 BEGIN / END PRIVATE KEY 區塊，避免頭尾混入 '=' 或雜字
    match = re.search(
        r"(-----BEGIN [A-Z ]*PRIVATE KEY-----)(.*?)(-----END [A-Z ]*PRIVATE KEY-----)",
        key,
        flags=re.DOTALL,
    )
    if match:
        header, body, footer = match.groups()
        # PEM 主體只保留合法 Base64 字元與換行
        clean_body = re.sub(r"[^A-Za-z0-9+/=]", "", body)
        wrapped_body = "\n".join(
            clean_body[i : i + 64] for i in range(0, len(clean_body), 64)
        )
        key = f"{header}\n{wrapped_body}\n{footer}\n"

    return key


@st.cache_resource(show_spinner=False)
def get_gspread_client():
    if "gcp_service_account" not in st.secrets:
        raise ValueError("缺少 [gcp_service_account] Secrets 設定。")

    raw_info = dict(st.secrets["gcp_service_account"])
    if "private_key" not in raw_info or not raw_info["private_key"]:
        raise ValueError("Secrets 中缺少 private_key。")

    raw_info["private_key"] = _normalize_private_key(raw_info["private_key"])

    creds = Credentials.from_service_account_info(raw_info, scopes=SCOPES)
    return gspread.authorize(creds)


def get_spreadsheet():
    sheet_id = str(st.secrets.get("SHEET_ID", "")).strip()
    if not sheet_id:
        raise ValueError("Secrets 中缺少 SHEET_ID。")
    client = get_gspread_client()
    return client.open_by_key(sheet_id)


def _ensure_worksheet(spreadsheet, title: str, headers: list[str]):
    try:
        ws = spreadsheet.worksheet(title)
    except gspread.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title=title, rows=500, cols=max(20, len(headers) + 2))

    existing = ws.row_values(1)
    if not existing:
        ws.update("A1", [headers])
    else:
        # 若缺新欄位（例如 deposit_taishin, deposit_ctbc），自動補在最後
        missing = [h for h in headers if h not in existing]
        if missing:
            updated_headers = existing + missing
            ws.update("A1", [updated_headers])
    return ws


def get_worksheets():
    sh = get_spreadsheet()
    ws_daily = _ensure_worksheet(sh, "daily_close", DAILY_HEADERS)
    ws_denom = _ensure_worksheet(sh, "denom_counts", DENOM_HEADERS)
    ws_petty = _ensure_worksheet(sh, "petty_cash_logs", PETTY_HEADERS)
    return ws_daily, ws_denom, ws_petty


def _records_to_df(ws, headers: list[str]) -> pd.DataFrame:
    rows = ws.get_all_values()
    if not rows:
        return pd.DataFrame(columns=headers)

    actual_headers = [h.strip() for h in rows[0]]
    data_rows = rows[1:]
    normalized = []
    for r in data_rows:
        if not any(cell.strip() for cell in r):
            continue
        padded = r + [""] * max(0, len(actual_headers) - len(r))
        normalized.append(padded[: len(actual_headers)])

    df = pd.DataFrame(normalized, columns=actual_headers)
    for col in headers:
        if col not in df.columns:
            df[col] = ""
    return df


@st.cache_data(ttl=60, show_spinner=False)
def load_data():
    ws_daily, ws_denom, ws_petty = get_worksheets()

    df_daily = _records_to_df(ws_daily, DAILY_HEADERS)
    df_denom = _records_to_df(ws_denom, DENOM_HEADERS)
    df_petty = _records_to_df(ws_petty, PETTY_HEADERS)

    for col in [
        "pos_cash",
        "line_pay",
        "other_revenue",
        "total_revenue",
        "petty_cash_spent",
        "expected_cash",
        "counted_cash",
        "cash_diff",
        "keep_cash",
        "expected_deposit",
        "deposit_total",
        "deposit_taishin",
        "deposit_ctbc",
    ]:
        if col in df_daily.columns:
            df_daily[col] = pd.to_numeric(df_daily[col], errors="coerce").fillna(0)

    for col in ["amount"]:
        if col in df_petty.columns:
            df_petty[col] = pd.to_numeric(df_petty[col], errors="coerce").fillna(0)

    return df_daily, df_denom, df_petty


def append_row_by_header(ws, row_dict: dict, default_headers: list[str]):
    headers = ws.row_values(1) or default_headers
    values = [row_dict.get(h, "") for h in headers]
    ws.append_row(values, value_input_option="USER_ENTERED")


# ---------------- UI ----------------
st.set_page_config(
    page_title="安泰穗咖啡商行｜每日結帳系統",
    page_icon="☕",
    layout="wide",
)

st.title("安泰穗咖啡商行｜每日結帳系統")

col_sync, col_info = st.columns([1, 3])
with col_sync:
    if st.button("重新同步雲端資料", use_container_width=True):
        st.cache_data.clear()
        st.cache_resource.clear()
        st.rerun()

try:
    df_daily, df_denom, df_petty = load_data()
except Exception as e:
    st.error(f"雲端連線或讀取失敗：{type(e).__name__} — {e}")
    with st.expander("排查重點"):
        st.markdown(
            """
            - 確認 Google Sheet 已共用給 `antaisui@project-df1301b2-f667-4aa5-9be.iam.gserviceaccount.com`（權限：**編輯者**）。
            - 確認 Google Cloud 專案已啟用 **Google Sheets API** 與 **Google Drive API**。
            - 確認 Streamlit Secrets 的 `[gcp_service_account]` 格式正確且已按 **Save**。
            """
        )
    st.stop()

tab_close, tab_petty, tab_history = st.tabs(["每日結帳", "零用金紀錄", "歷史明細"])

with tab_close:
    st.subheader("基本資訊與營收")
    c1, c2, c3 = st.columns(3)
    with c1:
        close_date = st.date_input("結帳日期", value=date.today())
    with c2:
        shift_operator = st.text_input("當班人員", value="安")
    with c3:
        pos_cash = st.number_input("POS 現金營收", min_value=0, step=10, value=0)

    c4, c5, c6 = st.columns(3)
    with c4:
        line_pay = st.number_input("LINE Pay / 行動支付", min_value=0, step=10, value=0)
    with c5:
        other_revenue = st.number_input("其他營收", min_value=0, step=10, value=0)
    with c6:
        petty_cash_spent = st.number_input("當日零用金支出", min_value=0, step=10, value=0)

    total_revenue = pos_cash + line_pay + other_revenue

    st.subheader("面額盤點")
    denom_counts = {}
    d_cols = st.columns(4)
    for idx, denom in enumerate(DENOMINATIONS):
        with d_cols[idx % 4]:
            denom_counts[denom] = st.number_input(
                f"{denom} 元張/枚數", min_value=0, step=1, value=0, key=f"denom_{denom}"
            )
    counted_cash = sum(denom * cnt for denom, cnt in denom_counts.items())

    st.subheader("留存與結餘轉存銀行")
    k1, k2, k3 = st.columns(3)
    with k1:
        keep_cash = st.number_input("隔日找零金留存", min_value=0, step=100, value=3000)
    with k2:
        expected_cash = max(0, pos_cash - petty_cash_spent)
        cash_diff = counted_cash - expected_cash
        st.metric("盤點現金 / 差額", f"{counted_cash:,} 元", delta=f"{cash_diff:+,} 元")
    with k3:
        expected_deposit = max(0, counted_cash - keep_cash)
        st.metric("建議轉存結餘", f"{expected_deposit:,} 元")

    # 兩個並排數字框：台新 / 中信
    b1, b2 = st.columns(2)
    with b1:
        deposit_taishin = st.number_input("台新銀行轉入", min_value=0, step=100, value=0)
    with b2:
        deposit_ctbc = st.number_input("中信銀行轉入", min_value=0, step=100, value=0)

    deposit_total = deposit_taishin + deposit_ctbc
    parts = []
    if deposit_taishin > 0:
        parts.append(f"台新 {deposit_taishin:,}")
    if deposit_ctbc > 0:
        parts.append(f"中信 {deposit_ctbc:,}")
    deposit_detail = " / ".join(parts) if parts else "無"

    deposit_diff = deposit_total - expected_deposit
    st.caption(f"轉存合計：**{deposit_total:,} 元**（{deposit_detail}）")
    if deposit_diff != 0:
        st.warning(f"轉存合計與建議轉存結餘相差 {deposit_diff:+,} 元，請確認是否為跨日補存或留存調整。")

    notes = st.text_area("備註", placeholder="例如：台新存零錢、其餘轉中信、發票／收據說明")

    if st.button("儲存今日結帳", type="primary", use_container_width=True):
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ws_daily, ws_denom, _ = get_worksheets()

        daily_row = {
            "date": close_date.isoformat(),
            "shift_operator": shift_operator.strip(),
            "pos_cash": pos_cash,
            "line_pay": line_pay,
            "other_revenue": other_revenue,
            "total_revenue": total_revenue,
            "petty_cash_spent": petty_cash_spent,
            "expected_cash": expected_cash,
            "counted_cash": counted_cash,
            "cash_diff": cash_diff,
            "keep_cash": keep_cash,
            "expected_deposit": expected_deposit,
            "deposit_total": deposit_total,
            "deposit_detail": deposit_detail,
            "deposit_taishin": deposit_taishin,
            "deposit_ctbc": deposit_ctbc,
            "notes": notes.strip(),
            "updated_at": now_str,
        }
        append_row_by_header(ws_daily, daily_row, DAILY_HEADERS)

        denom_row = {
            "date": close_date.isoformat(),
            "denom_1000": denom_counts[1000],
            "denom_500": denom_counts[500],
            "denom_100": denom_counts[100],
            "denom_50": denom_counts[50],
            "denom_20": denom_counts[20],
            "denom_10": denom_counts[10],
            "denom_5": denom_counts[5],
            "denom_1": denom_counts[1],
            "denom_total": counted_cash,
            "updated_at": now_str,
        }
        append_row_by_header(ws_denom, denom_row, DENOM_HEADERS)

        st.cache_data.clear()
        st.success(f"已儲存 {close_date.isoformat()} 結帳資料（{deposit_detail}）。")

with tab_petty:
    st.subheader("新增零用金／支出明細")
    p1, p2, p3, p4 = st.columns(4)
    with p1:
        petty_date = st.date_input("支出日期", value=date.today(), key="petty_date")
    with p2:
        petty_category = st.selectbox("類別", ["食材／耗材", "包材", "清潔／維修", "其他"])
    with p3:
        petty_account = st.selectbox("扣款帳戶", ["現金", "台新", "中信"])
    with p4:
        petty_amount = st.number_input("金額", min_value=0, step=10, value=0, key="petty_amount")

    p5, p6 = st.columns(2)
    with p5:
        petty_item = st.text_input("品項說明")
    with p6:
        petty_operator = st.text_input("經手人", value="安", key="petty_op")

    petty_notes = st.text_input("備註", key="petty_notes")

    if st.button("儲存零用金紀錄", use_container_width=True):
        _, _, ws_petty = get_worksheets()
        petty_row = {
            "date": petty_date.isoformat(),
            "category": petty_category,
            "item": petty_item.strip(),
            "amount": petty_amount,
            "account": petty_account,
            "operator": petty_operator.strip(),
            "notes": petty_notes.strip(),
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        append_row_by_header(ws_petty, petty_row, PETTY_HEADERS)
        st.cache_data.clear()
        st.success("已儲存零用金紀錄。")

with tab_history:
    st.subheader("每日結帳紀錄（含台新／中信轉存）")
    if not df_daily.empty:
        s1, s2, s3 = st.columns(3)
        s1.metric("累計台新轉入", f"{int(df_daily['deposit_taishin'].sum()):,} 元")
        s2.metric("累計中信轉入", f"{int(df_daily['deposit_ctbc'].sum()):,} 元")
        s3.metric("累計總轉存", f"{int(df_daily['deposit_total'].sum()):,} 元")
        st.dataframe(df_daily, use_container_width=True)
    else:
        st.info("目前尚無每日結帳紀錄。")

    st.subheader("零用金明細")
    if not df_petty.empty:
        st.dataframe(df_petty, use_container_width=True)
    else:
        st.info("目前尚無零用金紀錄。")
