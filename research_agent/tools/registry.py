from research_agent.models import ToolResult


class Registry:
    def __init__(self, tools: list):
        self.tools = {tool.name: tool for tool in tools}

    def catalog(self) -> str:
        return "\n".join(f"- {tool.name}: {tool.description}" for tool in self.tools.values())

    def run(self, name: str, query: str) -> ToolResult:
        tool = self.tools.get(name)
        if tool is None:
            return ToolResult(evidence=[], raw={"query": query}, error=f"unknown tool: {name}")
        try:
            return tool.run(query)
        except Exception as exc:
            return ToolResult(
                evidence=[],
                raw={"query": query},
                error=f"{type(exc).__name__}: {exc}",
            )
