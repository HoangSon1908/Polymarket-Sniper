"""PolyWeather Limit Hunter v2.0 — Tail-Risk & Capital-Efficiency Edition.
Nâng cấp dựa trên kiểm toán 4 trục ví thực tế (HoangSon2.csv) & quy chuẩn Polymarket Data API v2:
1. Vá 5 lỗi cốt lõi: get_bracket_prob() hợp nhất sổ lệnh YES/NO (bảo vệ Gap Filter), lọc market closed/inactive,
   parse_val() chống dính ngày trong tháng, ZoneInfo tự động DST + mốc ngày VN (UTC+7), Depth tính đúng USD (size * price).
2. Tối ưu mạng & UI: aiohttp timeout + retry 429, tách lỗi theo (city, date, type), gộp render HTML theo từng sự kiện
   (1 iframe/sự kiện thay vì 1 iframe/dòng) + clipboard API chuẩn.
3. Quản trị vốn & Hiệu suất (0 API phát sinh): hiển thị Local Time, Net ROI sau phí Taker Weather 1%, Daily Yield (%/ngày),
   tỷ lệ bù lỗ (1L = XW) và cảnh báo Dust / Min-size cho kèo 99.9¢.
4. Đồng bộ ví trực tiếp (Tùy chọn, Data API v2 Cursor-only): tự gắn nhãn vị thế OPEN đang giữ & cảnh báo vượt trần vốn/sự kiện.
"""
from __future__ import annotations

import asyncio
import html
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
import pandas as pd
import streamlit as st

# ==========================================
# CONSTANTS
# ==========================================
VERSION = "2.0"
CONFIG_FILE = "config.json"
GAMMA_URL = "https://gamma-api.polymarket.com/events/slug"
CLOB_URL = "https://clob.polymarket.com"
DATA_API_V2_POS = "https://data-api.polymarket.com/v2/positions"

DEFAULT_CONCURRENCY = 16
WEATHER_TAKER_FEE_RATE = 0.01  # Phí Taker danh mục Weather: C * 0.01 * p * (1 - p)
VN_TZ = timezone(timedelta(hours=7))
EVM_ADDR_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")

MONTH_NAMES = [
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
]
MONTH_PATTERN = "|".join(MONTH_NAMES)

CITIES_DATA = [
    {"key": "seattle", "name": "Seattle", "polymarketCity": "seattle", "tz": "America/Los_Angeles", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "losangeles", "name": "Los Angeles", "polymarketCity": "los-angeles", "tz": "America/Los_Angeles", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "sanfrancisco", "name": "San Francisco", "polymarketCity": "san-francisco", "tz": "America/Los_Angeles", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "denver", "name": "Denver", "polymarketCity": "denver", "tz": "America/Denver", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "chicago", "name": "Chicago", "polymarketCity": "chicago", "tz": "America/Chicago", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "dallas", "name": "Dallas", "polymarketCity": "dallas", "tz": "America/Chicago", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "austin", "name": "Austin", "polymarketCity": "austin", "tz": "America/Chicago", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "houston", "name": "Houston", "polymarketCity": "houston", "tz": "America/Chicago", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "mexicocity", "name": "Mexico City", "polymarketCity": "mexico-city", "tz": "America/Mexico_City", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "panamacity", "name": "Panama City", "polymarketCity": "panama-city", "tz": "America/Panama", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "miami", "name": "Miami", "polymarketCity": "miami", "tz": "America/New_York", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "atlanta", "name": "Atlanta", "polymarketCity": "atlanta", "tz": "America/New_York", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "nyc", "name": "New York", "polymarketCity": "nyc", "tz": "America/New_York", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "toronto", "name": "Toronto", "polymarketCity": "toronto", "tz": "America/Toronto", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "buenosaires", "name": "Buenos Aires", "polymarketCity": "buenos-aires", "tz": "America/Argentina/Buenos_Aires", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "saopaulo", "name": "São Paulo", "polymarketCity": "sao-paulo", "tz": "America/Sao_Paulo", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "london", "name": "London", "polymarketCity": "london", "tz": "Europe/London", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "lagos", "name": "Lagos", "polymarketCity": "lagos", "tz": "Africa/Lagos", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "amsterdam", "name": "Amsterdam", "polymarketCity": "amsterdam", "tz": "Europe/Amsterdam", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "paris", "name": "Paris", "polymarketCity": "paris", "tz": "Europe/Paris", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "munich", "name": "Munich", "polymarketCity": "munich", "tz": "Europe/Berlin", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "milan", "name": "Milan", "polymarketCity": "milan", "tz": "Europe/Rome", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "madrid", "name": "Madrid", "polymarketCity": "madrid", "tz": "Europe/Madrid", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "warsaw", "name": "Warsaw", "polymarketCity": "warsaw", "tz": "Europe/Warsaw", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "helsinki", "name": "Helsinki", "polymarketCity": "helsinki", "tz": "Europe/Helsinki", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "capetown", "name": "Cape Town", "polymarketCity": "cape-town", "tz": "Africa/Johannesburg", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "telaviv", "name": "Tel Aviv", "polymarketCity": "tel-aviv", "tz": "Asia/Jerusalem", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "moscow", "name": "Moscow", "polymarketCity": "moscow", "tz": "Europe/Moscow", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "istanbul", "name": "Istanbul", "polymarketCity": "istanbul", "tz": "Europe/Istanbul", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "ankara", "name": "Ankara", "polymarketCity": "ankara", "tz": "Europe/Istanbul", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "jeddah", "name": "Jeddah", "polymarketCity": "jeddah", "tz": "Asia/Riyadh", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "karachi", "name": "Karachi", "polymarketCity": "karachi", "tz": "Asia/Karachi", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "lucknow", "name": "Lucknow", "polymarketCity": "lucknow", "tz": "Asia/Kolkata", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "kualalumpur", "name": "Kuala Lumpur", "polymarketCity": "kuala-lumpur", "tz": "Asia/Kuala_Lumpur", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "jakarta", "name": "Jakarta", "polymarketCity": "jakarta", "tz": "Asia/Jakarta", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "singapore", "name": "Singapore", "polymarketCity": "singapore", "tz": "Asia/Singapore", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "hongkong", "name": "Hong Kong", "polymarketCity": "hong-kong", "tz": "Asia/Hong_Kong", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "beijing", "name": "Beijing", "polymarketCity": "beijing", "tz": "Asia/Shanghai", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "chengdu", "name": "Chengdu", "polymarketCity": "chengdu", "tz": "Asia/Shanghai", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "chongqing", "name": "Chongqing", "polymarketCity": "chongqing", "tz": "Asia/Shanghai", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "shanghai", "name": "Shanghai", "polymarketCity": "shanghai", "tz": "Asia/Shanghai", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "shenzhen", "name": "Shenzhen", "polymarketCity": "shenzhen", "tz": "Asia/Shanghai", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "taipei", "name": "Taipei", "polymarketCity": "taipei", "tz": "Asia/Taipei", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "qingdao", "name": "Qingdao", "polymarketCity": "qingdao", "tz": "Asia/Shanghai", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "wuhan", "name": "Wuhan", "polymarketCity": "wuhan", "tz": "Asia/Shanghai", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "guangzhou", "name": "Guangzhou", "polymarketCity": "guangzhou", "tz": "Asia/Shanghai", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "manila", "name": "Manila", "polymarketCity": "manila", "tz": "Asia/Manila", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "seoul", "name": "Seoul", "polymarketCity": "seoul", "tz": "Asia/Seoul", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "busan", "name": "Busan", "polymarketCity": "busan", "tz": "Asia/Seoul", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "tokyo", "name": "Tokyo", "polymarketCity": "tokyo", "tz": "Asia/Tokyo", "marketType": ["highest", "lowest"], "status": "active"},
    {"key": "wellington", "name": "Wellington", "polymarketCity": "wellington", "tz": "Pacific/Auckland", "marketType": ["highest", "lowest"], "status": "active"},
]

CITY_TZ_MAP = {c["name"]: c["tz"] for c in CITIES_DATA}

DEFAULT_FAVORITE_CITIES = [
    "Tokyo", "Busan", "Singapore", "Shanghai", "Wuhan", "Chengdu",
    "Chongqing", "Beijing", "Kuala Lumpur", "Manila",
    "Guangzhou", "Lucknow", "Karachi", "Jeddah", "Tel Aviv",
    "Amsterdam", "Cape Town", "Paris", "Milan", "Warsaw", "Madrid",
    "London", "Ankara", "Helsinki", "Istanbul", "Moscow", "Wellington",
    "Taipei", "Shenzhen", "Munich", "Seoul",
]

DEFAULT_CONFIG: dict[str, Any] = {
    # 1. Cài đặt Highest (giữ sàn bảo thủ 80c theo dữ liệu kiểm định: <80c lỗ -16.9%)
    "scan_highest": True,
    "h_filter_no": True,
    "h_min_p_no": 80.0,
    "h_max_p_no": 99.9,
    "h_gap_filter_enabled": True,
    "h_gap_top_k": 2,
    "h_gap_value": 4,

    # 2. Cài đặt Lowest
    "scan_lowest": True,
    "l_filter_no": True,
    "l_min_p_no": 80.0,
    "l_max_p_no": 99.9,
    "l_gap_filter_enabled": True,
    "l_gap_top_k": 1,
    "l_gap_value": 3,

    # 3. Quản trị rủi ro & Đồng bộ ví (tùy chọn)
    "wallet_address": "",
    "max_event_cap_usd": 150.0,
    "min_depth_usd": 10.0,
    "max_spread_cents": 20.0,
    "hide_expired": False,
    "sort_mode": "Gần Resolve nhất",

    # Dùng chung
    "selected_dates": ["Yesterday", "Today"],
    "selected_cities": DEFAULT_FAVORITE_CITIES.copy(),
    "excluded_cities": ["Lagos", "Hong Kong", "Jakarta", "Qingdao", "Denver"],
    "ordered_markets": [],
    "checked_markets": [],
}


# ==========================================
# UTILITY: SAFE FLOAT
# ==========================================
def sf(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or isinstance(val, (bool, dict, list)):
            return default
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


# ==========================================
# OOP CLASS 1: QUẢN LÝ THỜI GIAN & DST (ZONEINFO)
# ==========================================
class CityTimeManager:
    """Quản lý múi giờ IANA (tự động DST), giờ địa phương và đếm ngược đến 23:59:59 địa phương."""

    @classmethod
    def get_resolve_info(cls, city_name: str, date_str: str) -> tuple[float, str, str]:
        """
        Trả về (seconds_left, countdown_display, local_clock_str).
        Nếu đã hết hạn: seconds_left = float('inf') để đẩy xuống cuối khi sort gần resolve nhất.
        """
        tz_name = CITY_TZ_MAP.get(city_name)
        if not tz_name:
            return float("inf"), "", ""

        try:
            tz = ZoneInfo(tz_name)
            city_now = datetime.now(timezone.utc).astimezone(tz)
            local_clock = city_now.strftime("%H:%M")

            td = datetime.strptime(date_str, "%d/%m/%Y")
            resolve_time = datetime(td.year, td.month, td.day, 23, 59, 59, tzinfo=tz)

            total_seconds = (resolve_time - city_now).total_seconds()
            if total_seconds <= 0:
                return float("inf"), "Đã hết hạn", local_clock

            hours = int(total_seconds // 3600)
            minutes = int((total_seconds % 3600) // 60)
            disp = f"còn {hours}h {minutes:02d}m" if hours > 0 else f"còn {minutes}m"
            return total_seconds, disp, local_clock
        except Exception:
            return float("inf"), "", ""


# ==========================================
# OOP CLASS 2: QUẢN LÝ CẤU HÌNH VÀ STATE
# ==========================================
class ConfigManager:
    """Nạp/lưu config.json, tự động dọn cờ ngày cũ (>2 ngày) và cập nhật session_state."""

    @staticmethod
    def _prune_old_flags(flags: list[str]) -> list[str]:
        cutoff = (datetime.now(VN_TZ) - timedelta(days=2)).date()
        kept: list[str] = []
        for title in flags:
            m = re.search(r"on\s+(\d{2}/\d{2}/\d{4})", str(title))
            if not m:
                kept.append(title)
                continue
            try:
                d = datetime.strptime(m.group(1), "%d/%m/%Y").date()
                if d >= cutoff:
                    kept.append(title)
            except Exception:
                kept.append(title)
        return kept

    @classmethod
    def load_saved_config(cls) -> dict[str, Any]:
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                if isinstance(saved, dict):
                    cfg.update(saved)
            except Exception:
                pass
        cfg["ordered_markets"] = cls._prune_old_flags(cfg.get("ordered_markets", []))
        cfg["checked_markets"] = cls._prune_old_flags(cfg.get("checked_markets", []))
        return cfg

    @staticmethod
    def save_config_to_file(cfg: dict[str, Any]) -> None:
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except Exception as e:
            st.error(f"Lỗi khi lưu cấu hình: {e}")

    @classmethod
    def toggle_ordered_status(cls, event_title: str) -> None:
        if event_title in st.session_state.ordered_markets:
            st.session_state.ordered_markets.remove(event_title)
        else:
            st.session_state.ordered_markets.append(event_title)
            if event_title in st.session_state.checked_markets:
                st.session_state.checked_markets.remove(event_title)
        cls._sync_flags()

    @classmethod
    def toggle_checked_status(cls, event_title: str) -> None:
        if event_title in st.session_state.checked_markets:
            st.session_state.checked_markets.remove(event_title)
        else:
            st.session_state.checked_markets.append(event_title)
            if event_title in st.session_state.ordered_markets:
                st.session_state.ordered_markets.remove(event_title)
        cls._sync_flags()

    @classmethod
    def clear_all_flags(cls) -> None:
        st.session_state.ordered_markets = []
        st.session_state.checked_markets = []
        cls._sync_flags()

    @classmethod
    def _sync_flags(cls) -> None:
        if "current_config" in st.session_state:
            st.session_state.current_config["ordered_markets"] = list(st.session_state.ordered_markets)
            st.session_state.current_config["checked_markets"] = list(st.session_state.checked_markets)
            cls.save_config_to_file(st.session_state.current_config)


# ==========================================
# OOP CLASS 3: ĐỒNG BỘ VÍ OPEN (DATA API V2 - CURSOR ONLY)
# ==========================================
class WalletExposureSync:
    """Kéo vị thế OPEN chuẩn Polymarket Data API v2 (Cursor-only) để tự đánh dấu kèo đang giữ & tổng vốn/sự kiện."""

    @staticmethod
    async def fetch_open_weather_exposure(session: aiohttp.ClientSession, wallet: str) -> tuple[dict[str, dict[str, float]], dict[str, float], str]:
        addr = (wallet or "").strip()
        if not addr:
            return {}, {}, ""
        if not EVM_ADDR_RE.match(addr):
            return {}, {}, "Địa chỉ ví không đúng định dạng EVM (0x + 40 ký tự hex)."

        token_pos: dict[str, dict[str, float]] = {}
        event_cost: dict[str, float] = {}
        cursor: str | None = None
        seen_cursors: set[str] = set()
        anchors = {"user": addr, "status": "OPEN"}

        try:
            for _ in range(10):  # Giới hạn an toàn tối đa 10 trang OPEN
                params = {**anchors, "cursor": cursor} if cursor else {**anchors, "limit": 200}
                async with session.get(DATA_API_V2_POS, params=params) as resp:
                    if resp.status != 200:
                        return token_pos, event_cost, f"Data API v2 trả mã {resp.status}"
                    payload = await resp.json()

                batch = payload if isinstance(payload, list) else (payload.get("data") or payload.get("results") or [])
                pag = payload.get("pagination") or {} if isinstance(payload, dict) else {}
                nxt = pag.get("next_cursor") or (payload.get("next_cursor") if isinstance(payload, dict) else None)
                has_more = bool(pag.get("has_more", bool(nxt)))

                if not batch:
                    break

                for pos in batch:
                    tid = str(pos.get("token_id") or pos.get("asset") or pos.get("asset_id") or "").strip()
                    ev_slug = str(pos.get("event_slug") or pos.get("eventSlug") or "").strip()
                    shares = sf(pos.get("current_size") or pos.get("size"))
                    avg_p = sf(pos.get("avg_price") or pos.get("avgPrice"))
                    cost = sf(pos.get("initial_value") or pos.get("initialValue"))
                    if cost <= 0 and shares > 0 and avg_p > 0:
                        cost = shares * avg_p
                    realized = sf(pos.get("realized_pnl") or pos.get("realizedPnl"))
                    unrealized = sf(pos.get("unrealized_pnl") or pos.get("cashPnl"))
                    total_pnl = realized + unrealized

                    if tid and shares > 0.01:
                        prev = token_pos.get(tid, {"cost": 0.0, "shares": 0.0, "total_pnl": 0.0})
                        token_pos[tid] = {
                            "cost": prev["cost"] + cost,
                            "shares": prev["shares"] + shares,
                            "total_pnl": prev["total_pnl"] + total_pnl,
                        }
                    if ev_slug and cost > 0:
                        event_cost[ev_slug] = event_cost.get(ev_slug, 0.0) + cost

                if not has_more or not nxt or nxt in seen_cursors:
                    break
                seen_cursors.add(nxt)
                cursor = nxt

            return token_pos, event_cost, ""
        except Exception as e:
            return token_pos, event_cost, f"Lỗi đồng bộ ví v2: {e}"


# ==========================================
# OOP CLASS 4: QUÉT & PHÂN TÍCH POLYMARKET
# ==========================================
class MarketScanner:
    """Phân tích bracket, gọi Gamma + CLOB có retry/timeout, tính thanh khoản USD & hiệu suất vốn."""

    @staticmethod
    def parse_val(title: str) -> float:
        if not title:
            return 0.0
        text = str(title).lower()
        # Xóa trọn cụm ngày tháng ("on december 6, 2026" hoặc "december 6") để không bắt nhầm ngày thành nhiệt độ
        text = re.sub(rf"\b(?:on\s+)?(?:{MONTH_PATTERN})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s*\d{{4}})?\b", "", text)
        text = re.sub(r"\b\d{4}\b", "", text)

        m_below = re.search(r"([-+]?\d+(?:\.\d+)?)\s*(?:°f|°c|f|c)?\s*(?:or\s*below|or\s*lower|or\s*less)", text)
        if m_below:
            return float(m_below.group(1)) - 0.5

        m_above = re.search(r"([-+]?\d+(?:\.\d+)?)\s*(?:°f|°c|f|c)?\s*(?:or\s*higher|or\s*above|or\s*more)", text)
        if m_above:
            return float(m_above.group(1)) + 0.5

        m_range = re.search(r"([-+]?\d+(?:\.\d+)?)\s*(?:[-–—]|to|and)\s*([-+]?\d+(?:\.\d+)?)", text)
        if m_range:
            return (float(m_range.group(1)) + float(m_range.group(2))) / 2.0

        nums = re.findall(r"[-+]?\d+(?:\.\d+)?", text)
        return float(nums[-1]) if nums else 0.0

    @staticmethod
    def get_target_dates(selected_date_labels: list[str] | str) -> list[dict[str, str]]:
        dates: list[dict[str, str]] = []
        # Neo theo giờ VN (UTC+7) để deploy lên Streamlit Cloud (UTC) không bị lệch ngày Today/Yesterday
        now_vn = datetime.now(VN_TZ)
        label_map = {
            "Yesterday": -1,
            "Today": 0,
            "Tomorrow": 1,
            "Day After Tomorrow": 2,
        }
        if isinstance(selected_date_labels, str):
            selected_date_labels = list(label_map.keys()) if selected_date_labels == "All Days" else [selected_date_labels]
        for label in selected_date_labels:
            if label in label_map:
                d = now_vn + timedelta(days=label_map[label])
                dates.append({
                    "slug": f"{MONTH_NAMES[d.month - 1]}-{d.day}-{d.year}",
                    "display": d.strftime("%d/%m/%Y"),
                })
        return dates

    @staticmethod
    def _parse_outcome_yes_prob(m: dict[str, Any]) -> float:
        try:
            raw_op = m.get("outcomePrices")
            if raw_op:
                prices = json.loads(raw_op) if isinstance(raw_op, str) else raw_op
                if prices and len(prices) > 0:
                    p = sf(prices[0], -1.0)
                    if 0.0 <= p <= 1.0:
                        return p * 100.0
        except Exception:
            pass
        return -1.0

    @classmethod
    def get_bracket_prob(cls, m: dict[str, Any], books: dict[str, dict[str, Any]]) -> float:
        """
        VÁ LỖI NGHIÊM TRỌNG #1: Hợp nhất sổ lệnh bù nhau YES & NO trước khi chấm xác suất đỉnh cho Gap Filter.
        Tuyệt đối không dùng đơn lẻ min(y_asks) khi không có y_bids (tránh ô đuôi chết chiếm Top K).
        """
        try:
            tokens = json.loads(m.get("clobTokenIds", "[]"))
            if len(tokens) >= 2:
                yes_book = books.get(tokens[0], {})
                no_book = books.get(tokens[1], {})

                y_bids = [sf(b.get("price"), -1.0) for b in yes_book.get("bids", []) if "price" in b]
                y_asks = [sf(a.get("price"), -1.0) for a in yes_book.get("asks", []) if "price" in a]
                n_bids = [sf(b.get("price"), -1.0) for b in no_book.get("bids", []) if "price" in b]
                n_asks = [sf(a.get("price"), -1.0) for a in no_book.get("asks", []) if "price" in a]

                y_bids = [p for p in y_bids if 0.0 < p < 1.0]
                y_asks = [p for p in y_asks if 0.0 < p < 1.0]
                n_bids = [p for p in n_bids if 0.0 < p < 1.0]
                n_asks = [p for p in n_asks if 0.0 < p < 1.0]

                eff_yes_bid = max(
                    max(y_bids) if y_bids else 0.0,
                    (1.0 - min(n_asks)) if n_asks else 0.0,
                )
                eff_yes_ask = min(
                    min(y_asks) if y_asks else 1.0,
                    (1.0 - max(n_bids)) if n_bids else 1.0,
                )

                if eff_yes_bid > 0.0 and eff_yes_ask >= eff_yes_bid and (eff_yes_ask - eff_yes_bid) <= 0.25:
                    return ((eff_yes_bid + eff_yes_ask) / 2.0) * 100.0
                if eff_yes_bid > 0.0:
                    return eff_yes_bid * 100.0
        except Exception:
            pass

        gamma_p = cls._parse_outcome_yes_prob(m)
        if gamma_p >= 0.0:
            return gamma_p
        return 0.0

    @staticmethod
    def _calc_net_roi_pct(price_prob: float, is_taker: bool) -> float:
        """Tính % lãi ròng / vốn gốc nếu thắng ở mức giá price_prob (trừ 1% Taker Weather nếu Mua ngay)."""
        if not (0.0 < price_prob < 1.0):
            return 0.0
        gross_profit = 1.0 - price_prob
        fee = (WEATHER_TAKER_FEE_RATE * price_prob * (1.0 - price_prob)) if is_taker else 0.0
        net_profit = gross_profit - fee
        return (net_profit / price_prob) * 100.0

    @staticmethod
    async def _request_json(
        session: aiohttp.ClientSession,
        method: str,
        url: str,
        json_body: Any = None,
        attempts: int = 3,
    ) -> tuple[int, Any]:
        for i in range(attempts):
            try:
                req_ctx = session.get(url) if method == "GET" else session.post(url, json=json_body)
                async with req_ctx as resp:
                    if resp.status == 200:
                        return 200, await resp.json()
                    if resp.status == 404:
                        return 404, None
                    if resp.status == 429:
                        wait_s = min(4.0, sf(resp.headers.get("Retry-After"), 0.7 * (i + 1)))
                        await asyncio.sleep(wait_s)
                        continue
                    if resp.status >= 500:
                        await asyncio.sleep(0.4 * (i + 1))
                        continue
                    return resp.status, None
            except (aiohttp.ClientError, asyncio.TimeoutError):
                await asyncio.sleep(0.35 * (i + 1))
        return 0, None

    @classmethod
    async def check_event(
        cls,
        session: aiohttp.ClientSession,
        semaphore: asyncio.Semaphore,
        city: dict[str, Any],
        date_info: dict[str, str],
        m_type: str,
        type_cfg: dict[str, Any],
        global_cfg: dict[str, Any],
        wallet_tokens: dict[str, dict[str, float]],
        wallet_events: dict[str, float],
        matches_list: list[dict[str, Any]],
        status_log: list[dict[str, Any]],
    ) -> None:
        async with semaphore:
            slug = f"{m_type}-temperature-in-{city['polymarketCity']}-on-{date_info['slug']}"
            secs_left, time_disp, local_clock = CityTimeManager.get_resolve_info(city["name"], date_info["display"])
            if global_cfg.get("hide_expired", False) and secs_left == float("inf"):
                status_log.append({"city": city["name"], "type": m_type, "date": date_info["display"], "state": "EXPIRED"})
                return

            status_code, event = await cls._request_json(session, "GET", f"{GAMMA_URL}/{slug}")
            if status_code == 404:
                status_log.append({"city": city["name"], "type": m_type, "date": date_info["display"], "state": "NO_MARKET"})
                return
            if status_code != 200 or not isinstance(event, dict):
                status_log.append({"city": city["name"], "type": m_type, "date": date_info["display"], "state": "API_ERROR"})
                return

            if event.get("closed") is True:
                status_log.append({"city": city["name"], "type": m_type, "date": date_info["display"], "state": "CLOSED"})
                return

            markets = event.get("markets", [])
            if not markets:
                status_log.append({"city": city["name"], "type": m_type, "date": date_info["display"], "state": "NO_MARKET"})
                return

            book_reqs: list[dict[str, str]] = []
            market_tokens: dict[str, tuple[str, str]] = {}
            for m in markets:
                try:
                    tokens = json.loads(m.get("clobTokenIds", "[]"))
                except Exception:
                    tokens = []
                if len(tokens) < 2:
                    continue
                yes_id, no_id = str(tokens[0]), str(tokens[1])
                market_tokens[str(m.get("id"))] = (yes_id, no_id)
                book_reqs.extend([{"token_id": yes_id}, {"token_id": no_id}])

            if not book_reqs:
                status_log.append({"city": city["name"], "type": m_type, "date": date_info["display"], "state": "NO_MARKET"})
                return

            b_code, books_data = await cls._request_json(session, "POST", f"{CLOB_URL}/books", json_body=book_reqs)
            if b_code != 200 or not isinstance(books_data, list):
                status_log.append({"city": city["name"], "type": m_type, "date": date_info["display"], "state": "API_ERROR"})
                return

            books = {str(b.get("asset_id")): b for b in books_data if isinstance(b, dict) and b.get("asset_id")}
            sorted_markets = sorted(markets, key=lambda m: cls.parse_val(m.get("groupItemTitle") or m.get("question")))

            # Tính Top K bracket đỉnh nhiệt độ bằng xác suất đã vá lỗi
            top_bracket_indices: list[int] = []
            if type_cfg.get("gap_filter_enabled", False):
                probs = [(i, cls.get_bracket_prob(m, books)) for i, m in enumerate(sorted_markets)]
                probs = [x for x in probs if x[1] > 0.0]
                probs.sort(key=lambda x: x[1], reverse=True)
                top_k = int(type_cfg.get("gap_top_k", 2))
                top_bracket_indices = [x[0] for x in probs[:top_k]]

            min_depth_usd = sf(global_cfg.get("min_depth_usd"), 0.0)
            max_spread_c = sf(global_cfg.get("max_spread_cents"), 100.0)
            ev_open_usd = wallet_events.get(str(event.get("slug", "")), 0.0)
            days_left = max(secs_left / 86400.0, 0.25) if secs_left != float("inf") else 0.25

            event_has_match = False
            for idx, m in enumerate(sorted_markets):
                # VÁ LỖI #2: Bỏ qua market đã đóng / ngừng nhận lệnh
                if m.get("closed") is True or m.get("active") is False or m.get("acceptingOrders") is False:
                    continue

                tpair = market_tokens.get(str(m.get("id")))
                if not tpair:
                    continue
                yes_id, no_id = tpair
                no_book = books.get(no_id, {})

                # Tính giá và thanh khoản ĐÚNG USD (size * price)
                n_bids = no_book.get("bids", []) or []
                n_asks = no_book.get("asks", []) or []

                parsed_bids = [(sf(b.get("price"), -1.0), sf(b.get("size"), 0.0)) for b in n_bids]
                parsed_bids = [(p, sz) for p, sz in parsed_bids if 0.0 < p < 1.0 and sz > 0.0]
                parsed_asks = [(sf(a.get("price"), -1.0), sf(a.get("size"), 0.0)) for a in n_asks]
                parsed_asks = [(p, sz) for p, sz in parsed_asks if 0.0 < p < 1.0 and sz > 0.0]

                best_no_bid = max((p for p, _ in parsed_bids), default=None)
                best_no_ask = min((p for p, _ in parsed_asks), default=None)

                best_bid_usd = sum(p * sz for p, sz in parsed_bids if best_no_bid is not None and abs(p - best_no_bid) < 1e-6)
                best_ask_usd = sum(p * sz for p, sz in parsed_asks if best_no_ask is not None and abs(p - best_no_ask) < 1e-6)

                best_bid_cents = round(best_no_bid * 100.0, 2) if best_no_bid is not None else None
                best_ask_cents = round(best_no_ask * 100.0, 2) if best_no_ask is not None else None

                # Cộng dồn độ sâu Ask USD trong toàn bộ dải [min_limit, max_limit]
                min_limit = sf(type_cfg.get("min_p_no"), 80.0)
                max_limit = sf(type_cfg.get("max_p_no"), 99.9)
                cum_ask_usd_in_band = sum(
                    p * sz for p, sz in parsed_asks
                    if (min_limit / 100.0 - 1e-6) <= p <= (max_limit / 100.0 + 1e-6)
                )

                spread_val: float | None = None
                if best_no_ask is not None and best_no_bid is not None:
                    spread_val = round((best_no_ask - best_no_bid) * 100.0, 1)
                    spread_str = f"Spread {spread_val:.1f}¢"
                else:
                    spread_str = "Spread —"

                # Gap Filter
                pass_gap = True
                min_gap_dist = None
                if top_bracket_indices:
                    min_gap_dist = min(abs(idx - ref_idx) for ref_idx in top_bracket_indices)
                    if type_cfg.get("gap_filter_enabled", True):
                        gap_distance = int(type_cfg.get("gap_value", 4))
                        if min_gap_dist <= gap_distance:
                            pass_gap = False
                if not pass_gap:
                    continue

                # Logic lọc giá minh bạch (fix lỗi tắt checkbox bị về 0 & tách max_spread rõ ràng)
                is_match = False
                matched_price_c = 100.0
                target_type = "LIMIT_BID"
                eff_depth_usd = 0.0

                if not type_cfg.get("filter_no", True):
                    if best_ask_cents is not None:
                        is_match = True
                        matched_price_c = best_ask_cents
                        target_type = "MARKET_BUY"
                        eff_depth_usd = best_ask_usd
                    elif best_bid_cents is not None:
                        is_match = True
                        matched_price_c = best_bid_cents
                        target_type = "LIMIT_BID"
                        eff_depth_usd = best_bid_usd
                else:
                    spread_ok = (spread_val is None) or (spread_val <= max_spread_c)
                    if spread_ok:
                        if best_ask_cents is not None and (min_limit <= best_ask_cents <= max_limit) and cum_ask_usd_in_band >= min_depth_usd:
                            is_match = True
                            matched_price_c = best_ask_cents
                            target_type = "MARKET_BUY"
                            eff_depth_usd = cum_ask_usd_in_band
                        elif best_bid_cents is not None and (min_limit <= best_bid_cents < max_limit) and best_bid_usd >= min_depth_usd:
                            is_match = True
                            matched_price_c = best_bid_cents
                            target_type = "LIMIT_BID"
                            eff_depth_usd = best_bid_usd

                if not is_match:
                    continue

                event_has_match = True
                is_taker = (target_type == "MARKET_BUY")
                entry_prob = matched_price_c / 100.0
                net_roi_pct = cls._calc_net_roi_pct(entry_prob, is_taker=is_taker)
                daily_yield_pct = net_roi_pct / days_left
                loss_to_win_ratio = (100.0 / net_roi_pct) if net_roi_pct > 0 else 9999.0
                min_usd_for_5c = (5.0 / net_roi_pct) if net_roi_pct > 0 else 999.0

                held_info = wallet_tokens.get(no_id)
                held_usd = held_info["cost"] if held_info else 0.0

                matches_list.append({
                    "City": city["name"],
                    "Date": date_info["display"],
                    "Type": "Highest" if m_type == "highest" else "Lowest",
                    "Market": m.get("groupItemTitle") or m.get("question"),
                    "NO_Bid_Display": f"{best_bid_cents:.1f}¢" if best_bid_cents is not None else "Trống",
                    "NO_Bid_USD": best_bid_usd,
                    "NO_Ask_Display": f"{best_ask_cents:.1f}¢" if best_ask_cents is not None else "Trống",
                    "NO_Ask_USD": best_ask_usd,
                    "Cum_Ask_Band_USD": cum_ask_usd_in_band,
                    "Eff_Depth_USD": eff_depth_usd,
                    "Spread_Display": spread_str,
                    "MatchedPrice": matched_price_c,
                    "TargetType": target_type,
                    "NetROI_Pct": net_roi_pct,
                    "DailyYield_Pct": daily_yield_pct,
                    "LossWinRatio": loss_to_win_ratio,
                    "MinUSD_5c": min_usd_for_5c,
                    "GapDist": min_gap_dist,
                    "SecondsUntilResolve": secs_left,
                    "TimeLeftDisplay": time_disp,
                    "LocalClock": local_clock,
                    "Held_USD": held_usd,
                    "Event_Open_USD": ev_open_usd,
                    "Link": f"https://polymarket.com/event/{event['slug']}/{m['slug']}",
                    "EventTitle": f"{m_type.capitalize()} temperature in {city['name']} on {date_info['display']}?",
                })

            status_log.append({
                "city": city["name"],
                "type": m_type,
                "date": date_info["display"],
                "state": "MATCH" if event_has_match else "FILTERED",
            })

    @classmethod
    async def run_scan(
        cls,
        highest_cfg: dict[str, Any],
        lowest_cfg: dict[str, Any],
        global_cfg: dict[str, Any],
        selected_cities: list[str],
        excluded_cities: list[str],
        selected_dates: list[str],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        cities_to_scan = [c for c in CITIES_DATA if c.get("status") == "active"]
        if excluded_cities:
            cities_to_scan = [c for c in cities_to_scan if c["name"] not in excluded_cities]
        if selected_cities:
            cities_to_scan = [c for c in cities_to_scan if c["name"] in selected_cities]

        dates = cls.get_target_dates(selected_dates)
        matches_list: list[dict[str, Any]] = []
        status_log: list[dict[str, Any]] = []
        semaphore = asyncio.Semaphore(DEFAULT_CONCURRENCY)
        timeout = aiohttp.ClientTimeout(total=15, connect=6)
        connector = aiohttp.TCPConnector(limit=DEFAULT_CONCURRENCY * 2)

        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            wallet_tokens, wallet_events, wallet_err = await WalletExposureSync.fetch_open_weather_exposure(
                session, global_cfg.get("wallet_address", "")
            )
            tasks = []
            for city in cities_to_scan:
                m_types = city.get("marketType", ["highest", "lowest"])
                if not isinstance(m_types, list):
                    m_types = [m_types]
                for d in dates:
                    if highest_cfg["enabled"] and "highest" in m_types:
                        tasks.append(cls.check_event(
                            session, semaphore, city, d, "highest", highest_cfg,
                            global_cfg, wallet_tokens, wallet_events, matches_list, status_log,
                        ))
                    if lowest_cfg["enabled"] and "lowest" in m_types:
                        tasks.append(cls.check_event(
                            session, semaphore, city, d, "lowest", lowest_cfg,
                            global_cfg, wallet_tokens, wallet_events, matches_list, status_log,
                        ))
            await asyncio.gather(*tasks)

        return matches_list, status_log, wallet_err


# ==========================================
# HTML RENDER HELPER (1 IFRAME / EVENT GROUP)
# ==========================================
def render_event_rows_html(event_markets: pd.DataFrame, row_bg: str) -> tuple[str, int]:
    rows_html_parts: list[str] = []
    for idx, (_, row) in enumerate(event_markets.iterrows()):
        safe_id = re.sub(r"[^a-zA-Z0-9]", "", f"{row['City']}_{row['Market']}_{row['TargetType']}_{idx}")
        mkt_label = html.escape(str(row["Market"]))
        link_escaped = html.escape(str(row["Link"]), quote=True)

        target_tag = (
            "<span class='tag-buy'>⚡ BUY NOW</span>"
            if row.get("TargetType") == "MARKET_BUY"
            else "<span class='tag-limit'>🎯 LIMIT</span>"
        )
        held_tag = (
            f"<span class='tag-held'>🟢 HELD ${row['Held_USD']:,.0f}</span>"
            if sf(row.get("Held_USD")) > 0.01
            else ""
        )
        dust_note = (
            f"<span class='tag-warn' title='Cần tối thiểu ~${row['MinUSD_5c']:.0f} để lãi >= $0.05 (tránh kèo $5 lãi $0.00)'>⚠ Min ~${row['MinUSD_5c']:.0f}</span>"
            if row["MatchedPrice"] >= 99.75
            else ""
        )

        ask_depth_str = f"${row['NO_Ask_USD']:,.0f}"
        if row["TargetType"] == "MARKET_BUY" and row["Cum_Ask_Band_USD"] > row["NO_Ask_USD"] + 1.0:
            ask_depth_str += f" (dải ${row['Cum_Ask_Band_USD']:,.0f})"

        gap_str = f"Gap {int(row['GapDist'])}" if pd.notna(row.get("GapDist")) else "Gap —"
        metrics_line = (
            f"Net <b>+{row['NetROI_Pct']:.2f}%</b> • "
            f"<b style='color:#60a5fa'>{row['DailyYield_Pct']:.2f}%/ngày</b> • "
            f"<span style='color:#f59e0b'>1L={row['LossWinRatio']:,.0f}W</span> • {gap_str}"
        )

        rows_html_parts.append(f"""
        <div class="market-row" style="{row_bg}">
            <div class="col-mkt">
                <div class="mkt-title">{mkt_label} {target_tag} {held_tag} {dust_note}</div>
                <div class="mkt-sub">{metrics_line}</div>
            </div>
            <div class="col-book">
                <div class="book-cell">
                    <div class="price-btn-bid">No Bid {row['NO_Bid_Display']}</div>
                    <div class="depth-text">${row['NO_Bid_USD']:,.0f}</div>
                </div>
                <div class="spread-box">{row['Spread_Display']}</div>
                <div class="book-cell">
                    <div class="price-btn-ask">No Ask {row['NO_Ask_Display']}</div>
                    <div class="depth-text">{ask_depth_str}</div>
                </div>
            </div>
            <div class="col-act">
                <button id="btn_{safe_id}" class="copy-link" onclick="copyUrl('{safe_id}', '{link_escaped}')">Copy Link</button>
                <a class="open-link" href="{link_escaped}" target="_blank" rel="noopener noreferrer">Mở ↗</a>
            </div>
        </div>
        """)

    doc = f"""
    <!DOCTYPE html>
    <html><head><style>
        body {{
            background-color: transparent; margin: 0; padding: 0; color: #e6edf3;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
        }}
        .market-row {{
            display: flex; align-items: center; justify-content: space-between;
            padding: 8px 10px; font-size: 0.88rem; box-sizing: border-box;
            min-height: 70px; margin-bottom: 4px; border-radius: 6px;
        }}
        .col-mkt {{ flex: 2.3; padding-right: 10px; }}
        .mkt-title {{ font-weight: 600; color: #e6edf3; line-height: 1.3; }}
        .mkt-sub {{ font-size: 0.74rem; color: #b8a3ae; margin-top: 3px; }}
        .col-book {{ flex: 2.1; display: flex; gap: 10px; justify-content: center; align-items: center; }}
        .book-cell {{ text-align: center; }}
        .col-act {{ flex: 1.05; text-align: right; display: flex; gap: 6px; justify-content: flex-end; align-items: center; }}
        .price-btn-bid {{ background-color: #0d4429; color: #3fb950; padding: 4px 10px; border-radius: 4px; font-weight: 700; min-width: 96px; text-align: center; }}
        .price-btn-ask {{ background-color: #490e15; color: #f85149; padding: 4px 10px; border-radius: 4px; font-weight: 700; min-width: 96px; text-align: center; }}
        .spread-box {{ background-color: #26161f; color: #f472b6; padding: 4px 8px; border-radius: 4px; font-size: 0.78rem; border: 1px solid #4a2335; text-align: center; min-width: 82px; }}
        .depth-text {{ color: #9d8590; font-size: 0.71rem; margin-top: 2px; }}
        .tag-buy {{ background:#0d4429; color:#3fb950; padding:1px 6px; border-radius:4px; font-size:0.72rem; font-weight:700; margin-left:4px; border:1px solid #3fb950; }}
        .tag-limit {{ background:#3a2d0c; color:#e3b341; padding:1px 6px; border-radius:4px; font-size:0.72rem; font-weight:700; margin-left:4px; border:1px solid #e3b341; }}
        .tag-held {{ background:#113a26; color:#4ade80; padding:1px 6px; border-radius:4px; font-size:0.72rem; font-weight:700; margin-left:4px; border:1px solid #22c55e; }}
        .tag-warn {{ background:#3b1f0b; color:#fb923c; padding:1px 6px; border-radius:4px; font-size:0.70rem; font-weight:700; margin-left:4px; border:1px solid #f97316; }}
        .copy-link {{
            background-color: #ec4899; color: white; padding: 6px 11px; border-radius: 6px;
            font-size: 0.82rem; border: none; cursor: pointer; font-weight: 700;
            box-shadow: 0 2px 8px rgba(236,72,153,0.3);
        }}
        .copy-link:hover {{ background-color: #f43f5e; }}
        .open-link {{
            background-color: #2a1822; color: #fbcfe8; padding: 6px 9px; border-radius: 6px;
            font-size: 0.80rem; text-decoration: none; font-weight: 600; border: 1px solid #4a2335;
        }}
        .open-link:hover {{ background-color: #3d1f2f; }}
    </style></head>
    <body>
    {"".join(rows_html_parts)}
    <script>
    function copyUrl(id, url) {{
        var btn = document.getElementById("btn_" + id);
        function markCopied() {{
            btn.innerText = "Copied!";
            btn.style.backgroundColor = "#ffb7c5";
            btn.style.color = "#4a1525";
            setTimeout(function() {{
                btn.innerText = "Copy Link";
                btn.style.backgroundColor = "#ec4899";
                btn.style.color = "white";
            }}, 1800);
        }}
        if (navigator.clipboard && navigator.clipboard.writeText) {{
            navigator.clipboard.writeText(url).then(markCopied).catch(function() {{
                fallbackCopy(url, markCopied);
            }});
        }} else {{
            fallbackCopy(url, markCopied);
        }}
    }}
    function fallbackCopy(text, cb) {{
        var ta = document.createElement("textarea");
        ta.value = text; ta.style.position = "fixed"; ta.style.left = "-9999px";
        document.body.appendChild(ta); ta.select();
        try {{ if (document.execCommand("copy")) cb(); }} catch (e) {{}}
        document.body.removeChild(ta);
    }}
    </script>
    </body></html>
    """
    height = len(event_markets) * 76 + 8
    return doc, height


# ==========================================
# STREAMLIT UI
# ==========================================
st.set_page_config(page_title=f"PolyWeather Limit Hunter v{VERSION}", page_icon="🎯", layout="wide")
st.markdown("<div id='top'></div>", unsafe_allow_html=True)

if "config_loaded" not in st.session_state:
    st.session_state.current_config = ConfigManager.load_saved_config()
    st.session_state.selected_cities = list(st.session_state.current_config.get("selected_cities", DEFAULT_FAVORITE_CITIES))
    st.session_state.excluded_cities = list(st.session_state.current_config.get("excluded_cities", DEFAULT_CONFIG["excluded_cities"]))
    st.session_state.ordered_markets = list(st.session_state.current_config.get("ordered_markets", []))
    st.session_state.checked_markets = list(st.session_state.current_config.get("checked_markets", []))
    st.session_state.scan_results = None
    st.session_state.config_loaded = True

config = st.session_state.current_config

st.markdown("""
<style>
    .main, .stApp { background-color: #120b0e; }
    header { background-color: #1c1116 !important; border-bottom: 1px solid #4a2335; }
    .filter-box { background-color: #1c1116; padding: 18px; border-radius: 12px; border: 1px solid #4a2335; margin-bottom: 18px; box-shadow: 0 4px 15px rgba(236,72,153,0.1); }
    .type-panel { background-color: #170d12; border: 1px solid #3d1b2b; border-radius: 10px; padding: 14px; margin-top: 5px; }
    .result-card { background-color: #1c1116; border: 1px solid #4a2335; border-radius: 12px; padding: 14px; margin-bottom: 14px; }
    .city-header { color: #fbcfe8; font-size: 1.15rem; font-weight: bold; margin-bottom: 8px; display: flex; justify-content: space-between; align-items: center; }
    a[href="#top"] {
        position: fixed; bottom: 65px; right: 20px; background-color: #ec4899; color: white !important;
        padding: 9px 16px; border-radius: 50px; text-decoration: none; font-weight: bold; z-index: 1000;
        box-shadow: 0 4px 15px rgba(236,72,153,0.4);
    }
    a[href="#top"]:hover { background-color: #f43f5e; text-decoration: none; }
</style>
""", unsafe_allow_html=True)

with st.container():
    st.markdown('<div class="filter-box">', unsafe_allow_html=True)
    all_city_names = sorted([c["name"] for c in CITIES_DATA])
    st.session_state.selected_cities = [c for c in st.session_state.selected_cities if c not in st.session_state.excluded_cities]

    exclude_options = [c for c in all_city_names if c not in st.session_state.selected_cities]
    excluded_cities = st.multiselect(
        "EXCLUDE CITIES (BLACKLIST)",
        exclude_options,
        default=[c for c in st.session_state.excluded_cities if c in exclude_options],
    )
    st.session_state.excluded_cities = excluded_cities

    p1, p2, p3, p4, p5, p6 = st.columns([1.1, 1.1, 1.0, 0.9, 1.3, 1.2])
    with p1:
        if st.button("Morning Cities", use_container_width=True):
            st.session_state.selected_cities = [c for c in DEFAULT_FAVORITE_CITIES if c not in st.session_state.excluded_cities]
            st.session_state.current_config["selected_cities"] = st.session_state.selected_cities
            ConfigManager.save_config_to_file(st.session_state.current_config)
            st.rerun()
    with p2:
        if st.button("Evening Cities", use_container_width=True):
            morning_set = set(DEFAULT_FAVORITE_CITIES)
            st.session_state.selected_cities = [c["name"] for c in CITIES_DATA if c["name"] not in morning_set and c["name"] not in st.session_state.excluded_cities]
            st.session_state.current_config["selected_cities"] = st.session_state.selected_cities
            ConfigManager.save_config_to_file(st.session_state.current_config)
            st.rerun()
    with p3:
        if st.button("All Active", use_container_width=True):
            st.session_state.selected_cities = [c for c in all_city_names if c not in st.session_state.excluded_cities]
            st.session_state.current_config["selected_cities"] = st.session_state.selected_cities
            ConfigManager.save_config_to_file(st.session_state.current_config)
            st.rerun()
    with p4:
        if st.button("Clear All", use_container_width=True):
            st.session_state.selected_cities = []
            st.session_state.current_config["selected_cities"] = []
            ConfigManager.save_config_to_file(st.session_state.current_config)
            st.rerun()
    with p5:
        st.button("🧹 Reset Memory", use_container_width=True, on_click=ConfigManager.clear_all_flags, help="Xóa cờ Checked và Ordered")
    with p6:
        if st.button("🔄 Reset Defaults", use_container_width=True, help="Khôi phục toàn bộ cài đặt gốc"):
            st.session_state.current_config = json.loads(json.dumps(DEFAULT_CONFIG))
            st.session_state.selected_cities = list(DEFAULT_CONFIG["selected_cities"])
            st.session_state.excluded_cities = list(DEFAULT_CONFIG["excluded_cities"])
            st.session_state.ordered_markets = []
            st.session_state.checked_markets = []
            for k in [
                "chk_scan_highest", "chk_h_no", "num_h_min_no", "num_h_max_no", "chk_h_gap", "num_h_top_k", "num_h_gap",
                "chk_scan_lowest", "chk_l_no", "num_l_min_no", "num_l_max_no", "chk_l_gap", "num_l_top_k", "num_l_gap",
                "inp_wallet", "num_ev_cap", "num_min_depth", "num_max_spread", "chk_hide_exp", "sel_sort_mode",
            ]:
                st.session_state.pop(k, None)
            ConfigManager.save_config_to_file(st.session_state.current_config)
            st.toast("Đã khôi phục cài đặt mặc định!", icon="🔄")
            st.rerun()

    city_names = [c for c in all_city_names if c not in st.session_state.excluded_cities]
    selected_cities = st.multiselect(
        "SELECT CITIES TO SCAN",
        city_names,
        default=[c for c in st.session_state.selected_cities if c in city_names],
    )
    st.session_state.selected_cities = selected_cities

    d_col, s_col = st.columns([2.2, 1.3])
    with d_col:
        date_options = ["Yesterday", "Today", "Tomorrow", "Day After Tomorrow"]
        saved_dates = [d for d in config.get("selected_dates", ["Yesterday", "Today"]) if d in date_options]
        selected_dates = st.multiselect("SELECT DATES (THEO NGÀY VN UTC+7)", date_options, default=saved_dates)
    with s_col:
        sort_options = ["Gần Resolve nhất", "Daily Yield (%/ngày) cao nhất", "Net ROI (%) cao nhất"]
        cur_sort = config.get("sort_mode", "Gần Resolve nhất")
        sort_mode = st.selectbox("SẮP XẾP KÈO", sort_options, index=sort_options.index(cur_sort) if cur_sort in sort_options else 0, key="sel_sort_mode")

    # Preset dải giá nhanh (không ép cứng)
    pr_lbl, pr1, pr2, pr3 = st.columns([1.4, 1.2, 1.2, 1.2])
    pr_lbl.markdown("<p style='color:#9d8590; font-size:0.8rem; margin-top:8px'><b>Preset dải giá NO:</b></p>", unsafe_allow_html=True)
    if pr1.button("Full 80–99.9¢", use_container_width=True):
        st.session_state.num_h_min_no = st.session_state.num_l_min_no = 80.0
        st.session_state.num_h_max_no = st.session_state.num_l_max_no = 99.9
        st.rerun()
    if pr2.button("Sweet Spot 98–99.5¢", use_container_width=True, help="Dải đạt ~0.52%/ngày trên lịch sử ví (chỉ tham chiếu)"):
        st.session_state.num_h_min_no = st.session_state.num_l_min_no = 98.0
        st.session_state.num_h_max_no = st.session_state.num_l_max_no = 99.5
        st.rerun()
    if pr3.button("Ultra-Tail 99.5–99.9¢", use_container_width=True, help="Dải đuôi cực sát (chú ý hiệu suất vốn & min size)"):
        st.session_state.num_h_min_no = st.session_state.num_l_min_no = 99.5
        st.session_state.num_h_max_no = st.session_state.num_l_max_no = 99.9
        st.rerun()

    st.markdown("<hr style='border: 1px solid #3d1b2b; margin: 12px 0;'>", unsafe_allow_html=True)

    col_high, col_low = st.columns(2)
    with col_high:
        st.markdown('<div class="type-panel">', unsafe_allow_html=True)
        scan_highest = st.checkbox("🔥 SCAN HIGHEST MARKETS", value=config.get("scan_highest", True), key="chk_scan_highest")
        st.markdown("<p style='font-weight: 600; color: #f85149; font-size: 0.85rem; margin: 5px 0 2px;'>HIGHEST NO PRICE (MIN - MAX ¢)</p>", unsafe_allow_html=True)
        h_no1, h_no2, h_no3 = st.columns([0.6, 1.2, 1.2])
        with h_no1:
            h_filter_no = st.checkbox("Lọc giá", value=config.get("h_filter_no", True), label_visibility="collapsed", key="chk_h_no", disabled=not scan_highest)
        with h_no2:
            h_min_p_no = st.number_input("MIN", min_value=0.0, max_value=100.0, value=float(config.get("h_min_p_no", 80.0)), step=0.1, format="%.1f", label_visibility="collapsed", key="num_h_min_no", disabled=not scan_highest)
        with h_no3:
            h_max_p_no = st.number_input("MAX", min_value=0.0, max_value=100.0, value=float(config.get("h_max_p_no", 99.9)), step=0.1, format="%.1f", label_visibility="collapsed", key="num_h_max_no", disabled=not scan_highest)
        st.markdown(f"<p style='color:#9d8590; font-size:0.7rem; margin-top:-8px'>(Ask trong [{h_min_p_no:.1f}¢, {h_max_p_no:.1f}¢]: Mua ngay | Bid trong [{h_min_p_no:.1f}¢, {h_max_p_no:.1f}¢): Kê Limit)</p>", unsafe_allow_html=True)

        st.markdown("<p style='font-weight: 600; color: #e3b341; font-size: 0.85rem; margin: 10px 0 2px;'>HIGHEST GAP FILTER</p>", unsafe_allow_html=True)
        h_g1, h_g2, h_g3 = st.columns([0.6, 1.2, 1.2])
        with h_g1:
            h_gap_filter_enabled = st.checkbox("Gap H", value=config.get("h_gap_filter_enabled", True), label_visibility="collapsed", key="chk_h_gap", disabled=not scan_highest)
        with h_g2:
            h_gap_top_k = st.number_input("Top K H", min_value=1, max_value=5, value=int(config.get("h_gap_top_k", 2)), step=1, label_visibility="collapsed", key="num_h_top_k", disabled=not scan_highest)
        with h_g3:
            h_gap_value = st.number_input("Gap Val H", min_value=1, max_value=10, value=int(config.get("h_gap_value", 4)), step=1, label_visibility="collapsed", key="num_h_gap", disabled=not scan_highest)
        st.markdown(f"<p style='color:#9d8590; font-size:0.7rem; margin-top:-8px'>(Né ±{h_gap_value} ô từ Top {h_gap_top_k} đỉnh xác suất hợp nhất)</p>", unsafe_allow_html=True)
        st.markdown('</div>', unsafe_allow_html=True)

    with col_low:
        st.markdown('<div class="type-panel">', unsafe_allow_html=True)
        scan_lowest = st.checkbox("❄️ SCAN LOWEST MARKETS", value=config.get("scan_lowest", True), key="chk_scan_lowest")
        st.markdown("<p style='font-weight: 600; color: #f85149; font-size: 0.85rem; margin: 5px 0 2px;'>LOWEST NO PRICE (MIN - MAX ¢)</p>", unsafe_allow_html=True)
        l_no1, l_no2, l_no3 = st.columns([0.6, 1.2, 1.2])
        with l_no1:
            l_filter_no = st.checkbox("Lọc giá L", value=config.get("l_filter_no", True), label_visibility="collapsed", key="chk_l_no", disabled=not scan_lowest)
        with l_no2:
            l_min_p_no = st.number_input("MIN L", min_value=0.0, max_value=100.0, value=float(config.get("l_min_p_no", 80.0)), step=0.1, format="%.1f", label_visibility="collapsed", key="num_l_min_no", disabled=not scan_lowest)
        with l_no3:
            l_max_p_no = st.number_input("MAX L", min_value=0.0, max_value=100.0, value=float(config.get("l_max_p_no", 99.9)), step=0.1, format="%.1f", label_visibility="collapsed", key="num_l_max_no", disabled=not scan_lowest)
        st.markdown(f"<p style='color:#9d8590; font-size:0.7rem; margin-top:-8px'>(Ask trong [{l_min_p_no:.1f}¢, {l_max_p_no:.1f}¢]: Mua ngay | Bid trong [{l_min_p_no:.1f}¢, {l_max_p_no:.1f}¢): Kê Limit)</p>", unsafe_allow_html=True)

        st.markdown("<p style='font-weight: 600; color: #e3b341; font-size: 0.85rem; margin: 10px 0 2px;'>LOWEST GAP FILTER</p>", unsafe_allow_html=True)
        l_g1, l_g2, l_g3 = st.columns([0.6, 1.2, 1.2])
        with l_g1:
            l_gap_filter_enabled = st.checkbox("Gap L", value=config.get("l_gap_filter_enabled", True), label_visibility="collapsed", key="chk_l_gap", disabled=not scan_lowest)
        with l_g2:
            l_gap_top_k = st.number_input("Top K L", min_value=1, max_value=5, value=int(config.get("l_gap_top_k", 1)), step=1, label_visibility="collapsed", key="num_l_top_k", disabled=not scan_lowest)
        with l_g3:
            l_gap_value = st.number_input("Gap Val L", min_value=1, max_value=10, value=int(config.get("l_gap_value", 3)), step=1, label_visibility="collapsed", key="num_l_gap", disabled=not scan_lowest)
        st.markdown(f"<p style='color:#9d8590; font-size:0.7rem; margin-top:-8px'>(Né ±{l_gap_value} ô từ Top {l_gap_top_k} đỉnh xác suất hợp nhất)</p>", unsafe_allow_html=True)
        st.markdown('</div>', unsafe_allow_html=True)

    with st.expander("🛡️ Quản trị rủi ro, Thanh khoản USD & Đồng bộ ví OPEN (Data API v2)", expanded=False):
        r1, r2, r3, r4, r5 = st.columns([2.2, 1.0, 1.0, 1.0, 1.0])
        with r1:
            wallet_address = st.text_input("Địa chỉ ví Polymarket (0x... - tùy chọn)", value=config.get("wallet_address", ""), placeholder="0x... để tự gắn nhãn HELD & tính trần sự kiện", key="inp_wallet")
        with r2:
            max_event_cap_usd = st.number_input("Cảnh báo vốn/Sự kiện ($)", min_value=10.0, max_value=5000.0, value=float(config.get("max_event_cap_usd", 150.0)), step=10.0, key="num_ev_cap")
        with r3:
            min_depth_usd = st.number_input("Min Depth ($)", min_value=0.0, max_value=5000.0, value=float(config.get("min_depth_usd", 10.0)), step=5.0, key="num_min_depth")
        with r4:
            max_spread_cents = st.number_input("Max Spread (¢)", min_value=0.1, max_value=100.0, value=float(config.get("max_spread_cents", 20.0)), step=0.5, key="num_max_spread")
        with r5:
            st.markdown("<div style='height:26px'></div>", unsafe_allow_html=True)
            hide_expired = st.checkbox("Ẩn đã hết hạn", value=bool(config.get("hide_expired", False)), key="chk_hide_exp")

    st.markdown("---")
    col_msg, col_toggle, col_save, col_btn = st.columns([2.0, 1.2, 1.0, 1.1])
    with col_msg:
        st.markdown("<p style='color:#9d8590; font-size:0.86rem; margin-top:8px'>🚀 <b>Hunter v2.0:</b> Net ROI đã trừ phí Weather Taker 1% cho <b>BUY NOW</b> • Depth tính bằng <b>USD thực</b> • Tự động DST.</p>", unsafe_allow_html=True)
    with col_toggle:
        st.markdown("<div style='margin-top: 5px;'></div>", unsafe_allow_html=True)
        only_buy_now = st.toggle("⚡ Chỉ kèo vào luôn", value=False)

    def build_current_cfg() -> dict[str, Any]:
        return {
            "scan_highest": scan_highest,
            "h_filter_no": h_filter_no,
            "h_min_p_no": h_min_p_no,
            "h_max_p_no": h_max_p_no,
            "h_gap_filter_enabled": h_gap_filter_enabled,
            "h_gap_top_k": int(h_gap_top_k),
            "h_gap_value": int(h_gap_value),
            "scan_lowest": scan_lowest,
            "l_filter_no": l_filter_no,
            "l_min_p_no": l_min_p_no,
            "l_max_p_no": l_max_p_no,
            "l_gap_filter_enabled": l_gap_filter_enabled,
            "l_gap_top_k": int(l_gap_top_k),
            "l_gap_value": int(l_gap_value),
            "wallet_address": wallet_address.strip(),
            "max_event_cap_usd": float(max_event_cap_usd),
            "min_depth_usd": float(min_depth_usd),
            "max_spread_cents": float(max_spread_cents),
            "hide_expired": bool(hide_expired),
            "sort_mode": sort_mode,
            "selected_dates": selected_dates,
            "selected_cities": selected_cities,
            "excluded_cities": excluded_cities,
            "ordered_markets": list(st.session_state.ordered_markets),
            "checked_markets": list(st.session_state.checked_markets),
        }

    with col_save:
        if st.button("💾 Lưu Cài Đặt", use_container_width=True):
            st.session_state.current_config = build_current_cfg()
            ConfigManager.save_config_to_file(st.session_state.current_config)
            st.toast("✅ Đã lưu thông số thành công!", icon="💾")
    with col_btn:
        search_clicked = st.button("Search Markets", type="primary", use_container_width=True)
    st.markdown('</div>', unsafe_allow_html=True)

if search_clicked:
    if not scan_highest and not scan_lowest:
        st.warning("Vui lòng chọn ít nhất một loại market (Highest hoặc Lowest).")
    elif not selected_dates:
        st.warning("Vui lòng chọn ít nhất một ngày để quét.")
    else:
        st.session_state.current_config = build_current_cfg()
        ConfigManager.save_config_to_file(st.session_state.current_config)

        highest_cfg = {
            "enabled": scan_highest,
            "filter_no": h_filter_no,
            "min_p_no": h_min_p_no,
            "max_p_no": h_max_p_no,
            "gap_filter_enabled": h_gap_filter_enabled,
            "gap_top_k": int(h_gap_top_k),
            "gap_value": int(h_gap_value),
        }
        lowest_cfg = {
            "enabled": scan_lowest,
            "filter_no": l_filter_no,
            "min_p_no": l_min_p_no,
            "max_p_no": l_max_p_no,
            "gap_filter_enabled": l_gap_filter_enabled,
            "gap_top_k": int(l_gap_top_k),
            "gap_value": int(l_gap_value),
        }
        global_cfg = {
            "wallet_address": wallet_address.strip(),
            "min_depth_usd": float(min_depth_usd),
            "max_spread_cents": float(max_spread_cents),
            "hide_expired": bool(hide_expired),
        }

        with st.spinner("Đang quét sổ lệnh Polymarket & tính hiệu suất vốn..."):
            matches, status_log, wallet_err = asyncio.run(MarketScanner.run_scan(
                highest_cfg, lowest_cfg, global_cfg,
                selected_cities, excluded_cities, selected_dates,
            ))
            st.session_state.scan_results = {
                "matches": matches,
                "status_log": status_log,
                "wallet_err": wallet_err,
            }

if st.session_state.scan_results is not None:
    scan_data = st.session_state.scan_results
    if scan_data.get("wallet_err"):
        st.warning(f"⚠️ Đồng bộ ví: {scan_data['wallet_err']}")

    results = scan_data["matches"]
    status_log = scan_data["status_log"]

    actual_scanned_list = [c["name"] for c in CITIES_DATA if c.get("status") == "active" and c["name"] not in excluded_cities]
    if selected_cities:
        actual_scanned_list = [c for c in actual_scanned_list if c in selected_cities]
    total_scanned_cities = len(actual_scanned_list)

    df = pd.DataFrame(results) if results else pd.DataFrame()
    if only_buy_now and not df.empty:
        df = df[df["TargetType"] == "MARKET_BUY"].copy()

    if not df.empty:
        df["Priority"] = df["TargetType"].apply(lambda x: 0 if x == "MARKET_BUY" else 1)
        if sort_mode == "Daily Yield (%/ngày) cao nhất":
            df = df.sort_values(by=["DailyYield_Pct", "Priority", "SecondsUntilResolve"], ascending=[False, True, True])
            sorted_cities = df.groupby("City")["DailyYield_Pct"].max().sort_values(ascending=False).index.tolist()
        elif sort_mode == "Net ROI (%) cao nhất":
            df = df.sort_values(by=["NetROI_Pct", "Priority", "SecondsUntilResolve"], ascending=[False, True, True])
            sorted_cities = df.groupby("City")["NetROI_Pct"].max().sort_values(ascending=False).index.tolist()
        else:
            df = df.sort_values(by=["SecondsUntilResolve", "Priority", "DailyYield_Pct"], ascending=[True, True, False])
            sorted_cities = (
                df.groupby("City")
                .agg({"SecondsUntilResolve": "min", "DailyYield_Pct": "max"})
                .sort_values(by=["SecondsUntilResolve", "DailyYield_Pct"], ascending=[True, False])
                .index.tolist()
            )
    else:
        sorted_cities = []

    matched_cities_count = len(sorted_cities)

    # Phân loại chính xác thành phố không khớp (không còn báo đỏ giả do thiếu 1 nhánh lowest 404)
    log_df = pd.DataFrame(status_log) if status_log else pd.DataFrame(columns=["city", "type", "date", "state"])
    api_err_cities: list[str] = []
    no_mkt_cities: list[str] = []
    filtered_cities_list: list[str] = []
    for c in actual_scanned_list:
        if c in sorted_cities:
            continue
        sub_log = log_df[log_df["city"] == c] if not log_df.empty else pd.DataFrame()
        states = set(sub_log["state"].tolist()) if not sub_log.empty else set()
        if "API_ERROR" in states:
            api_err_cities.append(c)
        elif "FILTERED" in states or "CLOSED" in states or "EXPIRED" in states:
            filtered_cities_list.append(c)
        else:
            no_mkt_cities.append(c)

    col_title, col_badges = st.columns([1.7, 2.5])
    with col_title:
        badge_color = "#ec4899" if matched_cities_count > 0 else "#f85149"
        buy_now_cnt = int((df["TargetType"] == "MARKET_BUY").sum()) if not df.empty else 0
        limit_cnt = int((df["TargetType"] == "LIMIT_BID").sum()) if not df.empty else 0
        st.markdown(
            f"### Hunt Results <span style='background:{badge_color}; padding:2px 10px; border-radius:10px; font-size:0.8rem'>{matched_cities_count}/{total_scanned_cities} Cities</span> "
            f"<span style='background:#0d4429; color:#3fb950; padding:2px 8px; border-radius:8px; font-size:0.75rem'>⚡ {buy_now_cnt} Buy</span> "
            f"<span style='background:#3a2d0c; color:#e3b341; padding:2px 8px; border-radius:8px; font-size:0.75rem'>🎯 {limit_cnt} Limit</span>",
            unsafe_allow_html=True,
        )
        if st.session_state.ordered_markets:
            ordered_summary = []
            for item in st.session_state.ordered_markets:
                m_ord = re.search(r"(Highest|Lowest)\s+temperature\s+in\s+(.+?)\s+on\b", item)
                ordered_summary.append(f"{m_ord.group(2)} ({m_ord.group(1)[:4].upper()})" if m_ord else item[:18] + "...")
            st.markdown(f"<p style='color:#3fb950; font-size:0.85rem; margin-top:6px; margin-bottom:0;'><b>🟢 Ordered:</b> {', '.join(ordered_summary)}</p>", unsafe_allow_html=True)
        else:
            st.markdown("<p style='color:#9d8590; font-size:0.85rem; margin-top:6px; margin-bottom:0;'><b>🟢 Ordered:</b> None</p>", unsafe_allow_html=True)

    with col_badges:
        badges_html = ""
        if filtered_cities_list:
            badges_html += "<span style='color:#e3b341; font-size:0.82rem; font-weight:bold; margin-right:5px;'>🟡 FILTERED:</span>"
            for c in sorted(filtered_cities_list):
                badges_html += f"<span style='background:#3a2d0c; color:#e3b341; padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold; margin:0 5px 4px 0; border:1px solid #e3b341; display:inline-block;'>{c}</span>"
        if no_mkt_cities:
            badges_html += "<span style='color:#9ca3af; font-size:0.82rem; font-weight:bold; margin:0 5px 0 8px;'>⚪ NO MARKET:</span>"
            for c in sorted(no_mkt_cities):
                badges_html += f"<span style='background:#1f2937; color:#9ca3af; padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold; margin:0 5px 4px 0; border:1px solid #4b5563; display:inline-block;'>{c}</span>"
        if api_err_cities:
            badges_html += "<span style='color:#f85149; font-size:0.82rem; font-weight:bold; margin:0 5px 0 8px;'>🔴 API ERROR:</span>"
            for c in sorted(api_err_cities):
                badges_html += f"<span style='background:#490e15; color:#f85149; padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold; margin:0 5px 4px 0; border:1px solid #f85149; display:inline-block;'>{c}</span>"
        if not badges_html:
            badges_html = "<span style='color:#ec4899; font-size:0.85rem; font-style:italic; font-weight:bold;'>✅ All selected cities matched!</span>"
        st.markdown(f"<div style='margin-top: 8px;'>{badges_html}</div>", unsafe_allow_html=True)

    if not df.empty:
        for city_name in sorted_cities:
            city_results = df[df["City"] == city_name]
            local_clk = city_results.iloc[0]["LocalClock"]
            with st.container():
                st.markdown(
                    f"<div class='result-card'><div class='city-header'><span>{html.escape(city_name)}</span>"
                    f"<span style='font-size:0.82rem; color:#9d8590; font-weight:normal;'>🕒 Local {local_clk}</span></div>",
                    unsafe_allow_html=True,
                )

                for event_title in city_results["EventTitle"].unique():
                    event_markets = city_results[city_results["EventTitle"] == event_title]
                    time_left_str = event_markets.iloc[0]["TimeLeftDisplay"]
                    ev_open_usd = sf(event_markets.iloc[0].get("Event_Open_USD"))

                    if time_left_str:
                        t_style = (
                            "background:#490e15; color:#f85149; border:1px solid #f85149;"
                            if "hết hạn" in time_left_str
                            else "background:#26161f; color:#f472b6; border:1px solid #4a2335;"
                        )
                        time_tag = f" &nbsp;<span style='{t_style} padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold;'>⏳ {time_left_str}</span>"
                    else:
                        time_tag = ""

                    exp_tag = ""
                    if ev_open_usd > 0.01:
                        over_cap = ev_open_usd >= max_event_cap_usd
                        e_style = (
                            "background:#490e15; color:#fca5a5; border:1px solid #ef4444;"
                            if over_cap
                            else "background:#113a26; color:#4ade80; border:1px solid #22c55e;"
                        )
                        warn_ico = "⚠️ VƯỢT TRẦN " if over_cap else "💼 Ví đang giữ "
                        exp_tag = f" &nbsp;<span style='{e_style} padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold;'>{warn_ico}${ev_open_usd:,.1f}</span>"

                    is_ordered = event_title in st.session_state.ordered_markets
                    is_checked = event_title in st.session_state.checked_markets

                    if is_ordered:
                        title_color = "#3fb950"
                        badge = " &nbsp;<span style='background:#14472c; color:#3fb950; padding:2px 6px; border-radius:4px; font-size:0.74rem; font-weight:bold;'>🟢 ORDERED</span>"
                        row_bg = "background-color:#0d2a1a; border:1px solid #3fb950;"
                    elif is_checked:
                        title_color = "#e3b341"
                        badge = " &nbsp;<span style='background:#3a2d0c; color:#e3b341; padding:2px 6px; border-radius:4px; font-size:0.74rem; font-weight:bold;'>🟡 CHECKED</span>"
                        row_bg = "background-color:#211b0a; border:1px solid #e3b341;"
                    else:
                        title_color = "#e6edf3"
                        badge = ""
                        row_bg = "background-color:#170d12; border-bottom:1px solid #4a2335;"

                    title_col, check_btn_col, order_btn_col = st.columns([4.2, 0.9, 0.9])
                    with title_col:
                        st.markdown(
                            f"<div style='color:{title_color}; font-size:0.94rem; margin:5px 0 6px; font-weight:bold;'>"
                            f"{html.escape(event_title)}{time_tag}{exp_tag}{badge}</div>",
                            unsafe_allow_html=True,
                        )
                    with check_btn_col:
                        st.button(
                            "Uncheck" if is_checked else "Checked ✔",
                            key=f"chk_{event_title}",
                            on_click=ConfigManager.toggle_checked_status,
                            args=(event_title,),
                            use_container_width=True,
                        )
                    with order_btn_col:
                        st.button(
                            "Cancel Order" if is_ordered else "Order 🚀",
                            key=f"btn_{event_title}",
                            on_click=ConfigManager.toggle_ordered_status,
                            args=(event_title,),
                            use_container_width=True,
                        )

                    group_html, group_height = render_event_rows_html(event_markets, row_bg)
                    st.components.v1.html(group_html, height=group_height)

                st.markdown("</div>", unsafe_allow_html=True)
    else:
        st.warning("Không có market nào khớp điều kiện lọc.")

    st.markdown("[↑ Back to Top](#top)")
else:
    st.info("Chọn thành phố, ngày và bộ lọc, sau đó bấm 'Search Markets' để bắt đầu.")
