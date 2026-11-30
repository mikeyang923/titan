import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

RETRY_STATUS = {429, 500, 502, 503, 504}


class HttpError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class HttpClient:
    def __init__(self, user_agent: str, timeout: float = 20, retries: int = 2):
        self.user_agent = user_agent
        self.timeout = timeout
        self.retries = retries

    def get(self, url: str) -> str:
        return self._read(url, None, {"User-Agent": self.user_agent})

    def post_json(self, url: str, payload: dict) -> dict:
        body = self._read(
            url,
            json.dumps(payload).encode("utf-8"),
            {"User-Agent": self.user_agent, "Content-Type": "application/json"},
        )
        return json.loads(body)

    def _read(self, url: str, data: bytes | None, headers: dict) -> str:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                request = Request(url, data=data, headers=headers)
                with urlopen(request, timeout=self.timeout) as response:
                    return response.read().decode("utf-8", errors="replace")
            except HTTPError as exc:
                last = exc
                if exc.code in RETRY_STATUS and attempt < self.retries:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                detail = exc.read().decode("utf-8", errors="replace")[:300]
                raise HttpError(f"HTTP {exc.code}: {detail}", exc.code) from exc
            except (URLError, TimeoutError, OSError) as exc:
                last = exc
                if attempt < self.retries:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                raise HttpError(str(exc)) from exc
        raise HttpError(str(last))
