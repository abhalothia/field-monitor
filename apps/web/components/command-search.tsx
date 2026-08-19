"use client";

import { Command } from "cmdk";
import Fuse from "fuse.js";
import { useEffect, useMemo, useRef, useState } from "react";
import { mapHref } from "./route-contracts";

/** A safe, already-cached operating record that can be opened from Command–K. */
export type CommandSearchItem = {
  id: string;
  kind: "farm" | "farmer" | "field_worker" | "place";
  name: string;
  detail: string;
  href: string;
  keywords?: string[];
};

type CommandDestination = {
  id: string;
  group: "Recent" | "Go" | "Explore" | "Find";
  kind: string;
  name: string;
  detail: string;
  href: string;
  keywords: string[];
};

type AdminQuestionAnswer = {
  id: string;
  intent: string;
  answer: string;
  source: string;
  as_of?: string | null;
  limitations: string[];
  links: Array<{ label: string; href: string }>;
  write_capability: false;
};

export const COMMAND_RECENTS_KEY = "agro-ceo-command-recents-v1";
const COMMAND_RECENT_LIMIT = 5;
const COMMON_QUESTIONS = [
  "What needs attention?",
  "Which farmers need a visit?",
  "Which farms have reported disease?",
  "How did the operation look last week?",
];

function readRecents(): CommandDestination[] {
  try {
    const raw = window.sessionStorage.getItem(COMMAND_RECENTS_KEY);
    const value = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(value)) return [];
    return value.filter((item): item is CommandDestination => Boolean(item && typeof item.id === "string" && typeof item.kind === "string" && typeof item.name === "string" && typeof item.detail === "string" && typeof item.href === "string"))
      .map((item) => ({ id: item.id, group: "Recent" as const, kind: item.kind, name: item.name, detail: item.detail, href: item.href, keywords: Array.isArray(item.keywords) ? item.keywords.filter((keyword): keyword is string => typeof keyword === "string") : [] }))
      .slice(0, COMMAND_RECENT_LIMIT);
  } catch { return []; }
}

function writeRecents(items: CommandDestination[]) {
  try { window.sessionStorage.setItem(COMMAND_RECENTS_KEY, JSON.stringify(items.slice(0, COMMAND_RECENT_LIMIT))); } catch { /* recents never block navigation */ }
}

const DESTINATIONS: CommandDestination[] = [
  { id: "go:today", group: "Go", kind: "Page", name: "Today", detail: "Owner pulse and latest field day", href: "/home", keywords: ["home", "overview", "brief"] },
  { id: "go:field", group: "Go", kind: "Page", name: "Field", detail: "Map, activity, and coverage", href: "/map", keywords: ["map", "field", "locations"] },
  { id: "go:farmers", group: "Go", kind: "Page", name: "Farmers", detail: "People in the field network", href: "/farmers", keywords: ["farmers", "workers", "people"] },
  { id: "go:insights", group: "Go", kind: "Page", name: "Insights", detail: "Coverage, PO rhythm, and data truth", href: "/insights", keywords: ["insights", "metrics", "po", "queue"] },
  { id: "go:campaigns", group: "Go", kind: "Page", name: "Campaigns", detail: "Prepared field audiences", href: "/campaigns", keywords: ["campaigns", "communications", "outreach"] },
  { id: "explore:disease", group: "Explore", kind: "Filter", name: "Disease-reported field activity", detail: "Open the disease lens", href: mapHref({ query: "", view: "all", days: "30", show: ["disease"], date: "", lens: "disease" }), keywords: ["disease", "pest", "issue", "signal"] },
  { id: "explore:clear", group: "Explore", kind: "Filter", name: "No-disease field checks", detail: "Open clear field observations", href: mapHref({ query: "", view: "all", days: "30", show: ["no_disease"], date: "", lens: "disease" }), keywords: ["no disease", "clear", "healthy", "checked"] },
  { id: "explore:visits", group: "Explore", kind: "Filter", name: "Farmer visits in the last 7 days", detail: "Open recent visit activity", href: mapHref({ query: "", view: "farmer", days: "30", show: ["visited_l7d"], date: "", lens: "disease" }), keywords: ["visits", "visited", "recent", "l7d"] },
  { id: "explore:coverage-gap", group: "Explore", kind: "Coverage", name: "Farmers outside 14-day coverage", detail: "Review exactly linked overdue and never-visited farmers", href: "/actions", keywords: ["coverage", "overdue visits", "never visited", "l14", "visit gap"] },
  { id: "explore:accountable-work", group: "Explore", kind: "Work", name: "Accountable operating work", detail: "Owned, dated, audited canonical work", href: "/actions", keywords: ["work", "due", "owner", "blocked", "submitted", "queue"] },
  { id: "explore:open-work", group: "Explore", kind: "Filter", name: "Source tasks marked open", detail: "TrackWick pending or in-progress status", href: "/farms?activity=open_tasks", keywords: ["source work", "source tasks", "queue", "pending"] },
  { id: "explore:signal-quality", group: "Explore", kind: "Filter", name: "Signal quality and severity", detail: "Inspect what can be risk-ranked", href: "/insights", keywords: ["severity", "quality", "unknown", "signal"] },
];

/** Cache-first, keyboard-first command routing. It never asks the network while a person types. */
export function CommandSearch({ items, close, refresh, askEnabled }: {
  items: CommandSearchItem[];
  close: () => void;
  refresh: () => void;
  askEnabled: boolean;
}) {
  const [query, setQuery] = useState("");
  const [recents, setRecents] = useState<CommandDestination[]>([]);
  const [answer, setAnswer] = useState<AdminQuestionAnswer | null>(null);
  const [askError, setAskError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const records = useMemo<CommandDestination[]>(() => items.map((item) => ({
    id: `${item.kind}:${item.id}`, group: "Find", kind: item.kind === "field_worker" ? "Field worker" : item.kind,
    name: item.name, detail: item.detail, href: item.href, keywords: item.keywords || [],
  })), [items]);
  const all = useMemo(() => [...DESTINATIONS, ...records], [records]);
  const search = useMemo(() => new Fuse(all, {
    keys: [{ name: "name", weight: .62 }, { name: "keywords", weight: .24 }, { name: "detail", weight: .14 }],
    includeScore: true, threshold: .34, ignoreLocation: true, minMatchCharLength: 2,
  }), [all]);
  const needle = query.trim();
  const results = useMemo(() => {
    if (!needle) return [...recents, ...DESTINATIONS].filter((item, index, list) => list.findIndex((candidate) => candidate.href === item.href) === index);
    return directFieldCommand(needle, items).concat(search.search(needle).map((result) => result.item))
      .filter((item, index, list) => list.findIndex((candidate) => candidate.id === item.id) === index)
      .slice(0, 12);
  }, [items, needle, recents, search]);
  const groups = useMemo(() => (["Recent", "Go", "Explore", "Find"] as const).map((group) => ({ group, items: results.filter((item) => item.group === group) })).filter((entry) => entry.items.length), [results]);
  useEffect(() => { inputRef.current?.focus(); setRecents(readRecents()); }, []);
  function move(item: CommandDestination) {
    const next = [{ ...item, group: "Recent" as const }, ...recents.filter((recent) => recent.href !== item.href)].slice(0, COMMAND_RECENT_LIMIT);
    writeRecents(next);
    close();
    window.location.assign(item.href);
  }
  function changeQuery(value: string) {
    setQuery(value);
    setAnswer(null);
    setAskError(null);
  }
  async function ask(question = needle) {
    if (!askEnabled || question.trim().length < 2 || asking) return;
    setQuery(question); setAnswer(null); setAskError(null); setAsking(true);
    try {
      const response = await fetch("/api/v1/admin/questions", {
        method: "POST", credentials: "same-origin", headers: { "content-type": "application/json" },
        body: JSON.stringify({ question: question.trim() }),
      });
      const payload = (await response.json().catch(() => null)) as AdminQuestionAnswer & { detail?: string } | null;
      if (!response.ok || !payload) throw new Error(payload?.detail || "The operating question could not be answered.");
      setAnswer(payload);
    } catch (reason) {
      setAskError(reason instanceof Error ? reason.message : "The operating question could not be answered.");
    } finally { setAsking(false); }
  }
  return <Command.Dialog open onOpenChange={(open) => { if (!open) close(); }} label="Command centre" className="global-search-backdrop">
    <Command className="global-search" shouldFilter={false} loop>
      <div className="global-search-input"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.8" cy="10.8" r="6.8" /><path d="m16 16 4.2 4.2" /></svg><Command.Input ref={inputRef} value={query} onValueChange={changeQuery} placeholder="Find a farmer—or ask what needs attention…" />{needle.length > 1 ? <button type="button" className="global-ask-button" onClick={() => void ask()} disabled={!askEnabled || asking}>{asking ? "Reading…" : "Ask"}</button> : null}</div>
      {!needle && askEnabled ? <div className="global-question-prompts" aria-label="Common owner questions"><span>Common questions</span>{COMMON_QUESTIONS.map((question) => <button type="button" key={question} onClick={() => void ask(question)}>{question}</button>)}</div> : null}
      {answer ? <section className="global-answer" aria-live="polite"><p className="eyebrow">Grounded answer · read only</p><strong>{answer.answer}</strong><div><span>{answer.source}</span>{answer.as_of ? <time dateTime={answer.as_of}>As of {answer.as_of}</time> : null}</div>{answer.limitations.map((limitation) => <p key={limitation}>{limitation}</p>)}{answer.links.length ? <nav aria-label="Answer links">{answer.links.map((link) => <a key={link.href} href={link.href} onClick={close}>{link.label} <span aria-hidden="true">→</span></a>)}</nav> : null}</section> : null}
      {askError ? <div className="global-answer-error" role="alert"><strong>Ask is safely unavailable.</strong><span>{askError}</span></div> : null}
      <Command.List className="global-search-results">
        {groups.map(({ group, items: groupItems }) => <Command.Group key={group} heading={group}>{groupItems.map((item) => <Command.Item key={item.id} value={item.id} onSelect={() => move(item)}><span className="global-search-kind">{item.kind}</span><strong>{item.name}</strong><small>{item.detail}</small></Command.Item>)}</Command.Group>)}
        {needle && !results.length ? <Command.Empty>No trusted destination matches that yet.</Command.Empty> : null}
      </Command.List>
      <footer><button type="button" onClick={refresh}>Refresh record</button><span>Search opens records · Ask never writes</span></footer>
    </Command>
  </Command.Dialog>;
}

function directFieldCommand(query: string, items: CommandSearchItem[]): CommandDestination[] {
  const text = query.toLocaleLowerCase();
  const place = items.find((item) => item.kind === "place" && text.includes(item.name.toLocaleLowerCase()));
  if (!place) return [];
  if (/disease|pest|issue|signal/.test(text)) return [{ id: `direct:disease:${place.id}`, group: "Explore", kind: "Filter", name: `Disease activity in ${place.name}`, detail: "Open the disease lens at this place", href: mapHref({ query: place.name, view: "all", days: "30", show: ["disease"], date: "", lens: "disease" }), keywords: [] }];
  if (/visit|visited|recent|l7d/.test(text)) return [{ id: `direct:visit:${place.id}`, group: "Explore", kind: "Filter", name: `Recent visits in ${place.name}`, detail: "Open farmer visit activity at this place", href: mapHref({ query: place.name, view: "farmer", days: "30", show: ["visited_l7d"], date: "", lens: "disease" }), keywords: [] }];
  return [{ id: `direct:place:${place.id}`, group: "Find", kind: "Place", name: `Open ${place.name} on the field map`, detail: "Filter the map to this place", href: mapHref({ query: place.name, view: "all", days: "30", show: ["all"], date: "", lens: "disease" }), keywords: [] }];
}
