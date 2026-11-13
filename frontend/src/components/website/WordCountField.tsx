import { useId } from "react";

export const MIN_WORDS = 300;
export const MAX_WORDS = 4000;
const PRESETS = [800, 1200, 1500, 2000, 3000];

/** Parses the raw input. Empty means "no preference" (null); anything else must be a whole number in range. */
export function parseWordCount(raw: string): { value: number | null; error: string | null } {
  const text = raw.trim();
  if (!text) return { value: null, error: null };
  const n = Number(text);
  if (!Number.isInteger(n) || n < MIN_WORDS || n > MAX_WORDS)
    return { value: null, error: `Enter a whole number between ${MIN_WORDS} and ${MAX_WORDS}.` };
  return { value: n, error: null };
}

/** Shared by the Topics and Articles pages so both collect the target length the same way. */
export function WordCountField({
  value,
  onChange,
  error,
}: {
  value: string;
  onChange: (v: string) => void;
  error?: string | null;
}) {
  const id = useId();
  return (
    <div>
      <label htmlFor={id} className="text-sm font-medium text-ink">
        Word count
      </label>
      <input
        id={id}
        type="number"
        inputMode="numeric"
        min={MIN_WORDS}
        max={MAX_WORDS}
        step={100}
        className="input mt-1.5"
        placeholder="e.g. 1500 (leave empty for the default length)"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        aria-invalid={!!error}
      />
      {error ? (
        <p className="mt-1.5 text-xs text-red-600">{error}</p>
      ) : (
        <p className="mt-1.5 text-xs text-ink-3">
          The article will be about this long ({MIN_WORDS}–{MAX_WORDS} words).
        </p>
      )}
      <div className="mt-2.5 flex flex-wrap gap-1.5">
        {PRESETS.map((p) => (
          <button
            key={p}
            type="button"
            onClick={() => onChange(String(p))}
            className="cursor-pointer rounded-md border border-line bg-surface-2/60 px-2 py-0.5 text-xs text-ink-2 transition hover:text-ink"
          >
            {p}
          </button>
        ))}
      </div>
    </div>
  );
}
