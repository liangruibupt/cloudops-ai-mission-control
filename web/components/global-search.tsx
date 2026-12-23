"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { fetchResources } from "@/lib/resources";

export function GlobalSearch() {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const term = query.trim();

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(term), 300);
    return () => window.clearTimeout(timer);
  }, [term]);

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
      }
    }
    document.addEventListener("keydown", shortcut);
    return () => document.removeEventListener("keydown", shortcut);
  }, []);

  const ready = !!term && term === debounced;
  const { data, isFetching, isError } = useQuery({
    queryKey: ["global-resource-search", debounced],
    queryFn: ({ signal }) => fetchResources({
      q: debounced, cloud: "", type: "", region: "", status: "", sort: "", page: 1, page_size: 10,
    }, signal),
    enabled: ready,
    retry: false,
  });
  const items = ready ? data?.items ?? [] : [];
  const visible = open && !!term;

  return (
    <div className="relative min-w-48 flex-1" onBlur={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
    }}>
      <label htmlFor="global-search" className="sr-only">Search resources</label>
      <input
        ref={inputRef}
        id="global-search"
        className="w-full rounded border border-slate-400 bg-transparent px-3 py-2 text-sm"
        placeholder="Search resources (Ctrl/⌘ K)"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={visible}
        aria-controls="global-search-results"
        aria-activedescendant={visible && active >= 0 && items[active] ? `search-result-${active}` : undefined}
        value={query}
        onFocus={() => setOpen(true)}
        onChange={(event) => { setQuery(event.target.value); setActive(-1); setOpen(true); }}
        onKeyDown={(event) => {
          if (event.key === "Escape") { setOpen(false); setActive(-1); }
          if (event.key === "ArrowDown" && items.length) {
            event.preventDefault(); setOpen(true); setActive((current) => (current + 1) % items.length);
          }
          if (event.key === "ArrowUp" && items.length) {
            event.preventDefault(); setOpen(true); setActive((current) => (current <= 0 ? items.length - 1 : current - 1));
          }
          if (event.key === "Enter" && visible && active >= 0 && items[active]) {
            event.preventDefault(); setOpen(false); router.push(`/resources/${encodeURIComponent(items[active].id)}`);
          }
        }}
      />
      {visible && (
        <div className="search-results absolute z-10 mt-1 w-full rounded border border-slate-300 bg-white p-2 text-sm shadow-lg">
          {(!ready || isFetching) && <p role="status">Searching resources...</p>}
          {ready && !isFetching && isError && <p role="alert">Could not search resources.</p>}
          {ready && !isFetching && !isError && items.length === 0 && <p role="status">No resources found.</p>}
          <ul id="global-search-results" role="listbox" aria-label="Resource results">
            {items.map((item, index) => (
              <li
                key={item.id}
                id={`search-result-${index}`}
                role="option"
                aria-selected={index === active}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => { setOpen(false); router.push(`/resources/${encodeURIComponent(item.id)}`); }}
                onMouseMove={() => setActive(index)}
                className={`cursor-pointer rounded px-2 py-2 ${index === active ? "bg-blue-700 text-white" : ""}`}
              >
                {item.name || `Resource ${item.id}`}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
