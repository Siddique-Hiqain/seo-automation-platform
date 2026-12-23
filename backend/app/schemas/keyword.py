from datetime import datetime

from pydantic import BaseModel, Field


class KeywordResearchResponse(BaseModel):
    website_id: int
    keywords_created: int


class KeywordOut(BaseModel):
    id: int
    keyword: str
    source: str
    search_volume: int | None = None
    cpc: float | None = None
    competition: str | None = None
    has_metrics: bool = False
    used_in: int = 0
    # When the keyword was added to the library (uploaded, or synced from a topic).
    created_at: datetime | None = None


class KeywordLibraryResponse(BaseModel):
    website_id: int
    keywords: list[KeywordOut]


class KeywordUploadRequest(BaseModel):
    # Raw pasted text or the contents of a CSV / TXT file.
    text: str = Field(max_length=500_000)


class KeywordUploadResponse(BaseModel):
    added: int
    duplicates: int
    claimed: int
    skipped: int


class KeywordIdsRequest(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)


class KeywordFetchMetricsRequest(BaseModel):
    # None means every keyword in the library that has no metrics yet.
    ids: list[int] | None = Field(default=None, max_length=5000)


class KeywordFetchMetricsResponse(BaseModel):
    requested: int
    with_data: int
    remaining: int


class TopicKeywordsResponse(BaseModel):
    topic_id: int
    primary: KeywordOut | None = None
    secondary: list[KeywordOut] = []


class TopicKeywordsRequest(BaseModel):
    primary_id: int | None = None
    secondary_ids: list[int] = Field(default_factory=list, max_length=10)
