from dataclasses import asdict, dataclass


@dataclass
class Evidence:
    citation_id: str
    source: str
    title: str
    text: str
    url: str

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ToolResult:
    evidence: list[Evidence]
    raw: dict
    error: str | None = None


@dataclass
class Fact:
    text: str
    citation_ids: list[str]
    reason: str | None = None


@dataclass
class Answer:
    answer: str
    refused: bool
    facts: list[Fact]
    inferences: list[str]
    citation_ids: list[str]
    unverified: list[Fact]
    dropped_citation_ids: list[str]


@dataclass
class StepRecord:
    rationale: str
    tool: str | None
    arguments: dict | None
    output: dict | None
    error: str | None


@dataclass
class RunResult:
    question: str
    mode: str
    model: str
    steps: list[StepRecord]
    evidence: list[Evidence]
    answer: Answer
    elapsed_ms: int
    trace_path: str
    error: str | None = None
