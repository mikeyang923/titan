import json
import re
from urllib.parse import quote, urlencode

from research_agent.models import Evidence, ToolResult

API = "https://en.wikipedia.org/w/api.php"
TAG = re.compile(r"<[^>]+>")
_TOKEN = re.compile(r"[a-z0-9]{4,}")
_LINK = re.compile(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]")
_TEMPLATE = re.compile(r"\{\{[^{}]*\}\}")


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
            if len(evidence) == 0:
                extract = (extract + "\n" + self._matching_section(title, query)).strip()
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

    def _matching_section(self, title: str, query: str) -> str:
        """The lead extract omits later sections. Ratios for Basel III are one example."""
        wanted = {token for token in _TOKEN.findall(query.lower()) if token not in {"what", "when", "with", "from", "that", "this", "have"}}
        if not wanted:
            return ""
        try:
            listed = json.loads(self.http.get(API + "?" + urlencode({
                "action": "parse", "page": title, "prop": "sections", "format": "json",
            })))
        except Exception:
            return ""
        best_index = ""
        best_score = 0
        for section in listed.get("parse", {}).get("sections", []):
            if int(section.get("toclevel") or 9) > 2:
                continue
            score = sum(token in section.get("line", "").lower() for token in wanted)
            if score > best_score:
                best_score = score
                best_index = section.get("index") or ""
        if best_score == 0 or not best_index:
            return ""
        try:
            parsed = json.loads(self.http.get(API + "?" + urlencode({
                "action": "parse", "page": title, "prop": "wikitext", "section": best_index, "format": "json",
            })))
        except Exception:
            return ""
        wikitext = parsed.get("parse", {}).get("wikitext", {})
        raw = wikitext.get("*", "") if isinstance(wikitext, dict) else ""
        return _plain_wiki(raw)[:1500]


def _plain_wiki(raw: str) -> str:
    text = _TEMPLATE.sub(" ", raw)
    text = _LINK.sub(r"\1", text)
    text = re.sub(r"'''?|==+", " ", text)
    text = re.sub(r"(^|\s)\*+\s*", r"\1", text)
    text = TAG.sub(" ", text)
    return " ".join(text.split())
