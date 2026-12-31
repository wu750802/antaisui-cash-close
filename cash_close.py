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

# 台灣現行流通面額（不含 20 元）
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
    + [f"next_keep_{
