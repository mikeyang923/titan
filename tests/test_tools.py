import json

from research_agent.tools.arxiv import ArxivTool, arxiv_search_query, parse_arxiv
from research_agent.tools.fred import FredTool, parse_fred_csv, summarize
from research_agent.tools.wikipedia import WikipediaTool

WIKI_SEARCH = {
    "query": {
        "search": [
            {
                "pageid": 42,
                "title": "Discount window",
                "snippet": "A <b>lending</b> facility.",
            }
        ]
    }
}
WIKI_EXTRACT = {"query": {"pages": {"42": {"extract": "The discount window lends reserves."}}}}

ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2401.00001v2</id>
    <title>Credit  risk models</title>
    <summary>A paper about machine learning.</summary>
    <published>2024-01-02T00:00:00Z</published>
    <author><name>Ada Lovelace</name></author>
    <link rel="alternate" href="http://arxiv.org/abs/2401.00001v2"/>
  </entry>
</feed>
"""

FRED_CSV = """observation_date,UNRATE
2024-11-01,4.2
2025-11-01,4.5
"""


class MapHttp:
    def __init__(self, mapping):
        self.mapping = mapping
        self.urls = []

    def get(self, url):
        self.urls.append(url)
        for key, body in self.mapping.items():
            if key in url:
                return body
        raise AssertionError(url)


def test_wikipedia_search_and_extract():
    http = MapHttp(
        {
            "list=search": json.dumps(WIKI_SEARCH),
            "prop=extracts": json.dumps(WIKI_EXTRACT),
        }
    )
    result = WikipediaTool(http).run("discount window")
    assert result.error is None
    assert result.evidence[0].citation_id == "wiki:42"
    assert "lends reserves" in result.evidence[0].text
    assert result.evidence[0].url.endswith("Discount_window")


def test_wiki_list_markers_are_removed():
    from research_agent.tools.wikipedia import _plain_wiki

    assert _plain_wiki("* 4.5% Plus:\n* A mandatory buffer") == "4.5% Plus: A mandatory buffer"


def test_wikipedia_includes_a_section_that_matches_the_query():
    http = MapHttp(
        {
            "list=search": json.dumps(WIKI_SEARCH),
            "prop=extracts": json.dumps(WIKI_EXTRACT),
            "prop=sections": json.dumps({"parse": {"sections": [
                {"index": "3", "toclevel": 2, "line": "CET1 capital requirements"},
            ]}}),
            "prop=wikitext": json.dumps({"parse": {"wikitext": {"*": "Banks must hold a minimum CET1 ratio of 4.5%."}}}),
        }
    )
    result = WikipediaTool(http).run("Basel III capital requirements")
    assert "4.5%" in result.evidence[0].text


def test_arxiv_parser_and_tool():
    papers = parse_arxiv(ARXIV_XML)
    assert papers[0]["id"] == "2401.00001v2"
    assert papers[0]["title"] == "Credit risk models"
    http = MapHttp({"export.arxiv.org": ARXIV_XML})
    result = ArxivTool(http, min_interval=0).run("credit risk")
    assert result.evidence[0].citation_id == "arxiv:2401.00001v2"
    assert result.raw["search_query"] == "all:credit AND all:risk"


def test_arxiv_query_drops_malformed_syntax_and_dates_recent_work():
    assert arxiv_search_query('ti:("yield curve" OR inversion) 2020:2023') == (
        "all:yield AND all:curve AND all:inversion"
        " AND submittedDate:[20211130 TO 20261130]"
    )
    assert arxiv_search_query("recent sparse attention") == (
        "all:sparse AND all:attention AND submittedDate:[20211130 TO 20261130]"
    )


def test_fred_csv_summary_and_keyless_series():
    points = parse_fred_csv(FRED_CSV)
    text = summarize("UNRATE", points)
    assert "Comparison date 2024-11-01" in text
    assert "2025-11-01: 4.5" in text
    assert "+0.3" in text
    http = MapHttp({"fredgraph.csv": FRED_CSV})
    result = FredTool(http).run("UNRATE")
    assert result.evidence[0].citation_id == "fred:UNRATE"
    assert result.raw["source"] == "fred-csv"
    assert result.raw["observations"][-1] == ("2025-11-01", 4.5)


def test_fred_summary_states_missing_comparison_date():
    rows = parse_fred_csv(
        "observation_date,UNRATE\n2025-09-01,4.4\n2025-10-01,\n2026-10-01,4.1\n"
    )
    text = summarize("UNRATE", rows)
    assert "Comparison date 2025-10-01" in text
    assert "no observation" in text
    assert "2025-09-01: 4.4" in text
    assert "30 days before" in text


def test_catalog_phrase_fetches_one_series_without_a_key():
    http = MapHttp({"fredgraph.csv": FRED_CSV})
    result = FredTool(http).run("unemployment rate")
    assert result.evidence[0].citation_id == "fred:UNRATE"
    assert result.raw["catalog_match"] == "UNRATE"
    assert "UNRATE" in FredTool.description


def test_ambiguous_catalog_phrase_does_not_fetch():
    http = MapHttp({})
    result = FredTool(http).run("treasury yield")
    assert result.evidence == []
    assert result.raw["candidates"] == ["DGS2", "DGS10", "T10Y2Y"]
    assert http.urls == []


def test_query_with_two_series_ids_fetches_both():
    http = MapHttp({"fredgraph.csv": FRED_CSV})
    result = FredTool(http).run("T10Y2Y DGS2")
    assert [item.citation_id for item in result.evidence] == ["fred:T10Y2Y", "fred:DGS2"]
    assert len(http.urls) == 2


def test_query_with_three_series_ids_fetches_all():
    http = MapHttp({"fredgraph.csv": FRED_CSV})
    result = FredTool(http).run("UNRATE PAYEMS GDP")
    assert [item.citation_id for item in result.evidence] == ["fred:UNRATE", "fred:PAYEMS", "fred:GDP"]
    assert len(http.urls) == 3
    assert result.error is None


def test_tool_description_does_not_invite_the_env_var_as_a_query():
    assert "FRED_API_KEY" not in FredTool.description


def test_unknown_phrase_without_key_does_not_guess():
    result = FredTool(MapHttp({})).run("banana prices")
    assert result.evidence == []
    assert "No catalog series matched" in result.error


def test_fred_search_uses_api_key_then_observations():
    http = MapHttp(
        {
            "series/search": json.dumps({"seriess": [{"id": "UNRATE", "title": "Unemployment"}]}),
            "series/observations": json.dumps(
                {"observations": [{"date": "2025-11-01", "value": "4.5"}]}
            ),
        }
    )
    result = FredTool(http, api_key="test-key").run("U6 unemployment")
    assert result.evidence[0].citation_id == "fred:UNRATE"
    assert "api_key=test-key" in http.urls[0]
    assert result.raw["source"] == "fred-api"
