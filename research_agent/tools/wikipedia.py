import json
import re
from urllib.parse import quote, urlencode

from research_agent.models import Evidence, ToolResult

API = "https://en.wikipedia.org/w/api.php"
TAG = re.compile(r"<[^>]+>")


def strip_html(text: str) -> str:
    cleaned = TAG.sub("", text)
    return (
        cleaned.replace("&quot;", '"')
        .replace("&#039;", "'")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
    )


class WikipediaTool:
    name = "wikipedia"
    description = (
        "Search English Wikipedia. query is a short phrase. "
        "Returns page extracts cited as wiki:{pageid}."
    )

    def __init__(self, http, limit: int = 2):
        self.http = http
        self.limit = limit

    def run(self, query: str) -> ToolResult:
        search_url = API + "?" + urlencode(
            {
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": self.limit,
                "format": "json",
                "utf8": 1,
            }
        )
        try:
            payload = json.loads(self.http.get(search_url))
        except Exception as exc:
            return ToolResult([], {"query": query}, f"{type(exc).__name__}: {exc}")

        evidence: list[Evidence] = []
        hits = []
        for hit in payload.get("query", {}).get("search", []):
            pageid = hit.get("pageid")
            title = hit.get("title") or ""
            if not pageid or not title:
                continue
            extract = self._extract(pageid) or strip_html(hit.get("snippet") or "")
            url = "https://en.wikipedia.org/wiki/" + quote(title.replace(" ", "_"), safe="()'")
            item = Evidence(
                citation_id=f"wiki:{pageid}",
                source="wikipedia",
                title=title,
                text=extract[:4000],
                url=url,
            )
            evidence.append(item)
            hits.append(item.as_dict())
        return ToolResult(
            evidence,
            {"query": query, "hits": hits, "citation_ids": [item.citation_id for item in evidence]},
        )

    def _extract(self, pageid: int) -> str:
        url = API + "?" + urlencode(
            {
                "action": "query",
                "prop": "extracts",
                "explaintext": 1,
                "exchars": 2000,
                "pageids": pageid,
                "format": "json",
            }
        )
        try:
            payload = json.loads(self.http.get(url))
        except Exception:
            return ""
        page = payload.get("query", {}).get("pages", {}).get(str(pageid), {})
        return (page.get("extract") or "").strip()
