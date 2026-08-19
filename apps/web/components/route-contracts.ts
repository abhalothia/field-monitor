/**
 * Browser-facing operating routes are a product contract: command results,
 * copied links, and in-page controls must describe the same view.
 */

export type MapViewKind = "all" | "reported_farm" | "farmer" | "field_worker";
export type MapFocus = "all" | "disease" | "no_disease" | "visited_l7d" | "recent_checked" | "open_tasks";
export type MapLens = "disease" | "health" | "active" | "compliance";

export type MapRoute = {
  query: string;
  view: MapViewKind;
  days: "all" | "7" | "30";
  show: MapFocus[];
  date: string;
  lens: MapLens;
};

export type FarmerWork = "all" | "open_tasks" | "no_open_tasks";
export type FarmerRecorded = "all" | "location" | "visit" | "photo" | "issue" | "crop";
export type FarmerActivity = "all" | "open_tasks" | "disease_reported" | "updated_week" | "updated_month" | "no_recent_update";
export type FarmerOrder = "open_tasks" | "recently_updated" | "least_updated" | "name";
export type FarmerRoute = {
  query: string;
  work: FarmerWork[];
  recorded: FarmerRecorded[];
  activity: FarmerActivity[];
  order: FarmerOrder;
};

const MAP_FOCUS: readonly MapFocus[] = ["all", "disease", "no_disease", "visited_l7d", "recent_checked", "open_tasks"];
const FARMER_WORK: readonly FarmerWork[] = ["all", "open_tasks", "no_open_tasks"];
const FARMER_RECORDED: readonly FarmerRecorded[] = ["all", "location", "visit", "photo", "issue", "crop"];
const FARMER_ACTIVITY: readonly FarmerActivity[] = ["all", "open_tasks", "disease_reported", "updated_week", "updated_month", "no_recent_update"];

function routeValues<T extends string>(value: string | null, allowed: readonly T[]): T[] {
  const selected = (value || "all").split(",").filter((item): item is T => allowed.includes(item as T));
  return selected.length && !selected.includes("all" as T) ? [...new Set(selected)] : ["all" as T];
}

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
    lens: lens === "health" || lens === "active" || lens === "compliance" ? lens : "disease",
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

/** The farmer directory uses the same compact, shareable contract as Field. */
export function farmerRouteFromSearch(search: string): FarmerRoute {
  const params = new URLSearchParams(search);
  const order = params.get("order");
  return {
    query: params.get("query") || "",
    work: routeValues(params.get("work"), FARMER_WORK),
    recorded: routeValues(params.get("recorded"), FARMER_RECORDED),
    activity: routeValues(params.get("activity"), FARMER_ACTIVITY),
    order: order === "recently_updated" || order === "least_updated" || order === "name" ? order : "open_tasks",
  };
}

export function farmerHref(route: FarmerRoute): string {
  const params = new URLSearchParams();
  if (route.query.trim()) params.set("query", route.query.trim());
  if (!route.work.includes("all")) params.set("work", route.work.join(","));
  if (!route.recorded.includes("all")) params.set("recorded", route.recorded.join(","));
  if (!route.activity.includes("all")) params.set("activity", route.activity.join(","));
  if (route.order !== "open_tasks") params.set("order", route.order);
  const query = params.toString();
  return query ? `/farmers?${query}` : "/farmers";
}

export function reportedProfileHref(kind: "farmer" | "field_worker", id: string): string {
  const params = new URLSearchParams({ [kind === "farmer" ? "person" : "worker"]: id, record: "reported" });
  return `/farmers?${params.toString()}`;
}

export function reviewedFarmerProfileHref(id: string): string {
  return `/farmers?${new URLSearchParams({ person: id, record: "reviewed" }).toString()}`;
}
