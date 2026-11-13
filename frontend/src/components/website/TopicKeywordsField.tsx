import { useId } from "react";
import { X } from "lucide-react";
import { Spinner } from "../ui";
import { useKeywordLibrary, useSetTopicKeywords, useTopicKeywords } from "../../lib/queries";
import type { LibraryKeyword } from "../../lib/types";

const MAX_SECONDARY = 10;

/** Options grouped by where the keyword came from, so the SEO team's own keywords are easy to find. */
function KeywordOptions({ keywords }: { keywords: LibraryKeyword[] }) {
  const uploaded = keywords.filter((k) => k.source === "uploaded");
  const ai = keywords.filter((k) => k.source !== "uploaded");
  return (
    <>
      {uploaded.length > 0 && (
        <optgroup label="Uploaded by your team">
          {uploaded.map((k) => (
            <option key={k.id} value={k.id}>
              {k.keyword}
            </option>
          ))}
        </optgroup>
      )}
      {ai.length > 0 && (
        <optgroup label="AI suggested">
          {ai.map((k) => (
            <option key={k.id} value={k.id}>
              {k.keyword}
            </option>
          ))}
        </optgroup>
      )}
    </>
  );
}

/**
 * Primary and secondary keywords for one topic. Shared by the Topics and Articles pages.
 * Changes save right away, and the article writer reads what is saved here.
 */
export function TopicKeywordsField({ websiteId, topicId }: { websiteId: number; topicId: number }) {
  const primaryId = useId();
  const secondaryId = useId();
  const library = useKeywordLibrary(websiteId);
  const assigned = useTopicKeywords(topicId);
  const save = useSetTopicKeywords(websiteId, topicId);

  const keywords = library.data?.keywords ?? [];
  const primary = assigned.data?.primary ?? null;
  const secondary = assigned.data?.secondary ?? [];

  const commit = (nextPrimary: number | null, nextSecondary: number[]) =>
    save.mutate({ primaryId: nextPrimary, secondaryIds: nextSecondary });

  const secondaryIds = secondary.map((k) => k.id);
  const taken = new Set([...(primary ? [primary.id] : []), ...secondaryIds]);

  if (library.isLoading || assigned.isLoading)
    return (
      <div className="flex items-center gap-2 text-xs text-ink-3">
        <Spinner className="size-3.5" /> Loading keywords…
      </div>
    );

  if (library.error || assigned.error)
    return <p className="text-xs text-red-600">Couldn't load keywords. Reload the page to try again.</p>;

  if (keywords.length === 0)
    return (
      <div>
        <p className="text-sm font-medium text-ink">Keywords</p>
        <p className="mt-1.5 text-xs text-ink-3">
          No keywords in the library yet. Upload a list on the Keywords page to choose a primary keyword.
        </p>
      </div>
    );

  return (
    <div className="space-y-3">
      <p className="flex items-center gap-2 text-sm font-medium text-ink">
        Keywords {save.isPending && <Spinner className="size-3.5 text-ink-3" />}
      </p>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="min-w-0">
          <label htmlFor={primaryId} className="text-xs font-medium text-ink-2">
            Primary keyword
          </label>
          <select
            id={primaryId}
            className="input mt-1.5 h-10 py-0 text-sm"
            value={primary?.id ?? ""}
            onChange={(e) => commit(e.target.value ? Number(e.target.value) : null, secondaryIds)}
          >
            <option value="">None (the writer chooses)</option>
            {primary && (
              // Keep the current choice visible even though it is filtered out below.
              <option value={primary.id}>{primary.keyword}</option>
            )}
            <KeywordOptions keywords={keywords.filter((k) => !taken.has(k.id))} />
          </select>
        </div>

        <div className="min-w-0">
          <label htmlFor={secondaryId} className="text-xs font-medium text-ink-2">
            Secondary keywords
          </label>
          <select
            id={secondaryId}
            className="input mt-1.5 h-10 py-0 text-sm"
            value=""
            disabled={secondaryIds.length >= MAX_SECONDARY}
            onChange={(e) => e.target.value && commit(primary?.id ?? null, [...secondaryIds, Number(e.target.value)])}
          >
            <option value="">
              {secondaryIds.length >= MAX_SECONDARY ? `Up to ${MAX_SECONDARY} secondary keywords` : "Add a secondary keyword…"}
            </option>
            <KeywordOptions keywords={keywords.filter((k) => !taken.has(k.id))} />
          </select>
        </div>
      </div>

      {secondary.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {secondary.map((k) => (
            <span
              key={k.id}
              className="inline-flex items-center gap-1 rounded-md border border-line bg-surface-2/60 py-0.5 pr-1 pl-2 font-mono text-[11px] text-ink-2"
            >
              {k.keyword}
              <button
                type="button"
                onClick={() =>
                  commit(
                    primary?.id ?? null,
                    secondaryIds.filter((id) => id !== k.id),
                  )
                }
                className="grid size-4 cursor-pointer place-items-center rounded text-ink-3 transition hover:text-ink"
                aria-label={`Remove ${k.keyword}`}
              >
                <X className="size-3" />
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
