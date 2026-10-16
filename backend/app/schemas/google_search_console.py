from pydantic import BaseModel


class GscPropertyOption(BaseModel):
    property: str
    permission: str | None = None


class GscIntegrationResponse(BaseModel):
    id: int
    website_id: int
    status: str
    property: str | None = None
    properties: list[GscPropertyOption] = []
    connected_at: str | None = None


class GscConnectResponse(BaseModel):
    authorization_url: str


class GscSelectPropertyRequest(BaseModel):
    property: str


class SearchMetricPoint(BaseModel):
    date: str
    clicks: int
    impressions: int
    ctr: float
    position: float


class SearchMetricTotals(BaseModel):
    clicks: int
    impressions: int
    ctr: float
    position: float


class ArticleSearchMetricsResponse(BaseModel):
    article_id: int
    property: str | None = None
    has_data: bool
    totals: SearchMetricTotals
    series: list[SearchMetricPoint]
