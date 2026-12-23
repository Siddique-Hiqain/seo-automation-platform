import { useMemo, useRef, useState, type ReactNode } from "react";
import { Database, KeyRound, Search, SearchX, Trash2, Upload } from "lucide-react";
import { Badge, Button, Card, Dialog, EmptyState, ErrorState, Skeleton } from "../ui";
import { useDeleteKeywords, useFetchKeywordMetrics, useKeywordLibrary, useUploadKeywords } from "../../lib/queries";
import type { KeywordSource, LibraryKeyword } from "../../lib/types";
import { formatDate, parseDate } from "../../lib/utils";

const PAGE_SIZE = 100;
const MAX_FILE_BYTES = 2 * 1024 * 1024;

export const sourceLabel = (s: KeywordSource) => (s === "uploaded" ? "Uploaded" : "AI suggested");

function SourceBadge({ source }: { source: KeywordSource }) {
  return <Badge tone={source === "uploaded" ? "brand" : "neutral"}>{sourceLabel(source)}</Badge>;
}

const dash = <span className="text-ink-3">—</span>;

function metricCell(k: LibraryKeyword, value: ReactNode | null) {
  if (value != null) return value;
  return k.has_metrics ? <span className="text-ink-3">No data</span> : dash;
}

/** Local calendar day of a keyword, used to group the table into date sections. */
function dayKey(value: string | null): string {
  const d = parseDate(value);
  return d ? `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}` : "unknown";
}

function dayLabel(value: string | null): string {
  const d = parseDate(value);
  if (!d) return "Date unknown";
  const today = new Date();
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
  const sameDay = (a: Date, b: Date) =>
    a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  if (sameDay(d, today)) return "Today";
  if (sameDay(d, yesterday)) return "Yesterday";
  return d.toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: d.getFullYear() === today.getFullYear() ? undefined : "numeric",
  });
}

/** Splits rows (already newest first) into consecutive same-day groups. */
function groupByDay(rows: LibraryKeyword[]) {
  const groups: { key: string; label: string; rows: LibraryKeyword[] }[] = [];
  for (const k of rows) {
    const key = dayKey(k.created_at);
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.rows.push(k);
    else groups.push({ key, label: dayLabel(k.created_at), rows: [k] });
  }
  return groups;
}

export function KeywordsActions({ websiteId }: { websiteId: number }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button icon={Upload} onClick={() => setOpen(true)}>
        Upload keywords
      </Button>
      <UploadDialog websiteId={websiteId} open={open} onClose={() => setOpen(false)} />
    </>
  );
}

function UploadDialog({ websiteId, open, onClose }: { websiteId: number; open: boolean; onClose: () => void }) {
  const upload = useUploadKeywords(websiteId);
  const [text, setText] = useState("");
  const [fileError, setFileError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const close = () => {
    if (upload.isPending) return;
    setText("");
    setFileError(null);
    onClose();
  };

  const onFile = async (file: File | undefined) => {
    setFileError(null);
    if (!file) return;
    if (file.size > MAX_FILE_BYTES) {
      setFileError("That file is too large. Keep it under 2 MB.");
      return;
    }
    try {
      setText(await file.text());
    } catch {
      setFileError("Couldn't read that file.");
    }
    if (fileRef.current) fileRef.current.value = "";
  };

  const submit = () =>
    upload.mutate(text, {
      onSuccess: () => {
        setText("");
        onClose();
      },
    });

  return (
    <Dialog
      open={open}
      onClose={close}
      title="Upload keywords"
      description="Add your own keyword list. Use one keyword per line, or a CSV with the keyword in the first column."
      footer={
        <>
          <Button variant="secondary" onClick={close} disabled={upload.isPending}>
            Cancel
          </Button>
          <Button icon={Upload} loading={upload.isPending} disabled={!text.trim()} onClick={submit}>
            Add to library
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div>
          <input
            ref={fileRef}
            type="file"
            accept=".csv,.txt,text/csv,text/plain"
            onChange={(e) => onFile(e.target.files?.[0])}
            className="block w-full cursor-pointer text-sm text-ink-2 file:mr-3 file:cursor-pointer file:rounded-lg file:border file:border-line-strong file:bg-surface file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-ink hover:file:bg-surface-2"
            aria-label="Choose a CSV or text file"
          />
          {fileError && <p className="mt-1.5 text-xs text-red-600">{fileError}</p>}
        </div>
        <div>
          <label htmlFor="kw-paste" className="text-sm font-medium text-ink">
            Or paste keywords
          </label>
          <textarea
            id="kw-paste"
            className="input mt-1.5 h-44 py-2.5 font-mono text-xs"
            placeholder={"web copywriting tips\ncontent creation for websites\nconversion copy"}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <p className="mt-1.5 text-xs text-ink-3">
            Duplicates are ignored. Uploading a keyword the AI already suggested marks it as uploaded. No credits are used
            until you fetch metrics.
          </p>
        </div>
      </div>
    </Dialog>
  );
}

export function KeywordsTab({ websiteId }: { websiteId: number }) {
  const { data, isLoading, error, refetch } = useKeywordLibrary(websiteId);
  const del = useDeleteKeywords(websiteId);
  const fetchMetrics = useFetchKeywordMetrics(websiteId);

  const [query, setQuery] = useState("");
  const [source, setSource] = useState<"all" | KeywordSource>("all");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [confirmDelete, setConfirmDelete] = useState(false);
  // `null` = closed. An empty array means "every keyword without metrics".
  const [confirmFetch, setConfirmFetch] = useState<number[] | null>(null);
  const [uploadOpen, setUploadOpen] = useState(false);

  const all = data?.keywords ?? [];

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return all.filter((k) => (source === "all" || k.source === source) && (!q || k.keyword.toLowerCase().includes(q)));
  }, [all, query, source]);

  const shown = visible.slice(0, limit);
  const shownGroups = groupByDay(shown);
  // Whole-day totals (not just the shown slice), so a header stays right when "Show more" splits a day.
  const perDay = useMemo(() => {
    const m = new Map<string, number>();
    for (const k of visible) {
      const key = dayKey(k.created_at);
      m.set(key, (m.get(key) ?? 0) + 1);
    }
    return m;
  }, [visible]);
  const counts = useMemo(
    () => ({
      uploaded: all.filter((k) => k.source === "uploaded").length,
      ai: all.filter((k) => k.source === "ai_suggested").length,
      missing: all.filter((k) => !k.has_metrics).length,
    }),
    [all],
  );

  const selectedRows = all.filter((k) => selected.has(k.id));
  const selectedMissing = selectedRows.filter((k) => !k.has_metrics).length;
  const allShownSelected = shown.length > 0 && shown.every((k) => selected.has(k.id));

  const toggle = (id: number) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const toggleShown = () =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (allShownSelected) shown.forEach((k) => next.delete(k.id));
      else shown.forEach((k) => next.add(k.id));
      return next;
    });

  if (isLoading)
    return (
      <Card className="divide-y divide-line">
        {Array.from({ length: 6 }, (_, i) => (
          <div key={i} className="flex items-center gap-4 p-4">
            <Skeleton className="size-4" />
            <Skeleton className="h-4 w-1/3" />
            <Skeleton className="ml-auto h-4 w-24" />
          </div>
        ))}
      </Card>
    );
  if (error) return <ErrorState error={error} onRetry={() => refetch()} />;

  if (all.length === 0) {
    return (
      <>
        <Card>
          <EmptyState
            icon={KeyRound}
            title="No keywords yet"
            description="Upload your SEO team's keyword list. Keywords the AI suggests for topics will also show up here once topics are researched."
            action={
              <Button icon={Upload} onClick={() => setUploadOpen(true)}>
                Upload keywords
              </Button>
            }
          />
        </Card>
        <UploadDialog websiteId={websiteId} open={uploadOpen} onClose={() => setUploadOpen(false)} />
      </>
    );
  }

  const fetchCount = confirmFetch == null ? 0 : confirmFetch.length > 0 ? selectedMissing : counts.missing;

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
        <div className="relative flex-1 lg:max-w-xs">
          <Search className="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-ink-3" />
          <input
            className="input pl-10"
            placeholder="Search keywords…"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setLimit(PAGE_SIZE);
            }}
            aria-label="Search keywords"
          />
        </div>
        <select
          value={source}
          onChange={(e) => {
            setSource(e.target.value as "all" | KeywordSource);
            setLimit(PAGE_SIZE);
          }}
          className="input h-10 py-0 text-sm lg:w-auto"
          aria-label="Filter by source"
        >
          <option value="all">All sources</option>
          <option value="uploaded">Uploaded ({counts.uploaded})</option>
          <option value="ai_suggested">AI suggested ({counts.ai})</option>
        </select>
        <div className="flex gap-2 lg:ml-auto">
          <Button
            variant="secondary"
            icon={Database}
            disabled={counts.missing === 0 || fetchMetrics.isPending}
            loading={fetchMetrics.isPending}
            onClick={() => setConfirmFetch([])}
            title={counts.missing === 0 ? "Every keyword already has metrics" : undefined}
          >
            Fetch metrics{counts.missing > 0 ? ` (${counts.missing})` : ""}
          </Button>
        </div>
      </div>

      {selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-brand-500/20 bg-brand-500/5 px-4 py-2.5 text-sm text-brand-700 dark:text-brand-300">
          <span className="font-medium">{selected.size} selected</span>
          <div className="ml-auto flex gap-2">
            <Button
              size="sm"
              variant="secondary"
              icon={Database}
              disabled={selectedMissing === 0 || fetchMetrics.isPending}
              onClick={() => setConfirmFetch(selectedRows.map((k) => k.id))}
            >
              Fetch metrics{selectedMissing > 0 ? ` (${selectedMissing})` : ""}
            </Button>
            <Button size="sm" variant="secondary" icon={Trash2} onClick={() => setConfirmDelete(true)}>
              Delete
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
              Clear
            </Button>
          </div>
        </div>
      )}

      <p className="text-xs text-ink-3">
        Showing {Math.min(shown.length, visible.length)} of {visible.length} keywords · {counts.uploaded} uploaded ·{" "}
        {counts.ai} AI suggested
      </p>

      {visible.length === 0 ? (
        <Card>
          <EmptyState icon={SearchX} title="No keywords match your filters" description="Try clearing the search or filter." />
        </Card>
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-sm">
            <thead>
              <tr className="border-b border-line text-xs text-ink-3">
                <th className="w-10 py-2.5 pl-4">
                  <input
                    type="checkbox"
                    checked={allShownSelected}
                    onChange={toggleShown}
                    aria-label="Select all shown keywords"
                    className="cursor-pointer"
                  />
                </th>
                <th className="py-2.5 pr-3 font-medium">Keyword</th>
                <th className="px-3 py-2.5 font-medium">Source</th>
                <th className="px-3 py-2.5 text-right font-medium">Volume</th>
                <th className="px-3 py-2.5 text-right font-medium">CPC</th>
                <th className="px-3 py-2.5 font-medium">Competition</th>
                <th className="py-2.5 pr-4 pl-3 text-right font-medium">Used in</th>
              </tr>
            </thead>
            {shownGroups.map((group) => {
              const total = perDay.get(group.key) ?? group.rows.length;
              return (
                <tbody key={group.key} className="divide-y divide-line border-t border-line first-of-type:border-t-0">
                  <tr className="bg-surface-2/60">
                    <th colSpan={7} scope="rowgroup" className="py-2 pr-4 pl-4 text-left text-xs font-semibold text-ink-2">
                      {group.label}
                      <span className="ml-2 font-normal text-ink-3">
                        {total} keyword{total === 1 ? "" : "s"}
                      </span>
                    </th>
                  </tr>
                  {group.rows.map((k) => (
                    <tr key={k.id} className="transition hover:bg-surface-2/50">
                      <td className="py-2.5 pl-4">
                        <input
                          type="checkbox"
                          checked={selected.has(k.id)}
                          onChange={() => toggle(k.id)}
                          aria-label={`Select ${k.keyword}`}
                          className="cursor-pointer"
                        />
                      </td>
                      <td className="py-2.5 pr-3 font-medium text-ink" title={`Added ${formatDate(k.created_at, true)}`}>
                        {k.keyword}
                      </td>
                      <td className="px-3 py-2.5">
                        <SourceBadge source={k.source} />
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">
                        {metricCell(k, k.search_volume != null ? k.search_volume.toLocaleString() : null)}
                      </td>
                      <td className="px-3 py-2.5 text-right tabular-nums">
                        {metricCell(k, k.cpc != null ? `$${k.cpc.toFixed(2)}` : null)}
                      </td>
                      <td className="px-3 py-2.5">
                        {metricCell(k, k.competition ? <span className="capitalize">{k.competition.toLowerCase()}</span> : null)}
                      </td>
                      <td className="py-2.5 pr-4 pl-3 text-right tabular-nums text-ink-2">
                        {k.used_in > 0 ? `${k.used_in} topic${k.used_in === 1 ? "" : "s"}` : <span className="text-ink-3">Unused</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              );
            })}
          </table>
          {visible.length > shown.length && (
            <div className="border-t border-line p-3 text-center">
              <Button variant="ghost" size="sm" onClick={() => setLimit((l) => l + PAGE_SIZE)}>
                Show more ({visible.length - shown.length} left)
              </Button>
            </div>
          )}
        </Card>
      )}

      <Dialog
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title={`Delete ${selected.size} keyword${selected.size === 1 ? "" : "s"}?`}
        description="They are removed from the library and from any topic they were assigned to. Articles that are already written are not changed."
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              icon={Trash2}
              loading={del.isPending}
              onClick={() =>
                del.mutate([...selected], {
                  onSuccess: () => {
                    setSelected(new Set());
                    setConfirmDelete(false);
                  },
                })
              }
            >
              Delete
            </Button>
          </>
        }
      />

      <Dialog
        open={confirmFetch != null}
        onClose={() => !fetchMetrics.isPending && setConfirmFetch(null)}
        title="Fetch keyword metrics?"
        description={`This asks DataForSEO for the search volume, CPC and competition of ${fetchCount} keyword${
          fetchCount === 1 ? "" : "s"
        }. Keywords that already have metrics are skipped, and DataForSEO bills each lookup. It can take a minute or two.`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmFetch(null)} disabled={fetchMetrics.isPending}>
              Cancel
            </Button>
            <Button
              icon={Database}
              loading={fetchMetrics.isPending}
              onClick={() =>
                fetchMetrics.mutate(confirmFetch && confirmFetch.length > 0 ? confirmFetch : undefined, {
                  onSuccess: () => setConfirmFetch(null),
                })
              }
            >
              Fetch metrics
            </Button>
          </>
        }
      />
    </div>
  );
}
