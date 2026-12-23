import { useIsMutating, useMutation, useMutationState, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, ApiError } from "./api";
import { recordRun, setAutopilotStep, type StepKey } from "./runLog";
import type { ArticleUpdateRequest, WordPressCredentials } from "./types";

export const keys = {
  websites: ["websites"] as const,
  profile: (id: number) => ["website", id, "profile"] as const,
  topics: (id: number) => ["website", id, "topics"] as const,
  articles: (id: number) => ["website", id, "articles"] as const,
  article: (id: number) => ["article", id] as const,
  keywords: (id: number) => ["website", id, "keywords"] as const,
  topicKeywords: (topicId: number) => ["topic", topicId, "keywords"] as const,
  wordpressIntegration: (id: number) => ["website", id, "wordpress-integration"] as const,
  gscIntegration: (id: number) => ["website", id, "gsc-integration"] as const,
  articleMetrics: (id: number) => ["article", id, "search-metrics"] as const,
};

export const errorMessage = (e: unknown) =>
  e instanceof Error ? e.message : "Something went wrong";

/* ----------------------------- Queries ----------------------------- */

export function useWebsites() {
  return useQuery({ queryKey: keys.websites, queryFn: api.listWebsites });
}

export function useWebsite(id: number) {
  const q = useWebsites();
  return { ...q, data: q.data?.find((w) => w.id === id) };
}

/** Resolves to `null` when the profile hasn't been generated yet (backend answers 404). */
export async function fetchProfile(id: number) {
  try {
    return await api.getProfile(id);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

export function useProfile(id: number) {
  return useQuery({ queryKey: keys.profile(id), queryFn: () => fetchProfile(id) });
}

export function useTopics(id: number) {
  return useQuery({ queryKey: keys.topics(id), queryFn: () => api.getTopics(id) });
}

export function useKeywordLibrary(id: number) {
  return useQuery({ queryKey: keys.keywords(id), queryFn: () => api.getKeywordLibrary(id) });
}

export function useTopicKeywords(topicId: number, enabled = true) {
  return useQuery({
    queryKey: keys.topicKeywords(topicId),
    queryFn: () => api.getTopicKeywords(topicId),
    enabled: enabled && topicId > 0,
  });
}

export function useArticles(id: number) {
  return useQuery({ queryKey: keys.articles(id), queryFn: () => api.listArticles(id) });
}

export function useArticle(id: number) {
  return useQuery({ queryKey: keys.article(id), queryFn: () => api.getArticle(id) });
}

export async function fetchWordPressIntegration(websiteId: number) {
  try {
    return await api.getWordPressIntegration(websiteId);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

export function useWordPressIntegration(websiteId: number) {
  return useQuery({
    queryKey: keys.wordpressIntegration(websiteId),
    queryFn: () => fetchWordPressIntegration(websiteId),
    refetchInterval: (query) => query.state.data ? false : 5000,
  });
}

export function useConnectWordPress(websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (credentials: WordPressCredentials) => api.connectWordPress(websiteId, credentials),
    onSuccess: (integration) => {
      qc.setQueryData(keys.wordpressIntegration(websiteId), integration);
      toast.success("WordPress connected. You can now publish articles.");
    },
  });
}

export function useDisconnectWordPress(websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.disconnectWordPress(websiteId),
    onSuccess: () => {
      qc.setQueryData(keys.wordpressIntegration(websiteId), null);
      toast.success("WordPress disconnected from Hiqain.");
    },
  });
}

/* ----------------------- Google Search Console ----------------------- */

export async function fetchGscIntegration(websiteId: number) {
  try {
    return await api.getGscIntegration(websiteId);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

export function useGscIntegration(websiteId: number) {
  return useQuery({
    queryKey: keys.gscIntegration(websiteId),
    queryFn: () => fetchGscIntegration(websiteId),
  });
}

export function useConnectGsc(websiteId: number) {
  return useMutation({
    mutationFn: () => api.connectGsc(websiteId),
    onSuccess: ({ authorization_url }) => {
      // Hand off to Google's consent screen.
      window.location.href = authorization_url;
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useSelectGscProperty(websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (property: string) => api.selectGscProperty(websiteId, property),
    onSuccess: (integration) => {
      qc.setQueryData(keys.gscIntegration(websiteId), integration);
      toast.success("Search Console property connected.");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useDisconnectGsc(websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.disconnectGsc(websiteId),
    onSuccess: () => {
      qc.setQueryData(keys.gscIntegration(websiteId), null);
      toast.success("Google Search Console disconnected.");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export async function fetchArticleMetrics(articleId: number) {
  try {
    return await api.getArticleMetrics(articleId);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

export function useArticleMetrics(articleId: number) {
  return useQuery({
    queryKey: keys.articleMetrics(articleId),
    queryFn: () => fetchArticleMetrics(articleId),
  });
}

/* ----------------------- Featured image (AI) ---------------------------- */

export const rewriteMutationKey = (articleId: number) => ["rewrite", articleId] as const;

/** Writes the article again from its topic, replacing its title, meta tags, body and FAQs. */
export function useRewriteArticle(articleId: number, websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationKey: rewriteMutationKey(articleId),
    mutationFn: (wordCount?: number | null) => api.rewriteArticle(articleId, wordCount),
    onSuccess: (article) => {
      qc.setQueryData(keys.article(articleId), article);
      qc.invalidateQueries({ queryKey: keys.articles(websiteId) });
      toast.success("Article rewritten");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useIsRewriting(articleId: number) {
  return useIsMutating({ mutationKey: rewriteMutationKey(articleId) }) > 0;
}

export function useRefreshFeaturedImage(articleId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.refreshFeaturedImage(articleId),
    onSuccess: (article) => {
      qc.setQueryData(keys.article(articleId), article);
      toast.success("Featured image updated.");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useRemoveFeaturedImage(articleId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.removeFeaturedImage(articleId),
    onSuccess: (article) => {
      qc.setQueryData(keys.article(articleId), article);
      toast.success("Featured image removed.");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

/* ---------------------------- Mutations ---------------------------- */

export function useCreateWebsite() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.createWebsite,
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.websites }),
  });
}

/* ------------------------------ Agents ------------------------------ */

/** Pages the crawl agent fetches (backend allows 1–25). */
const CRAWL_MAX_PAGES = 10;

const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

interface StepResult {
  summary: string;
  invalidate: readonly (readonly unknown[])[];
}

/** One backend agent per step: runs the request and describes the outcome. */
function agentRunners(id: number, qc: QueryClient): Record<StepKey, () => Promise<StepResult>> {
  return {
    crawl: async () => {
      const r = await api.crawl(id, CRAWL_MAX_PAGES);
      if (r.pages_crawled === 0) throw new Error("No pages could be crawled. Check that the website is reachable.");
      return {
        summary: `Crawled ${plural(r.pages_crawled, "page")}${r.pages_failed ? ` · ${r.pages_failed} failed` : ""}`,
        invalidate: [keys.websites],
      };
    },
    chunk: async () => {
      const r = await api.chunk(id);
      return { summary: `Created ${plural(r.chunks_created, "chunk")} from ${plural(r.pages_chunked, "page")}`, invalidate: [] };
    },
    embed: async () => {
      const r = await api.embed(id);
      return { summary: `Indexed ${plural(r.chunks_embedded, "chunk")}`, invalidate: [] };
    },
    profile: async () => {
      const r = await api.generateProfile(id);
      qc.setQueryData(keys.profile(id), r);
      return { summary: "Business profile ready", invalidate: [keys.profile(id)] };
    },
    topics: async () => {
      const r = await api.researchTopics(id);
      return { summary: `Generated ${plural(r.topics_generated, "topic")}`, invalidate: [keys.topics(id), keys.articles(id)] };
    },
    keywords: async () => {
      const r = await api.researchKeywords(id);
      return { summary: `Fetched metrics for ${plural(r.keywords_created, "keyword")}`, invalidate: [keys.topics(id)] };
    },
    score: async () => {
      const r = await api.scoreTopics(id);
      return { summary: `Scored ${plural(r.topics_scored, "topic")}`, invalidate: [keys.topics(id)] };
    },
  };
}

export const agentsMutationKey = (websiteId: number) => ["agents", websiteId] as const;

export type AgentRunReason = "setup" | "more-topics";

/**
 * Runs the backend agents in order, stopping at the first failure. Used for the
 * automatic setup of a new business and for "More topics". Callbacks live on the
 * mutation (not on `mutate`), so they still fire if the user navigates away.
 */
export function useAgents(websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationKey: agentsMutationKey(websiteId),
    mutationFn: async ({ steps }: { steps: StepKey[]; reason: AgentRunReason }) => {
      const runners = agentRunners(websiteId, qc);
      try {
        for (const step of steps) {
          setAutopilotStep(websiteId, step);
          // Crawling flips the website status to "crawling" on the server.
          if (step === "crawl") setTimeout(() => qc.invalidateQueries({ queryKey: keys.websites }), 400);
          try {
            const { summary, invalidate } = await runners[step]();
            recordRun(websiteId, step, { ok: true, summary });
            await Promise.all(invalidate.map((k) => qc.invalidateQueries({ queryKey: k })));
          } catch (e) {
            recordRun(websiteId, step, { ok: false, summary: errorMessage(e) });
            throw e;
          }
        }
      } finally {
        setAutopilotStep(websiteId, null);
      }
    },
    onSuccess: (_, { reason }) =>
      toast.success(reason === "setup" ? "Setup complete. Your topics are ready." : "New topics are researched and scored."),
    onError: (e) => {
      toast.error(errorMessage(e));
      qc.invalidateQueries({ queryKey: keys.websites });
    },
  });
}

/** Why the agents are currently running for this business, or null when idle. */
export function useAgentRunReason(websiteId: number): AgentRunReason | null {
  const reasons = useMutationState({
    filters: { mutationKey: agentsMutationKey(websiteId), status: "pending" },
    select: (m) => (m.state.variables as { reason?: AgentRunReason } | undefined)?.reason ?? null,
  });
  return reasons[0] ?? null;
}

export function useUploadKeywords(websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (text: string) => api.uploadKeywords(websiteId, text),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: keys.keywords(websiteId) });
      const parts = [`${r.added} added`];
      if (r.claimed) parts.push(`${r.claimed} AI keyword${r.claimed === 1 ? "" : "s"} marked as uploaded`);
      if (r.duplicates) parts.push(`${r.duplicates} duplicate${r.duplicates === 1 ? "" : "s"} skipped`);
      if (r.skipped) parts.push(`${r.skipped} too long, skipped`);
      toast.success(parts.join(" · "));
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useDeleteKeywords(websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids: number[]) => api.deleteKeywords(websiteId, ids),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: keys.keywords(websiteId) });
      qc.invalidateQueries({ queryKey: keys.topics(websiteId) });
      qc.invalidateQueries({ queryKey: ["topic"] });
      toast.success(`${r.deleted} keyword${r.deleted === 1 ? "" : "s"} deleted.`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useFetchKeywordMetrics(websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids?: number[]) => api.fetchKeywordMetrics(websiteId, ids),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: keys.keywords(websiteId) });
      qc.invalidateQueries({ queryKey: keys.topics(websiteId) });
      qc.invalidateQueries({ queryKey: ["topic"] });
      if (r.requested === 0) toast.info("Every keyword already has metrics.");
      else
        toast.success(
          `Looked up ${r.requested} keyword${r.requested === 1 ? "" : "s"}: ${r.with_data} had search data.` +
            (r.remaining ? ` ${r.remaining} more are waiting. Run it again to continue.` : ""),
        );
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useSetTopicKeywords(websiteId: number, topicId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ primaryId, secondaryIds }: { primaryId: number | null; secondaryIds: number[] }) =>
      api.setTopicKeywords(topicId, primaryId, secondaryIds),
    onSuccess: (data) => {
      qc.setQueryData(keys.topicKeywords(topicId), data);
      qc.invalidateQueries({ queryKey: keys.keywords(websiteId) });
      // A primary keyword can change the topic's priority score.
      qc.invalidateQueries({ queryKey: keys.topics(websiteId) });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export const writeMutationKey = (topicId: number) => ["write", topicId] as const;

export function useWriteArticle(websiteId: number, topicId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationKey: writeMutationKey(topicId),
    mutationFn: (wordCount?: number | null) => api.writeArticle(topicId, wordCount),
    onSuccess: (r) => {
      toast.success(`Article drafted: ${r.article.title ?? "Untitled"}`);
      qc.invalidateQueries({ queryKey: keys.articles(websiteId) });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useIsWriting(topicId: number) {
  return useIsMutating({ mutationKey: writeMutationKey(topicId) }) > 0;
}

export function useUpdateArticle(articleId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: ArticleUpdateRequest) => api.updateArticle(articleId, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.article(articleId) });
      qc.invalidateQueries({ queryKey: ["website"] });
    },
  });
}

export function useDeleteWebsite(websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (confirmUrl: string) => api.deleteWebsite(websiteId, confirmUrl),
    onSuccess: () => {
      qc.removeQueries({ queryKey: ["website", websiteId] });
      qc.setQueryData(keys.websites, (websites: Awaited<ReturnType<typeof api.listWebsites>> | undefined) =>
        websites?.filter((website) => website.id !== websiteId),
      );
      qc.invalidateQueries({ queryKey: keys.websites });
      toast.success("Business deleted.");
    },
  });
}

export function usePublishArticle(articleId: number, websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (status: "draft" | "publish") => api.publishArticle(articleId, status),
    onSuccess: (result) => {
      toast.success(result.status === "publish" ? "Published to WordPress" : "Draft sent to WordPress");
      qc.invalidateQueries({ queryKey: keys.article(articleId) });
      qc.invalidateQueries({ queryKey: keys.articles(websiteId) });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useScheduleArticle(articleId: number, websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    // `scheduledAt` is an ISO 8601 UTC instant (…Z).
    mutationFn: (scheduledAt: string) => api.scheduleArticle(articleId, scheduledAt),
    onSuccess: (article) => {
      qc.setQueryData(keys.article(articleId), article);
      qc.invalidateQueries({ queryKey: keys.articles(websiteId) });
      toast.success("Article scheduled. It will publish automatically.");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useUnscheduleArticle(articleId: number, websiteId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.unscheduleArticle(articleId),
    onSuccess: (article) => {
      qc.setQueryData(keys.article(articleId), article);
      qc.invalidateQueries({ queryKey: keys.articles(websiteId) });
      toast.success("Schedule cancelled.");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}
