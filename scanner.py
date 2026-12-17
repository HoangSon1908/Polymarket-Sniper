"""PolyWeather Limit Hunter v2.5 — Zero-Bid Ghost Fix & Peak Transparency Edition.
Vá lỗi nghiêm trọng phát hiện trên Houston Lowest 06/12 (49°F $0 Vol / Buy No -- bị Gamma báo 90%):
1. Vá gốc get_bracket_prob_info():
   - Khi một ô có spread rộng (> 10¢) nhưng KHÔNG CÓ người mua YES nào (eff_yes_bid == 0, tức Buy No --),
     Gamma outcomePrices thường phản chiếu trực tiếp giá Ask treo 1 chiều (vd $0 Vol, Buy Yes 90¢ -> 90%).
     Bản v2.5 ép các ô không có eff_yes_bid (ở spread > 10¢) về 0.0%, và chỉ tin Gamma khi vol > 0.
2. Vá lỗi Fail-Open của Gap Filter:
   - Khi bật Gap Filter mà cả sự kiện không có đỉnh nào có thanh khoản Bid thực (top_bracket_indices rỗng
     hoặc max(eff_yes_bid) < 5¢), mặc định FAIL-CLOSED (chặn sự kiện thay vì thả lọt không lọc).
3. Minh bạch điểm neo Gap ngay trên tiêu đề sự kiện:
   - Hiển thị rõ `🎯 Đỉnh: ...` (các ô Top K mà tool đang lấy làm mốc đo GAP) để kiểm chứng bằng mắt trong 1 giây.
   - Gắn cảnh báo `⚠️ Sổ thưa (ΣBid XX¢)` nếu tổng YES Bid toàn sự kiện < 30¢ (thị trường chưa định giá rõ).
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
VERSION = "2.5"
CONFIG_FILE = "config.json"
GAMMA_URL = "https://gamma-api.polymarket.com/events/slug"
CLOB_URL = "https://clob.polymarket.com"
DATA_API_V2_POS = "https://data-api.polymarket.com/v2/positions"

DEFAULT_WALLET = os.getenv("DEFAULT_WALLET", "0x474d6503cd4867d611b012ed6c8a6faaaf5e6b5f")
DEFAULT_CONCURRENCY = 16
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
    "scan_highest": True,
    "h_filter_no": True,
    "h_min_p_no": 95.0,
    "h_max_p_no": 99.9,
    "h_gap_filter_enabled": True,
    "h_gap_top_k": 2,
    "h_gap_value": 4,

    "scan_lowest": True,
    "l_filter_no": True,
    "l_min_p_no": 99.1,
    "l_max_p_no": 99.9,
    "l_gap_filter_enabled": False,
    "l_gap_top_k": 1,
    "l_gap_value": 3,

    "wallet_address": DEFAULT_WALLET,
    "max_event_cap_usd": 150.0,
    "min_depth_usd": 10.0,
    "only_buy_now": True,

    "selected_dates": ["Yesterday", "Today"],
    "selected_cities": DEFAULT_FAVORITE_CITIES.copy(),
    "excluded_cities": ["Lagos", "Hong Kong", "Jakarta", "Qingdao", "Denver"],
}


# ==========================================
# UTILITY HELPERS
# ==========================================
def sf(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or isinstance(val, (bool, dict, list)):
            return default
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def short_bracket_label(m: dict[str, Any]) -> str:
    """Trả về tên gọn của ô nhiệt độ (vd: '2°C or below', '84-85°F', '9°C')."""
    gtitle = str(m.get("groupItemTitle") or "").strip()
    if gtitle:
        return gtitle
    q = str(m.get("question") or "").strip()
    m_be = re.search(r"\bbe\s+(.+?)\s+on\s+", q, flags=re.IGNORECASE)
    if m_be:
        return m_be.group(1).strip()
    return q[:28] if q else "?"


def format_held_summary(items: list[tuple[str, float]]) -> str:
    """Định dạng danh sách ô đang giữ để hiển thị gọn trên tiêu đề sự kiện."""
    if not items:
        return ""
    if len(items) == 1:
        return items[0][0]
    return ", ".join(f"{lbl} (${cost:,.0f})" for lbl, cost in items)


# ==========================================
# OOP CLASS 1: QUẢN LÝ THỜI GIAN & DST (ZONEINFO)
# ==========================================
class CityTimeManager:
    """Quản lý múi giờ IANA (tự động DST) và đếm ngược đến 23:59:59 địa phương."""

    @classmethod
    def get_resolve_info(cls, city_name: str, date_str: str) -> tuple[float, str]:
        tz_name = CITY_TZ_MAP.get(city_name)
        if not tz_name:
            return float("inf"), ""
        try:
            tz = ZoneInfo(tz_name)
            city_now = datetime.now(timezone.utc).astimezone(tz)
            td = datetime.strptime(date_str, "%d/%m/%Y")
            resolve_time = datetime(td.year, td.month, td.day, 23, 59, 59, tzinfo=tz)

            total_seconds = (resolve_time - city_now).total_seconds()
            if total_seconds <= 0:
                return float("inf"), "Đã hết hạn"

            hours = int(total_seconds // 3600)
            minutes = int((total_seconds % 3600) // 60)
            disp = f"còn {hours}h {minutes:02d}m" if hours > 0 else f"còn {minutes}m"
            return total_seconds, disp
        except Exception:
            return float("inf"), ""


# ==========================================
# OOP CLASS 2: QUẢN LÝ CỜ CHECKED / ORDERED TRONG PHIÊN
# ==========================================
class StateManager:
    """Lưu cờ Checked/Ordered tự động vào config.json và tự dọn cờ ngày cũ (>1 ngày)."""

    @staticmethod
    def _prune_old_flags(flags: list[str]) -> list[str]:
        cutoff = (datetime.now(VN_TZ) - timedelta(days=1)).date()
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
    def load_flags(cls) -> tuple[list[str], list[str]]:
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                if isinstance(saved, dict):
                    return (
                        cls._prune_old_flags(saved.get("ordered_markets", [])),
                        cls._prune_old_flags(saved.get("checked_markets", [])),
                    )
            except Exception:
                pass
        return [], []

    @staticmethod
    def _save_flags() -> None:
        try:
            payload = {
                "ordered_markets": list(st.session_state.ordered_markets),
                "checked_markets": list(st.session_state.checked_markets),
            }
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    @classmethod
    def toggle_ordered(cls, event_title: str) -> None:
        if event_title in st.session_state.ordered_markets:
            st.session_state.ordered_markets.remove(event_title)
        else:
            st.session_state.ordered_markets.append(event_title)
            if event_title in st.session_state.checked_markets:
                st.session_state.checked_markets.remove(event_title)
        cls._save_flags()

    @classmethod
    def toggle_checked(cls, event_title: str) -> None:
        if event_title in st.session_state.checked_markets:
            st.session_state.checked_markets.remove(event_title)
        else:
            st.session_state.checked_markets.append(event_title)
            if event_title in st.session_state.ordered_markets:
                st.session_state.ordered_markets.remove(event_title)
        cls._save_flags()


# ==========================================
# OOP CLASS 3: ĐỒNG BỘ VÍ OPEN (DATA API V2 - CURSOR ONLY)
# ==========================================
class WalletExposureSync:
    """Kéo vị thế OPEN chuẩn Polymarket Data API v2 (Cursor-only), lập bản đồ thuần theo token_id."""

    @staticmethod
    async def fetch_open_positions(
        session: aiohttp.ClientSession, wallet: str
    ) -> tuple[dict[str, dict[str, float]], str]:
        addr = (wallet or "").strip()
        if not addr:
            return {}, ""
        if not EVM_ADDR_RE.match(addr):
            return {}, "Địa chỉ ví không đúng định dạng EVM (0x + 40 ký tự hex)."

        token_pos: dict[str, dict[str, float]] = {}
        cursor: str | None = None
        seen_cursors: set[str] = set()
        anchors = {"user": addr, "status": "OPEN"}

        try:
            for _ in range(10):
                params = {**anchors, "cursor": cursor} if cursor else {**anchors, "limit": 200}
                async with session.get(DATA_API_V2_POS, params=params) as resp:
                    if resp.status != 200:
                        return token_pos, f"Data API v2 trả mã {resp.status}"
                    payload = await resp.json()

                batch = payload if isinstance(payload, list) else (payload.get("data") or payload.get("results") or [])
                pag = payload.get("pagination") or {} if isinstance(payload, dict) else {}
                nxt = pag.get("next_cursor") or (payload.get("next_cursor") if isinstance(payload, dict) else None)
                has_more = bool(pag.get("has_more", bool(nxt)))

                if not batch:
                    break

                for pos in batch:
                    tid = str(pos.get("token_id") or pos.get("asset") or pos.get("asset_id") or "").strip()
                    shares = sf(pos.get("current_size") or pos.get("size") or pos.get("total_size"))
                    avg_p = sf(pos.get("avg_price") or pos.get("avgPrice"))
                    cost = sf(
                        pos.get("entry_cost_usdc")
                        or pos.get("total_cost_usdc")
                        or pos.get("initial_value")
                        or pos.get("initialValue")
                    )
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

                if not has_more or not nxt or nxt in seen_cursors:
                    break
                seen_cursors.add(nxt)
                cursor = nxt

            return token_pos, ""
        except Exception as e:
            return token_pos, f"Lỗi đồng bộ ví v2: {e}"


# ==========================================
# OOP CLASS 4: QUÉT & PHÂN TÍCH POLYMARKET
# ==========================================
class MarketScanner:
    """Phân tích bracket, gọi Gamma + CLOB có retry/timeout, đối chiếu vị thế OPEN theo từng ô nhiệt độ."""

    @staticmethod
    def parse_val(title: str) -> float:
        if not title:
            return 0.0
        text = str(title).lower()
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
    def get_bracket_prob_info(cls, m: dict[str, Any], books: dict[str, dict[str, Any]]) -> tuple[float, float]:
        """
        Trả về (prob_pct: 0..100, eff_yes_bid_cents: 0..100).
        Vá lỗi Houston 49°F ($0 Vol / Buy No -- / Gamma báo 90%):
        1. Spread hẹp (<= 10¢) hoặc sổ chéo: lấy trung điểm CLOB trực tiếp.
        2. Spread rộng (> 10¢) nhưng KHÔNG có bất kỳ người mua YES nào (eff_yes_bid == 0, tức Buy No --):
           không dùng Gamma outcomePrices (vì Gamma phản chiếu Ask 1 chiều) -> trả 0.0%.
        3. Khi có eff_yes_bid > 0:
           - Chỉ tin Gamma khi ô đó thực sự đã có volume giao dịch (vol > 0), và kẹp trong [eff_yes_bid, eff_yes_ask].
           - Nếu qua đủ 4 rào chắn 2 chiều thật (eff_yes_bid >= 3¢, vốn đặt >= $2, eff_yes_ask <= 92¢, spread <= 75¢):
             lấy max(clamped_gamma, midpoint) để bắt kịp cú nhảy giá METAR.
        """
        eff_yes_bid = 0.0
        eff_yes_ask = 1.0
        bid_cap_ge3 = 0.0
        try:
            tokens = json.loads(m.get("clobTokenIds", "[]"))
            if len(tokens) >= 2:
                yes_book = books.get(tokens[0], {})
                no_book = books.get(tokens[1], {})

                y_bids = [
                    (p, sz) for b in (yes_book.get("bids", []) or [])
                    if 0.0 < (p := sf(b.get("price"), -1.0)) < 1.0 and (sz := sf(b.get("size"), 0.0)) > 0.0
                ]
                y_asks = [
                    (p, sz) for a in (yes_book.get("asks", []) or [])
                    if 0.0 < (p := sf(a.get("price"), -1.0)) < 1.0 and (sz := sf(a.get("size"), 0.0)) > 0.0
                ]
                n_bids = [
                    (p, sz) for b in (no_book.get("bids", []) or [])
                    if 0.0 < (p := sf(b.get("price"), -1.0)) < 1.0 and (sz := sf(b.get("size"), 0.0)) > 0.0
                ]
                n_asks = [
                    (p, sz) for a in (no_book.get("asks", []) or [])
                    if 0.0 < (p := sf(a.get("price"), -1.0)) < 1.0 and (sz := sf(a.get("size"), 0.0)) > 0.0
                ]

                eff_yes_bid = max(
                    max((p for p, _ in y_bids), default=0.0),
                    max((1.0 - p for p, _ in n_asks), default=0.0),
                )
                eff_yes_ask = min(
                    min((p for p, _ in y_asks), default=1.0),
                    min((1.0 - p for p, _ in n_bids), default=1.0),
                )

                bid_cap_ge3 = (
                    sum(p * sz for p, sz in y_bids if p >= 0.03)
                    + sum(p * sz for p, sz in n_asks if p <= 0.97)
                )

                if eff_yes_ask < eff_yes_bid or (eff_yes_ask - eff_yes_bid) <= 0.10:
                    return ((eff_yes_bid + eff_yes_ask) / 2.0) * 100.0, eff_yes_bid * 100.0
        except Exception:
            pass

        # VÁ LỖI HOUSTON 49°F: Spread rộng (>10¢) mà eff_yes_bid == 0 (Buy No --) -> bỏ qua làm đỉnh
        if eff_yes_bid <= 0.0:
            return 0.0, 0.0

        vol = sf(m.get("volumeNum") or m.get("volume"), 0.0)
        gamma_pct = -1.0
        if vol > 0.0:
            gamma_pct = cls._parse_outcome_yes_prob(m)
            if gamma_pct < 0.0:
                ltp = sf(m.get("lastTradePrice"), -1.0)
                if 0.0 <= ltp <= 1.0:
                    gamma_pct = ltp * 100.0

        clamped = (
            max(eff_yes_bid, min(eff_yes_ask, gamma_pct / 100.0))
            if gamma_pct >= 0.0
            else eff_yes_bid
        )

        spread = eff_yes_ask - eff_yes_bid
        has_real_two_sided = (
            (eff_yes_bid >= 0.03)
            and (bid_cap_ge3 >= 2.0)
            and (eff_yes_ask <= 0.92)
            and (spread <= 0.75)
        )
        if has_real_two_sided:
            mid = (eff_yes_bid + eff_yes_ask) / 2.0
            return max(clamped, mid) * 100.0, eff_yes_bid * 100.0

        return clamped * 100.0, eff_yes_bid * 100.0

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
        matches_list: list[dict[str, Any]],
        status_log: list[dict[str, Any]],
    ) -> None:
        async with semaphore:
            slug = f"{m_type}-temperature-in-{city['polymarketCity']}-on-{date_info['slug']}"
            secs_left, time_disp = CityTimeManager.get_resolve_info(city["name"], date_info["display"])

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

            sorted_markets = sorted(markets, key=lambda m: cls.parse_val(m.get("groupItemTitle") or m.get("question")))

            book_reqs: list[dict[str, str]] = []
            market_tokens: dict[str, tuple[str, str]] = {}
            ev_no_open_usd = 0.0
            ev_yes_open_usd = 0.0
            ev_held_no_items: list[tuple[str, float]] = []
            ev_held_yes_items: list[tuple[str, float]] = []

            for m in sorted_markets:
                try:
                    tokens = json.loads(m.get("clobTokenIds", "[]"))
                except Exception:
                    tokens = []
                if len(tokens) < 2:
                    continue
                yes_id, no_id = str(tokens[0]), str(tokens[1])
                market_tokens[str(m.get("id"))] = (yes_id, no_id)
                book_reqs.extend([{"token_id": yes_id}, {"token_id": no_id}])

                lbl = short_bracket_label(m)
                if no_id in wallet_tokens:
                    c_no = wallet_tokens[no_id]["cost"]
                    ev_no_open_usd += c_no
                    ev_held_no_items.append((lbl, c_no))
                if yes_id in wallet_tokens:
                    c_yes = wallet_tokens[yes_id]["cost"]
                    ev_yes_open_usd += c_yes
                    ev_held_yes_items.append((lbl, c_yes))

            if not book_reqs:
                status_log.append({"city": city["name"], "type": m_type, "date": date_info["display"], "state": "NO_MARKET"})
                return

            b_code, books_data = await cls._request_json(session, "POST", f"{CLOB_URL}/books", json_body=book_reqs)
            if b_code != 200 or not isinstance(books_data, list):
                status_log.append({"city": city["name"], "type": m_type, "date": date_info["display"], "state": "API_ERROR"})
                return

            books = {str(b.get("asset_id")): b for b in books_data if isinstance(b, dict) and b.get("asset_id")}

            # Tính xác suất đỉnh & tổng YES Bid toàn sự kiện để kiểm tra độ định giá của thị trường
            bracket_stats: list[tuple[int, float, float]] = []
            sum_yes_bid_c = 0.0
            max_yes_bid_c = 0.0
            for i, m in enumerate(sorted_markets):
                p_pct, yb_c = cls.get_bracket_prob_info(m, books)
                sum_yes_bid_c += yb_c
                if yb_c > max_yes_bid_c:
                    max_yes_bid_c = yb_c
                if p_pct > 0.0:
                    bracket_stats.append((i, p_pct, yb_c))

            bracket_stats.sort(key=lambda x: (x[1], x[2]), reverse=True)
            top_k = int(type_cfg.get("gap_top_k", 2))
            top_items = bracket_stats[:top_k]
            top_bracket_indices = [x[0] for x in top_items]

            # VÁ LỖI FAIL-OPEN: Nếu bật Gap Filter mà cả sự kiện không có ô nào có YES Bid >= 5¢ -> chặn an toàn
            if type_cfg.get("gap_filter_enabled", True) and (not top_bracket_indices or max_yes_bid_c < 5.0):
                status_log.append({"city": city["name"], "type": m_type, "date": date_info["display"], "state": "FILTERED"})
                return

            peak_labels = [f"{short_bracket_label(sorted_markets[i])} ({p:.0f}%)" for i, p, _ in top_items]
            peak_summary = ", ".join(peak_labels)

            min_depth_usd = sf(global_cfg.get("min_depth_usd"), 0.0)
            ev_slug = str(event.get("slug", "")).strip()
            event_url = f"https://polymarket.com/event/{ev_slug}"
            ev_held_no_text = format_held_summary(ev_held_no_items)
            ev_held_yes_text = format_held_summary(ev_held_yes_items)

            event_has_match = False
            for idx, m in enumerate(sorted_markets):
                if m.get("closed") is True or m.get("active") is False or m.get("acceptingOrders") is False:
                    continue

                tpair = market_tokens.get(str(m.get("id")))
                if not tpair:
                    continue
                yes_id, no_id = tpair
                no_book = books.get(no_id, {})

                parsed_bids = [
                    (p, sz) for b in (no_book.get("bids", []) or [])
                    if 0.0 < (p := sf(b.get("price"), -1.0)) < 1.0 and (sz := sf(b.get("size"), 0.0)) > 0.0
                ]
                parsed_asks = [
                    (p, sz) for a in (no_book.get("asks", []) or [])
                    if 0.0 < (p := sf(a.get("price"), -1.0)) < 1.0 and (sz := sf(a.get("size"), 0.0)) > 0.0
                ]

                best_no_bid = max((p for p, _ in parsed_bids), default=None)
                best_no_ask = min((p for p, _ in parsed_asks), default=None)

                best_bid_usd = sum(p * sz for p, sz in parsed_bids if best_no_bid is not None and abs(p - best_no_bid) < 1e-6)
                best_ask_usd = sum(p * sz for p, sz in parsed_asks if best_no_ask is not None and abs(p - best_no_ask) < 1e-6)

                best_bid_cents = round(best_no_bid * 100.0, 2) if best_no_bid is not None else None
                best_ask_cents = round(best_no_ask * 100.0, 2) if best_no_ask is not None else None

                min_limit = sf(type_cfg.get("min_p_no"), 80.0)
                max_limit = sf(type_cfg.get("max_p_no"), 99.9)
                cum_ask_usd_in_band = sum(
                    p * sz for p, sz in parsed_asks
                    if (min_limit / 100.0 - 1e-6) <= p <= (max_limit / 100.0 + 1e-6)
                )

                if best_no_ask is not None and best_no_bid is not None:
                    spread_val = round((best_no_ask - best_no_bid) * 100.0, 1)
                    spread_str = f"Spread {spread_val:.1f}¢"
                else:
                    spread_str = "Spread —"

                min_gap_dist = min((max(0, abs(idx - ref_idx) - 1) for ref_idx in top_bracket_indices), default=None)
                if type_cfg.get("gap_filter_enabled", True):
                    if min_gap_dist is None or min_gap_dist < int(type_cfg.get("gap_value", 4)):
                        continue

                is_match = False
                matched_price_c = 100.0
                target_type = "LIMIT_BID"

                if not type_cfg.get("filter_no", True):
                    if best_ask_cents is not None:
                        is_match, matched_price_c, target_type = True, best_ask_cents, "MARKET_BUY"
                    elif best_bid_cents is not None:
                        is_match, matched_price_c, target_type = True, best_bid_cents, "LIMIT_BID"
                else:
                    if best_ask_cents is not None and (min_limit <= best_ask_cents <= max_limit) and cum_ask_usd_in_band >= min_depth_usd:
                        is_match, matched_price_c, target_type = True, best_ask_cents, "MARKET_BUY"
                    elif best_bid_cents is not None and (min_limit <= best_bid_cents < max_limit) and best_bid_usd >= min_depth_usd:
                        is_match, matched_price_c, target_type = True, best_bid_cents, "LIMIT_BID"

                if not is_match:
                    continue

                event_has_match = True
                held_no_usd = wallet_tokens[no_id]["cost"] if no_id in wallet_tokens else 0.0
                held_yes_usd = wallet_tokens[yes_id]["cost"] if yes_id in wallet_tokens else 0.0
                mkt_slug = str(m.get("slug", "")).strip()
                mkt_url = f"https://polymarket.com/event/{ev_slug}/{mkt_slug}" if (mkt_slug and mkt_slug != ev_slug) else event_url

                matches_list.append({
                    "City": city["name"],
                    "Date": date_info["display"],
                    "Type": "Highest" if m_type == "highest" else "Lowest",
                    "Market": short_bracket_label(m),
                    "NO_Bid_Display": f"{best_bid_cents:.1f}¢" if best_bid_cents is not None else "Trống",
                    "NO_Bid_USD": best_bid_usd,
                    "NO_Ask_Display": f"{best_ask_cents:.1f}¢" if best_ask_cents is not None else "Trống",
                    "NO_Ask_USD": best_ask_usd,
                    "Cum_Ask_Band_USD": cum_ask_usd_in_band,
                    "Spread_Display": spread_str,
                    "MatchedPrice": matched_price_c,
                    "TargetType": target_type,
                    "GapDist": min_gap_dist,
                    "PeakSummary": peak_summary,
                    "SumYesBidCents": sum_yes_bid_c,
                    "SecondsUntilResolve": secs_left,
                    "TimeLeftDisplay": time_disp,
                    "Held_NO_USD": held_no_usd,
                    "Held_YES_USD": held_yes_usd,
                    "Event_NO_Open_USD": ev_no_open_usd,
                    "Event_YES_Open_USD": ev_yes_open_usd,
                    "Event_Held_NO_Text": ev_held_no_text,
                    "Event_Held_YES_Text": ev_held_yes_text,
                    "Link": mkt_url,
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
            wallet_tokens, wallet_err = await WalletExposureSync.fetch_open_positions(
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
                            global_cfg, wallet_tokens, matches_list, status_log,
                        ))
                    if lowest_cfg["enabled"] and "lowest" in m_types:
                        tasks.append(cls.check_event(
                            session, semaphore, city, d, "lowest", lowest_cfg,
                            global_cfg, wallet_tokens, matches_list, status_log,
                        ))
            await asyncio.gather(*tasks)

        return matches_list, status_log, wallet_err


# ==========================================
# HTML RENDER HELPER (KHÔNG IFRAME)
# ==========================================
def build_event_rows_html(event_markets: pd.DataFrame, row_class: str) -> str:
    rows_parts: list[str] = []
    for _, row in event_markets.iterrows():
        mkt_label = html.escape(str(row["Market"]))
        link_escaped = html.escape(str(row["Link"]), quote=True)

        target_tag = (
            "<span class='pw-tag pw-tag-buy'>⚡ BUY NOW</span>"
            if row.get("TargetType") == "MARKET_BUY"
            else "<span class='pw-tag pw-tag-limit'>🎯 LIMIT</span>"
        )

        gap_tag = ""
        if pd.notna(row.get("GapDist")):
            g = int(row["GapDist"])
            gap_cls = "pw-tag-gap-high" if g >= 4 else ("pw-tag-gap-mid" if g == 3 else "pw-tag-gap-low")
            gap_tag = f"<span class='pw-tag {gap_cls}'>📏 GAP {g}</span>"

        held_no_tag = (
            f"<span class='pw-tag pw-tag-held'>🟢 HELD NO ${row['Held_NO_USD']:,.0f}</span>"
            if sf(row.get("Held_NO_USD")) > 0.01
            else ""
        )
        held_yes_tag = (
            f"<span class='pw-tag pw-tag-yeswarn'>⚠️ HELD YES ${row['Held_YES_USD']:,.0f}</span>"
            if sf(row.get("Held_YES_USD")) > 0.01
            else ""
        )

        ask_depth_str = f"${row['NO_Ask_USD']:,.0f}"
        if row["TargetType"] == "MARKET_BUY" and row["Cum_Ask_Band_USD"] > row["NO_Ask_USD"] + 1.0:
            ask_depth_str += f" (dải ${row['Cum_Ask_Band_USD']:,.0f})"

        rows_parts.append(
            f"<div class='pw-row {row_class}'>"
            f"  <div class='pw-col-mkt'><span class='pw-mkt-name'>{mkt_label}</span>{target_tag}{gap_tag}{held_no_tag}{held_yes_tag}</div>"
            f"  <div class='pw-col-book'>"
            f"    <div class='pw-book-cell'>"
            f"      <div class='pw-pill-bid'>No Bid {row['NO_Bid_Display']}</div>"
            f"      <div class='pw-depth'>${row['NO_Bid_USD']:,.0f}</div>"
            f"    </div>"
            f"    <div class='pw-spread'>{row['Spread_Display']}</div>"
            f"    <div class='pw-book-cell'>"
            f"      <div class='pw-pill-ask'>No Ask {row['NO_Ask_Display']}</div>"
            f"      <div class='pw-depth'>{ask_depth_str}</div>"
            f"    </div>"
            f"  </div>"
            f"  <div class='pw-col-act'>"
            f"    <a class='pw-open-btn' href='{link_escaped}' target='_blank' rel='noopener noreferrer'>Mở ↗</a>"
            f"  </div>"
            f"</div>"
        )
    return "".join(rows_parts)


# ==========================================
# STREAMLIT UI
# ==========================================
st.set_page_config(page_title=f"PolyWeather Limit Hunter v{VERSION}", page_icon="🎯", layout="wide")
st.markdown("<div id='top'></div>", unsafe_allow_html=True)

if "init_done" not in st.session_state:
    ord_flags, chk_flags = StateManager.load_flags()
    st.session_state.selected_cities = list(DEFAULT_CONFIG["selected_cities"])
    st.session_state.excluded_cities = list(DEFAULT_CONFIG["excluded_cities"])
    st.session_state.ordered_markets = ord_flags
    st.session_state.checked_markets = chk_flags
    st.session_state.scan_results = None
    st.session_state.init_done = True

st.markdown("""
<style>
    .main, .stApp { background-color: #120b0e; }
    header { background-color: #1c1116 !important; border-bottom: 1px solid #4a2335; }
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #1c1116;
        border: 1px solid #4a2335 !important;
        border-radius: 12px !important;
    }
    .pw-city-title {
        color: #fbcfe8; font-size: 1.15rem; font-weight: 700;
        margin-bottom: 4px; text-shadow: 0 0 8px rgba(244,114,182,0.35);
    }
    .pw-row {
        display: flex; align-items: center; justify-content: space-between;
        padding: 9px 12px; margin-bottom: 6px; border-radius: 8px;
        font-size: 0.9rem; gap: 10px;
    }
    .pw-row-default { background-color: #170d12; border: 1px solid #3d1b2b; }
    .pw-row-ordered { background-color: #0d2a1a; border: 1px solid #3fb950; }
    .pw-row-checked { background-color: #211b0a; border: 1px solid #e3b341; }
    .pw-row-yeswarn { background-color: #26121b; border: 1px solid #f43f5e; }
    .pw-col-mkt { flex: 2.3; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
    .pw-mkt-name { color: #e6edf3; font-weight: 600; margin-right: 2px; }
    .pw-col-book { flex: 2.2; display: flex; gap: 12px; justify-content: center; align-items: center; }
    .pw-book-cell { text-align: center; }
    .pw-col-act { flex: 0.65; text-align: right; }
    .pw-pill-bid { background: #0d4429; color: #3fb950; padding: 4px 10px; border-radius: 5px; font-weight: 700; min-width: 98px; text-align: center; }
    .pw-pill-ask { background: #490e15; color: #f85149; padding: 4px 10px; border-radius: 5px; font-weight: 700; min-width: 98px; text-align: center; }
    .pw-spread { background: #26161f; color: #f472b6; padding: 4px 9px; border-radius: 5px; font-size: 0.78rem; border: 1px solid #4a2335; min-width: 82px; text-align: center; }
    .pw-depth { color: #9d8590; font-size: 0.72rem; margin-top: 2px; }
    .pw-tag { padding: 2px 8px; border-radius: 4px; font-size: 0.74rem; font-weight: 700; display: inline-block; }
    .pw-tag-buy { background: #0d4429; color: #3fb950; border: 1px solid #3fb950; }
    .pw-tag-limit { background: #3a2d0c; color: #e3b341; border: 1px solid #e3b341; }
    .pw-tag-gap-high { background: #0c3547; color: #38bdf8; border: 1px solid #38bdf8; }
    .pw-tag-gap-mid { background: #261c47; color: #a78bfa; border: 1px solid #a78bfa; }
    .pw-tag-gap-low { background: #3a2d0c; color: #fbbf24; border: 1px solid #fbbf24; }
    .pw-tag-held { background: #113a26; color: #4ade80; border: 1px solid #22c55e; }
    .pw-tag-yeswarn { background: #490e15; color: #fda4af; border: 1px solid #f43f5e; }
    .pw-open-btn {
        background-color: #ec4899; color: white !important; padding: 6px 14px;
        border-radius: 6px; text-decoration: none !important; font-size: 0.84rem;
        font-weight: 700; display: inline-block; box-shadow: 0 2px 8px rgba(236,72,153,0.3);
    }
    .pw-open-btn:hover { background-color: #f43f5e; }
    a[href="#top"] {
        position: fixed; bottom: 65px; right: 20px; background-color: #ec4899; color: white !important;
        padding: 9px 16px; border-radius: 50px; text-decoration: none; font-weight: bold; z-index: 1000;
        box-shadow: 0 4px 15px rgba(236,72,153,0.4);
    }
    a[href="#top"]:hover { background-color: #f43f5e; text-decoration: none; }
</style>
""", unsafe_allow_html=True)

with st.container(border=True):
    all_city_names = sorted([c["name"] for c in CITIES_DATA])
    st.session_state.selected_cities = [c for c in st.session_state.selected_cities if c not in st.session_state.excluded_cities]

    exclude_options = [c for c in all_city_names if c not in st.session_state.selected_cities]
    excluded_cities = st.multiselect(
        "EXCLUDE CITIES (BLACKLIST)",
        exclude_options,
        default=[c for c in st.session_state.excluded_cities if c in exclude_options],
    )
    st.session_state.excluded_cities = excluded_cities

    p1, p2 = st.columns(2)
    with p1:
        if st.button("☀️ Morning Cities", use_container_width=True):
            st.session_state.selected_cities = [c for c in DEFAULT_FAVORITE_CITIES if c not in st.session_state.excluded_cities]
            st.rerun()
    with p2:
        if st.button("🌙 Evening Cities", use_container_width=True):
            morning_set = set(DEFAULT_FAVORITE_CITIES)
            st.session_state.selected_cities = [c["name"] for c in CITIES_DATA if c["name"] not in morning_set and c["name"] not in st.session_state.excluded_cities]
            st.rerun()

    city_names = [c for c in all_city_names if c not in st.session_state.excluded_cities]
    selected_cities = st.multiselect(
        "SELECT CITIES TO SCAN",
        city_names,
        default=[c for c in st.session_state.selected_cities if c in city_names],
    )
    st.session_state.selected_cities = selected_cities

    date_options = ["Yesterday", "Today", "Tomorrow", "Day After Tomorrow"]
    selected_dates = st.multiselect(
        "SELECT DATES (THEO NGÀY VN UTC+7)",
        date_options,
        default=list(DEFAULT_CONFIG["selected_dates"]),
    )

    col_high, col_low = st.columns(2)
    with col_high:
        with st.container(border=True):
            scan_highest = st.checkbox("🔥 SCAN HIGHEST MARKETS", value=DEFAULT_CONFIG["scan_highest"], key="chk_scan_highest")
            st.markdown("<p style='font-weight: 600; color: #f85149; font-size: 0.84rem; margin: 4px 0 2px;'>HIGHEST NO PRICE (MIN - MAX ¢)</p>", unsafe_allow_html=True)
            h_no1, h_no2, h_no3 = st.columns([0.45, 1.25, 1.25])
            with h_no1:
                h_filter_no = st.checkbox("Lọc giá H", value=DEFAULT_CONFIG["h_filter_no"], label_visibility="collapsed", key="chk_h_no", disabled=not scan_highest)
            with h_no2:
                h_min_p_no = st.number_input("MIN H", min_value=0.0, max_value=100.0, value=float(DEFAULT_CONFIG["h_min_p_no"]), step=0.1, format="%.1f", label_visibility="collapsed", key="num_h_min_no", disabled=not scan_highest)
            with h_no3:
                h_max_p_no = st.number_input("MAX H", min_value=0.0, max_value=100.0, value=float(DEFAULT_CONFIG["h_max_p_no"]), step=0.1, format="%.1f", label_visibility="collapsed", key="num_h_max_no", disabled=not scan_highest)

            st.markdown("<p style='font-weight: 600; color: #e3b341; font-size: 0.84rem; margin: 8px 0 2px;'>HIGHEST GAP FILTER (TOP K / GAP)</p>", unsafe_allow_html=True)
            h_g1, h_g2, h_g3 = st.columns([0.45, 1.25, 1.25])
            with h_g1:
                h_gap_filter_enabled = st.checkbox("Gap H", value=DEFAULT_CONFIG["h_gap_filter_enabled"], label_visibility="collapsed", key="chk_h_gap", disabled=not scan_highest)
            with h_g2:
                h_gap_top_k = st.number_input("Top K H", min_value=1, max_value=5, value=int(DEFAULT_CONFIG["h_gap_top_k"]), step=1, label_visibility="collapsed", key="num_h_top_k", disabled=not scan_highest)
            with h_g3:
                h_gap_value = st.number_input("Gap Val H", min_value=1, max_value=10, value=int(DEFAULT_CONFIG["h_gap_value"]), step=1, label_visibility="collapsed", key="num_h_gap", disabled=not scan_highest)
            st.markdown(f"<p style='color:#9d8590; font-size:0.72rem; margin-top:-6px; margin-bottom:0;'>Cần tối thiểu {int(h_gap_value)} ô nằm giữa Top {int(h_gap_top_k)} đỉnh</p>", unsafe_allow_html=True)

    with col_low:
        with st.container(border=True):
            scan_lowest = st.checkbox("❄️ SCAN LOWEST MARKETS", value=DEFAULT_CONFIG["scan_lowest"], key="chk_scan_lowest")
            st.markdown("<p style='font-weight: 600; color: #f85149; font-size: 0.84rem; margin: 4px 0 2px;'>LOWEST NO PRICE (MIN - MAX ¢)</p>", unsafe_allow_html=True)
            l_no1, l_no2, l_no3 = st.columns([0.45, 1.25, 1.25])
            with l_no1:
                l_filter_no = st.checkbox("Lọc giá L", value=DEFAULT_CONFIG["l_filter_no"], label_visibility="collapsed", key="chk_l_no", disabled=not scan_lowest)
            with l_no2:
                l_min_p_no = st.number_input("MIN L", min_value=0.0, max_value=100.0, value=float(DEFAULT_CONFIG["l_min_p_no"]), step=0.1, format="%.1f", label_visibility="collapsed", key="num_l_min_no", disabled=not scan_lowest)
            with l_no3:
                l_max_p_no = st.number_input("MAX L", min_value=0.0, max_value=100.0, value=float(DEFAULT_CONFIG["l_max_p_no"]), step=0.1, format="%.1f", label_visibility="collapsed", key="num_l_max_no", disabled=not scan_lowest)

            st.markdown("<p style='font-weight: 600; color: #e3b341; font-size: 0.84rem; margin: 8px 0 2px;'>LOWEST GAP FILTER (TOP K / GAP)</p>", unsafe_allow_html=True)
            l_g1, l_g2, l_g3 = st.columns([0.45, 1.25, 1.25])
            with l_g1:
                l_gap_filter_enabled = st.checkbox("Gap L", value=DEFAULT_CONFIG["l_gap_filter_enabled"], label_visibility="collapsed", key="chk_l_gap", disabled=not scan_lowest)
            with l_g2:
                l_gap_top_k = st.number_input("Top K L", min_value=1, max_value=5, value=int(DEFAULT_CONFIG["l_gap_top_k"]), step=1, label_visibility="collapsed", key="num_l_top_k", disabled=not scan_lowest)
            with l_g3:
                l_gap_value = st.number_input("Gap Val L", min_value=1, max_value=10, value=int(DEFAULT_CONFIG["l_gap_value"]), step=1, label_visibility="collapsed", key="num_l_gap", disabled=not scan_lowest)
            st.markdown(f"<p style='color:#9d8590; font-size:0.72rem; margin-top:-6px; margin-bottom:0;'>Cần tối thiểu {int(l_gap_value)} ô nằm giữa Top {int(l_gap_top_k)} đỉnh</p>", unsafe_allow_html=True)

    with st.expander("🛡️ Đồng bộ ví OPEN & Thanh khoản USD", expanded=False):
        r1, r2, r3 = st.columns([2.6, 1.2, 1.2])
        with r1:
            wallet_address = st.text_input("Địa chỉ ví Polymarket (0x...)", value=DEFAULT_CONFIG["wallet_address"], key="inp_wallet")
        with r2:
            max_event_cap_usd = st.number_input("Cảnh báo vốn/Sự kiện ($)", min_value=10.0, max_value=5000.0, value=float(DEFAULT_CONFIG["max_event_cap_usd"]), step=10.0, key="num_ev_cap")
        with r3:
            min_depth_usd = st.number_input("Min Depth ($)", min_value=0.0, max_value=5000.0, value=float(DEFAULT_CONFIG["min_depth_usd"]), step=5.0, key="num_min_depth")

    col_toggle, col_btn = st.columns([2.2, 1.3], vertical_alignment="center")
    with col_toggle:
        only_buy_now = st.toggle("⚡ Chỉ kèo vào luôn (tắt nếu muốn xem thêm kèo Kê Limit)", value=DEFAULT_CONFIG["only_buy_now"])
    with col_btn:
        search_clicked = st.button("🔍 Search Markets", type="primary", use_container_width=True)

if search_clicked:
    if not scan_highest and not scan_lowest:
        st.warning("Vui lòng chọn ít nhất một loại market (Highest hoặc Lowest).")
    elif not selected_dates:
        st.warning("Vui lòng chọn ít nhất một ngày để quét.")
    else:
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
        }

        with st.spinner("Đang quét sổ lệnh Polymarket & đồng bộ ví OPEN..."):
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
        df = df.sort_values(by=["SecondsUntilResolve", "Priority", "MatchedPrice"], ascending=[True, True, True])
        sorted_cities = (
            df.groupby("City")
            .agg({"SecondsUntilResolve": "min", "MatchedPrice": "min"})
            .sort_values(by=["SecondsUntilResolve", "MatchedPrice"], ascending=[True, True])
            .index.tolist()
        )
    else:
        sorted_cities = []

    matched_cities_count = len(sorted_cities)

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
        elif "FILTERED" in states or "CLOSED" in states:
            filtered_cities_list.append(c)
        else:
            no_mkt_cities.append(c)

    auto_held_titles: set[str] = set()
    if not df.empty:
        auto_held_titles = set(df.loc[df["Event_NO_Open_USD"] > 0.01, "EventTitle"].unique().tolist())
    combined_ordered = list(dict.fromkeys(list(auto_held_titles) + list(st.session_state.ordered_markets)))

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
        if combined_ordered:
            ordered_summary = []
            for item in combined_ordered:
                m_ord = re.search(r"(Highest|Lowest)\s+temperature\s+in\s+(.+?)\s+on\b", item)
                ordered_summary.append(f"{m_ord.group(2)} ({m_ord.group(1)[:4].upper()})" if m_ord else item[:18] + "...")
            st.markdown(f"<p style='color:#3fb950; font-size:0.85rem; margin-top:6px; margin-bottom:0;'><b>🟢 Holding / Ordered:</b> {', '.join(ordered_summary)}</p>", unsafe_allow_html=True)
        else:
            st.markdown("<p style='color:#9d8590; font-size:0.85rem; margin-top:6px; margin-bottom:0;'><b>🟢 Holding / Ordered:</b> None</p>", unsafe_allow_html=True)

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
            with st.container(border=True):
                st.markdown(f"<div class='pw-city-title'>{html.escape(city_name)}</div>", unsafe_allow_html=True)

                for event_title in city_results["EventTitle"].unique():
                    event_markets = city_results[city_results["EventTitle"] == event_title]
                    first_row = event_markets.iloc[0]
                    time_left_str = first_row["TimeLeftDisplay"]
                    ev_no_usd = sf(first_row.get("Event_NO_Open_USD"))
                    ev_yes_usd = sf(first_row.get("Event_YES_Open_USD"))
                    ev_no_txt = html.escape(str(first_row.get("Event_Held_NO_Text") or ""))
                    ev_yes_txt = html.escape(str(first_row.get("Event_Held_YES_Text") or ""))
                    peak_txt = html.escape(str(first_row.get("PeakSummary") or ""))
                    sum_yb_c = sf(first_row.get("SumYesBidCents"), 100.0)

                    if time_left_str:
                        t_style = (
                            "background:#490e15; color:#f85149; border:1px solid #f85149;"
                            if "hết hạn" in time_left_str
                            else "background:#26161f; color:#f472b6; border:1px solid #4a2335;"
                        )
                        time_tag = f" &nbsp;<span style='{t_style} padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold;'>⏳ {time_left_str}</span>"
                    else:
                        time_tag = ""

                    peak_tag = (
                        f" &nbsp;<span style='background:#182436; color:#93c5fd; padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold; border:1px solid #3b82f6;'>🎯 Đỉnh: {peak_txt}</span>"
                        if peak_txt
                        else ""
                    )
                    thin_tag = (
                        f" &nbsp;<span style='background:#3b1f0b; color:#fb923c; padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold; border:1px solid #f97316;'>⚠️ Sổ thưa (ΣBid {sum_yb_c:.0f}¢)</span>"
                        if sum_yb_c < 30.0
                        else ""
                    )

                    is_auto_held = ev_no_usd > 0.01
                    is_manual_ordered = event_title in st.session_state.ordered_markets
                    is_checked = event_title in st.session_state.checked_markets
                    is_green = is_auto_held or is_manual_ordered

                    status_badges = ""
                    if is_auto_held:
                        over_cap = ev_no_usd >= max_event_cap_usd
                        e_style = (
                            "background:#490e15; color:#fca5a5; border:1px solid #ef4444;"
                            if over_cap
                            else "background:#14472c; color:#4ade80; border:1px solid #3fb950;"
                        )
                        lbl_ico = "⚠️ VƯỢT TRẦN " if over_cap else "🟢 HOLDING "
                        detail = f" • {ev_no_txt}" if ev_no_txt else ""
                        status_badges += f" &nbsp;<span style='{e_style} padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold;'>{lbl_ico}${ev_no_usd:,.1f}{detail}</span>"
                    elif is_manual_ordered:
                        status_badges += " &nbsp;<span style='background:#14472c; color:#3fb950; padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold; border:1px solid #3fb950;'>🟢 ORDERED</span>"

                    if is_checked:
                        status_badges += " &nbsp;<span style='background:#3a2d0c; color:#e3b341; padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold; border:1px solid #e3b341;'>🟡 CHECKED</span>"

                    if ev_yes_usd > 0.01:
                        y_detail = f" • {ev_yes_txt}" if ev_yes_txt else ""
                        status_badges += f" &nbsp;<span style='background:#490e15; color:#fda4af; padding:2px 7px; border-radius:4px; font-size:0.74rem; font-weight:bold; border:1px solid #f43f5e;'>⚠️ HOLD YES ${ev_yes_usd:,.1f}{y_detail}</span>"

                    if is_green:
                        title_color = "#3fb950"
                        row_class = "pw-row-ordered"
                    elif is_checked:
                        title_color = "#e3b341"
                        row_class = "pw-row-checked"
                    elif ev_yes_usd > 0.01:
                        title_color = "#fda4af"
                        row_class = "pw-row-yeswarn"
                    else:
                        title_color = "#e6edf3"
                        row_class = "pw-row-default"

                    title_col, check_btn_col, order_btn_col = st.columns([4.2, 0.9, 0.9], vertical_alignment="center")
                    with title_col:
                        st.markdown(
                            f"<div style='color:{title_color}; font-size:0.94rem; margin:4px 0; font-weight:bold;'>"
                            f"{html.escape(event_title)}{time_tag}{peak_tag}{thin_tag}{status_badges}</div>",
                            unsafe_allow_html=True,
                        )
                    with check_btn_col:
                        st.button(
                            "Uncheck" if is_checked else "Checked ✔",
                            key=f"chk_{event_title}",
                            on_click=StateManager.toggle_checked,
                            args=(event_title,),
                            use_container_width=True,
                        )
                    with order_btn_col:
                        if not is_auto_held:
                            st.button(
                                "Cancel Order" if is_manual_ordered else "Order 🚀",
                                key=f"btn_{event_title}",
                                on_click=StateManager.toggle_ordered,
                                args=(event_title,),
                                use_container_width=True,
                            )

                    st.markdown(build_event_rows_html(event_markets, row_class), unsafe_allow_html=True)
    else:
        st.warning("Không có market nào khớp điều kiện lọc.")

    st.markdown("[↑ Back to Top](#top)")
else:
    st.info("Chọn Morning/Evening Cities rồi bấm '🔍 Search Markets' để bắt đầu.")
