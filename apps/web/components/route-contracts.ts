/**
 * Browser-facing operating routes are a product contract: command results,
 * copied links, and in-page controls must describe the same view.
 */

export type MapViewKind = "all" | "reported_farm" | "farmer" | "field_worker";
export type MapFocus = "all" | "disease" | "no_disease" | "visited_l7d" | "recent_checked" | "open_tasks";
export type MapLens = "disease" | "active" | "compliance";

export type MapRoute = {
  query: string;
  view: MapViewKind;
  days: "all" | "7" | "30";
  show: MapFocus[];
  date: string;
  lens: MapLens;
};

const MAP_FOCUS: readonly MapFocus[] = ["all", "disease", "no_disease", "visited_l7d", "recent_checked", "open_tasks"];

export function mapRouteFromSearch(search: string): MapRoute {
  const params = new URLSearchParams(search);
  const view = params.get("view");
  const days = params.get("days");
  const lens = params.get("lens");
  const requestedFocus = (params.get("show") || "all").split(",").filter((item): item is MapFocus => MAP_FOCUS.includes(item as MapFocus));
  return {
    query: params.get("query") || "",
    view: view === "reported_farm" || view === "farmer" || view === "field_worker" ? view : "all",
    days: days === "all" || days === "7" || days === "30" ? days : "30",
    show: requestedFocus.length && !requestedFocus.includes("all") ? [...new Set(requestedFocus)] : ["all"],
    date: params.get("date") || "",
    lens: lens === "active" || lens === "compliance" ? lens : "disease",
  };
}

export function mapHref(route: MapRoute): string {
  const params = new URLSearchParams();
  if (route.query.trim()) params.set("query", route.query.trim());
  if (route.view !== "all") params.set("view", route.view);
  if (route.days !== "30") params.set("days", route.days);
  if (!route.show.includes("all")) params.set("show", route.show.join(","));
  if (route.date) params.set("date", route.date);
  if (route.lens !== "disease") params.set("lens", route.lens);
  const query = params.toString();
  return query ? `/map?${query}` : "/map";
}

export function reportedProfileHref(kind: "farmer" | "field_worker", id: string): string {
  const params = new URLSearchParams({ [kind === "farmer" ? "person" : "worker"]: id, record: "reported" });
  return `/farmers?${params.toString()}`;
}

export function reviewedFarmerProfileHref(id: string): string {
  return `/farmers?${new URLSearchParams({ person: id, record: "reviewed" }).toString()}`;
}
