import csv
import io
import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlencode

from research_agent.models import Evidence, ToolResult

CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
API = "https://api.stlouisfed.org/fred"
SERIES_ID = re.compile(r"^[A-Z][A-Z0-9]{1,20}$")


# Common US series. This is a lookup catalog, not a router for particular questions.
CATALOG = (
    ("UNRATE", "US unemployment rate, percent, monthly"),
    ("PAYEMS", "US total nonfarm payrolls, thousands of persons, monthly"),
    ("GDP", "Nominal US gross domestic product, billions of dollars, quarterly"),
    ("GDPC1", "Real US gross domestic product, billions of chained 2017 dollars, quarterly"),
    ("CPIAUCSL", "US CPI consumer price index, all urban consumers, index, monthly"),
    ("PCEPI", "US PCE price index, index 2017=100, monthly"),
    ("FEDFUNDS", "Effective federal funds rate, percent, monthly"),
    ("DGS2", "2-year US Treasury constant maturity yield, percent, daily"),
    ("DGS10", "10-year US Treasury constant maturity yield, percent, daily"),
    ("T10Y2Y", "10-year minus 2-year US Treasury yield spread, percent, daily"),
)
CATALOG_IDS = {series_id: description for series_id, description in CATALOG}
_STOP = {"the", "a", "an", "of", "and", "or", "for", "us", "over", "past", "year", "latest", "current"}


def catalog_text() -> str:
    lines = [f"{series_id}: {description}" for series_id, description in CATALOG]
    return "Series catalog:\n" + "\n".join(lines)


def series_ids_in_query(query: str) -> list[str]:
    found = []
    for token in re.findall(r"[A-Za-z][A-Za-z0-9]{1,20}", query):
        series_id = token.upper()
        if series_id in CATALOG_IDS and series_id not in found:
            found.append(series_id)
    return found


def match_catalog(query: str) -> list[tuple[str, str]]:
    folded = " ".join(query.casefold().split())
    upper = query.strip().upper()
    if upper in CATALOG_IDS:
        return [(upper, CATALOG_IDS[upper])]
    tokens = [token for token in re.findall(r"[a-z0-9]+", folded) if token not in _STOP and len(token) > 2]
    if not tokens:
        return []
    matches = []
    for series_id, description in CATALOG:
        haystack = f"{series_id} {description}".casefold()
        if all(token in haystack for token in tokens):
            matches.append((series_id, description))
    return matches


def parse_fred_csv(text: str) -> list[tuple[str, float | None]]:
    reader = csv.reader(io.StringIO(text.strip()))
    next(reader, None)
    rows = []
    for row in reader:
        if len(row) < 2 or not row[0].strip():
            continue
        raw = row[1].strip()
        if raw in {"", "."}:
            rows.append((row[0].strip(), None))
            continue
        try:
            rows.append((row[0].strip(), float(raw)))
        except ValueError:
            continue
    return rows


def parse_fred_observations(payload: dict) -> list[tuple[str, float | None]]:
    rows = []
    for item in payload.get("observations") or []:
        raw = str(item.get("value") or "").strip()
        date = str(item.get("date") or "")
        if raw in {"", "."}:
            rows.append((date, None))
            continue
        try:
            rows.append((date, float(raw)))
        except ValueError:
            continue
    rows.sort(key=lambda item: item[0])
    return rows


def _parse_day(value: str):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def summarize(series_id: str, rows: list[tuple[str, float | None]]) -> str:
    observed = [(date, value) for date, value in rows if value is not None]
    if not observed:
        return f"Series {series_id} returned no observations."
    latest_date, latest_value = observed[-1]
    latest = _parse_day(latest_date)
    parts = [f"Series {series_id}. Latest observation {latest_date}: {latest_value}."]
    if latest is None:
        return " ".join(parts)
    target = latest - timedelta(days=365)
    target_text = target.isoformat()
    by_date = {date: value for date, value in rows}
    if target_text in by_date and by_date[target_text] is None:
        parts.append(f"Comparison date {target_text} (365 days before {latest_date}) is present but has no observation.")
    elif target_text not in by_date:
        parts.append(f"Comparison date {target_text} (365 days before {latest_date}) is not in the series.")
    else:
        parts.append(f"Comparison date {target_text} (365 days before {latest_date}) has value {by_date[target_text]}.")
        change = latest_value - by_date[target_text]
        parts.append(f"Change computed from {target_text} to {latest_date}: {change:+.4g}.")
        return " ".join(parts)

    best = None
    best_gap = None
    for date, value in observed[:-1]:
        day = _parse_day(date)
        if day is None:
            continue
        gap = (day - target).days
        if best_gap is None or abs(gap) < abs(best_gap):
            best = (date, value, gap)
            best_gap = gap
    if best is None or abs(best[2]) > 45:
        parts.append("No observation within 45 days of the comparison date, so no change was computed.")
        return " ".join(parts)
    used_date, used_value, gap = best
    direction = "before" if gap < 0 else "after"
    when = "on" if gap == 0 else f"{abs(gap)} days {direction}"
    change = latest_value - used_value
    parts.append(
        f"Nearest observation used: {used_date}: {used_value}, {when} the comparison date."
    )
    parts.append(f"Change computed from {used_date} to {latest_date}: {change:+.4g}.")
    return " ".join(parts)


class FredTool:
    name = "fred"
    description = (
        "US economic time series from FRED. query is one or more catalog series ids, or a short phrase. "
        "Every named catalog id is fetched without an API key. A unique phrase match is fetched. "
        "Several phrase matches are listed and not fetched. "
        "The result states the latest observation, the comparison date 365 days earlier, "
        "whether that date is missing, the observation actually used, and the computed change. "
        "Citation id fred:{series_id}. A configured API key can search series outside this catalog.\n"
        + catalog_text()
    )

    def __init__(self, http, api_key: str | None = None):
        self.http = http
        self.api_key = api_key

    def run(self, query: str) -> ToolResult:
        query = query.strip()
        ids = series_ids_in_query(query)
        if len(ids) > 1:
            return self._series_many(ids)
        if len(ids) == 1:
            return self._series(ids[0])
        if SERIES_ID.fullmatch(query):
            return self._series(query)
        matches = match_catalog(query)
        if len(matches) == 1:
            result = self._series(matches[0][0])
            result.raw["catalog_match"] = matches[0][0]
            return result
        if len(matches) > 1:
            note = "Multiple catalog series match. Pick one id. " + "; ".join(
                f"{series_id}: {description}" for series_id, description in matches
            )
            return ToolResult([], {"query": query, "note": note, "candidates": [item[0] for item in matches]})
        if self.api_key:
            return self._search_api(query)
        return ToolResult(
            [],
            {"query": query, "note": "No catalog series matched."},
            "No catalog series matched. Retry with a series id from the FRED catalog.",
        )

    def _series(self, series_id: str) -> ToolResult:
        if self.api_key:
            url = API + "/series/observations?" + urlencode(
                {
                    "series_id": series_id,
                    "api_key": self.api_key,
                    "file_type": "json",
                    "sort_order": "asc",
                }
            )
            try:
                points = parse_fred_observations(json.loads(self.http.get(url)))
            except Exception as exc:
                return ToolResult([], {"series_id": series_id}, f"{type(exc).__name__}: {exc}")
            source = "fred-api"
        else:
            url = CSV_URL + "?" + urlencode({"id": series_id})
            try:
                points = parse_fred_csv(self.http.get(url))
            except Exception as exc:
                return ToolResult([], {"series_id": series_id}, f"{type(exc).__name__}: {exc}")
            source = "fred-csv"
        observed = [(date, value) for date, value in points if value is not None]
        if not observed:
            return ToolResult([], {"series_id": series_id, "source": source}, "no observations")
        text = summarize(series_id, points)
        evidence = Evidence(
            citation_id=f"fred:{series_id}",
            source="fred",
            title=series_id,
            text=text,
            url=f"https://fred.stlouisfed.org/series/{series_id}",
        )
        return ToolResult(
            [evidence],
            {
                "series_id": series_id,
                "source": source,
                "observations": observed[-24:],
                "summary": text,
                "citation_ids": [evidence.citation_id],
            },
        )

    def _series_many(self, series_ids: list[str]) -> ToolResult:
        evidence = []
        series = []
        errors = []
        for series_id in series_ids:
            result = self._series(series_id)
            evidence.extend(result.evidence)
            series.append(result.raw)
            if result.error:
                errors.append(f"{series_id}: {result.error}")
        note = " ".join(item.text for item in evidence)
        return ToolResult(
            evidence,
            {
                "series": series,
                "summary": note,
                "note": note,
                "citation_ids": [item.citation_id for item in evidence],
            },
            "; ".join(errors) or None,
        )

    def _search_api(self, query: str) -> ToolResult:
        url = API + "/series/search?" + urlencode(
            {
                "search_text": query,
                "api_key": self.api_key,
                "file_type": "json",
                "limit": 3,
            }
        )
        try:
            payload = json.loads(self.http.get(url))
        except Exception as exc:
            return ToolResult([], {"query": query}, f"{type(exc).__name__}: {exc}")
        hits = [
            {"id": item.get("id"), "title": item.get("title")}
            for item in (payload.get("seriess") or [])[:3]
            if item.get("id")
        ]
        if not hits:
            return ToolResult([], {"query": query, "hits": []}, "no FRED series matched")
        result = self._series(hits[0]["id"])
        result.raw["search"] = hits
        return result
