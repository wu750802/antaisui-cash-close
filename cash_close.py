cat <<'EOF' > cash_close.py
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

DENOMINATIONS = [1000, 500, 100, 50, 10, 5, 1]

DAILY_HEADERS = [
    "date",
    "shift_operator",
    "pos_cash",
    "line_pay",
    "other_revenue",
    "total_revenue",
    "petty_cash_spent",
    "expected_cash",
    "prev_keep_total",
    "counted_cash",
    "cash_delta_from_prev",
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

DENOM_HEADERS = (
    ["date"]
    + [f"prev_{d}" for d in DENOMINATIONS]
    + [f"counted_{d}" for d in DENOMINATIONS]
    + [f"delta_{d}" for d in DENOMINATIONS]
    + [f"next_keep_{d}" for d in DENOMINATIONS]
    + ["prev_total", "counted_total", "next_keep_total", "updated_at"]
)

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

EXCHANGE_HEADERS = [
    "date",
    "from_denom",
    "from_qty",
    "from_amount",
    "to_denom",
    "to_qty",
    "to_amount",
    "operator",
    "notes",
    "created_at",
]

TRANSFER_DENOM_HEADERS = (
    ["date", "target"]
    + [f"d_{d}" for d in DENOMINATIONS]
    + ["total_amount", "operator", "notes", "created_at"]
)


def _normalize_private_key(raw_key: str) -> str:
    key = str(raw_key or "").strip()
    if key.startswith('"private_key"'):
        try:
            wrapped = "{" + key.rstrip(",") + "}"
            parsed = json.loads(wrapped)
            key = str(parsed.get("private_key", "")).strip()
        except Exception:
            pass

    if (key.startswith('"') and key.endswith('"')) or (
        key.startswith("'") and key.endswith("'")
    ):
        key = key[1:-1]

    key = key.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\r\n", "\n").strip()

    match = re.search(
        r"(-----BEGIN [A-Z ]*PRIVATE KEY-----)(.*?)(-----END [A-Z ]*PRIVATE KEY-----)",
        key,
        flags=re.DOTALL,
    )
    if match:
        header, body, footer = match.groups()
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
    raw_info["private_key"] = _normalize_private_key(raw_info.get("private_key", ""))
    creds = Credentials.from_service_account_info(raw_info, scopes=SCOPES)
    return gspread.authorize(creds)


def get_spreadsheet():
    sheet_id = str(st.secrets.get("SHEET_ID", "")).strip()
    if not sheet_id:
        raise ValueError("Secrets 中缺少 SHEET_ID。")
    return get_gspread_client().open_by_key(sheet_id)


def _ensure_worksheet(spreadsheet, title: str, headers: list[str]):
    try:
        ws = spreadsheet.worksheet(title)
    except gspread.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title=title, rows=500, cols=max(24, len(headers) + 2))

    existing = ws.row_values(1)
    if not existing:
        ws.update("A1", [headers])
    else:
        missing = [h for h in headers if h not in existing]
        if missing:
            ws.update("A1", [existing + missing])
    return ws


def get_worksheets():
    sh = get_spreadsheet()
    return {
        "daily": _ensure_worksheet(sh, "daily_close", DAILY_HEADERS),
        "denom": _ensure_worksheet(sh, "denom_counts", DENOM_HEADERS),
        "petty": _ensure_worksheet(sh, "petty_cash_logs", PETTY_HEADERS),
        "exchange": _ensure_worksheet(sh, "exchange_logs", EXCHANGE_HEADERS),
        "transfer_denom": _ensure_worksheet(
            sh, "transfer_denom_logs", TRANSFER_DENOM_HEADERS
        ),
    }


def _records_to_df(ws, headers: list[str]) -> pd.DataFrame:
    rows = ws.get_all_values()
    if not rows:
        return pd.DataFrame(columns=headers)
    actual_headers = [h.strip() for h in rows[0]]
    normalized = []
    for r in rows[1:]:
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
def load_all_data():
    ws_map = get_worksheets()
    df_daily = _records_to_df(ws_map["daily"], DAILY_HEADERS)
    df_denom = _records_to_df(ws_map["denom"], DENOM_HEADERS)
    df_petty = _records_to_df(ws_map["petty"], PETTY_HEADERS)
    df_exchange = _records_to_df(ws_map["exchange"], EXCHANGE_HEADERS)
    df_transfer = _records_to_df(ws_map["transfer_denom"], TRANSFER_DENOM_HEADERS)

    for c in [
        "pos_cash",
        "line_pay",
        "other_revenue",
        "total_revenue",
        "petty_cash_spent",
        "expected_cash",
        "prev_keep_total",
        "counted_cash",
        "cash_delta_from_prev",
        "cash_diff",
        "keep_cash",
        "expected_deposit",
        "deposit_total",
        "deposit_taishin",
        "deposit_ctbc",
    ]:
        df_daily[c] = pd.to_numeric(df_daily[c], errors="coerce").fillna(0)

    for c in DENOM_HEADERS:
        if c not in ("date", "updated_at"):
            df_denom[c] = pd.to_numeric(df_denom[c], errors="coerce").fillna(0)

    df_petty["amount"] = pd.to_numeric(df_petty["amount"], errors="coerce").fillna(0)
    for c in ["from_denom", "from_qty", "from_amount", "to_denom", "to_qty", "to_amount"]:
        df_exchange[c] = pd.to_numeric(df_exchange[c], errors="coerce").fillna(0)
    for d in DENOMINATIONS:
        df_transfer[f"d_{d}"] = pd.to_numeric(df_transfer[f"d_{d}"], errors="coerce").fillna(0)
    df_transfer["total_amount"] = pd.to_numeric(
        df_transfer["total_amount"], errors="coerce"
    ).fillna(0)

    return df_daily, df_denom, df_petty, df_exchange, df_transfer


def append_row_by_header(ws, row_dict: dict, default_headers: list[str]):
    headers = ws.row_values(1) or default_headers
    values = [row_dict.get(h, "") for h in headers]
    ws.append_row(values, value_input_option="USER_ENTERED")


def get_prev_keep_counts(df_denom: pd.DataFrame) -> dict[int, int]:
    if df_denom.empty:
        return {d: 0 for d in DENOMINATIONS}
    last_row = df_denom.iloc[-1]
    result = {}
    for d in DENOMINATIONS:
        val = last_row.get(f"next_keep_{d}", 0)
        if pd.isna(val) or val == "":
            val = last_row.get(f"counted_{d}", 0)
        result[d] = int(float(val or 0))
    return result
