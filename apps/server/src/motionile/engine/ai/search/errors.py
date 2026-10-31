class SearchError(Exception):
    code = "search_failed"

    def __init__(self, reason: str) -> None:
        super().__init__(f"{self.code}: {reason}")
        self.reason = reason


class SearchUnavailable(SearchError):  # noqa: N818
    code = "search_unavailable"


class SearchRateLimited(SearchError):  # noqa: N818
    code = "search_rate_limited"

    def __init__(self, reason: str, *, retry_after_seconds: float | None = None) -> None:
        super().__init__(reason)
        self.retry_after_seconds = retry_after_seconds
