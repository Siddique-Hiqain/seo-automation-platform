import type {
  ArticleDetail,
  ArticleListResponse,
  ArticleSearchMetrics,
  ArticleUpdateRequest,
  ArticleWriterResponse,
  GscConnectResponse,
  GscIntegration,
  HealthResponse,
  KeywordFetchMetricsResponse,
  KeywordLibraryResponse,
  KeywordResearchResponse,
  KeywordUploadResponse,
  TopicKeywords,
  TopicResearchResponse,
  TopicScoreResponse,
  Website,
  WebsiteChunkResponse,
  WebsiteCrawlResponse,
  WebsiteEmbeddingResponse,
  WebsiteProfileResponse,
  WordPressIntegration,
  WordPressCredentials,
  WordPressPublishResponse,
} from "./types";

// Same-origin by default: paths like "/api/websites" and "/health" are sent as-is and,
// in dev, forwarded to FastAPI by the Vite proxy (see vite.config.ts). Set VITE_API_BASE
// to call a backend on another origin.
const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/+$/, "") ?? "";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** Turns FastAPI's `detail` (string or validation error list) into a readable message. */
function extractMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((d) => {
          const loc = Array.isArray(d?.loc) ? d.loc.filter((p: unknown) => p !== "body").join(".") : "";
          return loc ? `${loc}: ${d?.msg}` : d?.msg;
        })
        .filter(Boolean)
        .join("; ");
    }
  }
  return fallback;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...init.headers,
      },
    });
  } catch {
    throw new ApiError(0, "Can't reach the API server. Make sure the backend is running.");
  }

  const text = await res.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }

  if (!res.ok) {
    const fallback =
      res.status === 502 || res.status === 504
        ? "The backend didn't respond. It may be offline or the request timed out."
        : res.status >= 500
          ? "The server hit an unexpected error. Check the backend logs."
          : `Request failed (${res.status})`;
    throw new ApiError(res.status, extractMessage(body, fallback));
  }

  return body as T;
}

const post = <T>(path: string, data?: unknown) =>
  request<T>(path, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data) });

export const api = {
  health: () => request<HealthResponse>("/health"),
  healthDb: () => request<HealthResponse>("/health/db"),
  healthQdrant: () => request<HealthResponse>("/health/qdrant"),

  listWebsites: () => request<Website[]>("/api/websites"),
  createWebsite: (url: string) => post<Website>("/api/websites", { url }),
  deleteWebsite: (id: number, confirmUrl: string) =>
    request<void>(`/api/websites/${id}`, {
      method: "DELETE",
      body: JSON.stringify({ confirm_url: confirmUrl }),
    }),

  crawl: (id: number, maxPages: number) =>
    post<WebsiteCrawlResponse>(`/api/websites/${id}/crawl?max_pages=${maxPages}`),
  chunk: (id: number) => post<WebsiteChunkResponse>(`/api/websites/${id}/chunk`),
  embed: (id: number) => post<WebsiteEmbeddingResponse>(`/api/websites/${id}/embed`),

  generateProfile: (id: number) => post<WebsiteProfileResponse>(`/api/websites/${id}/profile`),
  getProfile: (id: number) => request<WebsiteProfileResponse>(`/api/websites/${id}/profile`),

  researchTopics: (id: number) => post<TopicResearchResponse>(`/api/websites/${id}/topics/research`),
  getTopics: (id: number) => request<TopicResearchResponse>(`/api/websites/${id}/topics`),
  researchKeywords: (id: number) => post<KeywordResearchResponse>(`/api/websites/${id}/keywords/research`),
  getKeywordLibrary: (id: number) => request<KeywordLibraryResponse>(`/api/websites/${id}/keyword-library`),
  uploadKeywords: (id: number, text: string) =>
    post<KeywordUploadResponse>(`/api/websites/${id}/keyword-library/upload`, { text }),
  deleteKeywords: (id: number, ids: number[]) =>
    post<{ deleted: number }>(`/api/websites/${id}/keyword-library/delete`, { ids }),
  fetchKeywordMetrics: (id: number, ids?: number[]) =>
    post<KeywordFetchMetricsResponse>(`/api/websites/${id}/keyword-library/fetch-metrics`, { ids: ids ?? null }),
  getTopicKeywords: (topicId: number) => request<TopicKeywords>(`/api/websites/topics/${topicId}/keywords`),
  setTopicKeywords: (topicId: number, primaryId: number | null, secondaryIds: number[]) =>
    request<TopicKeywords>(`/api/websites/topics/${topicId}/keywords`, {
      method: "PUT",
      body: JSON.stringify({ primary_id: primaryId, secondary_ids: secondaryIds }),
    }),
  scoreTopics: (id: number) => post<TopicScoreResponse>(`/api/websites/${id}/topics/score`),

  writeArticle: (topicId: number, wordCount?: number | null) =>
    post<ArticleWriterResponse>(`/api/websites/topics/${topicId}/write`, wordCount ? { word_count: wordCount } : undefined),
  listArticles: (id: number) => request<ArticleListResponse>(`/api/websites/${id}/articles`),
  getArticle: (articleId: number) => request<ArticleDetail>(`/api/articles/${articleId}`),
  rewriteArticle: (articleId: number, wordCount?: number | null) =>
    post<ArticleDetail>(`/api/articles/${articleId}/rewrite`, wordCount ? { word_count: wordCount } : undefined),
  updateArticle: (articleId: number, data: ArticleUpdateRequest) =>
    request<{ message: string; article_id: number }>(`/api/articles/${articleId}`, {
      method: "PUT",
      body: JSON.stringify(data),
    }),
  getWordPressIntegration: (websiteId: number) =>
    request<WordPressIntegration>(`/api/integrations/wordpress/websites/${websiteId}`),
  wordPressPluginDownloadUrl: () => `${API_BASE}/api/integrations/wordpress/plugin/download`,
  connectWordPress: (websiteId: number, credentials: WordPressCredentials) =>
    request<WordPressIntegration>(`/api/integrations/wordpress/websites/${websiteId}`, {
      method: "PUT",
      body: JSON.stringify(credentials),
      cache: "no-store",
    }),
  disconnectWordPress: (websiteId: number) =>
    request<void>(`/api/integrations/wordpress/websites/${websiteId}`, { method: "DELETE" }),
  publishArticle: (articleId: number, status: "draft" | "publish") =>
    post<WordPressPublishResponse>(`/api/articles/${articleId}/publish`, { status }),
  scheduleArticle: (articleId: number, scheduledAt: string) =>
    post<ArticleDetail>(`/api/articles/${articleId}/schedule`, { scheduled_at: scheduledAt }),
  unscheduleArticle: (articleId: number) =>
    request<ArticleDetail>(`/api/articles/${articleId}/schedule`, { method: "DELETE" }),

  getGscIntegration: (websiteId: number) =>
    request<GscIntegration>(`/api/integrations/google-search-console/websites/${websiteId}`),
  connectGsc: (websiteId: number) =>
    post<GscConnectResponse>(`/api/integrations/google-search-console/websites/${websiteId}/connect`),
  selectGscProperty: (websiteId: number, property: string) =>
    post<GscIntegration>(`/api/integrations/google-search-console/websites/${websiteId}/property`, { property }),
  disconnectGsc: (websiteId: number) =>
    request<void>(`/api/integrations/google-search-console/websites/${websiteId}`, { method: "DELETE" }),
  getArticleMetrics: (articleId: number) =>
    request<ArticleSearchMetrics>(`/api/integrations/google-search-console/articles/${articleId}/metrics`),
  refreshFeaturedImage: (articleId: number) =>
    post<ArticleDetail>(`/api/articles/${articleId}/featured-image`),
  removeFeaturedImage: (articleId: number) =>
    request<ArticleDetail>(`/api/articles/${articleId}/featured-image`, { method: "DELETE" }),
};
