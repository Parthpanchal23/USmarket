from __future__ import annotations

from io import BytesIO
from datetime import datetime
import math
import os
import re
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import altair as alt
import pandas as pd
import requests
import streamlit as st
import yfinance as yf
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle


ASSETS = {
    "Crude oil (WTI)": ("CL=F", "USD/barrel", "energy"),
    "Brent crude oil": ("BZ=F", "USD/barrel", "energy"),
    "Natural gas": ("NG=F", "USD/MMBtu", "energy"),
    "Gold": ("GC=F", "USD/troy ounce", "precious metal"),
    "Silver": ("SI=F", "USD/troy ounce", "precious metal"),
    "Copper": ("HG=F", "USD/pound", "industrial metal"),
    "Platinum": ("PL=F", "USD/troy ounce", "precious metal"),
    "Palladium": ("PA=F", "USD/troy ounce", "precious metal"),
    "Corn": ("ZC=F", "USD/bushel", "agriculture"),
    "Soybeans": ("ZS=F", "USD/bushel", "agriculture"),
    "Wheat": ("ZW=F", "USD/bushel", "agriculture"),
}
ALIASES = {
    "crude": "Crude oil (WTI)",
    "crude oil": "Crude oil (WTI)",
    "oil": "Crude oil (WTI)",
    "wti": "Crude oil (WTI)",
    "brent": "Brent crude oil",
    "gas": "Natural gas",
    "gols": "Gold",
}
ASSET_NAMES = {name.casefold(): name for name in ASSETS}
BENCHMARKS = {
    "US dollar index": ("DX-Y.NYB", "Broad US dollar strength"),
    "US 10-year yield": ("^TNX", "Interest-rate backdrop"),
    "S&P 500": ("^GSPC", "Broad risk and growth sentiment"),
    "VIX": ("^VIX", "Expected equity-market volatility"),
}
RETURN_SESSIONS = {"1 day": 1, "1 week": 5, "1 month": 21, "3 months": 63}
CHART_SESSIONS = {
    "Today": 1,
    "1 month": 21,
    "3 months": 63,
    "6 months": 126,
    "1 year": 252,
    "2 years": 504,
    "3 years": 756,
    "5 years": 1260,
}


@st.cache_data(ttl=45, show_spinner=False)
def load_history(ticker: str) -> pd.DataFrame:
    today = datetime.now().date()
    try:
        start_date = today.replace(year=today.year - 3)
    except ValueError:
        start_date = today.replace(year=today.year - 3, month=2, day=28)
    history = yf.Ticker(ticker).history(
        start=start_date.isoformat(),
        interval="1d",
        auto_adjust=False,
        actions=False,
        timeout=20,
    )
    price_columns = ["High", "Low", "Close"]
    if history.empty or not set(price_columns).issubset(history.columns):
        raise ValueError(f"No daily price history was returned for {ticker}.")
    columns = price_columns + (["Volume"] if "Volume" in history.columns else [])
    history = history.loc[:, columns].dropna(subset=price_columns)
    if "Volume" not in history.columns:
        history["Volume"] = float("nan")
    if history.empty:
        raise ValueError(f"No closing prices were returned for {ticker}.")
    return history


@st.cache_data(ttl=45, show_spinner=False)
def load_five_year_history(ticker: str) -> pd.DataFrame:
    today = datetime.now().date()
    try:
        start_date = today.replace(year=today.year - 5)
    except ValueError:
        start_date = today.replace(year=today.year - 5, month=2, day=28)
    history = yf.Ticker(ticker).history(
        start=start_date.isoformat(),
        interval="1d",
        auto_adjust=False,
        actions=False,
        timeout=20,
    )
    required_columns = ["High", "Low", "Close"]
    if history.empty or not set(required_columns).issubset(history.columns):
        raise ValueError(f"No five-year daily price history was returned for {ticker}.")
    columns = [
        column
        for column in ["Open", "High", "Low", "Close", "Adj Close", "Volume"]
        if column in history.columns
    ]
    history = history.loc[:, columns].dropna(subset=required_columns)
    if history.empty:
        raise ValueError(f"No valid five-year daily prices were returned for {ticker}.")
    return history


@st.cache_data(ttl=45, show_spinner=False)
def load_wti_spot_history() -> pd.DataFrame:
    response = requests.get(
        "https://eodhd.com/api/commodities/historical/WTI",
        params={
            "api_token": os.environ.get("EODHD_API_TOKEN", "demo"),
            "interval": "daily",
            "fmt": "json",
        },
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("EODHD returned an unexpected WTI history response.")

    spot = pd.DataFrame(payload["data"])
    if not {"date", "value"}.issubset(spot.columns):
        raise ValueError("EODHD WTI history is missing date or value fields.")
    spot["Date"] = pd.to_datetime(spot["date"], errors="coerce")
    spot["Value"] = pd.to_numeric(spot["value"], errors="coerce")
    spot = spot.dropna(subset=["Date", "Value"]).set_index("Date")[["Value"]].sort_index()
    if spot.empty:
        raise ValueError("EODHD returned no valid WTI spot prices.")
    return spot


def save_history_csv(history: pd.DataFrame, ticker: str) -> Path:
    safe_ticker = re.sub(r"[^A-Za-z0-9._-]+", "_", ticker)
    csv_path = Path(__file__).resolve().parent / "data" / "price_history" / f"{safe_ticker}-5-year.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.write_text(
        history.to_csv(index_label="Date", date_format="%Y-%m-%d"),
        encoding="utf-8",
    )
    return csv_path


@st.cache_data(ttl=45, show_spinner=False)
def load_current_quote(
    ticker: str,
) -> tuple[float | None, float | None, float | None, float | None, str | None, str | None]:
    try:
        intraday = yf.Ticker(ticker).history(
            period="1d",
            interval="1m",
            auto_adjust=False,
            actions=False,
            timeout=15,
        )
    except Exception as exc:
        return None, None, None, None, None, str(exc)
    if intraday.empty or "Close" not in intraday:
        return None, None, None, None, None, "Yahoo Finance returned no intraday quote."
    closes = intraday["Close"].dropna()
    if closes.empty:
        return None, None, None, None, None, "Yahoo Finance returned no valid intraday price."
    quote_time = pd.Timestamp(closes.index[-1]).strftime("%Y-%m-%d %H:%M %Z")
    today_high = float(intraday["High"].dropna().max()) if "High" in intraday else None
    today_low = float(intraday["Low"].dropna().min()) if "Low" in intraday else None

    try:
        fast_info = yf.Ticker(ticker).fast_info
        current_price = float(fast_info.get("lastPrice"))
        today_high = float(fast_info.get("dayHigh", today_high)) if fast_info.get("dayHigh") is not None else today_high
        today_low = float(fast_info.get("dayLow", today_low)) if fast_info.get("dayLow") is not None else today_low
        previous_close = float(fast_info.get("previousClose")) if fast_info.get("previousClose") is not None else None
    except Exception:
        current_price = float(closes.iloc[-1])
        previous_close = None

    return current_price, today_high, today_low, previous_close, quote_time, None


@st.cache_data(ttl=45, show_spinner=False)
def load_brent_api_quote() -> tuple[float, str, str, str]:
    token = os.environ.get("OILPRICEAPI_TOKEN")
    if not token:
        raise RuntimeError("OILPRICEAPI_TOKEN is not configured.")

    response = requests.get(
        "https://api.oilpriceapi.com/v1/prices/latest?by_code=BRENT_CRUDE_USD",
        headers={"Authorization": f"Token {token}"},
        timeout=10,
    )
    response.raise_for_status()

    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise ValueError("OilPriceAPI returned an unexpected response.")
    data = payload["data"]
    if data.get("code") != "BRENT_CRUDE_USD":
        raise ValueError("OilPriceAPI returned a quote for an unexpected market.")

    try:
        price = float(data["price"])
        currency = data["currency"]
        unit = data["unit"]
        as_of = data.get("as_of") or data["created_at"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("OilPriceAPI response is missing required price details.") from exc
    if not math.isfinite(price) or not all(
        isinstance(value, str) and value for value in (currency, unit, as_of)
    ):
        raise ValueError("OilPriceAPI returned invalid price details.")

    return price, currency, unit, as_of


def percent_return(history: pd.DataFrame, sessions: int) -> float | None:
    closes = history["Close"].dropna()
    if len(closes) <= sessions:
        return None
    return float((closes.iloc[-1] / closes.iloc[-sessions - 1] - 1) * 100)


def daily_return(history: pd.DataFrame) -> float | None:
    return percent_return(history, 1)


def ytd_return(history: pd.DataFrame) -> float | None:
    closes = history["Close"].dropna()
    current_year = closes.index[-1].year
    year_start = closes[closes.index.year == current_year]
    if year_start.empty:
        return None
    prior = closes[closes.index < year_start.index[0]]
    base = prior.iloc[-1] if not prior.empty else year_start.iloc[0]
    return float((closes.iloc[-1] / base - 1) * 100)


def daily_return_on_or_before(
    history: pd.DataFrame, event_date: pd.Timestamp
) -> float | None:
    closes = history["Close"].dropna()
    event_day = pd.Timestamp(event_date).date()
    eligible = closes[[pd.Timestamp(index_value).date() <= event_day for index_value in closes.index]]
    if len(eligible) < 2:
        return None
    return float((eligible.iloc[-1] / eligible.iloc[-2] - 1) * 100)


def describe_price_extreme(
    history: pd.DataFrame,
    price_field: str,
    label: str,
    unit: str,
    asset_type: str,
    benchmark_histories: dict[str, pd.DataFrame],
) -> list[str]:
    extreme_date = history[price_field].idxmax() if price_field == "High" else history[price_field].idxmin()
    position = int(history.index.get_loc(extreme_date))
    extreme_price = float(history.loc[extreme_date, price_field])
    close = history["Close"]
    event_return = daily_return(history.iloc[: position + 1])
    notes = [
        f"The {label} was {format_price(extreme_price)} {unit} on "
        f"{pd.Timestamp(extreme_date).strftime('%Y-%m-%d')}. The session closed at "
        f"{format_price(float(close.iloc[position]))}; its close-to-close move was "
        f"{format_return(event_return)}."
    ]

    if position >= 5:
        before_return = float((close.iloc[position] / close.iloc[position - 5] - 1) * 100)
        notes.append(f"The five sessions leading into the extreme returned {before_return:+.2f}%.")
    if position + 5 < len(close):
        after_return = float((close.iloc[position + 5] / close.iloc[position] - 1) * 100)
        notes.append(f"The following five sessions returned {after_return:+.2f}%.")

    dollar = benchmark_histories.get("US dollar index")
    dollar_return = daily_return_on_or_before(dollar, pd.Timestamp(extreme_date)) if dollar is not None else None
    if dollar_return is not None:
        if event_return is None or abs(event_return) < 0.01:
            notes.append(
                f"The US dollar index moved {dollar_return:+.2f}% on or before that date, "
                "but the commodity's session close was nearly unchanged, so there is no clear "
                "inverse move to compare."
            )
        elif (event_return > 0 and dollar_return < 0) or (event_return < 0 and dollar_return > 0):
            notes.append(
                f"The US dollar index moved {dollar_return:+.2f}% on or before that date, "
                "which is consistent with the usual inverse relationship for dollar-priced commodities."
            )
        else:
            notes.append(
                f"The US dollar index moved {dollar_return:+.2f}% on or before that date; "
                "it did not show the usual inverse pattern against the session close."
            )

    if asset_type == "precious metal":
        indicator_name = "US 10-year yield"
        indicator_explanation = "Treasury-yield and precious-metal moves"
    else:
        indicator_name = "S&P 500"
        indicator_explanation = "broad equity-market and commodity moves"
    indicator_history = benchmark_histories.get(indicator_name)
    indicator_return = (
        daily_return_on_or_before(indicator_history, pd.Timestamp(extreme_date))
        if indicator_history is not None
        else None
    )
    if indicator_return is not None:
        notes.append(
            f"{indicator_name} changed {indicator_return:+.2f}% on or before that date. "
            f"This is a broad-market comparison; {indicator_explanation} do not prove a direct cause."
        )

    notes.append(
        "Price and index movements show what coincided with the extreme, not its verified cause. "
        "A causal explanation needs date-matched supply, demand, inventory, weather, or policy news."
    )
    return notes


def format_return(value: float | None) -> str:
    return "Not enough data" if value is None else f"{value:+.2f}%"


def format_price(value: float) -> str:
    return f"${value:,.2f}"


def format_volume(value: float) -> str:
    return "Unavailable" if pd.isna(value) or value <= 0 else f"{value:,.0f}"


def nice_axis_max(value: float, target_intervals: int = 12) -> float:
    if not math.isfinite(value) or value <= 0:
        return 1.0
    raw_step = value / target_intervals
    magnitude = 10 ** math.floor(math.log10(raw_step))
    fraction = raw_step / magnitude
    step = next(
        candidate * magnitude
        for candidate in (1, 2, 5, 10)
        if candidate >= fraction
    )
    return math.ceil(value / step) * step


def price_volume_overlap_points(
    chart_frame: pd.DataFrame,
    price_axis_max: float,
    volume_axis_max: float,
) -> pd.DataFrame:
    points = chart_frame.loc[
        chart_frame["Close"].notna()
        & chart_frame["Volume"].notna()
        & (chart_frame["Volume"] > 0),
        ["Date", "Close", "Volume"],
    ].copy()
    price_position = points["Close"] / price_axis_max
    volume_position = points["Volume"] / volume_axis_max
    return points.loc[volume_position >= price_position]


def news_fields(article: dict[str, Any]) -> tuple[str, str, str]:
    content = article.get("content", article)
    if not isinstance(content, dict):
        content = article
    title = str(content.get("title") or "Untitled article")
    canonical = content.get("canonicalUrl") or {}
    link = canonical.get("url") if isinstance(canonical, dict) else None
    link = link or content.get("link") or ""
    provider = content.get("provider") or {}
    source = provider.get("displayName", "Yahoo Finance") if isinstance(provider, dict) else "Yahoo Finance"
    return title, str(link), str(source)


@st.cache_data(ttl=45, show_spinner=False)
def load_news(query: str) -> list[dict[str, Any]]:
    result = yf.Search(query, max_results=8, news_count=8)
    news = result.news
    return news if isinstance(news, list) else []


def movement_context(
    asset_type: str, asset_change: float | None, benchmark_changes: dict[str, float | None]
) -> list[str]:
    if asset_change is None or abs(asset_change) < 0.01:
        return ["The latest daily price change is unavailable or effectively flat."]

    direction = "rose" if asset_change > 0 else "fell"
    notes = [f"The commodity {direction} {abs(asset_change):.2f}% in its latest session."]

    dollar = benchmark_changes.get("US dollar index")
    if dollar is not None and abs(dollar) >= 0.05:
        if (asset_change > 0 and dollar < 0) or (asset_change < 0 and dollar > 0):
            notes.append(
                f"The US dollar moved {dollar:+.2f}%; that is consistent with the usual "
                "inverse dollar/commodity relationship, but does not establish the cause."
            )
        else:
            notes.append(
                f"The US dollar moved {dollar:+.2f}%, in the same direction as this commodity; "
                "other forces may be outweighing currency effects."
            )

    if asset_type == "precious metal":
        yield_change = benchmark_changes.get("US 10-year yield")
        if yield_change is not None and abs(yield_change) >= 0.05:
            notes.append(
                f"The 10-year Treasury yield proxy changed {yield_change:+.2f}% "
                "(relative market-price change); yields and precious metals can influence "
                "each other through the opportunity cost of holding non-yielding assets."
            )
    else:
        sp_change = benchmark_changes.get("S&P 500")
        if sp_change is not None and abs(sp_change) >= 0.05:
            notes.append(
                f"The S&P 500 moved {sp_change:+.2f}%, offering a broad risk/growth "
                "sentiment comparison rather than a direct commodity-demand measure."
            )

    vix_change = benchmark_changes.get("VIX")
    if vix_change is not None and abs(vix_change) >= 1:
        notes.append(
            f"The VIX moved {vix_change:+.2f}%, indicating a change in expected equity "
            "volatility that may affect risk appetite."
        )
    return notes


def headline_context(articles: list[dict[str, Any]]) -> list[str]:
    headlines = " ".join(news_fields(article)[0] for article in articles).casefold()
    themes = (
        (
            "Supply and geopolitics",
            ("supply", "opec", "production", "sanction", "conflict", "war", "outage", "export"),
            "Supply cuts or disruptions can tighten expected availability and support prices; "
            "production or export increases can have the opposite effect.",
        ),
        (
            "Inventories",
            ("inventory", "inventories", "stockpile", "storage", "draw", "build", "eia", "api"),
            "Stock draws can indicate tighter near-term availability, while stock builds can "
            "indicate looser supply. Check the report for the actual change and its size.",
        ),
        (
            "Demand and economic activity",
            ("demand", "consumption", "china", "growth", "recession", "manufacturing", "stimulus"),
            "Stronger expected consumption can support prices, especially for energy and "
            "industrial metals; weaker growth or demand can weigh on them.",
        ),
        (
            "Rates and currency",
            ("federal reserve", "fed ", "interest rate", "treasury", "yield", "dollar", "inflation"),
            "Rate and currency expectations can change the appeal of dollar-priced commodities "
            "and the opportunity cost of holding precious metals.",
        ),
        (
            "Weather and agriculture",
            ("weather", "hurricane", "storm", "drought", "crop", "harvest", "freeze"),
            "Weather can disrupt production, transport, or crop yields; the effect depends on "
            "the location, timing, and affected commodity.",
        ),
    )
    notes = [
        f"{theme} appears in recent headlines. {explanation}"
        for theme, keywords, explanation in themes
        if any(keyword in headlines for keyword in keywords)
    ]
    return notes or [
        "Headlines are listed below; no clear supply, demand, rates, or weather theme "
        "was detected in their titles."
    ]


def build_history_pdf(
    history: pd.DataFrame,
    display_name: str,
    ticker: str,
    unit: str,
    period_label: str,
    high_context: list[str],
    low_context: list[str],
) -> bytes:
    closes = history["Close"].dropna()
    daily_returns = closes.pct_change() * 100
    high_date = history["High"].idxmax()
    low_date = history["Low"].idxmin()
    highest_price = float(history.loc[high_date, "High"])
    lowest_price = float(history.loc[low_date, "Low"])
    table_rows = [
        [
            "Date",
            f"High ({unit})",
            f"Low ({unit})",
            f"Close ({unit})",
            "Volume",
            "Daily return",
        ]
    ]
    highest_row = None
    lowest_row = None
    for timestamp, close in closes.items():
        change = daily_returns.loc[timestamp]
        volume = history.loc[timestamp, "Volume"] if "Volume" in history else float("nan")
        if pd.Timestamp(timestamp) == pd.Timestamp(high_date):
            highest_row = len(table_rows)
        if pd.Timestamp(timestamp) == pd.Timestamp(low_date):
            lowest_row = len(table_rows)
        table_rows.append(
            [
                timestamp.strftime("%Y-%m-%d"),
                format_price(float(history.loc[timestamp, "High"])),
                format_price(float(history.loc[timestamp, "Low"])),
                format_price(float(close)),
                format_volume(float(volume)),
                "--" if pd.isna(change) else f"{change:+.2f}%",
            ]
        )

    start_price = float(closes.iloc[0])
    end_price = float(closes.iloc[-1])
    total_return = (end_price / start_price - 1) * 100
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle", parent=styles["Title"], alignment=TA_CENTER, fontSize=16
    )
    story = [
        Paragraph(
            f"{escape(display_name)} ({escape(ticker)}) — {escape(period_label)} Price History",
            title_style,
        ),
        Spacer(1, 0.12 * inch),
        Paragraph(
            f"Period: {closes.index[0].strftime('%Y-%m-%d')} to "
            f"{closes.index[-1].strftime('%Y-%m-%d')} | "
            f"Observations: {len(closes)} daily closes | "
            f"Period return: {total_return:+.2f}%",
            styles["BodyText"],
        ),
        Paragraph(
            f"<b>Window high:</b> {format_price(highest_price)} {escape(unit)} on "
            f"{pd.Timestamp(high_date).strftime('%Y-%m-%d')} &nbsp;&nbsp; "
            f"<b>Window low:</b> {format_price(lowest_price)} {escape(unit)} on "
            f"{pd.Timestamp(low_date).strftime('%Y-%m-%d')}",
            styles["BodyText"],
        ),
        Paragraph(
            "<b>High context</b>",
            styles["Heading3"],
        ),
        *[Paragraph(escape(note), styles["BodyText"]) for note in high_context],
        Paragraph(
            "<b>Low context</b>",
            styles["Heading3"],
        ),
        *[Paragraph(escape(note), styles["BodyText"]) for note in low_context],
        Paragraph(
            "Source: Yahoo Finance. Daily prices may be delayed or revised. "
            "Context describes observed price/index moves, not verified causes or investment advice.",
            styles["BodyText"],
        ),
        Spacer(1, 0.15 * inch),
    ]

    table = LongTable(
        table_rows,
        colWidths=[
            1.1 * inch,
            1.2 * inch,
            1.2 * inch,
            1.2 * inch,
            1.0 * inch,
            1.25 * inch,
        ],
        repeatRows=1,
        hAlign="LEFT",
    )
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183153")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("LEADING", (0, 0), (-1, -1), 10),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EDF2F7")]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCD5E0")),
    ]
    if highest_row is not None:
        table_style.extend(
            [
                ("BACKGROUND", (1, highest_row), (1, highest_row), colors.HexColor("#FDE68A")),
                ("TEXTCOLOR", (1, highest_row), (1, highest_row), colors.HexColor("#7C2D12")),
                ("FONTNAME", (1, highest_row), (1, highest_row), "Helvetica-Bold"),
            ]
        )
    if lowest_row is not None:
        table_style.extend(
            [
                ("BACKGROUND", (2, lowest_row), (2, lowest_row), colors.HexColor("#CCFBF1")),
                ("TEXTCOLOR", (2, lowest_row), (2, lowest_row), colors.HexColor("#115E59")),
                ("FONTNAME", (2, lowest_row), (2, lowest_row), "Helvetica-Bold"),
            ]
        )
    table.setStyle(
        TableStyle(table_style)
    )
    story.append(table)

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        rightMargin=0.45 * inch,
        leftMargin=0.45 * inch,
        topMargin=0.5 * inch,
        bottomMargin=0.5 * inch,
        title=f"{display_name} {period_label} price history",
    )

    def add_page_number(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(10.55 * inch, 0.25 * inch, f"Page {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=add_page_number, onLaterPages=add_page_number)
    return buffer.getvalue()


st.set_page_config(page_title="US Markets | Commodity dashboard", page_icon="📈", layout="wide")
st.markdown(
    """
    <style>
    [data-testid="stAppViewContainer"] { background: #f3f6fa; }
    [data-testid="stHeader"] { background: rgba(243, 246, 250, 0.9); }
    [data-testid="stMainBlockContainer"] { max-width: 1480px; padding-top: 2rem; padding-bottom: 3rem; }
    [data-testid="stSidebar"] { background: #102238; }
    [data-testid="stSidebar"] * { color: #e7eef7; }
    [data-testid="stSidebar"] [data-baseweb="select"] > div,
    [data-testid="stSidebar"] input { background: #1b314b; border-color: #38536f; }
    [data-testid="stSidebar"] [data-testid="stWidgetLabel"] p { color: #b6c8da; }
    h1, h2, h3, h4 { color: #142a40; letter-spacing: -0.025em; }
    [data-testid="stMetric"] {
        background: #ffffff; border: 1px solid #e2e9f0; border-radius: 16px;
        padding: 16px 18px; box-shadow: 0 4px 14px rgba(20, 42, 64, 0.045);
    }
    [data-testid="stMetricLabel"] p { color: #60758a; font-size: 0.82rem; font-weight: 600; }
    [data-testid="stMetricValue"] div { color: #132d45; font-size: 1.4rem; font-weight: 700; }
    [data-testid="stVerticalBlockBorderWrapper"] {
        background: #ffffff; border: 1px solid #e2e9f0; border-radius: 18px;
        box-shadow: 0 5px 18px rgba(20, 42, 64, 0.04);
    }
    [data-testid="stDownloadButton"] button, [data-testid="stButton"] button {
        background: #087f75; color: #ffffff; border: 0; border-radius: 10px;
        font-weight: 650; min-height: 2.8rem;
    }
    [data-testid="stDownloadButton"] button:hover, [data-testid="stButton"] button:hover {
        background: #06665f; color: #ffffff; border: 0;
    }
    .market-brand { padding: 0.6rem 0 1.4rem; border-bottom: 1px solid #29415b; margin-bottom: 1.4rem; }
    .market-brand-mark { color: #64d5c6; font-size: 0.72rem; font-weight: 800; letter-spacing: 0.16em; }
    .market-brand-name { color: #ffffff; font-size: 1.35rem; font-weight: 750; margin-top: 0.3rem; }
    .market-hero {
        display: flex; justify-content: space-between; align-items: center; gap: 1.5rem;
        background: linear-gradient(118deg, #10243a 0%, #17435b 68%, #146b68 100%);
        border-radius: 22px; padding: 2rem 2.2rem; margin-bottom: 1.35rem;
        box-shadow: 0 14px 32px rgba(16, 36, 58, 0.16);
    }
    .market-kicker { color: #79dfd1; font-size: 0.72rem; font-weight: 800; letter-spacing: 0.16em; }
    .market-title { color: #ffffff; font-size: 2.25rem; line-height: 1.12; font-weight: 760; margin: 0.45rem 0; }
    .market-subtitle { color: #d3e2ec; font-size: 0.96rem; margin: 0; }
    .market-symbol {
        color: #ffffff; font-size: 1rem; font-weight: 700; letter-spacing: 0.06em;
        border: 1px solid rgba(255,255,255,0.28); border-radius: 12px;
        padding: 0.7rem 0.95rem; white-space: nowrap;
    }
    .market-refresh { color: #8de2d6; display: block; font-size: 0.62rem; margin-top: 0.25rem; }
    .market-section-label { color: #587087; font-size: 0.72rem; font-weight: 800; letter-spacing: 0.12em; text-transform: uppercase; margin: 0.25rem 0 0.65rem; }
    .market-footnote { color: #718397; font-size: 0.78rem; }
    @media (max-width: 700px) {
        [data-testid="stMainBlockContainer"] { padding: 1rem 1rem 2rem; }
        .market-hero { align-items: flex-start; flex-direction: column; padding: 1.4rem; }
        .market-title { font-size: 1.8rem; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.sidebar.markdown(
    '<div class="market-brand"><div class="market-brand-mark">US MARKET WATCH</div>'
    '<div class="market-brand-name">MarketLens</div></div>',
    unsafe_allow_html=True,
)
st.sidebar.markdown("### Choose an asset")

asset_names = list(ASSETS)
selected_name = st.sidebar.selectbox("Market", asset_names)
custom_asset = st.sidebar.text_input(
    "Or enter another asset name or Yahoo Finance ticker",
    placeholder="Examples: gold, silver, copper, AAPL, BTC-USD",
)
chart_range = st.sidebar.selectbox(
    "Chart range",
    list(CHART_SESSIONS),
    index=list(CHART_SESSIONS).index("Today"),
)
st.sidebar.markdown(
    '<div class="market-footnote">Quotes and headlines are supplied by Yahoo Finance '
    "and may be delayed. Dashboard refreshes every 60 seconds.</div>",
    unsafe_allow_html=True,
)

custom_key = custom_asset.strip().casefold()
known_name = ALIASES.get(custom_key, ASSET_NAMES.get(custom_key, custom_asset.strip()))
if known_name in ASSETS:
    ticker, unit, asset_type = ASSETS[known_name]
    display_name = known_name
elif custom_asset.strip():
    ticker, unit, asset_type = custom_asset.strip().upper(), "quote currency per unit", "other asset"
    display_name = custom_asset.strip()
else:
    ticker, unit, asset_type = ASSETS[selected_name]
    display_name = selected_name

if st.sidebar.button("Refresh data now", type="primary", width="stretch"):
    load_history.clear()
    load_five_year_history.clear()
    load_current_quote.clear()
    load_wti_spot_history.clear()
    load_brent_api_quote.clear()
    load_news.clear()
    st.sidebar.success("Fetching the latest available market data.")

@st.fragment(run_every="60s")
def render_market_dashboard(
    ticker: str, display_name: str, unit: str, asset_type: str, chart_range: str
) -> None:
    try:
        with st.spinner("Loading price history..."):
            history = load_history(ticker)
            five_year_history = load_five_year_history(ticker)
    except Exception as exc:
        st.error(f"Could not load prices for {ticker}: {exc}")
        st.info("Check the ticker and your internet connection, then try again.")
        st.stop()

    try:
        history_csv_path = save_history_csv(five_year_history, ticker)
    except OSError as exc:
        history_csv_path = None
        st.warning(f"Could not save the five-year CSV for {ticker}: {exc}")

    today = datetime.now().date()
    latest_history_date = pd.Timestamp(history.index[-1]).date()
    close_index = -2 if latest_history_date == today and len(history) >= 2 else -1
    latest_close = float(history["Close"].iloc[close_index])
    latest_close_date = history.index[close_index]
    latest_date = history.index[-1]
    latest_volume = history["Volume"].iloc[-1]
    daily_change = daily_return(history)
    (
        current_quote,
        today_high,
        today_low,
        previous_close,
        quote_time,
        quote_error,
    ) = load_current_quote(ticker)
    brent_api_quote = None
    brent_api_error = None
    if ticker == "BZ=F":
        try:
            brent_api_quote = load_brent_api_quote()
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            brent_api_error = str(exc)

    current_price_unit = unit
    if brent_api_quote is not None:
        current_price, api_currency, api_unit, api_as_of = brent_api_quote
        current_price_unit = f"{api_currency}/{api_unit}"
    else:
        current_price = current_quote if current_quote is not None else latest_close
    today_high = today_high if today_high is not None else float(history["High"].iloc[-1])
    today_low = today_low if today_low is not None else float(history["Low"].iloc[-1])
    if current_quote is not None and brent_api_quote is None:
        daily_change = float((current_quote / latest_close - 1) * 100)

    st.markdown(
        f'<div class="market-hero"><div><div class="market-kicker">COMMODITY MARKET OVERVIEW</div>'
        f'<div class="market-title">{escape(display_name)}</div>'
        f'<p class="market-subtitle">Price action, performance and market context</p></div>'
        f'<div class="market-symbol">{escape(ticker)} &nbsp;·&nbsp; USD'
        '<span class="market-refresh">AUTO-REFRESH · 60 SEC</span></div></div>',
        unsafe_allow_html=True,
    )

    st.markdown('<div class="market-section-label">Price snapshot</div>', unsafe_allow_html=True)
    current_col, high_col, close_col, change_col, volume_col = st.columns(5)
    current_col.metric(f"Current price ({current_price_unit})", format_price(current_price))
    high_col.metric(f"Today's high ({unit})", format_price(today_high))
    close_col.metric(f"Latest close ({unit})", format_price(latest_close))
    change_col.metric("Latest session return", format_return(daily_change))
    volume_col.metric("Latest session volume", format_volume(latest_volume))
    if brent_api_quote is not None:
        st.caption(
            f"Current Brent price is from OilPriceAPI (as of {api_as_of}); "
            f"high, low, and historical prices are from Yahoo Finance. "
            f"Latest close date: {latest_close_date.strftime('%Y-%m-%d')}."
        )
    elif quote_time:
        st.caption(
            f"Current price is the latest available intraday quote ({quote_time}); "
            f"Today's high occurred on {latest_date.strftime('%Y-%m-%d')}. "
            f"Latest close date: {latest_close_date.strftime('%Y-%m-%d')}."
        )
    else:
        st.warning(
            f"Intraday price unavailable: {quote_error} "
            f"Showing the latest daily close instead ({latest_date.strftime('%Y-%m-%d')})."
        )
        st.caption(f"Today's high occurred on {latest_date.strftime('%Y-%m-%d')}.")
    if brent_api_error:
        st.warning(
            f"OilPriceAPI is unavailable for Brent: {brent_api_error} "
            "Using Yahoo Finance data as a fallback."
        )

    # st.markdown(
    #     '<div class="market-section-label">5-year price history</div>',
    #     unsafe_allow_html=True,
    # )
    # five_year_high_date = five_year_history["High"].idxmax()
    # five_year_low_date = five_year_history["Low"].idxmin()
    # five_year_high_col, five_year_low_col = st.columns(2)
    # five_year_high_col.metric(
    #     f"5-year high ({unit})",
    #     format_price(float(five_year_history.loc[five_year_high_date, "High"])),
    # )
    # five_year_high_col.caption(
    #     f"Daily high on {pd.Timestamp(five_year_high_date).strftime('%Y-%m-%d')}"
    # )
    # five_year_low_col.metric(
    #     f"5-year low ({unit})",
    #     format_price(float(five_year_history.loc[five_year_low_date, "Low"])),
    # )
    # five_year_low_col.caption(
    #     f"Daily low on {pd.Timestamp(five_year_low_date).strftime('%Y-%m-%d')}"
    # )
    # if history_csv_path is not None:
    #     st.caption(f"CSV saved to `{history_csv_path.relative_to(Path(__file__).resolve().parent)}`")
    # csv_data = five_year_history.to_csv(
    #     index_label="Date",
    #     date_format="%Y-%m-%d",
    # ).encode("utf-8")
    # st.download_button(
    #     "Download 5-year price data as CSV",
    #     data=csv_data,
    #     file_name=f"{re.sub(r'[^A-Za-z0-9._-]+', '_', ticker)}-5-year.csv",
    #     mime="text/csv",
    #     width="stretch",
    # )
    # with st.expander("View daily 5-year price data", expanded=True):
    #     st.dataframe(
    #         five_year_history.rename_axis("Date").reset_index(),
    #         hide_index=True,
    #         height=420,
    #         width="stretch",
    #     )

    # returns = {label: percent_return(history, sessions) for label, sessions in RETURN_SESSIONS.items()}
    # returns["Year to date"] = ytd_return(history)
    # st.markdown('<div class="market-section-label">Performance</div>', unsafe_allow_html=True)
    # return_items = list(returns.items())
    # for start in range(0, len(return_items), 3):
    #     row_items = return_items[start : start + 3]
    #     return_cols = st.columns(len(row_items))
    #     for column, (label, value) in zip(return_cols, row_items):
    #         column.metric(label, format_return(value))

    chart_history = (
        five_year_history
        if chart_range == "5 years"
        else history
    )
    chart = (
        chart_history.copy()
        if chart_range == "5 years"
        else chart_history.tail(CHART_SESSIONS[chart_range]).copy()
    )
    wti_spot_range = None
    if ticker == "CL=F" and chart_range == "1 year":
        try:
            wti_spot_history = load_wti_spot_history()
        except (requests.RequestException, ValueError) as exc:
            st.error(f"Could not load WTI spot history from EODHD: {exc}")
            st.stop()
        today_date = pd.Timestamp(datetime.now().date())
        one_year_ago = today_date - pd.DateOffset(years=1)
        wti_spot_range = wti_spot_history.loc[
            (wti_spot_history.index >= one_year_ago)
            & (wti_spot_history.index <= today_date)
        ]
        if wti_spot_range.empty:
            st.error("EODHD returned no WTI spot prices for the selected one-year range.")
            st.stop()
        range_high_date = wti_spot_range["Value"].idxmax()
        range_low_date = wti_spot_range["Value"].idxmin()
        range_high = float(wti_spot_range.loc[range_high_date, "Value"])
        range_low = float(wti_spot_range.loc[range_low_date, "Value"])
    else:
        range_high_date = chart["High"].idxmax()
        range_low_date = chart["Low"].idxmin()
        range_high = float(chart.loc[range_high_date, "High"])
        range_low = float(chart.loc[range_low_date, "Low"])
    range_volume = chart.loc[chart["Volume"].notna() & (chart["Volume"] > 0), "Volume"]
    st.markdown(
        '<div class="market-section-label">Selected chart range</div>',
        unsafe_allow_html=True,
    )
    range_high_col, range_low_col, range_volume_col = st.columns(3)
   
    range_high_col.metric(
        f"{chart_range} {'spot ' if wti_spot_range is not None else ''}high ({unit})",
        format_price(range_high),
    )
    range_high_col.caption(
        f"{'Daily spot value' if wti_spot_range is not None else 'Daily high'} on "
        f"{pd.Timestamp(range_high_date).strftime('%Y-%m-%d')}"
    )
    range_low_col.metric(
        f"{chart_range} {'spot ' if wti_spot_range is not None else ''}low ({unit})",
        format_price(range_low),
    )
    range_low_col.caption(
        f"{'Daily spot value' if wti_spot_range is not None else 'Daily low'} on "
        f"{pd.Timestamp(range_low_date).strftime('%Y-%m-%d')}"
    )
    if wti_spot_range is not None:
        st.caption(
            "WTI one-year range values use EODHD's daily Cushing spot prices. "
            "The chart and live quote still use Yahoo Finance futures data; "
            "spot prices may be delayed by up to a week."
        )
    if range_volume.empty:
        range_volume_col.metric(f"Highest volume · {chart_range}", "Unavailable")
    else:
        highest_volume_date = range_volume.idxmax()
        range_volume_col.metric(
            f"Highest volume · {chart_range}",
            format_volume(float(range_volume.loc[highest_volume_date])),
        )
        range_volume_col.caption(
            f"Close: {format_price(float(chart.loc[highest_volume_date, 'Close']))} · "
            f"{pd.Timestamp(highest_volume_date).strftime('%Y-%m-%d')}"
        )

    benchmark_changes: dict[str, float | None] = {}
    benchmark_histories: dict[str, pd.DataFrame] = {}
    benchmark_rows: list[dict[str, str]] = []
    benchmark_errors: list[str] = []
    with st.spinner("Checking broad-market context..."):
        for label, (benchmark_ticker, description) in BENCHMARKS.items():
            try:
                benchmark_history = load_history(benchmark_ticker)
                benchmark_histories[label] = benchmark_history
                change = daily_return(benchmark_history)
                benchmark_changes[label] = change
                benchmark_rows.append(
                    {
                        "Indicator": label,
                        "Latest daily change": format_return(change),
                        "What it represents": description,
                    }
                )
            except Exception as exc:
                benchmark_changes[label] = None
                benchmark_errors.append(f"{label} ({benchmark_ticker}): {exc}")

    chart.index = pd.to_datetime(chart.index).tz_localize(None)
    chart_high_context = describe_price_extreme(
        chart, "High", f"{chart_range} high", unit, asset_type, benchmark_histories
    )
    chart_low_context = describe_price_extreme(
        chart, "Low", f"{chart_range} low", unit, asset_type, benchmark_histories
    )
    st.markdown('<div class="market-section-label">Price history</div>', unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown(f"### Closing price and trading volume · {chart_range}")
        chart_frame = chart[["Close", "Volume"]].rename_axis("Date").reset_index()
        price_axis_max = nice_axis_max(float(chart_frame["Close"].max()))
        volume_axis_max = nice_axis_max(float(chart_frame["Volume"].max()))
        price_line = (
            alt.Chart(chart_frame)
            .mark_line(color="#087f75", strokeWidth=2)
            .encode(
                x=alt.X("Date:T", axis=alt.Axis(title=None)),
                y=alt.Y(
                    "Close:Q",
                    axis=alt.Axis(format="$,.2f", title=unit),
                    scale=alt.Scale(
                        domain=[0, price_axis_max],
                        nice=False,
                        zero=True,
                    ),
                ),
                tooltip=[
                    alt.Tooltip("Date:T", title="Date", format="%b %d, %Y"),
                    alt.Tooltip("Close:Q", title=f"Price ({unit})", format="$,.2f"),
                    alt.Tooltip("Volume:Q", title="Volume", format=",.0f"),
                    
                ],
            )
        )
        overlap_frame = price_volume_overlap_points(
            chart_frame,
            price_axis_max,
            volume_axis_max,
        )
        price_chart_layers = [price_line]
        if not overlap_frame.empty:
            price_markers = (
                alt.Chart(overlap_frame)
                .mark_circle(
                    color="#e53935",
                    size=80,
                    stroke="#ffffff",
                    strokeWidth=1,
                )
                .encode(
                    x=alt.X("Date:T"),
                    y=alt.Y(
                        "Close:Q",
                        scale=alt.Scale(
                            domain=[0, price_axis_max],
                            nice=False,
                            zero=True,
                        ),
                    ),
                    tooltip=[
                        alt.Tooltip("Date:T", title="Date", format="%b %d, %Y"),
                        alt.Tooltip("Close:Q", title=f"Price ({unit})", format="$,.2f"),
                        alt.Tooltip("Volume:Q", title="Volume", format=",.0f"),
                    ],
                )
            )
            price_chart_layers.append(price_markers)
        price_chart = alt.layer(*price_chart_layers).properties(height=360)
        date_zoom = alt.selection_interval(bind="scales", encodings=["x"])
        volume_chart_frame = chart_frame.loc[
            chart_frame["Volume"].notna() & (chart_frame["Volume"] > 0),
            ["Date", "Close", "Volume"],
        ]
        if volume_chart_frame.empty:
            st.altair_chart(price_chart.add_params(date_zoom), width="stretch")
            st.info("Trading volume is unavailable for this asset and date range.")
        else:
            volume_bars = (
                alt.Chart(volume_chart_frame)
                .mark_bar(color="#6f8fb5", opacity=0.35)
                .encode(
                    x=alt.X("Date:T", axis=alt.Axis(title=None)),
                    y=alt.Y(
                        "Volume:Q",
                        axis=alt.Axis(
                            format="~s",
                            title="Volume (shares / contracts)",
                            orient="right",
                        ),
                        scale=alt.Scale(
                            domain=[0, volume_axis_max],
                            nice=False,
                            zero=True,
                        ),
                    ),
                    tooltip=[
                        alt.Tooltip("Date:T", title="Date", format="%b %d, %Y"),
                        alt.Tooltip("Close:Q", title=f"Price ({unit})", format="$,.2f"),
                        alt.Tooltip("Volume:Q", title="Volume", format=",.0f"),
                    ],
                )
            )
            price_and_volume_chart = (
                alt.layer(volume_bars, price_chart)
                .resolve_scale(y="independent")
                .add_params(date_zoom)
                .properties(height=360)
            )
            st.altair_chart(price_and_volume_chart, width="stretch")
        st.download_button(
            f"Download {chart_range} data as PDF",
            data=build_history_pdf(
                chart,
                display_name,
                ticker,
                unit,
                chart_range.title(),
                chart_high_context,
                chart_low_context,
            ),
            file_name=(
                f"{re.sub(r'[^A-Za-z0-9._-]+', '_', ticker)}-"
                f"{chart_range.replace(' ', '-').lower()}-price-history.pdf"
            ),
            mime="application/pdf",
            width="stretch",
        )

    st.markdown('<div class="market-section-label">Price explanations</div>', unsafe_allow_html=True)

    context_col, headlines_col = st.columns([1, 1.15], gap="large")
    with context_col:
        with st.container(border=True):
            st.markdown(f"### Highs and lows · {chart_range}")
            st.caption(
                "Price action and broad-market indicators are clues, not proof of a catalyst."
            )
            with st.expander(f"Why the {chart_range} high?", expanded=True):
                for note in chart_high_context:
                    st.markdown(f"- {note}")
            with st.expander(f"Why the {chart_range} low?", expanded=True):
                for note in chart_low_context:
                    st.markdown(f"- {note}")
            st.markdown("#### Latest-session context")
            for note in movement_context(asset_type, daily_change, benchmark_changes):
                st.markdown(f"- {note}")
            if benchmark_rows:
                with st.expander("View market indicators"):
                    st.dataframe(
                        pd.DataFrame(benchmark_rows),
                        hide_index=True,
                        width="stretch",
                    )
            if benchmark_errors:
                st.warning("Some indicators were unavailable: " + "; ".join(benchmark_errors))

    with headlines_col:
        with st.container(border=True):
            st.markdown("### Related headlines")
            try:
                with st.spinner("Searching recent headlines..."):
                    articles = load_news(display_name)
                if not articles:
                    st.info("No related headlines were returned.")
                else:
                    st.markdown("**Potential factors in the headlines**")
                    for note in headline_context(articles):
                        st.markdown(f"- {note}")
                    st.caption("Headline topics are clues, not verified causes.")
                    for article in articles:
                        title, link, source = news_fields(article)
                        if link:
                            st.markdown(f"- [{title}]({link}) · {source}")
                        else:
                            st.markdown(f"- {title} · {source}")
            except Exception as exc:
                st.warning(f"Headlines could not be loaded: {exc}")

    st.markdown(
        '<div class="market-footnote" style="text-align:center; padding-top:1.5rem">'
        f"Last refreshed: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %Z')}. "
        "For education only—not investment advice. Verify prices and news with your broker "
        "or other authoritative sources before making decisions.</div>",
        unsafe_allow_html=True,
    )

render_market_dashboard(ticker, display_name, unit, asset_type, chart_range)
