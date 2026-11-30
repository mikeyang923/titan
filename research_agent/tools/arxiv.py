import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import urlencode

from research_agent.models import Evidence, ToolResult

API = "https://export.arxiv.org/api/query"
ATOM = "{http://www.w3.org/2005/Atom}"


_WORD = re.compile(r"[A-Za-z][A-Za-z-]{2,}")
_SKIP = {"and", "or", "andnot", "ti", "abs", "all", "recent"}
# The eval date is fixed so a saved trace does not depend on the clock.
_RECENT_START = "20211130"
_RECENT_END = "20261130"


def arxiv_search_query(query: str) -> str:
    """Keep words only. Spaces in the API mean OR, and raw boolean syntax returned HTTP 400."""
    recent = bool(re.search(r"\brecent\b|\b20\d{2}\b", query, re.IGNORECASE))
    words = []
    for word in _WORD.findall(query):
        lower = word.lower()
        if lower in _SKIP or lower in words:
            continue
        if re.fullmatch(r"20\d{2}", lower):
            recent = True
            continue
        words.append(lower)
    words = words[:6] or ["research"]
    search = " AND ".join(f"all:{word}" for word in words)
    if recent:
        search += f" AND submittedDate:[{_RECENT_START} TO {_RECENT_END}]"
    return search


def arxiv_id(raw: str) -> str:
    raw = raw.strip().rstrip("/")
    if "/abs/" in raw:
        return raw.split("/abs/")[-1]
    return raw


def parse_arxiv(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    papers = []
    for entry in root.findall(f"{ATOM}entry"):
        raw_id = (entry.findtext(f"{ATOM}id") or "").strip()
        paper_id = arxiv_id(raw_id)
        title = " ".join((entry.findtext(f"{ATOM}title") or "").split())
        if not paper_id or not title or title.lower() == "error":
            continue
        summary = " ".join((entry.findtext(f"{ATOM}summary") or "").split())
        published = (entry.findtext(f"{ATOM}published") or "")[:10]
        authors = [
            " ".join((node.findtext(f"{ATOM}name") or "").split())
            for node in entry.findall(f"{ATOM}author")
        ]
        authors = [name for name in authors if name][:8]
        url = ""
        for link in entry.findall(f"{ATOM}link"):
            if link.attrib.get("rel") == "alternate":
                url = link.attrib.get("href") or ""
                break
        if not url and raw_id.startswith("http"):
            url = raw_id
        papers.append(
            {
                "id": paper_id,
                "title": title,
                "summary": summary[:4000],
                "published": published,
                "authors": authors,
                "url": url,
            }
        )
    return papers


class ArxivTool:
    name = "arxiv"
    description = (
        "Search arXiv abstracts. query is a keyword phrase or an arXiv field query "
        'such as ti:"credit risk". Citation ids are arxiv:{id}.'
    )

    def __init__(self, http, min_interval: float = 3.0, limit: int = 5):
        self.http = http
        self.min_interval = min_interval
        self.limit = limit
        self._last = 0.0

    def run(self, query: str) -> ToolResult:
        search = arxiv_search_query(query)
        url = API + "?" + urlencode(
            {"search_query": search, "start": 0, "max_results": self.limit}
        )
        self._pace()
        try:
            xml_text = self.http.get(url)
        except Exception as exc:
            return ToolResult([], {"query": query}, f"{type(exc).__name__}: {exc}")
        papers = parse_arxiv(xml_text)
        evidence = [
            Evidence(
                citation_id=f"arxiv:{paper['id']}",
                source="arxiv",
                title=paper["title"],
                text=(
                    f"{paper['title']}. {paper['published']}. "
                    f"{', '.join(paper['authors'])}. {paper['summary']}"
                )[:4000],
                url=paper["url"],
            )
            for paper in papers
        ]
        return ToolResult(
            evidence,
            {
                "query": query,
                "search_query": search,
                "papers": papers,
                "citation_ids": [item.citation_id for item in evidence],
            },
        )

    def _pace(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()
