import { describe, expect, it } from "vitest";
import { farmerHref, farmerRouteFromSearch, mapHref, mapRouteFromSearch, reportedProfileHref, reviewedFarmerProfileHref } from "./route-contracts";

describe("operating route contracts", () => {
  it("reads a shareable multi-filter field route", () => {
    expect(mapRouteFromSearch("?query=Khurja&view=farmer&days=7&show=disease,visited_l7d&lens=active")).toEqual({
      query: "Khurja", view: "farmer", days: "7", show: ["disease", "visited_l7d"], date: "", lens: "active",
    });
  });

  it("writes the canonical route without default noise", () => {
    expect(mapHref({ query: "Khurja", view: "farmer", days: "30", show: ["disease"], date: "", lens: "disease" }))
      .toBe("/map?query=Khurja&view=farmer&show=disease");
  });

  it("keeps reviewed and reported profile routes unambiguous", () => {
    expect(reviewedFarmerProfileHref("farmer-1")).toBe("/farmers?person=farmer-1&record=reviewed");
    expect(reportedProfileHref("field_worker", "worker-1")).toBe("/farmers?worker=worker-1&record=reported");
  });

  it("reads and writes shareable farmer filters without defaults", () => {
    expect(farmerRouteFromSearch("?query=Ram&work=open_tasks&recorded=visit,issue&activity=disease_reported,updated_week&order=recently_updated")).toEqual({
      query: "Ram", work: ["open_tasks"], recorded: ["visit", "issue"], activity: ["disease_reported", "updated_week"], order: "recently_updated",
    });
    expect(farmerHref({ query: "Ram", work: ["open_tasks"], recorded: ["all"], activity: ["all"], order: "open_tasks" }))
      .toBe("/farmers?query=Ram&work=open_tasks");
  });
});
