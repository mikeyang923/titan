from research_agent.config import Settings
from research_agent.http import HttpClient
from research_agent.tools.arxiv import ArxivTool
from research_agent.tools.fred import FredTool
from research_agent.tools.registry import Registry
from research_agent.tools.wikipedia import WikipediaTool


def build_registry(settings: Settings, http: HttpClient) -> Registry:
    return Registry(
        [
            WikipediaTool(http),
            ArxivTool(http, min_interval=settings.arxiv_interval),
            FredTool(http, api_key=settings.fred_api_key),
        ]
    )
