"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

type Hit = {
  itemId: number;
  name: string;
  slug: string;
  sector: string | null;
  price: number | null;
  inGe500: boolean;
};

/** The only meaningful client-side JavaScript on the site. */
export function Search() {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[]>([]);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const hitsFor = useRef(""); // the text the list belongs to
  const goToFirst = useRef(false); // Enter came before its list
  const boxRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const router = useRouter();

  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) {
      setHits([]);
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const res = await fetch(`/api/search?q=${encodeURIComponent(term)}`, {
          signal: controller.signal,
        });
        if (!res.ok) return;
        const data = (await res.json()) as { results: Hit[] };
        setHits(data.results);
        hitsFor.current = term;
        if (goToFirst.current && data.results[0]) go(data.results[0]);
        goToFirst.current = false;
        setActive(0);
        setOpen(true);
      } catch {
        /* aborted or offline: leave the previous results in place */
      }
    }, 130);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [q]);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      // "/" focuses search the way a terminal would
      if (e.key === "/" && document.activeElement !== inputRef.current) {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  const go = (hit: Hit) => {
    setOpen(false);
    setQ("");
    router.push(`/item/${hit.itemId}-${hit.slug}`);
  };

  return (
    <div className="search" ref={boxRef}>
      <input
        ref={inputRef}
        value={q}
        onChange={(e) => {
          goToFirst.current = false;
          setQ(e.target.value);
        }}
        onFocus={() => hits.length > 0 && setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setActive((i) => Math.min(i + 1, hits.length - 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((i) => Math.max(i - 1, 0));
          } else if (e.key === "Enter") {
            e.preventDefault();
            // The list can still be the one for the text before the last keystroke
            if (hitsFor.current !== q.trim()) goToFirst.current = true;
            else if (hits[active]) go(hits[active]);
          } else if (e.key === "Escape") {
            setOpen(false);
            inputRef.current?.blur();
          }
        }}
        placeholder="Search items  /"
        aria-label="Search items"
        spellCheck={false}
        autoComplete="off"
      />
      {open && q.trim().length >= 2 && (
        <div className="search-results" role="listbox">
          {hits.length === 0 ? (
            <div className="search-empty">No items match “{q.trim()}”.</div>
          ) : (
            hits.map((hit, i) => (
              <div
                key={hit.itemId}
                role="option"
                aria-selected={i === active}
                className={`search-result${i === active ? " active" : ""}`}
                onMouseEnter={() => setActive(i)}
                onMouseDown={(e) => {
                  e.preventDefault();
                  go(hit);
                }}
              >
                <span>
                  {hit.name}
                  {hit.inGe500 && <span className="meta"> · GE500</span>}
                </span>
                <span className="meta">
                  {hit.price === null
                    ? "—"
                    : `${Math.round(hit.price).toLocaleString("en-US")} gp`}
                </span>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}
