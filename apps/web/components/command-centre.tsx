"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { COMMAND_RECENTS_KEY, CommandSearch, CommandSearchItem } from "./command-search";
import { FarmActivityFilter, FarmOrder, FarmStateFilter, MultiFilter, SortMenu } from "./directory-controls";
import { farmerHref, farmerRouteFromSearch, mapHref, mapRouteFromSearch, reportedProfileHref, reviewedFarmerProfileHref, type FarmerRoute, type MapFocus, type MapViewKind } from "./route-contracts";

type View = "home" | "map" | "insights" | "fields" | "farmers" | "communications" | "groups" | "actions" | "settings";
type Language = "en" | "hi";

type OperatingProfile = {
  display_name?: string;
  website_url?: string;
  coverage_label?: string;
  network_summary?: string;
  public_hub_label?: string;
  source_url?: string;
  map_embed_url?: string;
};

type LedgerItem = {
  severity: string;
  action: string;
  entity: { type: string; id: string };
  status: string;
  title: string;
  due_at?: string;
  observed_at?: string;
  allocation_id?: string;
  owner_id?: string;
  proof_required?: boolean;
};

type Portfolio = {
  as_of: string;
  scope: {
    active_farms: { count: number; items: Array<{ id: string; name: string; active_allocation_count: number }> };
    active_allocations: { count: number };
  };
  sources: { configured_count: number; attention: { total_count: number } };
  work: {
    availability: string;
    by_status: Record<string, number>;
    open: { total_count: number };
    overdue: { total_count: number };
    due_next_7_days: { total_count: number };
    blocked: { total_count: number };
    awaiting_review: { total_count: number };
    rejected_rework: { total_count: number };
    lifecycle: { detail: string };
  };
  field_signals: { open: { total_count: number } };
  field_information_requests: { open: { total_count: number } };
  risk_action_ledger: { total_count: number; items: LedgerItem[] };
};

type Runtime = {
  operating_unit?: { id: string; name: string };
  people: Array<{ id: string; name: string; role: string }>;
  allocations: Array<{
    id: string;
    operational_block_id: string;
    crop_name?: string;
    cultivar?: string | null;
    operational_block_name?: string;
    status: string;
  }>;
  reviewed_farms: Array<{ id: string; name: string }>;
  work_items: Array<{ id: string; title: string; status: string; allocation_id?: string }>;
  exceptions: Array<{ id: string; title: string; severity?: string; status: string; allocation_id?: string }>;
  person_operating_relationships?: {
    availability: string;
    items: Array<{ person_id: string; role: string; scope_type: string; starts_on: string; scope_name?: string | null }>;
  };
  latest_field_update?: { operational_block_name?: string; crop_name?: string; submitted_by?: string; observed_at?: string } | null;
};

type DataLane = { key?: string; label?: string; status?: string; detail?: string; next_step?: string };
type DataLanes = { lanes?: DataLane[] };
type ManagerSession = { authenticated: boolean; expires_at?: string; auth_method?: string };
type PilotStage = { key: string; title: string; status: "ready" | "not_started"; next_action: string };
type PilotReadiness = {
  overall: "not_started" | "in_setup" | "ready_for_field_loop";
  progress: { completed: number; total: number };
  next_stage?: PilotStage | null;
  stages: PilotStage[];
  counts: { people: number; operating_units: number; active_allocations: number; open_work_items: number };
};
type OperatingTag = { key: string; label: string; tone: "attention" | "current" | "neutral" };
type OperatingSnapshot = {
  metrics: {
    reported_plot_count: number;
    farm_count: number;
    farmer_count: number;
    open_task_count: number;
    completed_work_count: number;
    visit_count: number;
    disease_report_count: number;
    pest_report_count: number;
    location_evidence_count: number;
    photo_reference_count: number;
    attendance_present_days: number;
    reported_area_acres?: number | null;
    latest_activity_at?: string | null;
    refreshed_at?: string | null;
  };
  tags: OperatingTag[];
  categories?: {
    crop_profile: "pb1" | "1718" | "mixed" | "not_recorded";
    linked_place_count: number;
    latest_activity_kind: "registration" | "visit" | "issue" | "work" | "location" | "photo" | "attendance" | "unknown";
    coverage: {
      location_recorded: boolean;
      photo_recorded: boolean;
      visit_recorded: boolean;
      issue_recorded: boolean;
      area_recorded: boolean;
      crop_recorded: boolean;
      plot_recorded?: boolean;
      field_state_recorded?: boolean;
    };
    field_context?: {
      crop_stage?: string | null;
      water_condition?: string | null;
      kit_status?: string | null;
      observed_at?: string | null;
    };
    freshness: "updated_today" | "updated_this_week" | "updated_this_month" | "earlier_activity" | "no_activity_recorded";
    workload: "no_open_tasks" | "one_to_two_open_tasks" | "three_or_more_open_tasks";
  };
};
type TrackwickFarm = {
  id: string;
  farmer_name: string;
  place: string;
  reported_area_acres?: number | null;
  reported_plot_count?: number | null;
  open_work: number;
  latest_activity_at?: string | null;
  crop_photo_references: number;
  plot_photo_references: number;
  operating?: OperatingSnapshot;
};
type TrackwickFarmer = {
  id: string;
  name: string;
  tag?: string | null;
  farm_candidates: number;
  reported_area_acres?: number | null;
  open_work: number;
  latest_activity_at?: string | null;
  crop_photo_references: number;
  operating?: OperatingSnapshot;
};
type TrackwickFieldWorker = {
  id: string;
  name: string;
  reported_farmer_reach: number;
  open_work: number;
  completed_work: number;
  latest_activity_at?: string | null;
  latest_attendance_on?: string | null;
  operating?: OperatingSnapshot;
};
type TrackwickSignal = {
  id: string;
  finding_kind: "disease" | "pest";
  declared_severity: "unknown" | "low" | "moderate" | "high" | "critical";
  observed_at: string;
  farmer_name?: string | null;
};
type TrackwickWork = {
  id: string;
  label: string;
  status: string;
  farmer_name?: string | null;
  follow_up_at?: string | null;
  opened_at?: string | null;
};
type PlaceOperatingSummary = {
  id: string;
  place: string;
  metrics: {
    reported_farm_count: number;
    farmer_count: number;
    field_worker_count: number;
    open_task_count: number;
    visit_count: number;
    issue_report_count: number;
    location_evidence_count: number;
    photo_reference_count: number;
    latest_activity_at?: string | null;
    refreshed_at?: string | null;
  };
};
type TrackwickBoard = {
  source: { state: string; last_synced_at?: string | null };
  counts: {
    farmers: number;
    farm_candidates: number;
    field_workers: number;
    open_work: number;
    crop_photo_references: number;
    plot_photo_references: number;
    reported_visits: number;
    reported_input_events: number;
    reported_signals: number;
    geotagged_evidence: number;
  };
  farms: TrackwickFarm[];
  farmers: TrackwickFarmer[];
  field_workers: TrackwickFieldWorker[];
  signals: TrackwickSignal[];
  inbox: TrackwickWork[];
  daily_brief?: { as_of: string | null; visits: number; farmers_updated: number; disease_reports: number; open_tasks: number };
  map?: { points: Array<MapPoint>; places?: PlaceOperatingSummary[]; total_points: number; truncated: boolean };
};
type TrackwickMetrics = {
  coverage: { taken_kit: number; visited: number; recent: number; overdue: number; never_visited: number };
  visits: { filed_on_reporting_day: number; filing_officers: number; active_officers: number; active_officers_without_filed_visit: number };
  issues: { window_days: number; observation_count: number; by_issue: Array<{ issue_code: string; count: number; highest_severity: "low" | "moderate" | "high" | "critical" | "unknown" }> };
  pesticides: { event_count: number; off_kit_review_cues: number; events_with_timing_context: number; policy: string };
  outcomes?: { purchase_share?: { availability: "available" | "not_connected"; share_percent?: number | null; season_code?: string | null; snapshot_date?: string | null; reported_farmers?: number; reported_harvest_qtl?: number; fortune_purchase_qtl?: number; basis?: string; limitation?: string } };
  freshness: { status: "available" | "unavailable"; latest_source_updated_at?: string | null; age_hours?: number | null };
  warnings: string[];
};
type PoRhythm = {
  window: { days: number; from: string | null; through: string | null; basis: string };
  workers: Array<{
    id: string;
    name: string;
    reported_visits: number;
    days_with_visits: number;
    visits_per_active_day: number | null;
    reported_present_days: number;
    median_reported_field_minutes: number | null;
    field_span_days: number;
    median_reported_start_minutes: number | null;
    start_time_days: number;
  }>;
  queue: {
    open_count: number;
    aging: { zero_to_seven_days: number; eight_to_thirty_days: number; over_thirty_days: number; unknown_opened_at: number };
    follow_up_dated_count: number;
  };
  limitations: string[];
};
type FarmerCoverage = {
  source: string;
  window: { days: number; as_of: string; cutoff: string };
  summary: {
    eligible_farmers: number;
    recently_visited: number;
    overdue_after_visit: number;
    never_visited: number;
    linked_farmer_count: number;
    unmatched_eligible_count: number;
  };
  items: Array<{ id: string; name: string; coverage_state: "recently_visited" | "overdue_after_visit" | "never_visited"; last_valid_visit_at: string | null }>;
  truncated: boolean;
  limitations: string[];
};
type OwnerPulseTone = "risk" | "coverage" | "signal" | "truth" | "freshness" | "proof";
type OwnerPulseItem = { id: string; category: string; eyebrow: string; headline: string; detail?: string; basis: string; href: string; tone: OwnerPulseTone; score: number; revision: string };
type OwnerPulseMemory = Record<string, { opened_at?: number; revision?: string }>;
type DailyBriefReading = { summary: string; attention: string; model: string };
type ExecutiveSnapshot = {
  checkedAt: string;
  reportedVisits: number | null;
  recentlyReached: number | null;
  priorityDecisions: number | null;
  accountableOpen: number | null;
};
type FarmerCommunicationCohort = {
  key: "all_reported_farmers" | "disease_reported" | "missing_transplant_date" | "no_reported_visit" | "first_spray" | "second_spray" | "second_spray_vayego";
  label: string;
  detail: string;
  minimum_days?: number;
  maximum_days?: number;
  count: number;
};
type FarmerCommunicationRecord = {
  id: string;
  name: string;
  state: "timed" | "excluded";
  exclusion?: string;
  transplanted_on?: string;
  days_since_transplant?: number;
  latest_field_record_at?: string | null;
  crop_stage?: string | null;
  kit_status?: string | null;
  reported_vayego_applied?: boolean;
  reported_issue_since_transplant?: boolean;
  reported_disease: boolean;
  latest_disease_reported_on?: string | null;
  open_work: number;
  place?: string | null;
  place_status: "reported" | "multiple_reported_places" | "not_reported";
};
type FarmerCommunicationBoard = {
  selected_cohort: FarmerCommunicationCohort["key"];
  evaluated_on: string;
  source: { state: string; last_synced_at?: string | null; data_through?: string | null };
  summary: { reported_farmers: number; all_reported_farmers: number; timing_available: number; missing_transplant_date: number; ambiguous_transplant_dates: number; first_timing: number; second_timing: number; second_timing_vayego: number; disease_reported: number; no_reported_visit: number };
  cohorts: FarmerCommunicationCohort[];
  records: FarmerCommunicationRecord[];
  page: { offset: number; limit: number; total: number; has_more: boolean };
  delivery: { state: "audience_ready"; detail: string };
};
type MapSubjectKind = "reported_farm" | "farmer" | "field_worker" | "work" | "point";
type MapPoint = {
  id: string;
  latitude: number;
  longitude: number;
  kind: string;
  confidence: string;
  observed_at: string;
  label: string;
  has_disease?: boolean;
  health?: { crop_condition_score: number | null; crop_stage: string | null; water_condition: string | null; kit_status: string | null } | null;
  input_kinds?: Array<"pesticide" | "fertilizer">;
  input_approval?: boolean | null;
  related_farm?: { id: string; name: string; place: string; farmer_name: string | null } | null;
  subject: { kind: MapSubjectKind; id: string | null; name: string; place: string | null; farmer_name: string | null; open_work: number; operating?: OperatingSnapshot };
};
type ReviewedFarmerCard = {
  state: "reviewed";
  kind: "farmer";
  id: string;
  name: string;
  assignment_count: number;
};
type ProcurementHistory = {
  state: "not_loaded" | "published";
  summary?: {
    counters: { cohorts: number; input_source_rows: number; accepted_source_rows: number };
    coverage: { months: string[]; villages: number; varieties: number; quantity_qtl: number; weighted_rate_per_qtl?: number | null };
  };
};
type PasswordIdentitySummary = {
  id: string;
  person_id: string;
  person_name: string;
  login_id: string;
  access_role: "owner" | "admin" | "field_worker" | "farmer";
  identity_status: "active" | "suspended";
};
type WhatsAppAdminRoster = {
  capacity: number;
  approved_count: number;
  over_capacity: boolean;
  admins: Array<{
    id: string;
    name: string;
    role: "owner" | "admin";
    approval_status: "approved";
    login_status: string;
    phone_last4?: string | null;
  }>;
};

type ReviewedFarmDirectoryItem = {
  state: "reviewed";
  kind: "farm";
  id: string;
  name: string;
  field_count: number;
  crops: string[];
  open_work_count: number;
  latest_update_at?: string | null;
  operating?: OperatingSnapshot;
  reflection?: ReflectionLatest | null;
};
type ReportedFarmDirectoryItem = {
  state: "reported";
  kind: "reported_farm_candidate";
  id: string;
  name: string;
  reported_farmer_name: string;
  reported_area_acres?: number | null;
  reported_plot_count?: number | null;
  open_work_count: number;
  latest_update_at?: string | null;
  operating?: OperatingSnapshot;
  destination: { kind: "review_reported_farm"; id: string };
};
type FarmDirectoryItem = ReviewedFarmDirectoryItem | ReportedFarmDirectoryItem;

type FarmDirectory = FarmDirectoryItem[];
type PersonKind = "farmer" | "field_worker";
type EntityPerson = {
  id: string;
  name: string;
  kind: PersonKind;
  role: string;
  starts_on: string;
  field_id: string;
  field_name: string;
};
type EntityUpdate = {
  id: string;
  occurred_at: string;
  kind: string;
  state: "reviewed" | "reported";
  field_id: string;
  field_name: string;
  summary: string;
  status?: string;
  actor?: string | null;
  finding_kind?: string;
  declared_severity?: string;
  reported_health_score?: number;
  evidence_completeness_score?: number;
};
type ReflectionLatest = {
  reported_health_score: number;
  condition: "on_track" | "watch" | "urgent";
  evidence_completeness_score: number;
  reflection_on: string;
  photo_count: number;
  voice_count: number;
};
type ReflectionMedia = {
  id: string;
  kind: "photo" | "voice" | "file";
  media_type: string;
  size_bytes: number;
  captured_at: string;
  url: string;
};
type FarmReflection = {
  id: string;
  reflection_on: string;
  status: "reviewed";
  farmer_name: string;
  crop_name: string;
  field_id: string;
  field_name: string;
  summary: string;
  crop_stage: string;
  condition: "on_track" | "watch" | "urgent";
  support_needed: string;
  reported_health_score: number;
  evidence_completeness_score: number;
  reviewer_name?: string | null;
  reviewed_at: string;
  updated_at: string;
  media: ReflectionMedia[];
};
type ReflectionReviewItem = Omit<FarmReflection, "status" | "summary" | "crop_stage" | "condition" | "support_needed" | "reported_health_score" | "reviewed_at"> & {
  status: "collecting";
  summary: null;
  crop_stage: null;
  condition: null;
  support_needed: null;
  reported_health_score: null;
  reviewed_at: null;
};
type WhatsAppReadiness = {
  status: "ready" | "inbound_ready" | "blocked";
  live_inbound_eligible: boolean;
  live_outbound_eligible: boolean;
  checks: Record<string, boolean>;
  template_send_supported: boolean;
  gaps: string[];
};
type CommunicationHealth = {
  failed_delivery_count: number;
  unknown_delivery_count: number;
  awaiting_response_count: number;
  review_required_count: number;
  retryable_receipt_count: number;
  unavailable_media_count: number;
  failed_media_count: number;
  identity_review_count: number;
  context_review_count: number;
};
type CommunicationWorkflow = {
  id: string;
  workflow_key: string;
  version: number;
  purpose: string;
  status: "draft" | "published" | "paused";
  trigger: Record<string, unknown>;
  response_deadline_hours: number;
  run_count: number;
  latest_run_at?: string | null;
  open_escalation_count: number;
  published_at?: string | null;
};
type CommunicationRunStep = {
  id: string;
  kind: "reminder" | "escalation";
  due_at: string;
  status: string;
  resolution_note?: string | null;
};
type CommunicationWorkflowRun = {
  id: string;
  person_name: string;
  crop_name: string;
  interaction_status: string;
  created_at: string;
  steps: CommunicationRunStep[];
};
type CommunicationControl = {
  portal: { id: string; name: string };
  readiness: WhatsAppReadiness;
  health: CommunicationHealth;
  reflection_queue: ReflectionReviewItem[];
  workflows: CommunicationWorkflow[];
  runs: CommunicationWorkflowRun[];
};
type FarmRecord = {
  state: "reviewed";
  kind: "farm";
  id: string;
  name: string;
  now: {
    fields: Array<{ id: string; name: string }>;
    active_allocations: Array<{
      id: string;
      crop_name: string;
      cultivar?: string | null;
      season_id: string;
      season_name: string;
    }>;
    open_work_count: number;
    latest_update_at?: string | null;
  };
  people: EntityPerson[];
  updates: EntityUpdate[];
  reflections: {
    latest: ReflectionLatest | null;
    items: FarmReflection[];
    label: string;
    limitation: string;
  };
  context: { state: string; message: string };
  limitations: string[];
};
type ReportedFarmProfile = {
  state: "reported";
  kind: "farm";
  id: string;
  name: string;
  reported: {
    farmer_name: string;
    place: string;
    reported_area_acres?: number | null;
    reported_plot_count?: number | null;
    open_work: number;
    latest_activity_at?: string | null;
    plot_photo_references: number;
    crop_photo_references: number;
    operating?: OperatingSnapshot;
  };
  limitations: string[];
};
type FarmCandidateCase = {
  id: string;
  status: "open" | "held" | "accepted" | "rejected";
  updated_at: string;
  farm_name_suggestion: string;
  farmer_name: string;
  limitations: string[];
  accepted_farm_id?: string | null;
};
type FieldRecord = {
  state: "reviewed";
  kind: "field";
  id: string;
  name: string;
  area_hectares?: number | null;
  farm?: { id: string; name: string } | null;
  geometry: { state: string; message?: string };
  allocations: Array<{
    id: string;
    season_id: string;
    season_name: string;
    crop_name: string;
    cultivar?: string | null;
    area_hectares?: number | null;
    status: string;
    starts_on: string;
    ends_on: string;
  }>;
  people: EntityPerson[];
  updates: EntityUpdate[];
  limitations: string[];
};
type PersonContext = {
  state: "reviewed";
  kind: PersonKind;
  id: string;
  name: string;
  assignments: Array<{
    farm_id: string;
    farm_name: string;
    field_id?: string;
    field_name: string;
    role: string;
    starts_on: string;
  }>;
  context: { state: string; message: string };
  limitations: string[];
};
type ContextRecord = FarmRecord | ReportedFarmProfile | FieldRecord | PersonContext;
type ContextHistoryItem = { record: ContextRecord; openerId: string };
type ContextPanel = {
  kind: ContextRecord["kind"];
  loading: boolean;
  error: string | null;
  record: ContextRecord | null;
  history: ContextHistoryItem[];
  reauth?: boolean;
};
type DirectoryFilters = {
  state: FarmStateFilter[];
  activity: FarmActivityFilter[];
  order: FarmOrder;
  query: string;
  dateFrom: string;
  dateTo: string;
};

type ReportedFarmerProfile = {
  state: "reported";
  kind: "farmer";
  id: string;
  name: string;
  reported?: {
    farm_candidates?: number;
    reported_area_acres?: number | null;
    open_work?: number;
    latest_activity_at?: string | null;
    crop_photo_references?: number;
    operating?: OperatingSnapshot;
    source_activity?: ReportedSourceActivity;
  };
  account?: { state: "not_created" };
  limitations?: string[];
};
type ReportedFieldWorkerProfile = {
  state: "reported";
  kind: "field_worker";
  id: string;
  name: string;
  reported?: {
    reported_farmer_reach?: number;
    open_work?: number;
    completed_work?: number;
    latest_activity_at?: string | null;
    latest_attendance_on?: string | null;
    operating?: OperatingSnapshot;
    source_activity?: ReportedSourceActivity;
  };
  account?: { state: "not_created" };
  limitations?: string[];
};
type ReportedSourceActivity = {
  source_work: number;
  completed_source_work: number;
  reported_visits: number;
  reported_disease: number;
  reported_pest: number;
  reported_input_events: number;
  geotagged_evidence: number;
  latest_crop_context?: {
    observed_at: string;
    crop_stage?: string | null;
    water_condition?: string | null;
    crop_condition_score?: number | null;
  } | null;
};
type PersonProfile = PersonContext | ReportedFarmerProfile | ReportedFieldWorkerProfile;

type ProfileSelection = {
  kind: PersonProfile["kind"];
  loading: boolean;
  error: string | null;
  profile: PersonProfile | null;
  reauth?: boolean;
};

type AgentStatus = "enabled" | "disabled" | "blocked";
type AgentGroup = {
  id: string;
  group_key: string;
  name: string;
  group_type: "district" | "team" | "farmer_cohort";
  status: string;
  member_count: number;
  members_by_role: Record<string, number>;
};
type OperatingAgent = {
  id: string;
  version: number;
  name: string;
  description: string;
  count: number;
  summary: string;
  status: AgentStatus;
  enabled: boolean;
  definition_source: "code";
  editable: false;
  trigger: { kind: string; label: string };
  group_keys: string[];
  groups: AgentGroup[];
  recipient_roles: string[];
  recipient_count: number;
  channel: "in_app" | "whatsapp_direct";
  template_key: string | null;
  blocker: string | null;
  latest_run: {
    id: string;
    scheduled_for: string;
    status: "planned" | "handed_off" | "suppressed" | "completed" | "cancelled";
    selected_count: number;
    handed_off_count: number;
    suppressed_count: number;
    completed_count: number;
    workflow_run_count: number;
  } | null;
};
type CustomAgent = { id: string; name: string; instruction: string; enabled: boolean; status: "in_review" | "live"; updated_at: string };
type AgentBoard = { definition_source: "code"; editable: false; agents: OperatingAgent[]; custom_agents?: CustomAgent[] };

type GroupMemberRole = "farmer" | "field_worker" | "admin" | "agroceo";
type GroupMember = { person_id: string | null; name: string; role: GroupMemberRole };
type GroupMessage = { id: string; sender_name: string; sender_role: GroupMemberRole; text: string; sent_at: string };
type Group = {
  id: string; name: string; territory: string | null; member_count: number;
  last_activity: string | null; last_message: string | null; last_sender: string | null;
  members: GroupMember[]; messages: GroupMessage[];
};
type GroupsBoard = { groups: Group[] };

type State = {
  profile: OperatingProfile | null;
  portfolio: Portfolio | null;
  runtime: Runtime | null;
  lanes: DataLanes | null;
  session: ManagerSession | null;
  readiness: PilotReadiness | null;
  trackwick: TrackwickBoard | null;
  trackwickMetrics: TrackwickMetrics | null;
  poRhythm: PoRhythm | null;
  farmerCoverage: FarmerCoverage | null;
  agents: AgentBoard | null;
  canonicalFarmers: ReviewedFarmerCard[];
  groups: GroupsBoard | null;
  procurementHistory: ProcurementHistory | null;
  loading: boolean;
  error: string | null;
  needsLaunchLogin: boolean;
  stale: boolean;
  updatedAt: string | null;
};

const EMPTY_STATE: State = {
  profile: null,
  portfolio: null,
  runtime: null,
  lanes: null,
  session: null,
  readiness: null,
  trackwick: null,
  trackwickMetrics: null,
  poRhythm: null,
  farmerCoverage: null,
  agents: null,
  canonicalFarmers: [],
  groups: null,
  procurementHistory: null,
  loading: true,
  error: null,
  needsLaunchLogin: false,
  stale: false,
  updatedAt: null,
};

const OPERATING_CACHE_KEY = "agro-ceo-operating-record-v1";
const FIELD_WEATHER_CACHE_PREFIX = "agro-ceo-field-weather-v1:";
const FIELD_WEATHER_CACHE_TTL_MS = 60 * 60_000;
const DIRECTORY_CACHE_PREFIX = "agro-ceo-farm-directory-v1:";
const PROFILE_CACHE_PREFIX = "agro-ceo-profile-v1:";
const OWNER_PULSE_MEMORY_KEY = "agro-ceo-owner-pulse-v1";

function readSessionCache<T>(key: string): T | null {
  try {
    const saved = window.sessionStorage.getItem(key);
    return saved ? JSON.parse(saved) as T : null;
  } catch { return null; }
}

function writeSessionCache(key: string, value: unknown) {
  try { window.sessionStorage.setItem(key, JSON.stringify(value)); } catch { /* caching never blocks the record */ }
}

function clearPrivateBrowserCache() {
  try {
    for (let index = window.sessionStorage.length - 1; index >= 0; index -= 1) {
      const key = window.sessionStorage.key(index);
      if (key === OPERATING_CACHE_KEY || key === OWNER_PULSE_MEMORY_KEY || key === COMMAND_RECENTS_KEY || key?.startsWith(DIRECTORY_CACHE_PREFIX) || key?.startsWith(PROFILE_CACHE_PREFIX)) {
        window.sessionStorage.removeItem(key);
      }
    }
  } catch { /* storage cleanup must never block a sign-out */ }
}

function endExpiredWorkspaceSession() {
  clearPrivateBrowserCache();
  void fetch("/api/v1/launch/logout", { method: "POST", credentials: "same-origin" }).catch(() => undefined);
}

type Translation = {
  home: string; map: string; insights: string; fields: string; farmers: string; communications: string; groups: string; actions: string; settings: string;
  refresh: string; updated: string; loading: string; noData: string; open: string;
  fieldMap: string; programmeContext: string; notFieldMap: string; reviewedFields: string;
  people: string; nextMove: string; dataReadiness: string; unlock: string; lock: string;
  manager: string; signIn: string; signal: string; source: string; fieldUpdates: string;
  evidence: string; work: string; noActions: string; english: string; hindi: string;
  operator: string; farm: string; received: string;
  farmTruth: string;
};

const WORDS: Record<Language, Translation> = {
  en: {
    home: "Today", map: "Field", insights: "Insights", fields: "Farms", farmers: "Farmers", communications: "Campaigns", groups: "Groups", actions: "Agents", settings: "Settings",
    refresh: "Refresh", updated: "Updated", loading: "Reading the operating record…",
    noData: "Nothing has been verified here yet.", open: "Open", fieldMap: "Field map",
    programmeContext: "Programme context", notFieldMap: "This is public programme context, not a farm boundary.",
    reviewedFields: "Reviewed fields", people: "People", nextMove: "Agents", dataReadiness: "Data readiness",
    unlock: "Unlock manager actions", lock: "Lock manager actions", manager: "Manager access",
    signIn: "Sign in", signal: "signals", source: "sources", fieldUpdates: "field updates",
    evidence: "Proof required", work: "work", noActions: "No open actions need attention.",
    english: "EN", hindi: "हि", operator: "Field team", farm: "Farm", received: "Observed",
    farmTruth: "Review",
  },
  hi: {
    home: "आज", map: "फील्ड", insights: "इनसाइट्स", fields: "फार्म", farmers: "किसान", communications: "अभियान", groups: "समूह", actions: "एजेंट", settings: "सेटिंग्स",
    refresh: "ताज़ा करें", updated: "अपडेट", loading: "रिकॉर्ड पढ़ा जा रहा है…",
    noData: "अभी यहां कोई सत्यापित जानकारी नहीं है।", open: "खुला", fieldMap: "खेत का नक्शा",
    programmeContext: "कार्यक्रम संदर्भ", notFieldMap: "यह सार्वजनिक कार्यक्रम संदर्भ है, खेत की सीमा नहीं।",
    reviewedFields: "सत्यापित खेत", people: "लोग", nextMove: "एजेंट", dataReadiness: "डेटा की तैयारी",
    unlock: "मैनेजर कार्रवाइयां खोलें", lock: "मैनेजर कार्रवाइयां बंद करें", manager: "मैनेजर पहुंच",
    signIn: "साइन इन", signal: "संकेत", source: "स्रोत", fieldUpdates: "खेत अपडेट",
    evidence: "प्रमाण ज़रूरी", work: "काम", noActions: "ध्यान देने वाला कोई खुला काम नहीं है।",
    english: "EN", hindi: "हि", operator: "फील्ड टीम", farm: "फार्म", received: "देखा गया",
    farmTruth: "Review",
  },
};

const NAV: Array<{ view: View; href: string }> = [
  { view: "home", href: "/home" },
  { view: "map", href: "/map" },
  { view: "farmers", href: "/farmers" },
  { view: "insights", href: "/insights" },
  { view: "groups", href: "/groups" },
  { view: "communications", href: "/campaigns" },
];

async function readJson<T>(url: string, init?: RequestInit): Promise<{ value: T; response: Response }> {
  const response = await fetch(url, { credentials: "same-origin", cache: "no-store", ...init });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const error = new Error("The operating record is unavailable.") as Error & { status?: number; detail?: string };
    error.status = response.status;
    error.detail = typeof payload?.detail === "string" ? payload.detail : undefined;
    throw error;
  }
  return { value: (await response.json()) as T, response };
}

function count(value?: number) {
  return new Intl.NumberFormat("en-IN").format(value || 0);
}

function quantity(value?: number | null) {
  if (value === null || value === undefined) return "—";
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 }).format(value);
}

function fieldSpan(minutes?: number | null) {
  if (minutes === null || minutes === undefined) return "—";
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  return remainder ? `${hours}h ${remainder}m` : `${hours}h`;
}

function clockTime(minutes?: number | null) {
  if (minutes === null || minutes === undefined) return "—";
  const hour = Math.floor(minutes / 60) % 24;
  const minute = minutes % 60;
  return `${hour % 12 || 12}:${String(minute).padStart(2, "0")} ${hour >= 12 ? "pm" : "am"}`;
}

function personName(value: string) {
  const match = value.match(/\(([^)]+)\)/);
  return match?.[1] || value.replace(/^FC-\d+\s*/i, "").trim() || value;
}

function personCode(value: string) {
  return value.match(/^(FC-\d+)/i)?.[1] || "";
}

function dateTime(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "—" : new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" }).format(date);
}

function updatedAgo(value?: string | null) {
  if (!value) return "No update yet";
  const timestamp = new Date(value).valueOf();
  if (Number.isNaN(timestamp)) return "No update yet";
  const elapsed = Math.max(0, Date.now() - timestamp);
  const minutes = Math.floor(elapsed / 60_000);
  if (minutes < 1) return "Updated just now";
  if (minutes < 60) return `Updated ${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `Updated ${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.floor(hours / 24);
  if (days < 60) return `Updated ${days} day${days === 1 ? "" : "s"} ago`;
  const months = Math.floor(days / 30);
  return `Updated ${months} month${months === 1 ? "" : "s"} ago`;
}

function executiveSnapshot(state: Partial<State>): ExecutiveSnapshot | null {
  if (!state.updatedAt) return null;
  const priorityDecisions = state.portfolio?.risk_action_ledger.items.filter((item) => item.severity === "critical" || item.severity === "high").length;
  return {
    checkedAt: state.updatedAt,
    reportedVisits: state.trackwick ? state.trackwick.counts.reported_visits : null,
    recentlyReached: state.trackwickMetrics ? state.trackwickMetrics.coverage.recent : null,
    priorityDecisions: priorityDecisions ?? null,
    accountableOpen: state.portfolio ? state.portfolio.work.open.total_count : null,
  };
}

function executiveDeltaLines(current: ExecutiveSnapshot, previous: ExecutiveSnapshot) {
  const lines: string[] = [];
  if (current.reportedVisits !== null && previous.reportedVisits !== null) {
    const change = current.reportedVisits - previous.reportedVisits;
    if (change > 0) lines.push(`${count(change)} new visit${change === 1 ? "" : "s"} filed`);
  }
  if (current.recentlyReached !== null && previous.recentlyReached !== null) {
    const change = current.recentlyReached - previous.recentlyReached;
    if (change) lines.push(`L14 reach ${change > 0 ? "up" : "down"} ${count(Math.abs(change))}`);
  }
  if (current.priorityDecisions !== null && previous.priorityDecisions !== null) {
    const change = current.priorityDecisions - previous.priorityDecisions;
    if (change > 0) lines.push(`${count(change)} new priority decision${change === 1 ? "" : "s"}`);
    if (change < 0) lines.push(`${count(Math.abs(change))} decision${change === -1 ? "" : "s"} left the priority queue`);
  }
  if (current.accountableOpen !== null && previous.accountableOpen !== null) {
    const change = current.accountableOpen - previous.accountableOpen;
    if (change) lines.push(`accountable work ${change > 0 ? "up" : "down"} ${count(Math.abs(change))}`);
  }
  return lines.slice(0, 3);
}

function OperatingTagChips({ snapshot, limit = 3 }: { snapshot?: OperatingSnapshot; limit?: number }) {
  return <>{snapshot?.tags.slice(0, limit).map((tag) => <span className={`operating-tag ${tag.tone}`} key={tag.key}>{tag.label}</span>)}</>;
}

function OperatingTags({ snapshot, limit = 3, className = "" }: { snapshot?: OperatingSnapshot; limit?: number; className?: string }) {
  if (!snapshot?.tags.length) return null;
  return <div className={`operating-tags ${className}`.trim()}><OperatingTagChips snapshot={snapshot} limit={limit} /></div>;
}

function activityTimestamp(value?: string | null) {
  const timestamp = value ? new Date(value).valueOf() : 0;
  return Number.isNaN(timestamp) ? 0 : timestamp;
}

function matchesActivityFilters(value: string | null | undefined, openWork: number, filters: FarmActivityFilter[], snapshot?: OperatingSnapshot) {
  if (filters.includes("all")) return true;
  const timestamp = activityTimestamp(value);
  const age = timestamp ? Date.now() - timestamp : Number.POSITIVE_INFINITY;
  return filters.includes("open_tasks") && openWork > 0
    || filters.includes("disease_reported") && Boolean(snapshot?.metrics.disease_report_count)
    || filters.includes("updated_week") && age <= 7 * 86_400_000
    || filters.includes("updated_month") && age <= 30 * 86_400_000
    || filters.includes("no_recent_update") && age > 30 * 86_400_000;
}

function matchesRecordedEvidence(
  snapshot: OperatingSnapshot | undefined,
  filters: Array<"all" | "location" | "visit" | "photo" | "issue" | "crop">,
) {
  if (filters.includes("all")) return true;
  const coverage = snapshot?.categories?.coverage || {
    location_recorded: Boolean(snapshot?.metrics.location_evidence_count),
    photo_recorded: Boolean(snapshot?.metrics.photo_reference_count),
    visit_recorded: Boolean(snapshot?.metrics.visit_count),
    issue_recorded: Boolean((snapshot?.metrics.disease_report_count || 0) + (snapshot?.metrics.pest_report_count || 0)),
    area_recorded: snapshot?.metrics.reported_area_acres !== null && snapshot?.metrics.reported_area_acres !== undefined,
    crop_recorded: false,
  };
  return filters.includes("location") && coverage.location_recorded
    || filters.includes("visit") && coverage.visit_recorded
    || filters.includes("photo") && coverage.photo_recorded
    || filters.includes("issue") && coverage.issue_recorded
    || filters.includes("crop") && coverage.crop_recorded;
}

function roleName(role: string) {
  return role.replaceAll("_", " ");
}

function isFarmer(role: string) {
  return /farmer|grower/i.test(role);
}

export function CommandCentre({ view }: { view: View }) {
  const [language, setLanguage] = useState<Language>("en");
  const [state, setState] = useState<State>(EMPTY_STATE);
  const [managerBusy, setManagerBusy] = useState(false);
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);
  const [notificationMenuOpen, setNotificationMenuOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [profileSelection, setProfileSelection] = useState<ProfileSelection | null>(null);
  const [dailyBriefReading, setDailyBriefReading] = useState<DailyBriefReading | null>(null);
  const [previousExecutiveSnapshot, setPreviousExecutiveSnapshot] = useState<ExecutiveSnapshot | null>(null);
  const stateRef = useRef<State>(EMPTY_STATE);
  const cachedStateRef = useRef<Partial<State> | null>(null);
  const loadRequest = useRef<Promise<void> | null>(null);
  const profileRequest = useRef(0);
  const profileOpener = useRef<string | null>(null);
  const commandToolsRef = useRef<HTMLDivElement>(null);
  const t = WORDS[language];

  useEffect(() => {
    try {
      const cached = window.sessionStorage.getItem(OPERATING_CACHE_KEY);
      if (!cached) return;
      const value = JSON.parse(cached) as Partial<State>;
      if (!value.session?.authenticated) return;
      cachedStateRef.current = value;
      setPreviousExecutiveSnapshot(executiveSnapshot(value));
      // Cached records make the shell feel immediate, but they must never revive an expired sign-in.
      setState((current) => ({ ...current, ...value, session: null, loading: false, error: null }));
    } catch { /* a bad local cache should never block the operating record */ }
  }, []);

  useEffect(() => { stateRef.current = state; }, [state]);

  const dailyBriefKey = state.trackwick?.daily_brief
    ? [state.trackwick.daily_brief.as_of, state.trackwick.daily_brief.visits, state.trackwick.daily_brief.farmers_updated, state.trackwick.daily_brief.disease_reports, state.trackwick.daily_brief.open_tasks].join(":")
    : "";
  useEffect(() => {
    if (!state.session?.authenticated || !dailyBriefKey) {
      setDailyBriefReading(null);
      return;
    }
    let active = true;
    void readJson<{ reading: DailyBriefReading | null }>("/api/v1/trackwick/daily-brief-reading")
      .then(({ value }) => { if (active) setDailyBriefReading(value.reading); })
      .catch(() => { if (active) setDailyBriefReading(null); });
    return () => { active = false; };
  }, [dailyBriefKey, state.session?.authenticated]);

  useEffect(() => {
    if (state.session && !state.session.authenticated) {
      cachedStateRef.current = null;
      try { window.sessionStorage.removeItem(OPERATING_CACHE_KEY); } catch { /* cache cleanup never blocks the record */ }
      return;
    }
    if (!state.session?.authenticated || !state.profile || !state.trackwick) return;
    try {
      const { session: _session, loading: _loading, error: _error, needsLaunchLogin: _needsLaunchLogin, ...cached } = state;
      const cacheValue = { ...cached, session: { authenticated: true } };
      cachedStateRef.current = cacheValue;
      window.sessionStorage.setItem(OPERATING_CACHE_KEY, JSON.stringify(cacheValue));
    } catch { /* cache is an enhancement, not a dependency */ }
  }, [state]);

  const load = useCallback((force = false) => {
    if (loadRequest.current) return loadRequest.current;
    // Always confirm access with the server. The cache is for rendering, never authorization.
    const request = (async () => {
    setState((current) => ({ ...current, loading: current.profile === null, error: null }));
    const results = await Promise.allSettled([
      readJson<OperatingProfile>("/api/v1/operating-profile"),
      readJson<Portfolio>("/api/v1/portfolio"),
      readJson<Runtime>("/api/v1/runtime"),
      readJson<DataLanes>("/api/v1/data-lanes"),
      readJson<ManagerSession>("/api/v1/manager-session/status"),
      readJson<PilotReadiness>("/api/v1/pilot/readiness"),
      readJson<ProcurementHistory>("/api/v1/procurement-history/latest"),
    ]);
    const runtimeIsAwaitingFirstFarm = results[2].status === "rejected" && results[2].reason?.status === 404;
    const rejected = results.find((result, index): result is PromiseRejectedResult => (
      result.status === "rejected" && !(index === 2 && runtimeIsAwaitingFirstFarm)
    ));
    const status = rejected?.reason?.status;
    if (status === 401) {
      endExpiredWorkspaceSession();
      setState((current) => ({ ...current, loading: false, needsLaunchLogin: true }));
      return;
    }
    const previous = stateRef.current;
    const session = results[4].status === "fulfilled" ? results[4].value.value : previous.session;
    const hasPrivateAccess = Boolean(session?.authenticated);
    // Groups is an optional, decoupled surface: it fetches in parallel but with
    // its own catch, so a missing/optional endpoint can never mark the whole
    // operating record "stale" (which would freeze every manager's dashboard).
    const [privateResults, groupsBoard] = hasPrivateAccess
      ? await Promise.all([
          Promise.allSettled([
            readJson<TrackwickBoard>("/api/v1/trackwick/command-centre-board").then(({ value }) => value),
            readJson<TrackwickMetrics>("/api/v1/trackwick/metrics").then(({ value }) => value),
            readJson<PoRhythm>("/api/v1/trackwick/po-rhythm").then(({ value }) => value),
            readJson<FarmerCoverage>("/api/v1/trackwick/farmer-coverage").then(({ value }) => value),
            readJson<ReviewedFarmerCard[]>("/api/v1/people?kind=farmer&limit=100").then(({ value }) => value),
            readJson<AgentBoard>("/api/v1/agents").then(({ value }) => value),
          ]),
          readJson<GroupsBoard>("/api/v1/communications/groups").then(({ value }) => value).catch(() => ({ groups: [] } as GroupsBoard)),
        ])
      : [[], null];
    const privateFailed = privateResults.some((result) => result.status === "rejected");
    const currentRecordExists = Boolean(previous.profile);
    setState((current) => ({
      profile: results[0].status === "fulfilled" ? results[0].value.value : current.profile,
      portfolio: results[1].status === "fulfilled" ? results[1].value.value : current.portfolio,
      runtime: results[2].status === "fulfilled" ? results[2].value.value : current.runtime,
      lanes: results[3].status === "fulfilled" ? results[3].value.value : current.lanes,
      session,
      readiness: results[5].status === "fulfilled" ? results[5].value.value : current.readiness,
      trackwick: hasPrivateAccess ? (privateResults[0]?.status === "fulfilled" ? privateResults[0].value : current.trackwick) : null,
      trackwickMetrics: hasPrivateAccess ? (privateResults[1]?.status === "fulfilled" ? privateResults[1].value : current.trackwickMetrics) : null,
      poRhythm: hasPrivateAccess ? (privateResults[2]?.status === "fulfilled" ? privateResults[2].value : current.poRhythm) : null,
      farmerCoverage: hasPrivateAccess ? (privateResults[3]?.status === "fulfilled" ? privateResults[3].value : current.farmerCoverage) : null,
      agents: hasPrivateAccess ? (privateResults[5]?.status === "fulfilled" ? privateResults[5].value : current.agents) : null,
      canonicalFarmers: hasPrivateAccess ? (privateResults[4]?.status === "fulfilled" ? privateResults[4].value : current.canonicalFarmers) : [],
      groups: hasPrivateAccess ? (groupsBoard ?? current.groups) : null,
      procurementHistory: results[6].status === "fulfilled" ? results[6].value.value : current.procurementHistory,
      loading: false,
      needsLaunchLogin: !session?.authenticated && !currentRecordExists,
      stale: Boolean(rejected || privateFailed),
      updatedAt: rejected || privateFailed ? current.updatedAt : new Date().toISOString(),
      error: rejected && !currentRecordExists ? "The live record could not be reached." : null,
    }));
    })();
    loadRequest.current = request;
    void request.then(
      () => { if (loadRequest.current === request) loadRequest.current = null; },
      () => { if (loadRequest.current === request) loadRequest.current = null; },
    );
    return request;
  }, []);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (!state.session?.authenticated) return;
    const hourly = window.setInterval(() => { void load(true); }, 60 * 60 * 1000);
    return () => window.clearInterval(hourly);
  }, [load, state.session?.authenticated]);

  useEffect(() => {
    let lastRevalidation = 0;
    const revalidate = () => {
      if (document.visibilityState === "hidden" || Date.now() - lastRevalidation < 30_000) return;
      lastRevalidation = Date.now();
      void load();
    };
    window.addEventListener("focus", revalidate);
    window.addEventListener("online", revalidate);
    document.addEventListener("visibilitychange", revalidate);
    return () => {
      window.removeEventListener("focus", revalidate);
      window.removeEventListener("online", revalidate);
      document.removeEventListener("visibilitychange", revalidate);
    };
  }, [load]);

  useEffect(() => {
    function openSearch(event: KeyboardEvent) {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "k") return;
      event.preventDefault();
      setNotificationMenuOpen(false);
      setProfileMenuOpen(false);
      setSearchOpen(true);
    }
    window.addEventListener("keydown", openSearch);
    return () => window.removeEventListener("keydown", openSearch);
  }, []);

  useEffect(() => {
    function dismissMenus(event: PointerEvent) {
      if (!commandToolsRef.current?.contains(event.target as Node)) {
        setNotificationMenuOpen(false);
        setProfileMenuOpen(false);
      }
    }
    function dismissWithEscape(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setNotificationMenuOpen(false);
      setProfileMenuOpen(false);
      setSearchOpen(false);
    }
    document.addEventListener("pointerdown", dismissMenus);
    window.addEventListener("keydown", dismissWithEscape);
    return () => {
      document.removeEventListener("pointerdown", dismissMenus);
      window.removeEventListener("keydown", dismissWithEscape);
    };
  }, []);

  async function openPersonProfile(
    id: string, kind: PersonKind, recordState: "reviewed" | "reported", openerId: string,
  ) {
    if (!state.session?.authenticated) return;
    profileOpener.current = openerId;
    const request = ++profileRequest.current;
    const cacheKey = `${PROFILE_CACHE_PREFIX}${recordState}:${kind}:${id}`;
    const cached = readSessionCache<PersonProfile>(cacheKey);
    setProfileSelection({ kind, loading: !cached, error: null, profile: cached });
    try {
      const { value } = recordState === "reviewed"
        ? await readJson<PersonContext>("/api/v1/people/" + kind + "/" + id)
        : kind === "farmer"
          ? await readJson<ReportedFarmerProfile>("/api/v1/reported-farmer-profiles/" + id)
          : await readJson<ReportedFieldWorkerProfile>("/api/v1/reported-field-worker-profiles/" + id);
      if (request === profileRequest.current) {
        writeSessionCache(cacheKey, value);
        setProfileSelection({ kind, loading: false, error: null, profile: value });
      }
    } catch (error) {
      if (request === profileRequest.current) {
        if (cached) return;
        const reauth = requiresReauthentication(error);
        if (reauth) expireManagerSession(requiresLaunchLogin(error));
        setProfileSelection({ kind, loading: false, error: profileReadError(error), profile: null, reauth });
      }
    }
  }

  function closeProfile() {
    const openerId = profileOpener.current;
    profileRequest.current += 1;
    profileOpener.current = null;
    setProfileSelection(null);
    window.requestAnimationFrame(() => {
      if (openerId) document.getElementById(openerId)?.focus();
    });
  }

  const expireManagerSession = useCallback((launchLogin = false) => {
    if (launchLogin) endExpiredWorkspaceSession();
    setState((current) => ({
      ...current,
      session: launchLogin ? null : { authenticated: false },
      needsLaunchLogin: launchLogin || current.needsLaunchLogin,
    }));
  }, []);

  async function endManagerSession() {
    setManagerBusy(true);
    try {
      clearPrivateBrowserCache();
      const response = await fetch("/api/v1/launch/logout", { method: "POST", credentials: "same-origin" });
      if (!response.ok) throw new Error("Could not sign out.");
      setNotificationMenuOpen(false);
      setProfileMenuOpen(false);
      // A logout must never leave the previous private board on screen.
      setState({ ...EMPTY_STATE, session: { authenticated: false }, loading: false, needsLaunchLogin: true });
    } catch {
      setState((current) => ({ ...current, error: "We could not sign you out. Check your connection and try again." }));
    } finally {
      setManagerBusy(false);
    }
  }

  const notificationItems = (state.agents?.agents || []).filter((agent) => agent.status === "enabled" && agent.count > 0).slice(0, 4);

  if (state.needsLaunchLogin) {
    return (
      <main className="session-wall">
        <section className="session-wall-card"><p className="eyebrow">AGRO CEO</p><h1>Your session ended.</h1><p>For your security, sign in again to continue where you left off.</p><Link href={`/login?next=/${view}&reason=session-expired`} className="primary-action">{t.signIn} <span aria-hidden="true">→</span></Link></section>
      </main>
    );
  }

  return (
    <main className={`command-shell command-shell-${view}`}>
      <header className="command-header">
        <Link className="brand-mark" href="/home"><i aria-hidden="true" /> AGRO CEO</Link>
        <nav className="command-nav" aria-label="AGRO CEO views">
          {NAV.map((item) => <Link key={item.view} href={item.href} aria-current={item.view === view ? "page" : undefined} className={item.view === view ? "nav-link active" : "nav-link"}>{t[item.view]}</Link>)}
        </nav>
        <div className="command-tools" ref={commandToolsRef}>
          <button type="button" className="tool-icon language-toggle" onClick={() => setLanguage((current) => current === "en" ? "hi" : "en")} aria-label="Switch interface language">{language === "en" ? t.hindi : t.english}</button>
          <button type="button" className="command-trigger" onClick={() => { setNotificationMenuOpen(false); setProfileMenuOpen(false); setSearchOpen(true); }} aria-label="Open command centre" title="Command centre (⌘K)"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.8" cy="10.8" r="6.8" /><path d="m16 16 4.2 4.2" /></svg><span>Find or ask</span><kbd>⌘K</kbd></button>
          <div className="notification-menu"><button type="button" className="tool-icon notification-toggle" onClick={() => { setNotificationMenuOpen((current) => !current); setProfileMenuOpen(false); }} aria-expanded={notificationMenuOpen} aria-controls="notification-panel" aria-label={notificationItems.length ? `Notifications: ${notificationItems.length} items need attention` : "Notifications"} title="Notifications"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4" /></svg>{notificationItems.length ? <span className="notification-dot" aria-hidden="true" /> : null}</button>{notificationMenuOpen ? <NotificationDropdown items={notificationItems} close={() => setNotificationMenuOpen(false)} /> : null}</div>
          <div className="profile-menu"><button type="button" className="profile-avatar" onClick={() => { setProfileMenuOpen((current) => !current); setNotificationMenuOpen(false); }} aria-expanded={profileMenuOpen} aria-controls="profile-panel" aria-label="Fortune Farms menu"><img src="/favicon.png" alt="" /></button>{profileMenuOpen ? <div id="profile-panel" className="profile-dropdown"><div className="menu-heading"><strong>Fortune Farms</strong><span>Signed in</span></div><Link href="/settings" onClick={() => setProfileMenuOpen(false)}>Settings</Link><button type="button" onClick={() => void endManagerSession()} disabled={managerBusy}>{managerBusy ? "Logging out…" : "Log out"}</button></div> : null}</div>
        </div>
      </header>
      {searchOpen ? <CommandSearch items={commandSearchItems(state)} close={() => setSearchOpen(false)} refresh={() => void load(true)} askEnabled={Boolean(state.session?.authenticated)} /> : null}
      {view === "home" ? <OwnerPulse state={state} /> : null}

      {view === "home" || view === "map" || view === "insights" || view === "fields" || view === "farmers" || view === "communications" || view === "groups" ? <section className={`command-intro ${view !== "home" ? "command-intro-compact" : ""}`}>
        <div>
          <p className="eyebrow">{state.profile?.coverage_label || "Fortune Farms"}</p>
          {view === "home" ? <FieldMoment points={state.trackwick?.map?.points || []} /> : <h1>{headingFor(view, t)}</h1>}
        </div>
      </section> : null}

      {state.error && view !== "home" ? <div className="honest-notice honest-notice-action" role="status"><span>{state.error}</span><button type="button" onClick={() => void load(true)}>Try again</button></div> : state.stale ? <div className="honest-notice honest-notice-stale honest-notice-action" role="status"><span>Showing your last saved view while we reconnect.</span><button type="button" onClick={() => void load(true)}>Refresh</button></div> : null}
      {view === "home" ? <HomeView t={t} state={state} retry={() => void load(true)} reading={dailyBriefReading} previousSnapshot={previousExecutiveSnapshot} /> : null}
      {view === "map" ? <MapView state={state} /> : null}
      {view === "insights" ? <InsightsView board={state.trackwick} metrics={state.trackwickMetrics} rhythm={state.poRhythm} coverage={state.farmerCoverage} portfolio={state.portfolio} loading={state.loading} /> : null}
      {view === "fields" ? <FieldsView t={t} state={state} canOpenProfiles={Boolean(state.session?.authenticated)} accessResolved={state.session !== null} expireManagerSession={expireManagerSession} /> : null}
      {view === "farmers" ? <FarmersView farmers={state.canonicalFarmers} readiness={state.readiness} trackwick={state.trackwick} canOpenProfiles={Boolean(state.session?.authenticated)} accessResolved={state.session !== null} selection={profileSelection} openProfile={openPersonProfile} closeProfile={closeProfile} /> : null}
      {view === "communications" ? <FarmerCommunicationView canRead={Boolean(state.session?.authenticated)} /> : null}
      {view === "groups" ? <GroupsView groups={state.groups} authenticated={Boolean(state.session?.authenticated)} /> : null}
      {view === "actions" ? <><AgentsView agents={state.agents} /><OperatingWorkView portfolio={state.portfolio} board={state.trackwick} rhythm={state.poRhythm} coverage={state.farmerCoverage} /></> : null}
      {view === "settings" ? <SettingsView state={state} managerBusy={managerBusy} logout={endManagerSession} /> : null}
      <nav className="mobile-nav" aria-label="Primary views">
        {NAV.filter((item) => item.view !== "settings").map((item) => <Link key={item.view} href={item.href} aria-current={item.view === view ? "page" : undefined} className={item.view === view ? "active" : ""}>{t[item.view]}</Link>)}
      </nav>
    </main>
  );
}

function WhatsAppMark({ size = 20 }: { size?: number }) {
  return <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true" fill="currentColor"><path d="M17.5 14.4c-.3-.15-1.77-.87-2.04-.97-.27-.1-.47-.15-.67.15-.2.3-.77.97-.94 1.17-.17.2-.35.22-.65.07-.3-.15-1.26-.46-2.4-1.48-.89-.79-1.49-1.77-1.66-2.07-.17-.3-.02-.46.13-.61.13-.13.3-.35.45-.52.15-.17.2-.3.3-.5.1-.2.05-.37-.02-.52-.07-.15-.67-1.62-.92-2.22-.24-.58-.49-.5-.67-.51h-.57c-.2 0-.52.07-.79.37-.27.3-1.04 1.02-1.04 2.49 0 1.47 1.07 2.89 1.22 3.09.15.2 2.1 3.2 5.08 4.49.71.31 1.26.49 1.69.62.71.23 1.36.2 1.87.12.57-.09 1.77-.72 2.02-1.42.25-.7.25-1.3.17-1.42-.07-.13-.27-.2-.57-.35zM12.05 21.5a9.4 9.4 0 0 1-4.8-1.32l-.34-.2-3.57.94.95-3.48-.22-.36A9.42 9.42 0 1 1 12.05 21.5z" /></svg>;
}

function messageClock(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "" : new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" }).format(date);
}

function GroupAvatars({ members }: { members: GroupMember[] }) {
  return <span className="g-avatars">
    {members.slice(0, 4).map((m, i) => <i key={(m.person_id || m.name) + i} className={`g-av g-${m.role}`} title={`${m.name} · ${m.role.replace("_", " ")}`}>{m.name.trim().charAt(0).toUpperCase()}</i>)}
  </span>;
}

function GroupsView({ groups, authenticated }: { groups: GroupsBoard | null; authenticated: boolean }) {
  const [open, setOpen] = useState<Group | null>(null);
  const list = groups?.groups || [];
  if (!authenticated) return <p className="groups-empty">Sign in to see the WhatsApp groups AgroCEO is part of.</p>;
  return <section className="groups-view">
    <p className="groups-lede"><span className="groups-wa"><WhatsAppMark size={16} /></span>WhatsApp groups AgroCEO is in — tap any group to read the conversation.</p>
    {!list.length
      ? <p className="groups-empty">No groups yet. A group appears here the moment AgroCEO is added to a WhatsApp group.</p>
      : <div className="groups-table" role="table" aria-label="WhatsApp groups">
          <div className="groups-row groups-head" role="row"><span>Group</span><span>People</span><span>Latest message</span><span>Territory</span></div>
          {list.map((g) => <button key={g.id} type="button" className="groups-row" role="row" onClick={() => setOpen(g)}>
            <span className="g-name"><strong>{g.name}</strong></span>
            <span className="g-people"><GroupAvatars members={g.members} />{g.member_count > 4 ? <em>+{g.member_count - 4}</em> : null}</span>
            <span className="g-last">{g.last_message ? <>{g.last_sender ? <b>{g.last_sender.split(" ")[0]}: </b> : null}{g.last_message}</> : <span className="g-quiet">No messages yet</span>}<time>{g.last_activity ? updatedAgo(g.last_activity) : ""}</time></span>
            <span className="g-territory">{g.territory || "—"}</span>
          </button>)}
        </div>}
    {open ? <GroupModal group={open} close={() => setOpen(null)} /> : null}
  </section>;
}

function GroupModal({ group, close }: { group: Group; close: () => void }) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") close(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);
  return <div className="group-modal-backdrop" onClick={close}>
    <aside className="group-modal" role="dialog" aria-modal="true" aria-label={group.name} onClick={(event) => event.stopPropagation()}>
      <header className="group-modal-head">
        <span className="group-modal-mark"><WhatsAppMark size={18} /></span>
        <div className="group-modal-title"><h2>{group.name}</h2><p>{group.member_count} people · {group.territory || "no territory set"}</p></div>
        <button type="button" className="group-modal-close" onClick={close} aria-label="Close">×</button>
      </header>
      <div className="group-members-strip">{group.members.map((m, i) => <span key={(m.person_id || m.name) + i} className={`gm-chip g-${m.role}`}>{m.name}</span>)}</div>
      <div className="group-thread">
        {group.messages.length
          ? group.messages.map((msg) => <div key={msg.id} className={`gm-msg ${msg.sender_role === "agroceo" ? "gm-out" : "gm-in"}`}>
              {msg.sender_role !== "agroceo" ? <span className={`gm-from g-${msg.sender_role}`}>{msg.sender_name}</span> : null}
              <p>{msg.text}</p>
              <time>{messageClock(msg.sent_at)}</time>
            </div>)
          : <p className="groups-empty">No messages recorded in this group yet.</p>}
      </div>
    </aside>
  </div>;
}

function headingFor(view: View, t: Translation) {
  return ({ home: "Today, in the field.", map: "Field", insights: "Insights", fields: languageFarmHeading(t), farmers: t.farmers, communications: "Campaigns", groups: "Groups", actions: t.nextMove, settings: t.settings })[view];
}

type FieldWeather = { temperature: number; code: number; fetchedAt: number };

function FieldMoment({ points }: { points: MapPoint[] }) {
  const [now, setNow] = useState<Date | null>(null);
  const [weather, setWeather] = useState<FieldWeather | null>(null);
  const fieldLocation = useMemo(() => {
    if (!points.length) return null;
    const latitude = points.reduce((total, point) => total + point.latitude, 0) / points.length;
    const longitude = points.reduce((total, point) => total + point.longitude, 0) / points.length;
    return { latitude, longitude };
  }, [points]);

  useEffect(() => {
    const updateClock = () => setNow(new Date());
    updateClock();
    const interval = window.setInterval(updateClock, 60_000);
    return () => window.clearInterval(interval);
  }, []);

  useEffect(() => {
    if (!fieldLocation) return;
    const cacheKey = `${FIELD_WEATHER_CACHE_PREFIX}${fieldLocation.latitude.toFixed(1)}:${fieldLocation.longitude.toFixed(1)}`;
    const cached = readSessionCache<FieldWeather>(cacheKey);
    if (cached && cached.fetchedAt > Date.now() - FIELD_WEATHER_CACHE_TTL_MS) {
      setWeather(cached);
      return;
    }
    let active = true;
    const params = new URLSearchParams({
      latitude: fieldLocation.latitude.toFixed(4),
      longitude: fieldLocation.longitude.toFixed(4),
      current: "temperature_2m,weather_code",
      timezone: "auto",
    });
    void fetch(`https://api.open-meteo.com/v1/forecast?${params}`, { cache: "no-store" })
      .then((response) => response.ok ? response.json() as Promise<{ current?: { temperature_2m?: number; weather_code?: number } }> : null)
      .then((payload) => {
        const current = payload?.current;
        if (!active || typeof current?.temperature_2m !== "number" || typeof current.weather_code !== "number") return;
        const next = { temperature: current.temperature_2m, code: current.weather_code, fetchedAt: Date.now() };
        writeSessionCache(cacheKey, next);
        setWeather(next);
      }).catch(() => { /* weather is useful context, never a blocker */ });
    return () => { active = false; };
  }, [fieldLocation]);

  const date = now ? new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Kolkata" }).format(now) : "Field briefing";
  const time = now ? new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Asia/Kolkata", timeZoneName: "short" }).format(now) : "";
  const weatherLine = weather ? `${Math.round(weather.temperature)}°C · ${weatherLabel(weather.code)}` : "Weather updating";
  return <div className="field-moment"><h1>{date}{time ? <span> · {time}</span> : null}</h1><p><i aria-hidden="true">{weather ? weatherIcon(weather.code) : "◌"}</i>{weatherLine}</p></div>;
}

function weatherIcon(code: number) {
  if (code === 0) return "☀";
  if (code <= 3) return "⛅";
  if (code <= 48) return "☁";
  if (code <= 67 || code <= 82) return "☂";
  if (code <= 86) return "❄";
  return "ϟ";
}

function weatherLabel(code: number) {
  if (code === 0) return "Clear";
  if (code <= 2) return "Partly cloudy";
  if (code === 3) return "Overcast";
  if (code <= 48) return "Foggy";
  if (code <= 57) return "Drizzle";
  if (code <= 67) return "Rain";
  if (code <= 77) return "Snow showers";
  if (code <= 82) return "Rain showers";
  if (code <= 86) return "Snow showers";
  return "Thunderstorms";
}

function OwnerPulse({ state }: { state: State }) {
  const [memory, setMemory] = useState<OwnerPulseMemory>({});
  const [hour, setHour] = useState(() => Math.floor(Date.now() / 3_600_000));
  const candidates = useMemo(() => ownerPulseCandidates(state), [state]);
  const items = useMemo(() => chooseOwnerPulse(candidates, memory), [candidates, memory, hour]);
  const [active, setActive] = useState(0);
  useEffect(() => { setMemory(readSessionCache<OwnerPulseMemory>(OWNER_PULSE_MEMORY_KEY) || {}); }, []);
  useEffect(() => {
    const updateHour = () => setHour(Math.floor(Date.now() / 3_600_000));
    const hourly = window.setInterval(updateHour, 60_000);
    return () => window.clearInterval(hourly);
  }, []);
  useEffect(() => {
    setActive(0);
  }, [items.map((item) => `${item.id}:${item.revision}`).join(":")]);
  if (!state.session?.authenticated) return null;
  if (!items.length && state.stale) return null;
  if (!items.length) return <aside className="owner-pulse owner-pulse-calm" aria-label="Owner pulse"><span className="owner-pulse-mark" aria-hidden="true">✓</span><p>Owner pulse</p><div className="owner-pulse-all-clear"><strong>No current owner signal needs attention.</strong><span>{state.updatedAt ? updatedAgo(state.updatedAt) : "Checking the operating record"}</span></div></aside>;
  const itemIndex = Math.min(active, items.length - 1);
  const item = items[itemIndex];
  const opened = () => {
    const next = { ...memory, [item.id]: { opened_at: Date.now(), revision: item.revision } };
    setMemory(next);
    writeSessionCache(OWNER_PULSE_MEMORY_KEY, next);
  };
  return <aside className={`owner-pulse ${item.tone}`} aria-label="Owner pulse"><span className="owner-pulse-mark" aria-hidden="true">◈</span><p>{item.eyebrow}</p><Link href={item.href} onClick={opened} aria-live="polite"><strong>{item.headline}</strong>{item.detail ? <span>{item.detail}</span> : null}</Link><details className="owner-pulse-why"><summary>Why now?</summary><span>{item.basis}</span></details><div className="owner-pulse-steps" aria-label={`${itemIndex + 1} of ${items.length} salient updates`}>{items.map((pulse, index) => <button type="button" key={pulse.id} className={index === itemIndex ? "active" : ""} onClick={() => setActive(index)} aria-label={`Show owner pulse ${index + 1}: ${pulse.headline}`} aria-current={index === itemIndex ? "true" : undefined} />)}</div></aside>;
}

function ownerPulseCandidates(state: State): OwnerPulseItem[] {
  const candidates: OwnerPulseItem[] = [];
  const add = (item: Omit<OwnerPulseItem, "revision">) => candidates.push({ ...item, revision: `${item.score}:${item.headline}:${item.detail || ""}` });
  const priorityDecision = state.portfolio?.risk_action_ledger.items.find((item) => item.severity === "critical" || item.severity === "high");
  if (priorityDecision) add({ id: `decision:${priorityDecision.entity.type}:${priorityDecision.entity.id}`, category: "decision", eyebrow: "Owner decision", headline: priorityDecision.title, detail: "Canonical action needs a decision", basis: `This is the highest-ranked ${priorityDecision.severity} item in the reviewed action ledger.`, href: "/actions", tone: "risk", score: priorityDecision.severity === "critical" ? 100 : 94 });
  const reach = state.trackwickMetrics?.coverage;
  if (reach?.overdue) add({ id: "coverage:overdue", category: "coverage", eyebrow: "Coverage", headline: `${count(reach.overdue)} farmers missed the 14-day visit window`, detail: `${count(reach.recent)} of ${count(reach.taken_kit)} recently reached`, basis: "Coverage is measured from valid reported visits in the rolling 14-day window.", href: "/map?show=visited_l7d", tone: "coverage", score: 80 + Math.min(10, Math.round(reach.overdue / Math.max(1, reach.taken_kit) * 10)) });
  if (reach?.never_visited) add({ id: "coverage:never-visited", category: "coverage", eyebrow: "Coverage gap", headline: `${count(reach.never_visited)} eligible farmers have never been visited`, detail: "First contact is distinct from overdue follow-up", basis: "The eligible source cohort has no valid reported visit for these farmer records.", href: "/insights", tone: "coverage", score: 84 });
  const queue = state.poRhythm?.queue;
  const agedWork = queue ? queue.aging.eight_to_thirty_days + queue.aging.over_thirty_days : 0;
  if (agedWork) add({ id: "queue:aged", category: "queue", eyebrow: "Queue truth", headline: `${count(agedWork)} source tasks are open for more than 7 days`, detail: queue?.follow_up_dated_count ? `${count(queue.follow_up_dated_count)} have a follow-up date` : "None have a follow-up date", basis: "Source status is old enough to warrant review; it is not treated as accountable work.", href: "/farms?activity=open_tasks", tone: "truth", score: queue?.aging.over_thirty_days ? 86 : 78 });
  const issues = state.trackwickMetrics?.issues;
  const severeIssue = issues?.by_issue.find((issue) => issue.highest_severity === "critical" || issue.highest_severity === "high");
  if (severeIssue) add({ id: `signal:severity:${severeIssue.issue_code}`, category: "signal", eyebrow: "Field alert", headline: `${severeIssue.issue_code.replaceAll("_", " ")} has ${severeIssue.highest_severity} reported severity`, detail: `${count(severeIssue.count)} observations in the latest ${issues?.window_days || 7} days`, basis: "This is the highest reported severity in the current observation window—not a diagnosis.", href: "/actions", tone: "risk", score: severeIssue.highest_severity === "critical" ? 92 : 87 });
  const leadSignal = issues?.by_issue[0];
  if (leadSignal) add({ id: `signal:lead:${leadSignal.issue_code}`, category: "signal", eyebrow: `Field signal · L${issues?.window_days || 7}`, headline: `${count(leadSignal.count)} ${leadSignal.issue_code.replaceAll("_", " ")} observations`, detail: "Observation count—not prevalence or diagnosis", basis: "This issue has the most dated observations in the current reporting window.", href: "/actions", tone: "signal", score: 76 });
  if (issues?.observation_count && issues.by_issue.length && issues.by_issue.every((issue) => issue.highest_severity === "unknown")) add({ id: "signal:quality", category: "quality", eyebrow: "Signal quality", headline: "Field issue severity is not being captured", detail: `${count(issues.observation_count)} observations cannot yet be risk-ranked`, basis: "Every reported issue in this window is missing a usable severity value.", href: "/insights", tone: "freshness", score: 74 });
  const rhythm = state.poRhythm;
  const workersWithVisits = rhythm?.workers.filter((worker) => worker.reported_visits > 0) || [];
  const workersWithoutSpan = workersWithVisits.filter((worker) => worker.field_span_days === 0).length;
  if (workersWithVisits.length && workersWithoutSpan / workersWithVisits.length >= .5) add({ id: "po:rhythm-quality", category: "quality", eyebrow: "PO data quality", headline: `Field span is missing for ${count(workersWithoutSpan)} active POs`, detail: "Capacity planning needs reported attendance duration", basis: "At least half of POs with filed visits have no reported field-duration span.", href: "/insights", tone: "freshness", score: 68 });
  const freshness = state.trackwickMetrics?.freshness;
  if (freshness?.status === "available" && freshness.age_hours !== null && freshness.age_hours !== undefined && freshness.age_hours >= 24) add({ id: "source:freshness", category: "quality", eyebrow: "Data freshness", headline: `Field source is ${Math.round(freshness.age_hours)} hours behind`, detail: "Use the latest reported field day, not live assumptions", basis: "The newest published source update is at least 24 hours old.", href: "/insights", tone: "freshness", score: 64 });
  const hasSourceActivity = Boolean(state.trackwick?.counts.reported_visits || state.trackwick?.counts.reported_signals);
  const hasReviewedScope = Boolean(state.portfolio?.scope.active_farms.count || state.portfolio?.scope.active_allocations.count);
  if (hasSourceActivity && !hasReviewedScope) add({ id: "proof:reviewed-scope", category: "proof", eyebrow: "Business proof", headline: "Field activity is not linked to reviewed operating scope", detail: "Source records cannot yet prove farm-level programme value", basis: "Published source activity exists, but no active reviewed farm scope is available to join it to.", href: "/insights", tone: "proof", score: 75 });
  else if (state.trackwickMetrics?.outcomes?.purchase_share?.availability === "not_connected") add({ id: "proof:purchase", category: "proof", eyebrow: "Business proof", headline: "Purchase capture is not linked yet", detail: "Activity cannot be called commercial value yet", basis: "No reviewed season purchase snapshot is connected to the operating record.", href: "/insights", tone: "proof", score: 62 });
  return candidates;
}

function chooseOwnerPulse(candidates: OwnerPulseItem[], memory: OwnerPulseMemory): OwnerPulseItem[] {
  const now = Date.now();
  const ranked = [...candidates].map((item) => {
    const opened = memory[item.id];
    const recentlyOpened = opened?.revision === item.revision && opened.opened_at && now - opened.opened_at < 60 * 60_000;
    return { ...item, score: item.score - (recentlyOpened ? 18 : 0) };
  }).sort((left, right) => right.score - left.score || left.id.localeCompare(right.id));
  const selected: OwnerPulseItem[] = [];
  const usedCategories = new Set<string>();
  for (const item of ranked) {
    if (usedCategories.has(item.category)) continue;
    selected.push(item);
    usedCategories.add(item.category);
    if (selected.length === 3) return selected;
  }
  for (const item of ranked) {
    if (selected.some((selectedItem) => selectedItem.id === item.id)) continue;
    selected.push(item);
    if (selected.length === 3) break;
  }
  return selected;
}

function commandSearchItems(state: State): CommandSearchItem[] {
  const all: CommandSearchItem[] = [
    ...(state.trackwick?.farms || []).map((farm) => ({ id: farm.id, kind: "farm" as const, name: farm.place, detail: farm.farmer_name, href: `/farms?reported_farm=${encodeURIComponent(farm.id)}`, keywords: [farm.farmer_name, farm.place] })),
    ...(state.trackwick?.farmers || []).map((farmer) => ({ id: farmer.id, kind: "farmer" as const, name: personName(farmer.name), detail: `${count(farmer.farm_candidates)} reported registrations · ${count(farmer.open_work)} open tasks`, href: reportedProfileHref("farmer", farmer.id), keywords: [farmer.name, farmer.tag || ""] })),
    ...(state.trackwick?.field_workers || []).map((worker) => ({ id: worker.id, kind: "field_worker" as const, name: worker.name, detail: `${count(worker.reported_farmer_reach)} farmers assigned · ${count(worker.open_work)} open tasks`, href: reportedProfileHref("field_worker", worker.id), keywords: ["worker", "po", "field team"] })),
    ...state.canonicalFarmers.map((farmer) => ({ id: farmer.id, kind: "farmer" as const, name: farmer.name, detail: `${count(farmer.assignment_count)} farms`, href: reviewedFarmerProfileHref(farmer.id), keywords: ["reviewed", "farmer"] })),
    ...(state.trackwick?.map?.places || []).map((place) => ({ id: place.id, kind: "place" as const, name: place.place, detail: `${count(place.metrics.reported_farm_count)} reported farms · ${count(place.metrics.visit_count)} visits`, href: mapHref({ query: place.place, view: "all", days: "30", show: ["all"], date: "", lens: "disease" }), keywords: ["village", "place", place.place] })),
  ];
  const seen = new Set<string>();
  return all.filter((item) => {
    const key = `${item.kind}:${item.id}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function languageFarmHeading(t: Translation) {
  return t.farm === "Farm" ? "Farms" : t.farm;
}

function HomeView({ t, state, retry, reading, previousSnapshot }: { t: Translation; state: State; retry: () => void; reading: DailyBriefReading | null; previousSnapshot: ExecutiveSnapshot | null }) {
  const isFirstLoad = state.loading && state.updatedAt === null && !state.trackwick;
  if (isFirstLoad) return <HomeLoadingState />;
  if (state.error && !state.trackwick) return <HomeUnavailableState retry={retry} />;

  const portfolio = state.portfolio;
  const readiness = state.readiness;
  const history = state.procurementHistory?.summary;
  const trackwick = state.trackwick;
  const nextMove = portfolio?.risk_action_ledger.items[0];
  const firstTruth = readiness?.next_stage;
  const reportedFarmCount = trackwick?.counts.farm_candidates || 0;
  const mapPoints = trackwick?.map?.points || [];
  const locationCount = trackwick?.map?.total_points || trackwick?.counts.geotagged_evidence || 0;
  const hasBoard = Boolean(trackwick);
  const isEmptyBoard = hasBoard && !reportedFarmCount && !mapPoints.length;
  const title = reportedFarmCount
    ? `${count(reportedFarmCount)} farms in the field.`
    : isEmptyBoard
      ? "No field activity yet."
      : nextMove?.title || firstTruth?.title || "Field activity is ready.";
  const detail = reportedFarmCount
    ? `${count(trackwick?.counts.reported_visits)} visits · ${count(trackwick?.counts.reported_signals)} field issues.`
    : isEmptyBoard
      ? "New field activity will appear here as it is recorded."
      : nextMove ? actionLine(nextMove) : history ? `${count(history.coverage.quantity_qtl)} qtl across ${count(history.coverage.villages)} villages.` : "Saved field activity will appear here when available.";
  const mapIsPreparing = state.loading && !mapPoints.length;
  return <section className="single-surface home-map-stage">
    <div className="home-map-copy"><p className="eyebrow">Fortune Farms</p><h2>{title}</h2><p>{detail}</p><ExecutiveDelta state={state} previous={previousSnapshot} /><DailyBrief brief={trackwick?.daily_brief} reading={reading} state={state} />{hasBoard ? <div className="home-map-metrics"><span><strong>{count(locationCount)}</strong> locations</span><span><strong>{count(trackwick?.counts.farmers)}</strong> farmers</span><span><strong>{count(trackwick?.counts.field_workers)}</strong> field workers</span></div> : null}<Link href="/map" className="primary-action">Open map <span aria-hidden="true">→</span></Link></div>
    {mapIsPreparing ? <MapLoadingState label="Loading field activity" /> : <OperatingMap points={mapPoints} preview />}
  </section>;
}

function ExecutiveDelta({ state, previous }: { state: State; previous: ExecutiveSnapshot | null }) {
  const current = executiveSnapshot(state);
  if (!current || !previous || current.checkedAt === previous.checkedAt) return null;
  const lines = executiveDeltaLines(current, previous);
  if (!lines.length) return null;
  return <section className="executive-delta" aria-label="Changes since the last operating record"><p className="eyebrow">Since last check</p><p>{lines.join(" · ")}</p><span>{updatedAgo(previous.checkedAt).replace("Updated", "Last checked")}</span></section>;
}

function InsightsView({ board, metrics, rhythm, coverage, portfolio, loading }: { board: TrackwickBoard | null; metrics: TrackwickMetrics | null; rhythm: PoRhythm | null; coverage: FarmerCoverage | null; portfolio: Portfolio | null; loading: boolean }) {
  const places = [...(board?.map?.places || [])]
    .filter((place) => place.metrics.issue_report_count || place.metrics.open_task_count || place.metrics.visit_count)
    .sort((left, right) => right.metrics.issue_report_count - left.metrics.issue_report_count || right.metrics.open_task_count - left.metrics.open_task_count || right.metrics.visit_count - left.metrics.visit_count || left.place.localeCompare(right.place))
    .slice(0, 6);
  const reach = metrics?.coverage;
  const issues = metrics?.issues;
  const input = metrics?.pesticides;
  const reachPercent = reach?.taken_kit ? Math.round(reach.recent / reach.taken_kit * 100) : null;
  const issueMaximum = Math.max(...(issues?.by_issue.map((issue) => issue.count) || [1]));
  const leadIssue = issues?.by_issue[0];
  const freshness = metrics?.freshness;
  const ownerLedger = portfolio?.risk_action_ledger.items || [];
  const priorityOwnerActions = ownerLedger.filter((item) => item.severity === "critical" || item.severity === "high");
  const purchaseCapture = metrics?.outcomes?.purchase_share;
  const purchaseCaptureLabel = purchaseCapture?.availability === "available" && purchaseCapture.share_percent !== null && purchaseCapture.share_percent !== undefined
    ? `${purchaseCapture.share_percent}%`
    : "Not linked";
  const recentlyReached = reach?.recent || 0;
  const overdueAfterVisit = reach ? Math.max(0, reach.visited - reach.recent) : 0;
  const neverVisited = reach?.never_visited || 0;
  const queue = rhythm?.queue;
  const queueAged = queue ? queue.aging.eight_to_thirty_days + queue.aging.over_thirty_days : 0;
  const accountableWork = portfolio?.work;
  const accountableOpen = accountableWork?.open.total_count || 0;
  const rhythmWindow = rhythm?.window;
  const freshnessLabel = freshness?.status === "available" && freshness.age_hours !== null && freshness.age_hours !== undefined
    ? freshness.age_hours < 1 ? "Source updated within the hour" : `Source updated ${Math.round(freshness.age_hours)}h ago`
    : board?.source.last_synced_at ? `Source synced ${dateTime(board.source.last_synced_at)}` : "Source freshness is not available";
  if (!board && loading) return <section className="insights-workspace"><DirectoryLoadingState label="Preparing field insights" /></section>;
  return <section className="insights-workspace">
    <header className="insights-heading"><div><p className="eyebrow">Decision view</p><h2>What changed. What matters.</h2><p>Field evidence and operating work—shown with its reporting window and source limits.</p></div><span className={freshness?.status === "available" ? "insight-freshness current" : "insight-freshness"}>{freshnessLabel}</span></header>
    <section className="owner-control" aria-label="Owner control summary"><div><p className="eyebrow">Owner control</p><h3>Programme decisions, not just field activity.</h3><p>The control layer keeps Fortune’s source signals, reviewed operating record, and purchase proof separate until the evidence is actually linked.</p></div><dl><div><dt>Priority decisions</dt><dd>{count(priorityOwnerActions.length)}</dd><span>Critical or high ledger items</span></div><div><dt>Active scope</dt><dd>{portfolio ? count(portfolio.scope.active_farms.count) : "—"}</dd><span>{portfolio ? `${count(portfolio.scope.active_allocations.count)} active crop allocations` : "Reviewed scope is loading"}</span></div><div><dt>Accountable work</dt><dd>{portfolio ? count(accountableOpen) : "—"}</dd><span>{portfolio ? `${count(accountableWork?.overdue.total_count)} overdue · ${count(accountableWork?.awaiting_review.total_count)} awaiting acceptance` : "Canonical work is loading"}</span></div><div><dt>Purchase capture</dt><dd>{purchaseCaptureLabel}</dd><span>{purchaseCapture?.availability === "available" ? `Published aggregate${purchaseCapture.season_code ? ` · ${purchaseCapture.season_code}` : ""}` : "Needs one published season snapshot"}</span></div></dl></section>
    <SeasonScorecard coverage={coverage} reach={reach} purchase={purchaseCapture} />
    <section className="insight-card-grid" aria-label="Field operating indicators">
      <InsightCard eyebrow="Reach · L14" value={reachPercent === null ? "—" : `${reachPercent}%`} detail={reach ? `${count(reach.recent)} recently visited of ${count(reach.taken_kit)} eligible farmers` : "Visit coverage will appear after published records are available."} href={mapHref({ query: "", view: "farmer", days: "30", show: ["visited_l7d"], date: "", lens: "disease" })} foot={reach ? `${count(reach.overdue)} overdue · ${count(reach.never_visited)} never visited` : undefined} tone="reach" />
      <InsightCard eyebrow={`Field signals · L${issues?.window_days || 7}`} value={issues ? count(issues.observation_count) : "—"} detail={leadIssue ? `${leadIssue.issue_code.replaceAll("_", " ")} leads the reported observations` : "No dated disease or pest observations in this window."} href={mapHref({ query: "", view: "all", days: "30", show: ["disease"], date: "", lens: "disease" })} foot={leadIssue ? `${leadIssue.highest_severity} highest reported severity` : "Signals are observations, not a diagnosis."} tone="signal" />
      <InsightCard eyebrow="Accountable work" value={portfolio ? count(accountableOpen) : "—"} detail="Canonical work has an owner, due date, and audited state change." href="/actions" foot={accountableWork ? `${count(accountableWork.overdue.total_count)} overdue · ${count(accountableWork.awaiting_review.total_count)} awaiting acceptance` : undefined} tone="work" />
      <InsightCard eyebrow="Input review" value={input ? count(input.event_count) : "—"} detail={input ? `${count(input.off_kit_review_cues)} event${input.off_kit_review_cues === 1 ? "" : "s"} flagged for review` : "Reported input records will appear here."} href={mapHref({ query: "", view: "all", days: "30", show: ["all"], date: "", lens: "compliance" })} foot="Review cue only—not a compliance verdict." tone="input" />
    </section>
    <section className="insight-layout">
      <article className="insight-panel insight-signal-panel"><div className="insight-panel-heading"><div><p className="eyebrow">Field watch</p><h3>Reported signals by issue</h3></div><Link href={mapHref({ query: "", view: "all", days: "30", show: ["disease"], date: "", lens: "disease" })} className="text-link">Open Field <span aria-hidden="true">→</span></Link></div>{issues?.by_issue.length ? <ol className="issue-bars">{issues.by_issue.slice(0, 5).map((issue) => <li key={issue.issue_code}><div><span>{issue.issue_code.replaceAll("_", " ")}</span><b className={`severity ${issue.highest_severity}`}>{issue.highest_severity}</b><strong>{count(issue.count)}</strong></div><i><em style={{ width: `${Math.max(8, issue.count / issueMaximum * 100)}%` }} /></i></li>)}</ol> : <p className="insight-empty">No dated disease or pest observations are available for this reporting window.</p>}<p className="insight-method">Counts are dated field observations in the latest {issues?.window_days || 7} days—not disease prevalence.</p></article>
      <article className="insight-panel insight-attention-panel"><div className="insight-panel-heading"><div><p className="eyebrow">Where to act</p><h3>Place watchlist</h3></div><Link href={mapHref({ query: "", view: "all", days: "30", show: ["all"], date: "", lens: "active" })} className="text-link">Open Field <span aria-hidden="true">→</span></Link></div>{places.length ? <div className="insight-table-wrap"><table className="insight-table"><thead><tr><th>Place</th><th>Visits</th><th>Signals</th><th>Open work</th><th>Last activity</th></tr></thead><tbody>{places.map((place) => <tr key={place.id}><th><Link href={mapHref({ query: place.place, view: "all", days: "30", show: ["all"], date: "", lens: "active" })}>{place.place}</Link></th><td>{count(place.metrics.visit_count)}</td><td className={place.metrics.issue_report_count ? "attention" : undefined}>{count(place.metrics.issue_report_count)}</td><td className={place.metrics.open_task_count ? "attention" : undefined}>{count(place.metrics.open_task_count)}</td><td>{updatedAgo(place.metrics.latest_activity_at)}</td></tr>)}</tbody></table></div> : <p className="insight-empty">Place-level trends will appear once field activity is connected to a reported place.</p>}<p className="insight-method">Places are ranked by reported signals, then open work, then visit activity.</p></article>
    </section>
    <section className="insight-layout insight-rhythm-layout">
      <article className="insight-panel insight-rhythm-panel"><div className="insight-panel-heading"><div><p className="eyebrow">PO rhythm · {rhythmWindow ? `L${rhythmWindow.days}` : "source"}</p><h3>How field coverage is moving</h3></div><Link href="/map" className="text-link">Open field map <span aria-hidden="true">→</span></Link></div>{rhythm?.workers.length ? <div className="insight-table-wrap"><table className="insight-table rhythm-table"><thead><tr><th>PO</th><th>Visits / day</th><th>Visit days</th><th>Median span</th><th>Median start</th></tr></thead><tbody>{rhythm.workers.slice(0, 8).map((worker) => <tr key={worker.id}><th>{worker.name}</th><td>{worker.visits_per_active_day === null ? "—" : worker.visits_per_active_day}</td><td>{count(worker.days_with_visits)}</td><td>{fieldSpan(worker.median_reported_field_minutes)}</td><td>{clockTime(worker.median_reported_start_minutes)}</td></tr>)}</tbody></table></div> : <p className="insight-empty">PO cadence appears once linked visit and attendance records are published.</p>}<p className="insight-method">{rhythmWindow?.from && rhythmWindow?.through ? `${rhythmWindow.from} to ${rhythmWindow.through} · ` : ""}Observed filing cadence and reported attendance—not a performance score. Field span is available for the days where TrackWick supplied a duration.</p></article>
      <article className="insight-panel insight-queue-truth"><div className="insight-panel-heading"><div><p className="eyebrow">Queue truth</p><h3>Is open work actually current?</h3></div><Link href="/farms?activity=open_tasks" className="text-link">Inspect work <span aria-hidden="true">→</span></Link></div>{queue ? <><dl className="queue-aging"><div><dt>0–7 days</dt><dd>{count(queue.aging.zero_to_seven_days)}</dd></div><div><dt>8–30 days</dt><dd>{count(queue.aging.eight_to_thirty_days)}</dd></div><div><dt>30+ days</dt><dd>{count(queue.aging.over_thirty_days)}</dd></div></dl><p className="queue-callout">{queue.follow_up_dated_count ? `${count(queue.follow_up_dated_count)} open tasks have a follow-up date.` : "No open tasks have a follow-up date."}</p></> : <p className="insight-empty">Task aging appears after TrackWick work status is published.</p>}<p className="insight-method">This is a source-status queue: pending/in-progress does not prove a task is due, assigned, or capacity demand. Validate lifecycle before using it for resourcing.</p></article>
    </section>
    <section className="insight-layout insight-follow-through">
      <article className="insight-panel insight-coverage-panel"><div className="insight-panel-heading"><div><p className="eyebrow">Coverage gap</p><h3>Who still needs a visit?</h3></div><Link href="/actions" className="text-link">Review linked farmers <span aria-hidden="true">→</span></Link></div>{reach?.taken_kit ? <><div className="coverage-strip" aria-label={`${count(recentlyReached)} recently visited, ${count(overdueAfterVisit)} overdue after a prior visit, and ${count(neverVisited)} never visited`}><i className="recent" style={{ flex: recentlyReached }} /><i className="overdue" style={{ flex: overdueAfterVisit }} /><i className="never" style={{ flex: neverVisited }} /></div><dl className="coverage-facts"><div><dt>Recently visited</dt><dd>{count(recentlyReached)}</dd></div><div><dt>Overdue</dt><dd>{count(overdueAfterVisit)}</dd></div><div><dt>Never visited</dt><dd>{count(neverVisited)}</dd></div></dl></> : <p className="insight-empty">Visit coverage appears after eligible farmers and valid visits are published.</p>}{coverage?.source === "available" ? <p className="insight-method"><strong>{count(coverage.summary.linked_farmer_count)} of {count(coverage.summary.eligible_farmers)}</strong> eligible farmers are exactly linked to the field network; {count(coverage.summary.unmatched_eligible_count)} unmatched code{coverage.summary.unmatched_eligible_count === 1 ? "" : "s"} remain aggregate-only.</p> : null}<p className="insight-method">Eligible farmers are tracked against a valid visit in the last 14 days.</p></article>
    </section>
  </section>;
}

function SeasonScorecard({ coverage, reach, purchase }: { coverage: FarmerCoverage | null; reach: TrackwickMetrics["coverage"] | undefined; purchase: NonNullable<NonNullable<TrackwickMetrics["outcomes"]>["purchase_share"]> | undefined }) {
  const hasCoverage = coverage?.source === "available";
  const hasPurchase = purchase?.availability === "available";
  return <section className="season-scorecard" aria-label="Season scorecard">
    <div className="season-scorecard-heading"><p className="eyebrow">Season scorecard</p><h3>Field reach and purchase proof</h3><p>Two useful facts, kept separate until they can be joined farmer by farmer.</p></div>
    <div className="season-scorecard-section"><p className="eyebrow">Field reach · L14</p><dl><div><dt>Eligible field cohort</dt><dd>{hasCoverage ? count(coverage.summary.eligible_farmers) : reach ? count(reach.taken_kit) : "—"}</dd></div><div><dt>Recently visited</dt><dd>{reach ? count(reach.recent) : "—"}</dd></div><div><dt>Exactly linked</dt><dd>{hasCoverage ? count(coverage.summary.linked_farmer_count) : "—"}</dd></div></dl><p>{hasCoverage ? `${count(coverage.summary.unmatched_eligible_count)} eligible code${coverage.summary.unmatched_eligible_count === 1 ? " is" : "s are"} still aggregate-only.` : "Exact identity linkage is not available yet."}</p></div>
    <div className="season-scorecard-section outcome"><p className="eyebrow">Published purchase snapshot{hasPurchase && purchase.season_code ? ` · ${purchase.season_code}` : ""}</p><dl><div><dt>Reported growers</dt><dd>{hasPurchase ? count(purchase.reported_farmers) : "—"}</dd></div><div><dt>Reported harvest</dt><dd>{hasPurchase ? `${quantity(purchase.reported_harvest_qtl)} qtl` : "—"}</dd></div><div><dt>Fortune purchased</dt><dd>{hasPurchase ? `${quantity(purchase.fortune_purchase_qtl)} qtl` : "—"}</dd></div></dl><p>{hasPurchase ? `${purchase.share_percent}% of reported harvest in this snapshot.` : "No published season purchase snapshot."}</p></div>
    <p className="season-scorecard-truth">{hasPurchase ? "This is an aggregate purchase share—not a field-to-purchase conversion. The system cannot yet say whether recently covered farmers are the growers in this snapshot." : "Field coverage is operating evidence, not a business outcome, until Fortune publishes a season purchase snapshot."}</p>
  </section>;
}

function InsightCard({ eyebrow, value, detail, href, foot, tone }: { eyebrow: string; value: string; detail: string; href: string; foot?: string; tone: "reach" | "signal" | "work" | "input" }) {
  return <Link href={href} className={`insight-card ${tone}`}><p>{eyebrow}</p><strong>{value}</strong><span>{detail}</span>{foot ? <small>{foot}</small> : null}</Link>;
}

function executiveBriefText(state: State, brief: NonNullable<TrackwickBoard["daily_brief"]>) {
  const lines = [
    `Fortune Farms field brief · ${new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" }).format(new Date(`${brief.as_of}T12:00:00+05:30`))}`,
    `Latest field record: ${count(brief.visits)} visits filed · ${count(brief.farmers_updated)} farmers updated · ${count(brief.disease_reports)} disease reports.`,
  ];
  const reach = state.trackwickMetrics?.coverage;
  const exact = state.farmerCoverage?.source === "available" ? state.farmerCoverage.summary : null;
  if (reach) lines.push(`Field reach · L14: ${count(reach.recent)} of ${count(reach.taken_kit)} eligible farmers recently visited${exact ? ` · ${count(exact.linked_farmer_count)} of ${count(exact.eligible_farmers)} exactly linked` : ""}.`);
  const work = state.portfolio?.work;
  const priority = state.portfolio?.risk_action_ledger.items.filter((item) => item.severity === "critical" || item.severity === "high").length;
  if (work && priority !== undefined) lines.push(`Owner control: ${count(priority)} priority decisions · ${count(work.open.total_count)} accountable work open · ${count(work.overdue.total_count)} overdue.`);
  const purchase = state.trackwickMetrics?.outcomes?.purchase_share;
  if (purchase?.availability === "available" && purchase.share_percent !== null && purchase.share_percent !== undefined) lines.push(`Purchase proof: ${purchase.share_percent}% of reported harvest in the published aggregate snapshot—not a field-to-purchase conversion.`);
  else if (purchase?.availability === "not_connected") lines.push("Purchase proof: no linked season snapshot; field activity is not yet commercial value.");
  else lines.push("Purchase proof: not available in this operating record.");
  return lines.join("\n");
}

function DailyBrief({ brief, reading, state }: { brief?: TrackwickBoard["daily_brief"]; reading: DailyBriefReading | null; state: State }) {
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  if (!brief?.as_of) return null;
  const day = brief.as_of;
  const items = [
    { label: "Visits filed", value: brief.visits, href: mapHref({ query: "", view: "all", days: "30", show: ["all"], date: day, lens: "disease" }) },
    { label: "Farmers updated", value: brief.farmers_updated, href: mapHref({ query: "", view: "farmer", days: "30", show: ["all"], date: day, lens: "disease" }) },
    { label: "Disease reports", value: brief.disease_reports, href: mapHref({ query: "", view: "all", days: "30", show: ["disease"], date: day, lens: "disease" }) },
  ];
  async function copyBrief() {
    try {
      await navigator.clipboard.writeText(executiveBriefText(state, brief!));
      setCopyState("copied");
      window.setTimeout(() => setCopyState("idle"), 2_500);
    } catch {
      setCopyState("failed");
      window.setTimeout(() => setCopyState("idle"), 2_500);
    }
  }
  return <section className="daily-brief" aria-label="Daily field brief">
    <div className="daily-brief-heading"><div><p className="eyebrow">Daily brief</p><span>Latest field record · {new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" }).format(new Date(`${day}T12:00:00+05:30`))}</span></div><button type="button" className="brief-copy" onClick={() => void copyBrief()}>{copyState === "copied" ? "Copied" : copyState === "failed" ? "Copy failed" : "Copy briefing"}</button></div>
    <div className="daily-brief-items">{items.map((item) => <Link href={item.href} key={item.label}><strong>{count(item.value)}</strong><span>{item.label}</span></Link>)}</div>
    {reading ? <div className="daily-brief-reading"><span>Field read</span><p>{reading.summary}</p><p>{reading.attention}</p></div> : null}
  </section>;
}

function HomeLoadingState() {
  return <section className="single-surface home-map-stage home-loading-stage" role="status" aria-live="polite" aria-busy="true">
    <div className="home-map-copy home-loading-copy"><p className="eyebrow">Fortune Farms</p><p className="home-loading-status"><span className="directory-loading-dot" aria-hidden="true" />Loading workspace</p><h2>Preparing your field view.</h2><p>Opening saved activity, then checking for updates.</p><span className="home-loading-progress" aria-hidden="true"><i /></span></div>
    <div className="home-loading-map" aria-hidden="true"><div><span className="home-loading-map-label">Field activity</span><strong>Loading the map</strong><p>Your saved view appears first.</p><span className="home-loading-map-progress"><i /></span></div></div>
  </section>;
}

function HomeUnavailableState({ retry }: { retry: () => void }) {
  return <section className="single-surface home-map-stage home-loading-stage home-unavailable" role="status">
    <div className="home-map-copy home-loading-copy"><p className="eyebrow">Fortune Farms</p><p className="home-loading-status">Connection paused</p><h2>The field workspace could not open.</h2><p>We will keep your last saved view whenever one is available. Try again when you are ready.</p><button type="button" className="primary-action" onClick={retry}>Try again <span aria-hidden="true">→</span></button></div>
    <div className="home-loading-map" aria-hidden="true"><div><span className="home-loading-map-label">Field activity</span><strong>Waiting to reconnect</strong><p>Nothing has been replaced with an empty view.</p></div></div>
  </section>;
}

type MapMode = "disease" | "active" | "compliance" | "health";

function OperatingMap({ points, mode = "disease", preview = false, selectedPoint, onSelect, onModeChange, emptyState, clearFilters }: { points: MapPoint[]; mode?: MapMode; preview?: boolean; selectedPoint?: MapPoint | null; onSelect?: (point: MapPoint | null) => void; onModeChange?: (mode: MapMode) => void; emptyState?: { title: string; detail: string }; clearFilters?: () => void }) {
  const mapElement = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<import("leaflet").Map | null>(null);
  const markerLayerRef = useRef<import("leaflet").LayerGroup | null>(null);
  const clusterLayerRef = useRef<import("leaflet").LayerGroup | null>(null);
  const leafletRef = useRef<typeof import("leaflet") | null>(null);
  const fittedDataRef = useRef<string | null>(null);
  const [active, setActive] = useState<MapPoint | null>(selectedPoint || null);
  const [mapReady, setMapReady] = useState(false);
  const [mapHealth, setMapHealth] = useState<"loading" | "ready" | "cached">("loading");
  const visible = useMemo(() => preview ? points.slice(0, 700) : points, [points, preview]);
  const modePoints = useMemo(() => mapPointsForMode(visible, mode), [mode, visible]);
  const hasMapPoints = visible.length > 0;
  const dataKey = `${preview}:${mode}:${modePoints.length}:${modePoints[0]?.id || ""}:${modePoints.at(-1)?.id || ""}`;

  const select = useCallback((point: MapPoint | null) => {
    setActive(point);
    onSelect?.(point);
  }, [onSelect]);

  useEffect(() => { setActive(selectedPoint || null); }, [selectedPoint]);

  useEffect(() => {
    // The board arrives after the shell. Wait until there is a real map node
    // and cached points before booting Leaflet; otherwise an early empty pass
    // would leave the real map permanently in its fallback state.
    if (!hasMapPoints) return;
    let cancelled = false;
    setMapHealth("loading");
    void import("leaflet").then((module) => {
      // Leaflet is CommonJS. Browser bundlers differ on whether its API lives
      // on the module namespace or `default`; accept both so a deployment
      // never leaves the cached activity canvas blank.
      const L = (typeof module.map === "function" ? module : module.default) as typeof import("leaflet");
      if (cancelled || !mapElement.current || typeof L?.map !== "function") throw new Error("Map could not start");
      const map = L.map(mapElement.current, {
        zoomControl: false,
        attributionControl: true,
        preferCanvas: true,
        scrollWheelZoom: true,
        dragging: true,
        doubleClickZoom: true,
        keyboard: true,
        touchZoom: true,
      });
      L.control.zoom({ position: "bottomright" }).addTo(map);
      map.getContainer().setAttribute("aria-label", "Interactive field activity map. Drag to explore, scroll or pinch to zoom, and use arrow keys after focusing the map to pan.");
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 18,
        attribution: "© OpenStreetMap contributors",
      }).addTo(map);
      leafletRef.current = L;
      mapRef.current = map;
      clusterLayerRef.current = L.layerGroup().addTo(map);
      markerLayerRef.current = L.layerGroup().addTo(map);
      setMapReady(true);
      setMapHealth("ready");
      const resize = () => map.invalidateSize({ pan: false });
      map.whenReady(() => { window.requestAnimationFrame(resize); window.setTimeout(resize, 120); });
    }).catch(() => {
      if (!cancelled) {
        setMapReady(false);
        setMapHealth("cached");
      }
    });
    return () => {
      cancelled = true;
      const map = mapRef.current;
      if (map) map.remove();
      if (mapRef.current === map) {
        mapRef.current = null;
        markerLayerRef.current = null;
        clusterLayerRef.current = null;
        leafletRef.current = null;
      }
    };
  }, [hasMapPoints, preview]);

  useEffect(() => {
    const L = leafletRef.current;
    const map = mapRef.current;
    const layer = markerLayerRef.current;
    const clusterLayer = clusterLayerRef.current;
    if (!L || !map || !layer || !clusterLayer) return;
    layer.clearLayers();
    clusterLayer.clearLayers();
    if (!modePoints.length) return;
    const render = () => {
      layer.clearLayers();
      clusterLayer.clearLayers();
      const groups = mapClusters(modePoints, map.getZoom());
      for (const group of groups) {
        if (group.points.length < 3) continue;
        const trend = mapClusterTrend(group.points, mode);
        const color = mapMarkerColor(trend.tone);
        L.rectangle(mapClusterBounds(group), {
          color: color.stroke, weight: 1.1, opacity: .54, fillColor: color.fill, fillOpacity: .08, dashArray: "3 4", interactive: false,
        }).bindTooltip(trend.label, { direction: "top", sticky: true, opacity: .98 }).addTo(clusterLayer);
      }
      for (const group of groups) {
        if (group.points.length > 1) {
          const status = mapClusterStatus(group.points, mode);
          const color = mapMarkerColor(status.tone);
          const marker = L.circleMarker([group.latitude, group.longitude], {
            radius: clusterMarkerRadius(group.points, mode),
            color: color.stroke, weight: 1.5, fillColor: color.fill, fillOpacity: .96,
          }).bindTooltip(`${count(group.points.length)} ${mapModeNoun(mode)} nearby · ${status.label}`, { direction: "top", sticky: true });
          marker.on("click", () => map.setView([group.latitude, group.longitude], Math.min(map.getZoom() + 2, 16)));
          marker.addTo(layer);
          continue;
        }
        const point = group.points[0];
        const status = mapActivityStatus(point, mode);
        const color = mapMarkerColor(status.tone);
        const marker = L.circleMarker([point.latitude, point.longitude], {
          radius: active?.id === point.id ? 10 : pointMarkerRadius(point, mode),
          color: color.stroke, weight: active?.id === point.id ? 2.8 : 1.35, fillColor: color.fill, fillOpacity: .97,
        }).bindTooltip(mapTooltip(point, mode), { direction: "top", sticky: true, opacity: .98 });
        marker.on("click", () => select(point));
        marker.addTo(layer);
      }
    };
    const bounds = L.latLngBounds(modePoints.map((point) => [point.latitude, point.longitude] as [number, number]));
    if (bounds.isValid() && fittedDataRef.current !== dataKey) {
      fittedDataRef.current = dataKey;
      map.fitBounds(bounds.pad(preview ? .18 : .1), { maxZoom: preview ? 11 : 13, animate: false });
    }
    render();
    map.on("zoomend", render);
    return () => { map.off("zoomend", render); };
  }, [active?.id, dataKey, mapReady, mode, modePoints, preview, select]);

  if (!visible.length) return <div className="operating-map map-empty"><strong>{emptyState?.title || "No saved location activity yet"}</strong><p>{emptyState?.detail || "Location activity will appear here after a field visit is recorded."}</p>{clearFilters ? <button type="button" className="quiet-button" onClick={clearFilters}>Clear filters</button> : null}</div>;
  const area = mapAreaLabel(visible);
  return <div className={`operating-map ${preview ? "operating-map-preview" : ""}`} aria-label="Field activity map">
    <div className="leaflet-map" ref={mapElement} aria-hidden={mapHealth !== "ready"} />
    {mapHealth !== "ready" && modePoints.length ? <CachedMapFallback points={modePoints} mode={mode} onSelect={select} /> : null}
    <div className="map-area-label"><strong>{area}</strong><span className="map-gesture-copy">Drag · scroll to zoom</span><span className="map-touch-copy">Drag · pinch to zoom</span></div>
    {!preview ? <><MapModeSwitcher mode={mode} onChange={onModeChange} /><MapLegend mode={mode} />{!modePoints.length ? <div className="map-mode-empty">No {mapModeNoun(mode)} in this filtered view.</div> : null}</> : null}
    {preview && active ? <MapGlance point={active} close={() => select(null)} /> : null}
  </div>;
}

function MapModeSwitcher({ mode, onChange }: { mode: MapMode; onChange?: (mode: MapMode) => void }) {
  return <nav className="map-mode-switcher" aria-label="Map lens"><span>Show</span><div>{(["disease", "health", "active", "compliance"] as const).map((item) => <button type="button" key={item} onClick={() => onChange?.(item)} className={mode === item ? "active" : undefined} aria-pressed={mode === item}>{item === "disease" ? "Disease" : item === "health" ? "Health" : item === "active" ? "Active" : "Compliance"}</button>)}</div></nav>;
}

function MapLegend({ mode }: { mode: MapMode }) {
  if (mode === "disease") return <div className="map-legend" aria-label="Disease map legend"><span className="disease"><i />Disease reported</span><span className="current"><i />No disease reported</span><span className="map-size-copy">Circle size = checks nearby · dashed boxes = local pattern</span></div>;
  if (mode === "health") return <div className="map-legend" aria-label="Health map legend"><span className="current"><i />Good condition reported</span><span className="task"><i />Fair condition</span><span className="disease"><i />Poor condition</span><span className="map-size-copy">Latest observed crop condition · reported evidence, not a verdict</span></div>;
  if (mode === "active") return <div className="map-legend" aria-label="Active map legend"><span className="task"><i />Open task</span><span className="current"><i />Recently checked</span><span className="map-size-copy">Circle size = active workload nearby · dashed boxes = local pattern</span></div>;
  return <div className="map-legend" aria-label="Compliance map legend"><span className="task"><i />Approval pending</span><span className="map-size-copy">Circle size = fertilizer/pesticide records nearby · dashed boxes = local pattern</span></div>;
}

function mapAreaLabel(points: MapPoint[]) {
  const frequency = new Map<string, number>();
  for (const point of points) {
    const place = point.subject.place?.split("·").at(-1)?.trim();
    if (place) frequency.set(place, (frequency.get(place) || 0) + 1);
  }
  return [...frequency.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || "Field area";
}

function CachedMapFallback({ points, mode, onSelect }: { points: MapPoint[]; mode: MapMode; onSelect: (point: MapPoint) => void }) {
  const groups = useMemo(() => mapClusters(points.slice(0, 900), 9), [points]);
  const extent = useMemo(() => {
    const latitudes = points.map((point) => point.latitude);
    const longitudes = points.map((point) => point.longitude);
    const minLat = Math.min(...latitudes); const maxLat = Math.max(...latitudes);
    const minLng = Math.min(...longitudes); const maxLng = Math.max(...longitudes);
    return { minLat, maxLat, minLng, maxLng, latSpan: Math.max(.01, maxLat - minLat), lngSpan: Math.max(.01, maxLng - minLng) };
  }, [points]);
  return <div className="cached-map-fallback" aria-label="Cached field activity">
    <svg viewBox="0 0 1000 650" role="img" aria-label={`${count(points.length)} cached field activities`}>
      <path d="M80 510C230 420 295 530 430 385S690 245 910 120" className="cached-map-route" />
      <path d="M110 150C320 270 460 130 620 255S795 455 920 535" className="cached-map-route muted" />
      {groups.map((group, index) => {
        const x = 60 + ((group.longitude - extent.minLng) / extent.lngSpan) * 880;
        const y = 590 - ((group.latitude - extent.minLat) / extent.latSpan) * 530;
        const first = group.points[0];
        const radius = clusterMarkerRadius(group.points, mode);
        const status = mapClusterStatus(group.points, mode);
        return <g key={`${group.latitude}:${group.longitude}:${index}`} className={`cached-map-point ${status.tone}`} role="button" tabIndex={0} aria-label={`${first.subject.name}, ${count(group.points.length)} activities, ${status.label}`} onClick={() => onSelect(first)} onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect(first); } }}>
          <title>{`${first.subject.name} · ${count(group.points.length)} activities`}</title>{group.points.length >= 3 ? <rect className={`cached-map-cluster-box ${mapClusterTrend(group.points, mode).tone}`} x={x - radius - 7} y={y - radius - 7} width={(radius + 7) * 2} height={(radius + 7) * 2} /> : null}<circle cx={x} cy={y} r={radius} /><circle cx={x} cy={y} r="2.4" className="cached-map-point-core" />
        </g>;
      })}
    </svg>
  </div>;
}

function MapView({ state }: { state: State }) {
  const initialRoute = () => mapRouteFromSearch(typeof window === "undefined" ? "" : window.location.search);
  const [query, setQuery] = useState(() => initialRoute().query);
  const [kind, setKind] = useState<MapViewKind>(() => initialRoute().view);
  const [days, setDays] = useState<"all" | "7" | "30">(() => initialRoute().days);
  const [focus, setFocus] = useState<MapFocus[]>(() => initialRoute().show);
  const [exactDate, setExactDate] = useState(() => initialRoute().date);
  const [mode, setMode] = useState<MapMode>(() => initialRoute().lens);
  const syncFromHistory = useRef(true);
  const [selected, setSelected] = useState<MapPoint | null>(null);
  // On phones the map is the hero: collapse the filter controls behind one tap.
  const [filtersOpen, setFiltersOpen] = useState(true);
  useEffect(() => { if (typeof window !== "undefined" && window.innerWidth < 760) setFiltersOpen(false); }, []);
  const allPoints = state.trackwick?.map?.points || [];
  const mapIsPreparing = state.loading && !allPoints.length;
  const points = useMemo(() => {
    const minimum = days === "all" ? null : Date.now() - Number(days) * 86_400_000;
    const needle = query.trim().toLocaleLowerCase();
    return allPoints.filter((point) => {
      if (exactDate && point.observed_at.slice(0, 10) !== exactDate) return false;
      if (kind === "reported_farm" && point.subject.kind !== kind && !point.related_farm) return false;
      if (kind !== "all" && kind !== "reported_farm" && point.subject.kind !== kind) return false;
      if (minimum && new Date(point.observed_at).valueOf() < minimum) return false;
      if (!matchesMapFocus(point, focus)) return false;
      if (!needle) return true;
      return [point.subject.name, point.subject.place, point.subject.farmer_name, point.label].filter(Boolean).some((value) => value!.toLocaleLowerCase().includes(needle));
    });
  }, [allPoints, days, exactDate, focus, kind, query]);
  useEffect(() => {
    setSelected((current) => {
      if (current && points.some((point) => point.id === current.id)) return current;
      return points.find((point) => point.subject.kind === "field_worker") || points[0] || null;
    });
  }, [points]);
  const viewLabel = kind === "reported_farm" ? "farm" : kind === "field_worker" ? "worker" : kind === "farmer" ? "farmer" : "field";
  const diseaseCount = points.filter((point) => point.has_disease).length;
  const openTaskCount = points.filter((point) => point.subject.open_work > 0).length;
  useEffect(() => {
    const readRoute = () => {
      const next = initialRoute();
      syncFromHistory.current = true;
      setQuery(next.query); setKind(next.view); setDays(next.days); setFocus(next.show); setExactDate(next.date); setMode(next.lens);
    };
    readRoute();
    window.addEventListener("popstate", readRoute);
    return () => window.removeEventListener("popstate", readRoute);
  }, []);
  useEffect(() => {
    if (syncFromHistory.current) { syncFromHistory.current = false; return; }
    const href = mapHref({ query, view: kind, days, show: focus, date: exactDate, lens: mode });
    if (`${window.location.pathname}${window.location.search}` !== href) window.history.replaceState({}, "", href);
  }, [days, exactDate, focus, kind, mode, query]);
  const clearFilters = () => { setQuery(""); setKind("all"); setDays("30"); setFocus(["all"]); setExactDate(""); setMode("disease"); };
  const hasActiveFilters = Boolean(query.trim()) || kind !== "all" || days !== "30" || Boolean(exactDate) || !focus.includes("all") || mode !== "disease";
  return <section className={`map-workspace ${selected ? "map-workspace-selected" : ""}`}>
    <details className="map-filters" open={filtersOpen} onToggle={(event) => setFiltersOpen((event.currentTarget as HTMLDetailsElement).open)}>
      <summary className="map-filters-bar"><strong>{count(points.length)} {viewLabel} {points.length === 1 ? "location" : "locations"}</strong><span className="map-filters-cta">Filter</span></summary>
      <div className="map-controls" aria-label="Map filters">
        <label><input type="search" aria-label="Find a farmer, farm, or village" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Farmer, farm, village" /></label>
        <MapTabs label="View" value={kind} onChange={setKind} options={[["all", "Everything"], ["reported_farm", "Farms"], ["farmer", "Farmers"], ["field_worker", "Workers"]]} />
        <MapTabs label="Activity date" value={days} onChange={setDays} options={[["7", "Last 7 days"], ["30", "Last 30 days"], ["all", "All history"]]} />
        <MultiFilter label="Show" values={focus} options={[["all", "All points"], ["disease", "Disease reported"], ["no_disease", "No disease reported"], ["visited_l7d", "Visits L7D"], ["recent_checked", "Field activity L7D"], ["open_tasks", "Open tasks"]]} onChange={setFocus} />
        <p className="map-summary" aria-live="polite"><strong>{count(points.length)} {viewLabel} {points.length === 1 ? "location" : "locations"}</strong>{diseaseCount || openTaskCount ? <span>{[diseaseCount ? `${count(diseaseCount)} disease-marked ${diseaseCount === 1 ? "location" : "locations"}` : null, openTaskCount ? `${count(openTaskCount)} ${openTaskCount === 1 ? "location" : "locations"} with open tasks` : null].filter(Boolean).join(" · ")}</span> : <span>No reported disease or open tasks</span>}</p>
      </div>
    </details>
    {exactDate ? <p className="map-date-filter">Showing activity recorded on {new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" }).format(new Date(`${exactDate}T12:00:00+05:30`))}<button type="button" onClick={() => setExactDate("")}>Clear day</button></p> : null}
    <div className="map-content"><div className="map-canvas">{mapIsPreparing ? <MapLoadingState label="Loading map" /> : <OperatingMap points={points} mode={mode} selectedPoint={selected} onSelect={setSelected} onModeChange={setMode} clearFilters={allPoints.length && hasActiveFilters ? clearFilters : undefined} emptyState={allPoints.length ? { title: "No locations match this view", detail: "Try a broader activity window, another record type, or clear the map filters." } : { title: "No saved location activity yet", detail: "Location activity will appear here after a field visit is recorded." }} />}</div></div>
    {selected ? <MapInspector point={selected} state={state} viewKind={kind} close={() => setSelected(null)} /> : null}
  </section>;
}

function MapTabs<T extends string>({ label, value, onChange, options }: { label: string; value: T; onChange: (value: T) => void; options: ReadonlyArray<readonly [T, string]> }) {
  return <div className="map-type-tabs" aria-label={label}><span>{label}</span><div>{options.map(([option, title]) => <button type="button" key={option} className={value === option ? "active" : ""} aria-pressed={value === option} onClick={() => onChange(option)}>{title}</button>)}</div></div>;
}

function MapInspector({ point, state, viewKind, close }: { point: MapPoint; state: State; viewKind: "all" | MapSubjectKind; close: () => void }) {
  const relatedFarm = viewKind === "reported_farm" && point.subject.kind !== "reported_farm" ? point.related_farm : null;
  const subject = relatedFarm ? { ...point.subject, kind: "reported_farm" as const, id: relatedFarm.id, name: relatedFarm.name, place: relatedFarm.place, farmer_name: relatedFarm.farmer_name } : point.subject;
  const status = mapActivityStatus(point);
  const metrics = subject.operating?.metrics;
  const fieldContext = subject.operating?.categories?.field_context;
  const fieldState = [fieldContext?.crop_stage, fieldContext?.water_condition, fieldContext?.kit_status].filter(Boolean).join(" · ");
  const fieldStateFact = fieldState ? [["Latest field state", fieldState]] : [];
  // Latest observed crop condition for this evidence point (score/stage), reported not verified.
  const healthFact = point.health && point.health.crop_condition_score != null
    ? [["Latest condition", `${point.health.crop_condition_score}/10${point.health.crop_stage ? ` · ${point.health.crop_stage}` : ""}`]]
    : [];
  const matchingActivity = (state.trackwick?.map?.points || []).filter((candidate) => subject.kind === "reported_farm"
    ? candidate.subject.kind === "reported_farm" && candidate.subject.id === subject.id || candidate.related_farm?.id === subject.id
    : candidate.subject.kind === subject.kind && candidate.subject.id === subject.id).sort((a, b) => new Date(b.observed_at).valueOf() - new Date(a.observed_at).valueOf());
  const farm = subject.kind === "reported_farm" ? state.trackwick?.farms.find((candidate) => candidate.id === subject.id) : null;
  const farmer = subject.kind === "farmer" ? state.trackwick?.farmers.find((candidate) => candidate.id === subject.id) : null;
  const worker = subject.kind === "field_worker" ? state.trackwick?.field_workers.find((candidate) => candidate.id === subject.id) : null;
  const placeSummary = subject.place
    ? (state.trackwick?.map?.places || []).find((place) => place.place === subject.place)
    : null;
  const facts = [...(subject.kind === "reported_farm"
    ? [["Farmer", farm?.farmer_name || subject.farmer_name || "—"], ["Plots", count(metrics?.reported_plot_count ?? farm?.reported_plot_count ?? undefined)], ["Open Tasks", count(metrics?.open_task_count ?? farm?.open_work ?? subject.open_work)], ["Field Activity", count(metrics?.location_evidence_count ?? matchingActivity.length)], ...fieldStateFact]
    : subject.kind === "farmer"
      ? [["Reported registrations", count(metrics?.farm_count ?? farmer?.farm_candidates)], ["Open Tasks", count(metrics?.open_task_count ?? farmer?.open_work ?? subject.open_work)], ["Photo Evidence", count(metrics?.photo_reference_count ?? farmer?.crop_photo_references)], ["Field Activity", count(metrics?.location_evidence_count ?? matchingActivity.length)], ...fieldStateFact]
      : subject.kind === "field_worker"
        ? [["Farmers Assigned", count(metrics?.farmer_count ?? worker?.reported_farmer_reach)], ["Open Tasks", count(metrics?.open_task_count ?? worker?.open_work ?? subject.open_work)], ["Completed Work", count(metrics?.completed_work_count ?? worker?.completed_work)], ["Field Activity", count(metrics?.location_evidence_count ?? matchingActivity.length)], ...fieldStateFact]
        : [["Place", subject.place || "—"], ["Open Tasks", count(subject.open_work)], ["Field Activity", count(matchingActivity.length)], ["Last Activity", dateTime(point.observed_at)]]), ...healthFact];
  const placeFacts = placeSummary ? [
    ["Farms here", count(placeSummary.metrics.reported_farm_count)],
    ["Farmers here", count(placeSummary.metrics.farmer_count)],
    ["Field workers", count(placeSummary.metrics.field_worker_count)],
    ["Open farmer tasks", count(placeSummary.metrics.open_task_count)],
  ] : [];
  return <aside className="map-inspector" aria-label="Selected map record">
    <div className="map-inspector-record">
      <button type="button" className="map-glance-close" onClick={close} aria-label="Close selected record">×</button>
      <p className="eyebrow">{subject.kind === "reported_farm" ? "Farm registration" : subject.kind.replaceAll("_", " ")}</p>
      <h2>{subject.name}</h2>
      <p className="map-inspector-place">{[subject.place, subject.farmer_name].filter(Boolean).join(" · ") || "Field activity location"}<span>{updatedAgo(point.observed_at)}</span></p>
      <div className="map-record-tags"><span>{subject.kind === "reported_farm" ? "Farm registration" : subject.kind.replaceAll("_", " ")}</span><span className={status.tone}>{status.label}</span><OperatingTagChips snapshot={subject.operating} limit={2} /></div>
      <dl>{[...facts, ...placeFacts].filter(([, value]) => value !== "0" && value !== "—").map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      <section className="map-inspector-history"><p className="eyebrow">Recent activity</p>{matchingActivity.slice(0, 4).map((activity) => <div key={activity.id}><strong>{activity.subject.place || activity.subject.farmer_name || "Field activity"}</strong><span>{dateTime(activity.observed_at)}</span></div>)}</section>
      {mapProfileHref(subject) ? <Link href={mapProfileHref(subject)!} className="primary-action">Open full profile <span aria-hidden="true">→</span></Link> : null}
    </div>
  </aside>;
}

function mapTooltip(point: MapPoint, mode: MapMode = "disease") {
  const label = escapeMapText(point.subject.name || point.label);
  const detail = point.subject.place || point.subject.farmer_name || dateTime(point.observed_at);
  return `<strong>${label}</strong><br><span>${escapeMapText(detail)} · ${mapActivityStatus(point, mode).label}</span>`;
}

type MapActivityTone = "disease" | "task" | "current" | "earlier";

function matchesMapFocus(point: MapPoint, focus: Array<"all" | "disease" | "no_disease" | "visited_l7d" | "recent_checked" | "open_tasks">) {
  if (focus.includes("all")) return true;
  const activityAge = Date.now() - new Date(point.observed_at).valueOf();
  const openTasks = point.subject.open_work;
  return focus.includes("disease") && Boolean(point.has_disease)
    || focus.includes("no_disease") && !point.has_disease
    || focus.includes("visited_l7d") && point.kind === "visit_location" && activityAge <= 7 * 86_400_000
    || focus.includes("recent_checked") && activityAge <= 7 * 86_400_000
    || focus.includes("open_tasks") && openTasks > 0;
}

function healthStatus(point: MapPoint): { tone: MapActivityTone; label: string } {
  const score = point.health?.crop_condition_score ?? null;
  if (score == null) return { tone: "earlier", label: "No condition reported" };
  const shown = `${score}/10`;
  if (score >= 7) return { tone: "current", label: `Good condition reported · ${shown}` };
  if (score >= 4) return { tone: "task", label: `Fair condition reported · ${shown}` };
  return { tone: "disease", label: `Poor condition reported · ${shown}` };
}

function mapActivityStatus(point: MapPoint, mode?: MapMode): { tone: MapActivityTone; label: string } {
  if (mode === "health") return healthStatus(point);
  if (mode === "disease") return point.has_disease
    ? { tone: "disease", label: "Disease reported" }
    : { tone: "current", label: "No disease reported" };
  if (mode === "compliance") {
    if (point.input_approval === true) return { tone: "current", label: "Approved input record" };
    if (point.input_approval === false) return { tone: "disease", label: "Input not approved" };
    return { tone: "task", label: "Input approval pending" };
  }
  const openTasks = point.subject.open_work;
  if (point.has_disease) return { tone: "disease", label: "Disease reported" };
  if (openTasks > 0) return { tone: "task", label: openTasks === 1 ? "1 open task" : `${openTasks} open tasks` };
  const age = Date.now() - new Date(point.observed_at).valueOf();
  if (age <= 7 * 86_400_000) return { tone: "current", label: "Updated this week" };
  if (age <= 30 * 86_400_000) return { tone: "current", label: "Updated this month" };
  return { tone: "earlier", label: "Earlier activity" };
}

function mapClusterStatus(points: MapPoint[], mode?: MapMode) {
  if (mode) return mapClusterTrend(points, mode);
  const statuses = points.map((point) => mapActivityStatus(point, mode));
  const disease = statuses.filter((status) => status.tone === "disease").length;
  const task = statuses.filter((status) => status.tone === "task").length;
  const current = statuses.filter((status) => status.tone === "current").length;
  if (disease) return { tone: "disease" as const, label: `${count(disease)} disease reports` };
  if (task) return { tone: "task" as const, label: `${count(task)} open tasks` };
  if (current) return { tone: "current" as const, label: `${count(current)} updated recently` };
  return { tone: "earlier" as const, label: "Earlier activity" };
}

function mapPointsForMode(points: MapPoint[], mode: MapMode) {
  if (mode === "disease") return points;
  if (mode === "health") return points.filter((point) => point.health?.crop_condition_score != null);
  if (mode === "active") return points.filter((point) => point.subject.open_work > 0 || Date.now() - new Date(point.observed_at).valueOf() <= 7 * 86_400_000);
  return points.filter((point) => Boolean(point.input_kinds?.length));
}

function mapModeNoun(mode: MapMode) {
  return mode === "disease" ? "disease checks" : mode === "health" ? "condition reports" : mode === "active" ? "active records" : "input records";
}

function pointMarkerRadius(point: MapPoint, mode: MapMode) {
  if (mode === "active") return Math.min(10, 5.5 + Math.max(0, point.subject.open_work) * 1.35);
  if (mode === "compliance") return Math.min(10, 5.5 + (point.input_kinds?.length || 1) * 1.4);
  return 7.2;
}

function clusterMarkerRadius(points: MapPoint[], mode: MapMode) {
  const magnitude = mode === "active"
    ? points.reduce((total, point) => total + Math.max(1, point.subject.open_work), 0)
    : mode === "compliance"
      ? points.reduce((total, point) => total + (point.input_kinds?.length || 1), 0)
      : points.length;
  return Math.min(24, 6 + Math.sqrt(magnitude) * 2);
}

function mapClusterTrend(points: MapPoint[], mode: MapMode): { tone: MapActivityTone; label: string } {
  if (mode === "health") {
    const scored = points.map((point) => point.health?.crop_condition_score).filter((score): score is number => score != null);
    if (!scored.length) return { tone: "earlier", label: "No condition reported" };
    const average = scored.reduce((total, score) => total + score, 0) / scored.length;
    const shown = `${average.toFixed(1)}/10`;
    if (average >= 7) return { tone: "current", label: `${count(scored.length)} condition reports · avg ${shown} (good)` };
    if (average >= 4) return { tone: "task", label: `${count(scored.length)} condition reports · avg ${shown} (fair)` };
    return { tone: "disease", label: `${count(scored.length)} condition reports · avg ${shown} (poor)` };
  }
  if (mode === "disease") {
    const reported = points.filter((point) => point.has_disease).length;
    const clear = points.length - reported;
    if (!reported) return { tone: "current", label: `${count(clear)} checks with no disease reported` };
    if (!clear) return { tone: "disease", label: `${count(reported)} disease reports` };
    return reported >= clear
      ? { tone: "disease", label: `${count(reported)} disease reported · ${count(clear)} no disease reported` }
      : { tone: "current", label: `${count(clear)} no disease reported · ${count(reported)} disease reported` };
  }
  if (mode === "active") {
    const openTasks = points.filter((point) => point.subject.open_work > 0).length;
    const checked = points.length - openTasks;
    if (!openTasks) return { tone: "current", label: `${count(checked)} recently checked` };
    if (!checked) return { tone: "task", label: `${count(openTasks)} locations with open tasks` };
    return openTasks >= checked
      ? { tone: "task", label: `${count(openTasks)} open-task locations · ${count(checked)} recently checked` }
      : { tone: "current", label: `${count(checked)} recently checked · ${count(openTasks)} open-task locations` };
  }
  const approved = points.filter((point) => point.input_approval === true).length;
  const notApproved = points.filter((point) => point.input_approval === false).length;
  const pending = points.length - approved - notApproved;
  if (notApproved) return { tone: "disease", label: `${count(notApproved)} input records not approved` };
  if (approved && !pending) return { tone: "current", label: `${count(approved)} approved input records` };
  return { tone: "task", label: `${count(pending)} input approvals pending` };
}

function mapClusterBounds(group: { latitude: number; longitude: number; points: MapPoint[] }): [[number, number], [number, number]] {
  const latitudes = group.points.map((point) => point.latitude);
  const longitudes = group.points.map((point) => point.longitude);
  const span = Math.max(.006, Math.max(...latitudes) - Math.min(...latitudes), Math.max(...longitudes) - Math.min(...longitudes)) * 1.25;
  return [[group.latitude - span / 2, group.longitude - span / 2], [group.latitude + span / 2, group.longitude + span / 2]];
}

function mapMarkerColor(tone: MapActivityTone) {
  return ({ disease: { stroke: "#a6574b", fill: "#f4d8d2" }, task: { stroke: "#a67a2d", fill: "#f5e7bd" }, current: { stroke: "#497054", fill: "#dcebcf" }, earlier: { stroke: "#879783", fill: "#f3f5ed" } })[tone];
}

function escapeMapText(value: string) {
  return value.replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" })[character] || character);
}

function mapClusters(points: MapPoint[], zoom: number) {
  const precision = Math.max(.0012, .24 / 2 ** Math.max(0, zoom - 7));
  const groups = new Map<string, { latitude: number; longitude: number; points: MapPoint[] }>();
  for (const point of points) {
    const key = `${Math.round(point.latitude / precision)}:${Math.round(point.longitude / precision)}`;
    const group = groups.get(key) || { latitude: 0, longitude: 0, points: [] };
    group.latitude += point.latitude;
    group.longitude += point.longitude;
    group.points.push(point);
    groups.set(key, group);
  }
  return [...groups.values()].map((group) => ({ ...group, latitude: group.latitude / group.points.length, longitude: group.longitude / group.points.length }));
}

function MapGlance({ point, close }: { point: MapPoint; close: () => void }) {
  const subject = point.subject;
  const status = mapActivityStatus(point);
  return <aside className="map-glance" aria-live="polite">
    <button type="button" className="map-glance-close" onClick={close} aria-label="Close map card">×</button>
    <p className="eyebrow">{subject.kind === "reported_farm" ? "Farm" : subject.kind.replaceAll("_", " ")}</p>
    <strong>{subject.name}</strong>
    <p>{[subject.place, subject.farmer_name, status.label, `Updated ${dateTime(point.observed_at)}`].filter(Boolean).join(" · ")}</p>
    {mapProfileHref(subject) ? <Link href={mapProfileHref(subject)!} className="text-link">Open profile <span aria-hidden="true">→</span></Link> : null}
  </aside>;
}

function mapProfileHref(subject: MapPoint["subject"]) {
  if (!subject.id) return null;
  if (subject.kind === "reported_farm") return `/farms?reported_farm=${encodeURIComponent(subject.id)}`;
  if (subject.kind === "farmer") return `/farmers?person=${encodeURIComponent(subject.id)}`;
  if (subject.kind === "field_worker") return `/farmers?worker=${encodeURIComponent(subject.id)}`;
  return null;
}

const EMPTY_DIRECTORY_FILTERS: DirectoryFilters = {
  state: ["all"],
  activity: ["all"],
  order: "open_tasks",
  query: "",
  dateFrom: "",
  dateTo: "",
};
const MANAGER_ACCESS_BOUNDARY_ID = "farm-manager-access-boundary";
const FARM_DIRECTORY_PAGE_SIZE = 100;

function filtersFromLocation() {
  const params = new URLSearchParams(window.location.search);
  const state = parseFilterValues<FarmStateFilter>(params.get("state"), ["all", "reviewed", "reported"]);
  const activity = parseFilterValues<FarmActivityFilter>(params.get("activity"), ["all", "open_tasks", "disease_reported", "updated_week", "updated_month", "no_recent_update"]);
  const order = params.get("order");
  return {
    state,
    activity,
    order: order === "recently_updated" || order === "least_updated" || order === "name" || order === "open_tasks" ? order : "open_tasks",
    query: params.get("query") || "",
    dateFrom: params.get("date_from") || "",
    dateTo: params.get("date_to") || "",
  } satisfies DirectoryFilters;
}

function parseFilterValues<T extends string>(value: string | null, allowed: readonly T[]): T[] {
  const values = (value || "all").split(",").filter((entry): entry is T => (allowed as readonly string[]).includes(entry));
  if (!values.length || values.includes("all" as T)) return ["all" as T];
  return [...new Set(values)];
}

function directoryParams(filters: DirectoryFilters) {
  const params = new URLSearchParams();
  params.set("kind", "farm");
  params.set("state", filters.state.join(","));
  params.set("activity", filters.activity.join(","));
  params.set("order", filters.order);
  if (filters.query.trim()) params.set("query", filters.query.trim());
  if (filters.dateFrom) params.set("date_from", filters.dateFrom);
  if (filters.dateTo) params.set("date_to", filters.dateTo);
  return params;
}

function FieldsView({ t, state, canOpenProfiles, accessResolved, expireManagerSession }: {
  t: Translation;
  state: State;
  canOpenProfiles: boolean;
  accessResolved: boolean;
  expireManagerSession: (launchLogin?: boolean) => void;
}) {
  const [filters, setFilters] = useState<DirectoryFilters>(EMPTY_DIRECTORY_FILTERS);
  const [draftFilters, setDraftFilters] = useState<DirectoryFilters>(EMPTY_DIRECTORY_FILTERS);
  const [filtersReady, setFiltersReady] = useState(false);
  const [directoryPage, setDirectoryPage] = useState(0);
  const [directory, setDirectory] = useState<{ items: FarmDirectory; loading: boolean; error: string | null; stale: boolean; hasMore: boolean }>({
    items: [], loading: false, error: null, stale: false, hasMore: true,
  });
  const [panel, setPanel] = useState<ContextPanel | null>(null);
  const directoryRequest = useRef(0);
  const panelRequest = useRef(0);
  const directoryOpener = useRef<string | null>(null);
  const managerAccessWasEnabled = useRef(canOpenProfiles);
  const pendingManagerExpiryFocus = useRef(false);
  const initialFarmRequest = useRef<string | null>(null);
  const initialReportedFarmRequest = useRef<string | null>(null);
  const loadMoreRef = useRef<HTMLDivElement | null>(null);
  const nextPageRequested = useRef(false);

  useEffect(() => {
    function syncFromUrl() {
      const next = filtersFromLocation();
      initialFarmRequest.current = new URLSearchParams(window.location.search).get("farm");
      initialReportedFarmRequest.current = new URLSearchParams(window.location.search).get("reported_farm");
      setFilters(next);
      setDraftFilters(next);
      setFiltersReady(true);
    }
    syncFromUrl();
    window.addEventListener("popstate", syncFromUrl);
    return () => window.removeEventListener("popstate", syncFromUrl);
  }, []);

  useEffect(() => {
    if (!filtersReady || draftFilters.query.trim() === filters.query) return;
    const timeout = window.setTimeout(() => {
      const next = { ...filters, query: draftFilters.query.trim() };
      const params = directoryParams(next);
      params.delete("kind");
      window.history.replaceState({}, "", `/farms?${params.toString()}`);
      setDirectoryPage(0);
      setFilters(next);
    }, 220);
    return () => window.clearTimeout(timeout);
  }, [draftFilters.query, filters, filtersReady]);

  useEffect(() => {
    if (!filtersReady || !accessResolved || !canOpenProfiles) {
      if (filtersReady && accessResolved) setDirectory({ items: [], loading: false, error: null, stale: false, hasMore: false });
      return;
    }
    const request = ++directoryRequest.current;
    const params = directoryParams(filters);
    params.set("limit", String(FARM_DIRECTORY_PAGE_SIZE));
    params.set("offset", String(directoryPage * FARM_DIRECTORY_PAGE_SIZE));
    const cacheKey = DIRECTORY_CACHE_PREFIX + params.toString();
    let cached: FarmDirectory | null = null;
    try {
      const saved = window.sessionStorage.getItem(cacheKey);
      cached = saved ? JSON.parse(saved) as FarmDirectory : null;
    } catch { /* a bad local cache is discarded by the next successful read */ }
    setDirectory((current) => ({
      items: directoryPage === 0 && cached ? cached : current.items,
      loading: true,
      error: null,
      stale: Boolean(current.items.length),
      hasMore: current.hasMore,
    }));
    void readJson<FarmDirectory>("/api/v1/farms?" + params)
      .then(({ value }) => {
        if (request === directoryRequest.current) {
          nextPageRequested.current = false;
          setDirectory((current) => {
            const items = directoryPage ? [...current.items, ...value] : value;
            try { window.sessionStorage.setItem(cacheKey, JSON.stringify(value)); } catch { /* cache is optional */ }
            return { items, loading: false, error: null, stale: false, hasMore: value.length === FARM_DIRECTORY_PAGE_SIZE };
          });
        }
      })
      .catch((error: unknown) => {
        if (request !== directoryRequest.current) return;
        nextPageRequested.current = false;
        const message = profileReadError(error);
        if (requiresReauthentication(error)) expireManagerSession(requiresLaunchLogin(error));
        setDirectory((current) => ({ items: current.items, loading: false, error: current.items.length ? null : message, stale: Boolean(current.items.length), hasMore: false }));
      });
  }, [accessResolved, canOpenProfiles, directoryPage, expireManagerSession, filters, filtersReady]);

  useEffect(() => {
    const target = loadMoreRef.current;
    if (!target || directory.loading || !directory.hasMore || !canOpenProfiles) return;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) loadNextPage();
    }, { rootMargin: "480px" });
    observer.observe(target);
    return () => observer.disconnect();
  }, [canOpenProfiles, directory.hasMore, directory.loading]);

  function loadNextPage() {
    if (nextPageRequested.current || directory.loading || !directory.hasMore) return;
    nextPageRequested.current = true;
    setDirectoryPage((current) => current + 1);
  }

  useEffect(() => {
    const expired = managerAccessWasEnabled.current && !canOpenProfiles;
    managerAccessWasEnabled.current = canOpenProfiles;
    if (canOpenProfiles) return;
    directoryRequest.current += 1;
    panelRequest.current += 1;
    if (expired) pendingManagerExpiryFocus.current = true;
    setPanel(null);
  }, [canOpenProfiles]);

  useEffect(() => {
    if (canOpenProfiles || panel || !pendingManagerExpiryFocus.current) return;
    pendingManagerExpiryFocus.current = false;
    restoreFocusAfterManagerExpiry();
  }, [canOpenProfiles, panel]);

  function updateDirectoryFilters(patch: Partial<Pick<DirectoryFilters, "state" | "activity" | "order">>) {
    const next = { ...filters, ...patch };
    const params = directoryParams(next);
    params.delete("kind");
    const query = params.toString();
    window.history.pushState({}, "", query ? `/farms?${query}` : "/farms");
    setDraftFilters((current) => ({ ...current, ...patch }));
    setDirectoryPage(0);
    setFilters(next);
  }

  function restoreFocusAfterManagerExpiry() {
    const openerId = directoryOpener.current;
    directoryOpener.current = null;
    const target = (openerId ? document.getElementById(openerId) : null)
      || document.getElementById(MANAGER_ACCESS_BOUNDARY_ID);
    target?.focus();
  }

  function panelHistory(openerId: string, nested: boolean) {
    if (!nested || !panel?.record) return [];
    return [...panel.history, { record: panel.record, openerId }];
  }

  async function openFarm(id: string, openerId: string, nested = false) {
    if (!canOpenProfiles) return;
    if (!nested) directoryOpener.current = openerId;
    const history = panelHistory(openerId, nested);
    const request = ++panelRequest.current;
    const cacheKey = `${PROFILE_CACHE_PREFIX}reviewed:farm:${id}`;
    const cached = readSessionCache<FarmRecord>(cacheKey);
    setPanel({ kind: "farm", loading: !cached, error: null, record: cached, history });
    try {
      const { value } = await readJson<FarmRecord>("/api/v1/farms/" + id);
      if (request === panelRequest.current) { writeSessionCache(cacheKey, value); setPanel({ kind: "farm", loading: false, error: null, record: value, history }); }
    } catch (error) {
      if (cached) return;
      finishPanelError(request, "farm", history, error);
    }
  }

  async function openReportedFarm(id: string, openerId: string) {
    if (!canOpenProfiles) return;
    directoryOpener.current = openerId;
    const request = ++panelRequest.current;
    const cacheKey = `${PROFILE_CACHE_PREFIX}reported:farm:${id}`;
    const cached = readSessionCache<ReportedFarmProfile>(cacheKey);
    setPanel({ kind: "farm", loading: !cached, error: null, record: cached, history: [] });
    try {
      const { value } = await readJson<ReportedFarmProfile>("/api/v1/reported-farm-profiles/" + id);
      if (request === panelRequest.current) { writeSessionCache(cacheKey, value); setPanel({ kind: "farm", loading: false, error: null, record: value, history: [] }); }
    } catch (error) {
      if (cached) return;
      finishPanelError(request, "farm", [], error);
    }
  }

  useEffect(() => {
    const farmId = initialFarmRequest.current;
    if (!filtersReady || !canOpenProfiles || !farmId) return;
    initialFarmRequest.current = null;
    void openFarm(farmId, MANAGER_ACCESS_BOUNDARY_ID);
  }, [canOpenProfiles, filtersReady]);

  useEffect(() => {
    const farmId = initialReportedFarmRequest.current;
    if (!filtersReady || !canOpenProfiles || !farmId) return;
    initialReportedFarmRequest.current = null;
    void openReportedFarm(farmId, MANAGER_ACCESS_BOUNDARY_ID);
  }, [canOpenProfiles, filtersReady]);

  async function openField(id: string, openerId: string) {
    if (!canOpenProfiles) return;
    const history = panelHistory(openerId, true);
    const request = ++panelRequest.current;
    const cacheKey = `${PROFILE_CACHE_PREFIX}reviewed:field:${id}`;
    const cached = readSessionCache<FieldRecord>(cacheKey);
    setPanel({ kind: "field", loading: !cached, error: null, record: cached, history });
    try {
      const { value } = await readJson<FieldRecord>("/api/v1/fields/" + id);
      if (request === panelRequest.current) { writeSessionCache(cacheKey, value); setPanel({ kind: "field", loading: false, error: null, record: value, history }); }
    } catch (error) {
      if (cached) return;
      finishPanelError(request, "field", history, error);
    }
  }

  async function openPerson(kind: PersonKind, id: string, openerId: string) {
    if (!canOpenProfiles) return;
    const history = panelHistory(openerId, true);
    const request = ++panelRequest.current;
    const cacheKey = `${PROFILE_CACHE_PREFIX}reviewed:${kind}:${id}`;
    const cached = readSessionCache<PersonContext>(cacheKey);
    setPanel({ kind, loading: !cached, error: null, record: cached, history });
    try {
      const { value } = await readJson<PersonContext>("/api/v1/people/" + kind + "/" + id);
      if (request === panelRequest.current) { writeSessionCache(cacheKey, value); setPanel({ kind, loading: false, error: null, record: value, history }); }
    } catch (error) {
      if (cached) return;
      finishPanelError(request, kind, history, error);
    }
  }

  function finishPanelError(
    request: number,
    kind: ContextPanel["kind"],
    history: ContextHistoryItem[],
    error: unknown,
  ) {
    if (request !== panelRequest.current) return;
    const message = profileReadError(error);
    const reauth = requiresReauthentication(error);
    if (reauth) expireManagerSession(requiresLaunchLogin(error));
    setPanel({ kind, loading: false, error: message, record: null, history, reauth });
  }

  function closePanel() {
    if (!panel) return;
    panelRequest.current += 1;
    const previous = panel.history.at(-1);
    if (previous) {
      setPanel({
        kind: previous.record.kind,
        loading: false,
        error: null,
        record: previous.record,
        history: panel.history.slice(0, -1),
      });
      window.requestAnimationFrame(() => document.getElementById(previous.openerId)?.focus());
      return;
    }
    const openerId = directoryOpener.current;
    directoryOpener.current = null;
    setPanel(null);
    window.requestAnimationFrame(() => {
      if (openerId) document.getElementById(openerId)?.focus();
    });
  }

  if (panel) {
    return <ContextProfilePanel
      panel={panel}
      close={closePanel}
      operatingUnit={state.runtime?.operating_unit}
      openFarm={(id, openerId) => void openFarm(id, openerId, true)}
      openField={(id, openerId) => void openField(id, openerId)}
      openPerson={(kind, id, openerId) => void openPerson(kind, id, openerId)}
    />;
  }

  const canLoadMore = directory.hasMore;
  return <section className="directory-workspace farm-directory">
    <div className="directory-toolbar directory-toolbar-controls"><div className="directory-title"><h1>Farms</h1><span>{count(directory.items.length)} loaded</span></div><MultiFilter label="Status" values={filters.state} options={[["all", "All records"], ["reported", "Registrations to review"], ["reviewed", "Reviewed farms"]]} onChange={(state) => updateDirectoryFilters({ state })} /><MultiFilter label="Activity" values={filters.activity} options={[["all", "All activity"], ["disease_reported", "Disease reported"], ["open_tasks", "Open tasks"], ["updated_week", "Field activity L7D"], ["updated_month", "Field activity L30D"], ["no_recent_update", "No recent update"]]} onChange={(activity) => updateDirectoryFilters({ activity })} /><SortMenu value={filters.order} onChange={(order) => updateDirectoryFilters({ order })} options={[["open_tasks", "Open tasks"], ["recently_updated", "Recently updated"], ["least_updated", "Least updated"], ["name", "Name"]]} /><label className="directory-find"><span className="sr-only">Find farms</span><input type="search" maxLength={80} value={draftFilters.query} onChange={(event) => setDraftFilters((current) => ({ ...current, query: event.target.value }))} placeholder="Find farm, farmer, or village" /></label></div>
    {!accessResolved
      ? <DirectoryLoadingState label="Opening farms" />
      : !canOpenProfiles
      ? <EmptyState focusId={MANAGER_ACCESS_BOUNDARY_ID} title="Sign in to open farms" detail="Farm records are available to named Fortune admins." action={{ href: "/login?next=/farms", label: "Sign in" }} />
      : directory.loading && !directory.items.length
        ? <DirectoryLoadingState label="Updating farms" />
        : directory.items.length
          ? <><div className="farm-card-grid">{directory.items.map((farm) => farm.state === "reported"
            ? <button id={`reported-farm-directory-${farm.id}`} type="button" className="farm-directory-card directory-card-button compact-entity-card reported-candidate-card" key={farm.id} onClick={(event) => void openReportedFarm(farm.destination.id, event.currentTarget.id)}><span className="person-initial farm-initial">{farm.name.slice(0, 1).toUpperCase()}</span><div className="farm-card-summary"><p className="entity-card-type">Farm to review</p><h3>{farm.name}</h3><p className="farm-card-context">{farm.reported_farmer_name}</p><div className="entity-card-metrics"><span><strong>{count(farm.reported_plot_count || undefined)}</strong> Plots</span><span className={farm.open_work_count ? "attention" : undefined}><strong>{count(farm.open_work_count)}</strong> Open Tasks</span></div><OperatingTags snapshot={farm.operating} limit={2} /><p className="entity-card-updated">{updatedAgo(farm.latest_update_at)}</p></div></button>
            : <button id={`farm-directory-${farm.id}`} type="button" className="farm-directory-card directory-card-button compact-entity-card" key={farm.id} onClick={(event) => void openFarm(farm.id, event.currentTarget.id)}><span className="person-initial farm-initial">{farm.name.slice(0, 1).toUpperCase()}</span><div className="farm-card-summary"><div className="farm-card-heading"><div><p className="entity-card-type">Reviewed farm</p><h3>{farm.name}</h3></div>{farm.reflection ? <span className={`health-score health-${farm.reflection.condition}`} aria-label={`Reported crop health ${farm.reflection.reported_health_score} out of 100`}><strong>{farm.reflection.reported_health_score}</strong><small>reported</small></span> : null}</div><p className="farm-card-context">{farm.crops.join(" · ") || "No active crop recorded"}</p><div className="entity-card-metrics"><span><strong>{farm.field_count ? count(farm.field_count) : "—"}</strong> {farm.field_count ? "Fields" : "Field setup pending"}</span><span className={farm.open_work_count ? "attention" : undefined}><strong>{count(farm.open_work_count)}</strong> Open Tasks</span>{farm.reflection ? <span><strong>{farm.reflection.photo_count + farm.reflection.voice_count}</strong> Evidence</span> : null}</div><p className="entity-card-updated">{updatedAgo(farm.latest_update_at)}</p></div></button>)}</div>{canLoadMore ? <div className="directory-more" ref={loadMoreRef}><button className="quiet-button" type="button" onClick={loadNextPage} disabled={directory.loading}>{directory.loading ? "Loading farms…" : "Load more farms"}</button></div> : null}</>
        : directory.error
          ? <p className="profile-message profile-error" role="alert">{directory.error}</p>
          : <EmptyState title="No farms match these filters." detail="Try another view or search." />}
  </section>;
}

function ContextProfilePanel({ panel, close, operatingUnit, openFarm, openField, openPerson }: {
  panel: ContextPanel;
  close: () => void;
  operatingUnit?: { id: string; name: string };
  openFarm: (id: string, openerId: string) => void;
  openField: (id: string, openerId: string) => void;
  openPerson: (kind: PersonKind, id: string, openerId: string) => void;
}) {
  const backTarget = panel.history.at(-1)?.record.name || "Farms";
  const subject = panel.kind === "field_worker" ? "Field Worker" : roleName(panel.kind);
  return <aside className="single-surface profile-panel entity-profile-panel" aria-label={`${subject} context`} aria-busy={panel.loading}>
    <button type="button" className="quiet-button profile-back" onClick={close} autoFocus>Back to {backTarget}</button>
    {panel.loading
      ? <p className="profile-message" role="status">Reading this {subject} context…</p>
      : panel.error
        ? <p className="profile-message profile-error" role="alert">{panel.error} {panel.reauth ? <Link href="/login?next=/farms&reason=session-expired">Sign in again</Link> : null}</p>
        : panel.record?.kind === "farm" && panel.record.state === "reported"
          ? <ReportedFarmPanel record={panel.record} operatingUnit={operatingUnit} />
          : panel.record?.kind === "farm"
          ? <FarmRecordPanel record={panel.record} openField={openField} openPerson={openPerson} />
          : panel.record?.kind === "field"
            ? <FieldRecordPanel record={panel.record} openFarm={openFarm} openPerson={openPerson} />
            : panel.record
              ? <PersonContextPanel record={panel.record} openFarm={openFarm} openField={openField} />
              : null}
  </aside>;
}

function ReportedFarmPanel({ record, operatingUnit }: {
  record: ReportedFarmProfile;
  operatingUnit?: { id: string; name: string };
}) {
  const photoReferences = record.reported.plot_photo_references + record.reported.crop_photo_references;
  const [candidate, setCandidate] = useState<FarmCandidateCase | null>(null);
  const [farmName, setFarmName] = useState(record.name);
  const [reviewState, setReviewState] = useState<"loading" | "ready" | "saving" | "done" | "error">("loading");
  const [reviewMessage, setReviewMessage] = useState("");
  useEffect(() => {
    let active = true;
    void readJson<FarmCandidateCase>(`/api/v1/farm-candidates/registrations/${record.id}/case`, { method: "POST" })
      .then(({ value }) => { if (active) { setCandidate(value); setFarmName(value.farm_name_suggestion || record.name); setReviewState("ready"); } })
      .catch(() => { if (active) { setReviewState("error"); setReviewMessage("This registration is not eligible for Farm review right now."); } });
    return () => { active = false; };
  }, [record.id, record.name]);
  async function acceptCandidate() {
    if (!candidate || !operatingUnit || !farmName.trim()) return;
    if (!window.confirm(`Create “${farmName.trim()}” and link ${candidate.farmer_name} as its reviewed Grower? No Field, boundary, crop, or land right will be created.`)) return;
    setReviewState("saving");
    try {
      const { value } = await readJson<{ status: string; farm_id?: string }>(`/api/v1/farm-candidates/cases/${candidate.id}/accept`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ operating_unit_id: operatingUnit.id, farm_name: farmName.trim(), grower_effective_on: new Date().toISOString().slice(0, 10), expected_updated_at: candidate.updated_at }),
      });
      setReviewState("done");
      setReviewMessage(value.status === "accepted" ? "Farm created." : "Saved.");
    } catch {
      setReviewState("error");
      setReviewMessage("The review could not be saved. Refresh this profile and try again.");
    }
  }
  return <div className="entity-profile-content reported-farm-context">
    <p className="eyebrow">Farm</p>
    <h2>{record.name}</h2>
    <p className="profile-context">Review the farm. Build the record as work happens.</p>
    <OperatingTags snapshot={record.reported.operating} limit={6} className="profile-operating-tags" />
    <div className="farm-profile-sections">
      <section>
        <h3>Farm details</h3>
        <dl className="profile-facts">
          <div><dt>Farmer</dt><dd>{record.reported.farmer_name}</dd></div>
          <div><dt>Location</dt><dd>{record.reported.place}</dd></div>
          <div><dt>Area</dt><dd>{record.reported.reported_area_acres == null ? "—" : `${record.reported.reported_area_acres} acres`}</dd></div>
          <div><dt>Plots</dt><dd>{count(record.reported.reported_plot_count || undefined)}</dd></div>
        </dl>
      </section>
      <section>
        <h3>Activity</h3>
        <dl className="profile-facts">
          <div><dt>Open tasks</dt><dd>{count(record.reported.open_work)}</dd></div>
          <div><dt>Last activity</dt><dd>{updatedAgo(record.reported.latest_activity_at)}</dd></div>
          <div><dt>Photos</dt><dd>{count(photoReferences)}</dd></div>
        </dl>
      </section>
      <section>
        <h3>Make it a Farm</h3>
        <p className="profile-context">Create the Farm and connect its farmer.</p>
        {reviewState === "loading" ? <p className="empty-copy" role="status">Getting it ready…</p> : null}
        {reviewState === "ready" && candidate ? <div className="candidate-review-form"><label>Farm name<input value={farmName} maxLength={160} onChange={(event) => setFarmName(event.target.value)} /></label><p>{candidate.farmer_name} · {operatingUnit?.name || "Fortune Farms"}</p><button className="primary-action" type="button" onClick={() => void acceptCandidate()} disabled={!operatingUnit || !farmName.trim()}>Create Farm <span aria-hidden="true">→</span></button></div> : null}
        {reviewState === "saving" ? <p className="empty-copy" role="status">Creating Farm…</p> : null}
        {reviewState === "done" || reviewState === "error" ? <p className={reviewState === "error" ? "profile-message profile-error" : "profile-message"}>{reviewMessage}</p> : null}
      </section>
    </div>
  </div>;
}

function FarmRecordPanel({ record, openField, openPerson }: {
  record: FarmRecord;
  openField: (id: string, openerId: string) => void;
  openPerson: (kind: PersonKind, id: string, openerId: string) => void;
}) {
  return <div className="entity-profile-content">
    <p className="eyebrow">Reviewed Farm</p>
    <h2>{record.name}</h2>
    <div className="farm-profile-sections">
      <section>
        <h3>Now</h3>
        <div className="profile-summary-line"><span>{count(record.now.open_work_count)} open work</span><span>{updatedAgo(record.now.latest_update_at)}</span></div>
        <div className="entity-chip-list" aria-label="Fields">
          {record.now.fields.length ? record.now.fields.map((field) => <button id={`farm-field-${record.id}-${field.id}`} className="entity-chip entity-chip-link" type="button" key={field.id} onClick={(event) => openField(field.id, event.currentTarget.id)}>{field.name} <span aria-hidden="true">→</span></button>) : <span className="empty-copy">Field setup pending</span>}
        </div>
      </section>
      <section>
        <h3>Daily crop reflection</h3>
        {record.reflections.latest ? <div className="reflection-scorecard"><div><p>{record.reflections.label}</p><strong>{record.reflections.latest.reported_health_score}<small>/100</small></strong><span>{roleName(record.reflections.latest.condition)} · {record.reflections.latest.reflection_on}</span></div><div><p>Evidence complete</p><strong>{record.reflections.latest.evidence_completeness_score}<small>%</small></strong><span>{count(record.reflections.latest.photo_count)} photo · {count(record.reflections.latest.voice_count)} voice</span></div></div> : <p className="empty-copy">No reviewed daily reflection yet.</p>}
        <p className="context-limitation">{record.reflections.limitation}</p>
        <ReflectionTimeline reflections={record.reflections.items} />
      </section>
      <section>
        <h3>People</h3>
        {record.people.length ? <ul className="entity-link-list">{record.people.map((person, index) => <li key={`${person.id}-${person.field_id}-${person.role}`}><button id={`farm-person-${record.id}-${person.id}-${index}`} className="context-link" type="button" onClick={(event) => openPerson(person.kind, person.id, event.currentTarget.id)}><strong>{person.name}</strong><span>{roleName(person.role)} · {person.field_name}</span></button></li>)}</ul> : <p className="empty-copy">No reviewed Farmer or Field Worker relationship is attached.</p>}
      </section>
      <section>
        <h3>Updates</h3>
        <EntityUpdates updates={record.updates} />
      </section>
      <section>
        <h3>Context</h3>
        <p className="profile-context">{record.context.message}</p>
        {record.limitations.map((limitation) => <p className="context-limitation" key={limitation}>{limitation}</p>)}
      </section>
    </div>
  </div>;
}

function ReflectionTimeline({ reflections }: { reflections: FarmReflection[] }) {
  if (!reflections.length) return null;
  return <ol className="reflection-timeline">{reflections.map((reflection) => {
    const photos = reflection.media.filter((item) => item.kind === "photo");
    const voices = reflection.media.filter((item) => item.kind === "voice");
    return <li key={reflection.id}>
      <div className="reflection-heading"><div><time dateTime={reflection.reflection_on}>{reflection.reflection_on}</time><strong>{reflection.summary}</strong></div><span className={`health-score health-${reflection.condition}`}><strong>{reflection.reported_health_score}</strong><small>{roleName(reflection.condition)}</small></span></div>
      {photos.length ? <div className="reflection-photos">{photos.map((photo) => <img key={photo.id} src={photo.url} alt={`Crop update from ${reflection.farmer_name} on ${reflection.reflection_on}`} loading="lazy" />)}</div> : <p className="empty-copy">No retained crop photo.</p>}
      {voices.map((voice) => <div className="voice-evidence" key={voice.id}><span>Voice memo · reviewed summary</span><audio controls preload="none" src={voice.url}>Voice memo playback is unavailable.</audio></div>)}
      <dl className="reflection-answers"><div><dt>Crop / work</dt><dd>{reflection.crop_stage}</dd></div><div><dt>Condition</dt><dd>{roleName(reflection.condition)}</dd></div><div><dt>Help needed</dt><dd>{reflection.support_needed}</dd></div></dl>
      <p className="reflection-review">Reviewed by {reflection.reviewer_name || "an approved manager"} · Evidence {reflection.evidence_completeness_score}% complete</p>
    </li>;
  })}</ol>;
}

function FieldRecordPanel({ record, openFarm, openPerson }: {
  record: FieldRecord;
  openFarm: (id: string, openerId: string) => void;
  openPerson: (kind: PersonKind, id: string, openerId: string) => void;
}) {
  const latestUpdateAt = record.updates.reduce<string | null>((latest, update) => {
    if (!latest || activityTimestamp(update.occurred_at) > activityTimestamp(latest)) return update.occurred_at;
    return latest;
  }, null);
  return <div className="entity-profile-content field-context">
    <p className="eyebrow">Reviewed Field</p>
    <h2>{record.name}</h2>
    <div className="profile-summary-line"><span>{record.area_hectares == null ? "Area not recorded" : `${record.area_hectares} hectares`}</span><span>Geometry {roleName(record.geometry.state)}</span><span>{updatedAgo(latestUpdateAt)}</span></div>
    {record.farm ? <button id={`field-farm-${record.id}-${record.farm.id}`} className="context-link context-parent-link" type="button" onClick={(event) => openFarm(record.farm!.id, event.currentTarget.id)}><strong>{record.farm.name}</strong><span>Open Farm <span aria-hidden="true">→</span></span></button> : <p className="empty-copy">This Field is not attached to an active reviewed Farm.</p>}
    <section className="field-crop-seasons">
      <h3>Crop seasons</h3>
      {record.allocations.length ? <div className="entity-chip-list">{record.allocations.map((allocation) => <span className="entity-chip crop-season-chip" key={allocation.id}><strong>{allocation.crop_name}{allocation.cultivar ? ` · ${allocation.cultivar}` : ""}</strong>{allocation.season_name} · {allocation.starts_on} to {allocation.ends_on} · {roleName(allocation.status)}</span>)}</div> : <p className="empty-copy">No crop season is recorded for this Field.</p>}
    </section>
      <section>
        <h3>People</h3>
      {record.people.length ? <ul className="entity-link-list">{record.people.map((person, index) => <li key={`${person.id}-${person.role}-${index}`}><button id={`field-person-${record.id}-${person.id}-${index}`} className="context-link" type="button" onClick={(event) => openPerson(person.kind, person.id, event.currentTarget.id)}><strong>{person.name}</strong><span>{roleName(person.role)}</span></button></li>)}</ul> : <p className="empty-copy">No reviewed people are attached to this Field.</p>}
      </section>
      <section>
        <h3>Geometry</h3>
        <p className="profile-context">{record.geometry.message || "A reviewed field boundary is required before this Field can appear on a map."}</p>
        <p className="context-limitation">A Field boundary is added only when it is confirmed.</p>
      </section>
      <section>
      <h3>Updates</h3>
      <EntityUpdates updates={record.updates} />
    </section>
    {record.limitations.map((limitation) => <p className="context-limitation" key={limitation}>{limitation}</p>)}
  </div>;
}

function PersonContextPanel({ record, openFarm, openField }: {
  record: PersonContext;
  openFarm: (id: string, openerId: string) => void;
  openField: (id: string, openerId: string) => void;
}) {
  return <div className="entity-profile-content person-context">
    <p className="eyebrow">Reviewed {record.kind === "farmer" ? "Farmer" : "Field Worker"}</p>
    <h2>{record.name}</h2>
    <section>
      <h3>Assignments</h3>
      <ul className="assignment-list">{record.assignments.map((assignment, index) => <li key={`${assignment.farm_id}-${assignment.field_id || "no-field"}-${assignment.role}`}><div><strong>{roleName(assignment.role)}</strong><span>Since {assignment.starts_on}</span></div><div className="assignment-links"><button id={`person-farm-${record.id}-${index}`} className="entity-chip entity-chip-link" type="button" onClick={(event) => openFarm(assignment.farm_id, event.currentTarget.id)}>{assignment.farm_name}</button>{assignment.field_id ? <button id={`person-field-${record.id}-${index}`} className="entity-chip entity-chip-link" type="button" onClick={(event) => openField(assignment.field_id!, event.currentTarget.id)}>{assignment.field_name}</button> : <span className="entity-chip">{assignment.field_name}</span>}</div></li>)}</ul>
    </section>
    <section>
      <h3>Context</h3>
      <p className="profile-context">{record.context.message}</p>
      {record.limitations.map((limitation) => <p className="context-limitation" key={limitation}>{limitation}</p>)}
    </section>
  </div>;
}

function EntityUpdates({ updates }: { updates: EntityUpdate[] }) {
  if (!updates.length) return <p className="empty-copy">No updates in this record.</p>;
  return <ol className="entity-update-list">{updates.map((update) => {
    const disease = update.finding_kind === "disease";
    const severity = update.declared_severity || "not declared";
    return <li className={disease ? "disease-update" : undefined} key={`${update.kind}-${update.id}`}>
      <div><span className={`status-chip ${update.state}`}>{update.state}</span>{disease ? <span className={`severity ${severity}`}>{severity} severity</span> : null}</div>
      <strong>{disease ? "Disease reported" : update.summary}</strong>
      <time dateTime={update.occurred_at}>{dateTime(update.occurred_at)}</time>
      <p>{disease ? `Reported event with ${severity} declared severity. This is not a diagnosis.` : [update.field_name, update.actor, update.status ? roleName(update.status) : null].filter(Boolean).join(" · ")}</p>
    </li>;
  })}</ol>;
}

function FarmersView({ farmers, readiness, trackwick, canOpenProfiles, accessResolved, selection, openProfile, closeProfile }: {
  farmers: ReviewedFarmerCard[];
  readiness: PilotReadiness | null;
  trackwick: TrackwickBoard | null;
  canOpenProfiles: boolean;
  accessResolved: boolean;
  selection: ProfileSelection | null;
  openProfile: (id: string, kind: PersonKind, recordState: "reviewed" | "reported", openerId: string) => Promise<void>;
  closeProfile: () => void;
}) {
  const sourceFarmers = trackwick?.farmers || [];
  const mapProfileRequested = useRef(false);
  useEffect(() => {
    if (!canOpenProfiles || mapProfileRequested.current) return;
    const params = new URLSearchParams(window.location.search);
    const farmerId = params.get("person");
    const workerId = params.get("worker");
    if (!farmerId && !workerId) return;
    mapProfileRequested.current = true;
    const recordState = params.get("record") === "reviewed" ? "reviewed" : "reported";
    void openProfile(farmerId || workerId!, farmerId ? "farmer" : "field_worker", recordState, "map-profile-link");
  }, [canOpenProfiles, openProfile]);
  if (selection) return <ProfileReading selection={selection} close={closeProfile} />;
  const farmerCount = farmers.length + sourceFarmers.length;
  return <section className="directory-workspace people-workspace">
    <div className="directory-toolbar people-toolbar"><div className="directory-title"><h1>Farmers</h1><span>{count(farmerCount)}</span></div></div>
    {!accessResolved ? <DirectoryLoadingState label="Opening farmers" /> : farmerCount ? <div className="farmer-directory-sections">
      {farmers.length ? <section><div className="surface-heading"><div><p className="eyebrow">Reviewed operating record</p><h2>Reviewed farmers</h2></div><span className="count-badge">{count(farmers.length)}</span></div><div className="people-list source-card-grid">{farmers.map((person) => <button id={`profile-reviewed-farmer-${person.id}`} type="button" className="person-row compact-entity-card" key={person.id} onClick={(event) => void openProfile(person.id, "farmer", "reviewed", event.currentTarget.id)}><span className="person-initial">{person.name.slice(0, 1).toUpperCase()}</span><div className="person-summary"><p className="entity-card-type">Reviewed farmer</p><h3>{person.name}</h3><div className="entity-card-metrics"><span><strong>{count(person.assignment_count)}</strong> Reviewed Farms</span></div></div></button>)}</div></section> : null}
      {sourceFarmers.length ? <section><div className="surface-heading"><div><p className="eyebrow">Field network</p><h2>Farmers</h2></div><span className="count-badge">{count(sourceFarmers.length)}</span></div><ReportedFarmers farmers={sourceFarmers} canOpenProfiles={canOpenProfiles} openProfile={openProfile} /></section> : null}
    </div> : <p className="empty-copy">No farmers yet.</p>}
  </section>;
}

function ReportedFarmers({ farmers, canOpenProfiles, openProfile }: {
  farmers: TrackwickFarmer[];
  canOpenProfiles: boolean;
  openProfile: (id: string, kind: "farmer", recordState: "reported", openerId: string) => Promise<void>;
}) {
  const initialRoute = () => farmerRouteFromSearch(typeof window === "undefined" ? "" : window.location.search);
  const [route, setRoute] = useState<FarmerRoute>(initialRoute);
  const [visibleCount, setVisibleCount] = useState(100);
  const loadMoreRef = useRef<HTMLDivElement | null>(null);
  const nextPageRequested = useRef(false);
  const matched = farmers.filter((person) => `${person.name} ${personName(person.name)}`.toLowerCase().includes(route.query.trim().toLowerCase())
    && (route.work.includes("all") || route.work.includes("open_tasks") && person.open_work > 0 || route.work.includes("no_open_tasks") && person.open_work === 0)
    && matchesRecordedEvidence(person.operating, route.recorded)
    && matchesActivityFilters(person.latest_activity_at, person.open_work, route.activity, person.operating));
  const ordered = [...matched].sort((left, right) => route.order === "name"
    ? personName(left.name).localeCompare(personName(right.name))
    : route.order === "recently_updated"
      ? activityTimestamp(right.latest_activity_at) - activityTimestamp(left.latest_activity_at) || personName(left.name).localeCompare(personName(right.name))
      : route.order === "least_updated"
        ? activityTimestamp(left.latest_activity_at) - activityTimestamp(right.latest_activity_at) || personName(left.name).localeCompare(personName(right.name))
        : right.open_work - left.open_work || activityTimestamp(right.latest_activity_at) - activityTimestamp(left.latest_activity_at) || personName(left.name).localeCompare(personName(right.name)));
  const visible = ordered.slice(0, visibleCount);
  const updateRoute = (next: FarmerRoute) => {
    setRoute(next);
    setVisibleCount(100);
    const href = farmerHref(next);
    if (`${window.location.pathname}${window.location.search}` !== href) window.history.replaceState({}, "", href);
  };
  useEffect(() => {
    const restoreRoute = () => {
      setRoute(farmerRouteFromSearch(window.location.search));
      setVisibleCount(100);
    };
    window.addEventListener("popstate", restoreRoute);
    return () => window.removeEventListener("popstate", restoreRoute);
  }, []);
  function loadNextPage() {
    if (nextPageRequested.current || visible.length >= ordered.length) return;
    nextPageRequested.current = true;
    setVisibleCount((current) => current + 100);
  }
  useEffect(() => {
    nextPageRequested.current = false;
    const target = loadMoreRef.current;
    if (!target || visible.length >= ordered.length) return;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) loadNextPage();
    }, { rootMargin: "480px" });
    observer.observe(target);
    return () => observer.disconnect();
  }, [visible.length, ordered.length]);
  return <><div className="directory-secondary-toolbar directory-secondary-toolbar-filters"><MultiFilter label="Work" values={route.work} options={[["all", "All farmers"], ["open_tasks", "Open tasks"], ["no_open_tasks", "No open tasks"]]} onChange={(work) => updateRoute({ ...route, work })} /><MultiFilter label="Recorded" values={route.recorded} options={[["all", "All records"], ["location", "Location"], ["visit", "Visit"], ["photo", "Photo"], ["issue", "Issue"], ["crop", "Crop"]]} onChange={(recorded) => updateRoute({ ...route, recorded })} /><MultiFilter label="Activity" values={route.activity} options={[["all", "All activity"], ["disease_reported", "Disease reported"], ["open_tasks", "Open tasks"], ["updated_week", "Field activity L7D"], ["updated_month", "Field activity L30D"], ["no_recent_update", "No recent update"]]} onChange={(activity) => updateRoute({ ...route, activity })} /><SortMenu value={route.order} options={[["open_tasks", "Open tasks"], ["recently_updated", "Recently updated"], ["least_updated", "Least updated"], ["name", "Name"]]} onChange={(order) => updateRoute({ ...route, order })} /><label className="directory-find"><span className="sr-only">Find farmers</span><input type="search" value={route.query} onChange={(event) => updateRoute({ ...route, query: event.target.value })} placeholder="Find farmer" /></label></div><div className="people-list source-card-grid">{visible.map((person) => <button id={`profile-reported-farmer-${person.id}`} type="button" className="person-row compact-entity-card" key={person.id} onClick={(event) => void openProfile(person.id, "farmer", "reported", event.currentTarget.id)}><span className="person-initial">{personName(person.name).slice(0, 1).toUpperCase()}</span><div className="person-summary"><p className="person-code">{personCode(person.name)}</p><p className="entity-card-type">Reported farmer</p><h3>{personName(person.name)}</h3><div className="entity-card-metrics"><span><strong>{count(person.farm_candidates)}</strong> Reported registrations</span><span className={person.open_work ? "attention" : undefined}><strong>{count(person.open_work)}</strong> Open Tasks</span></div><OperatingTags snapshot={person.operating} limit={2} /><p className="entity-card-updated">{updatedAgo(person.latest_activity_at)}</p></div></button>)}</div>{visible.length < ordered.length ? <div className="directory-more" ref={loadMoreRef}><button type="button" className="quiet-button" onClick={loadNextPage}>Load more farmers</button></div> : null}</>;
}

function ProfileControl({ canOpenProfiles, controlId, label, text, open }: {
  canOpenProfiles: boolean;
  controlId: string;
  label: string;
  text: string;
  open: (openerId: string) => void;
}) {
  if (!canOpenProfiles) return <Link id={controlId} className="profile-locked" href="/login">Sign in to open</Link>;
  return <button id={controlId} type="button" className="text-link profile-open" onClick={(event) => open(event.currentTarget.id)} aria-label={label}>{text} <span aria-hidden="true">→</span></button>;
}

function ProfileReading({ selection, close }: { selection: ProfileSelection; close: () => void }) {
  if (selection.profile) return <ProfilePanel profile={selection.profile} close={close} />;
  const subject = selection.kind === "field_worker" ? "field worker" : "farmer";
  return <aside className="single-surface profile-panel" aria-label={`${subject} profile`} aria-busy={selection.loading}>
    <button type="button" className="quiet-button profile-back" onClick={close} autoFocus>Back to {selection.kind === "field_worker" ? "field work" : "farmers"}</button>
    {selection.loading
      ? <p className="profile-message" role="status">Reading this {subject} profile…</p>
      : <p className="profile-message profile-error" role="alert">{selection.error} {selection.reauth ? <Link href="/login?next=/farmers&reason=session-expired">Sign in again</Link> : null}</p>}
  </aside>;
}

function ProfilePanel({ profile, close }: { profile: PersonProfile; close: () => void }) {
  const reported = profile.state === "reported";
  const subject = profile.kind === "field_worker" ? "Field worker" : "Farmer";
  return <aside className="single-surface profile-panel" aria-label={`${profile.name} profile`}>
    <button type="button" className="quiet-button profile-back" onClick={close} autoFocus>Back to {profile.kind === "field_worker" ? "field work" : "farmers"}</button>
    <p className="eyebrow">{subject}</p>
    <h2>{profile.name}</h2>
    <p className="profile-context">{reported ? "Farm history, field activity, and current work in one place." : profile.limitations?.[0] || "Current operating relationships in one place."}</p>
    {reported ? <OperatingTags snapshot={profile.reported?.operating} limit={6} className="profile-operating-tags" /> : null}
    <PersonProfileFacts profile={profile} />
    <div className="profile-action">
      {reported
        ? <a className="primary-action" href="/manager?review=farm-truth">Open <span aria-hidden="true">→</span></a>
        : <a className="primary-action" href="/manager">Open <span aria-hidden="true">→</span></a>}
    </div>
  </aside>;
}

function PersonProfileFacts({ profile }: { profile: PersonProfile }) {
  if (profile.state === "reported") {
    const activity = profile.reported?.source_activity;
    const latest = activity?.latest_crop_context;
    if (profile.kind === "field_worker") {
      return <dl className="profile-facts">
        <div><dt>Farmers</dt><dd>{count(profile.reported?.reported_farmer_reach)}</dd></div>
        <div><dt>Open tasks</dt><dd>{count(profile.reported?.open_work)}</dd></div>
        <div><dt>Completed tasks</dt><dd>{count(profile.reported?.completed_work)}</dd></div>
        <div><dt>Latest activity</dt><dd>{updatedAgo(profile.reported?.latest_activity_at)}</dd></div>
        <div><dt>Latest attendance</dt><dd>{profile.reported?.latest_attendance_on || "—"}</dd></div>
        <div><dt>Visits</dt><dd>{count(activity?.reported_visits)}</dd></div>
        <div><dt>Crop inputs</dt><dd>{count(activity?.reported_input_events)}</dd></div>
        <div><dt>Disease / pest</dt><dd>{count(activity?.reported_disease)} / {count(activity?.reported_pest)}</dd></div>
        <div><dt>Latest crop check</dt><dd>{latest ? [latest.crop_stage, latest.water_condition, latest.crop_condition_score == null ? null : `${latest.crop_condition_score}/10`].filter(Boolean).join(" · ") || dateTime(latest.observed_at) : "—"}</dd></div>
      </dl>;
    }
    return <dl className="profile-facts">
      <div><dt>Reported registrations</dt><dd>{count(profile.reported?.farm_candidates)}</dd></div>
      <div><dt>Area</dt><dd>{profile.reported?.reported_area_acres == null ? "—" : `${profile.reported.reported_area_acres} acres`}</dd></div>
      <div><dt>Open tasks</dt><dd>{count(profile.reported?.open_work)}</dd></div>
      <div><dt>Latest activity</dt><dd>{updatedAgo(profile.reported?.latest_activity_at)}</dd></div>
      <div><dt>Photos</dt><dd>{count(profile.reported?.crop_photo_references)}</dd></div>
      <div><dt>Visits</dt><dd>{count(activity?.reported_visits)}</dd></div>
      <div><dt>Crop inputs</dt><dd>{count(activity?.reported_input_events)}</dd></div>
      <div><dt>Disease / pest</dt><dd>{count(activity?.reported_disease)} / {count(activity?.reported_pest)}</dd></div>
      <div><dt>Latest crop check</dt><dd>{latest ? [latest.crop_stage, latest.water_condition, latest.crop_condition_score == null ? null : `${latest.crop_condition_score}/10`].filter(Boolean).join(" · ") || dateTime(latest.observed_at) : "—"}</dd></div>
    </dl>;
  }
  const farms = Array.from(new Map(profile.assignments.map((assignment) => [assignment.farm_id, {
    id: assignment.farm_id, name: assignment.farm_name,
  }])).values());
  return <div className="profile-groups">
    <section className="profile-relationships">
      <h3>Canonical Farms</h3>
      <ul>{farms.map((farm) => <li key={farm.id}><strong>{farm.name}</strong><Link className="text-link" href={`/farms?farm=${encodeURIComponent(farm.id)}`}>Open Farm <span aria-hidden="true">→</span></Link></li>)}</ul>
    </section>
    <section className="profile-relationships">
      <h3>Reviewed assignments</h3>
      <ul>{profile.assignments.map((assignment) => <li key={`${assignment.farm_id}-${assignment.field_id}-${assignment.role}`}><strong>{roleName(assignment.role)}</strong><span>{assignment.field_name} · {assignment.farm_name} · since {assignment.starts_on}</span></li>)}</ul>
    </section>
  </div>;
}

function CommunicationsControlPanel({ canRead }: { canRead: boolean }) {
  const [control, setControl] = useState<CommunicationControl | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [action, setAction] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!canRead) return;
    setLoading(true); setError(null);
    try {
      const { value } = await readJson<CommunicationControl>("/api/v1/communications/control");
      setControl(value);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "WhatsApp operations could not be read.");
    } finally { setLoading(false); }
  }, [canRead]);

  useEffect(() => { void load(); }, [load]);

  async function post(path: string, body?: Record<string, unknown>) {
    setAction(path); setError(null);
    try {
      const response = await fetch(path, {
        method: "POST", credentials: "same-origin",
        headers: body ? { "content-type": "application/json" } : undefined,
        body: body ? JSON.stringify(body) : undefined,
      });
      const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
      if (!response.ok) throw new Error(payload?.detail || "The communication control could not be updated.");
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The communication control could not be updated.");
      throw reason;
    } finally { setAction(null); }
  }

  if (!canRead) return null;
  if (!control && loading) return <DirectoryLoadingState label="Reading WhatsApp operations" />;
  if (!control) return <section className="communication-empty"><strong>WhatsApp operations are unavailable.</strong><p>{error || "Try again after the operating service is available."}</p><button type="button" className="quiet-button" onClick={() => void load()}>Try again</button></section>;

  const attention = control.health.failed_delivery_count + control.health.unknown_delivery_count
    + control.health.retryable_receipt_count + control.health.failed_media_count
    + control.health.identity_review_count + control.health.context_review_count;
  const openEscalations = control.runs.flatMap((run) => run.steps.map((step) => ({ run, step })))
    .filter(({ step }) => step.kind === "escalation" && step.status === "open");
  const readinessLabel = control.readiness.live_outbound_eligible
    ? "Inbound and outbound ready"
    : control.readiness.live_inbound_eligible
      ? "Inbound ready · outbound locked"
      : "Transport locked";

  return <section className="communication-control" aria-label="WhatsApp operations">
    <div className="communication-control-heading">
      <div><p className="eyebrow">Admin control · {control.portal.name}</p><h2>WhatsApp operations</h2><p>Review farm evidence, watch delivery truth, and control bounded workflows without opening a conversation archive.</p></div>
      <div className="communication-control-actions"><span className={`communication-state ${control.readiness.live_outbound_eligible ? "ready" : "attention"}`}>{readinessLabel}</span><button type="button" className="quiet-button" onClick={() => void load()} disabled={loading}>{loading ? "Refreshing…" : "Refresh"}</button></div>
    </div>
    {error ? <div className="communication-warning" role="alert"><strong>Control update failed.</strong><span>{error}</span></div> : null}
    <div className="communication-control-metrics">
      <div><span>Reflections to review</span><strong>{count(control.reflection_queue.length)}</strong><small>Photo and voice evidence</small></div>
      <div><span>Awaiting response</span><strong>{count(control.health.awaiting_response_count)}</strong><small>Delivery is not completion</small></div>
      <div><span>Open escalations</span><strong>{count(openEscalations.length)}</strong><small>Require a named resolution</small></div>
      <div><span>Transport attention</span><strong>{count(attention)}</strong><small>Failure, ambiguity, or routing review</small></div>
    </div>
    {!control.readiness.live_outbound_eligible ? <details className="communication-readiness" open>
      <summary>Why proactive sending is locked</summary>
      <p>{control.readiness.live_inbound_eligible ? "Inbound evidence can be accepted safely, but proactive templates remain unavailable." : "No live WhatsApp traffic is eligible until the private transport checks pass."}</p>
      <ul>{control.readiness.gaps.map((gap) => <li key={gap}>{communicationGapLabel(gap)}</li>)}</ul>
    </details> : null}
    <section className="communication-review-queue">
      <div className="communication-section-heading"><div><p className="eyebrow">Human authority</p><h3>Daily reflections to review</h3></div><span>{count(control.reflection_queue.length)} open</span></div>
      {control.reflection_queue.length
        ? <div className="reflection-review-list">{control.reflection_queue.map((reflection) => <ReflectionReviewCard key={reflection.id} reflection={reflection} busy={action === `/api/v1/communications/reflections/${reflection.id}/review`} review={(body) => post(`/api/v1/communications/reflections/${reflection.id}/review`, body)} />)}</div>
        : <p className="communication-calm">No daily reflection is waiting for review.</p>}
    </section>
    <section className="communication-workflows">
      <div className="communication-section-heading"><div><p className="eyebrow">Bounded automation</p><h3>Workflow control</h3></div><span>{count(control.workflows.length)} versions</span></div>
      {control.workflows.length ? <div className="workflow-control-list">{control.workflows.map((workflow) => <article key={workflow.id}><div><strong>{workflow.purpose === "operational_campaign" ? "Daily farm reflection" : "Weekly farmer check-in"}</strong><span>Version {workflow.version} · {roleName(workflow.status)}</span></div><dl><div><dt>Runs</dt><dd>{count(workflow.run_count)}</dd></div><div><dt>Escalations</dt><dd>{count(workflow.open_escalation_count)}</dd></div><div><dt>Latest</dt><dd>{dateTime(workflow.latest_run_at)}</dd></div></dl>{workflow.status === "published" ? <button type="button" className="quiet-button" disabled={action === `/api/v1/communications/workflows/${workflow.id}/pause`} onClick={() => { if (window.confirm("Pause this workflow? No new runs or reminders will be sent.")) void post(`/api/v1/communications/workflows/${workflow.id}/pause`); }}>{action === `/api/v1/communications/workflows/${workflow.id}/pause` ? "Pausing…" : "Pause"}</button> : <span className="workflow-state">{roleName(workflow.status)}</span>}</article>)}</div> : <p className="communication-calm">No workflow has been published for this portal. Activation remains an explicit setup action.</p>}
    </section>
    <section className="communication-escalations">
      <div className="communication-section-heading"><div><p className="eyebrow">Owned follow-through</p><h3>Open escalations</h3></div><span>{count(openEscalations.length)} open</span></div>
      {openEscalations.length ? <div className="escalation-list">{openEscalations.map(({ run, step }) => <EscalationResolution key={step.id} run={run} step={step} busy={action === `/api/v1/communications/workflow-escalations/${step.id}/resolve`} resolve={(note) => post(`/api/v1/communications/workflow-escalations/${step.id}/resolve`, { resolution_note: note })} />)}</div> : <p className="communication-calm">No farmer follow-up is waiting for an admin resolution.</p>}
    </section>
  </section>;
}

function ReflectionReviewCard({ reflection, busy, review }: {
  reflection: ReflectionReviewItem;
  busy: boolean;
  review: (body: Record<string, unknown>) => Promise<void>;
}) {
  const [cropStage, setCropStage] = useState("");
  const [condition, setCondition] = useState<"on_track" | "watch" | "urgent">("on_track");
  const [support, setSupport] = useState("");
  const [summary, setSummary] = useState("");
  const [error, setError] = useState<string | null>(null);
  const photos = reflection.media.filter((item) => item.kind === "photo");
  const voices = reflection.media.filter((item) => item.kind === "voice");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(null);
    try {
      await review({ crop_stage: cropStage, condition, support_needed: support, summary });
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The reflection could not be reviewed.");
    }
  }

  return <article className="reflection-review-card">
    <div className="reflection-review-context"><div><p className="eyebrow">{reflection.reflection_on} · {reflection.crop_name}</p><h4>{reflection.farmer_name}</h4><span>{reflection.field_name} · updated {updatedAgo(reflection.updated_at)}</span></div><span className={photos.length && voices.length ? "evidence-ready" : "evidence-partial"}>{photos.length} photo · {voices.length} voice</span></div>
    {photos.length ? <div className="reflection-review-photos">{photos.map((photo) => <img key={photo.id} src={photo.url} alt={`Crop evidence from ${reflection.farmer_name}`} loading="lazy" />)}</div> : null}
    {voices.map((voice) => <div className="voice-evidence" key={voice.id}><span>Farmer voice memo</span><audio controls preload="none" src={voice.url}>Voice memo playback is unavailable.</audio></div>)}
    <form className="reflection-review-form" onSubmit={submit}>
      <label>Crop stage / work<input value={cropStage} onChange={(event) => setCropStage(event.target.value)} maxLength={500} required /></label>
      <label>Condition<select value={condition} onChange={(event) => setCondition(event.target.value as typeof condition)}><option value="on_track">On track</option><option value="watch">Watch</option><option value="urgent">Urgent</option></select></label>
      <label>Support needed<input value={support} onChange={(event) => setSupport(event.target.value)} maxLength={500} required /></label>
      <label className="reflection-summary-field">Reviewed summary<textarea value={summary} onChange={(event) => setSummary(event.target.value)} maxLength={600} rows={3} required /></label>
      <button className="primary-action" disabled={busy}>{busy ? "Publishing…" : "Publish reviewed reflection"} <span aria-hidden="true">→</span></button>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
    </form>
  </article>;
}

function EscalationResolution({ run, step, busy, resolve }: {
  run: CommunicationWorkflowRun;
  step: CommunicationRunStep;
  busy: boolean;
  resolve: (note: string) => Promise<void>;
}) {
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(null);
    try { await resolve(note); } catch (reason) { setError(reason instanceof Error ? reason.message : "The escalation could not be resolved."); }
  }
  return <form className="escalation-row" onSubmit={submit}><div><strong>{run.person_name}</strong><span>{run.crop_name} · due {dateTime(step.due_at)}</span></div><label><span className="sr-only">Resolution note</span><input value={note} onChange={(event) => setNote(event.target.value)} maxLength={500} placeholder="How was this resolved?" required /></label><button type="submit" className="quiet-button" disabled={busy}>{busy ? "Saving…" : "Resolve"}</button>{error ? <p className="form-error" role="alert">{error}</p> : null}</form>;
}

function communicationGapLabel(gap: string) {
  const labels: Record<string, string> = {
    organization_api_not_configured: "LoopMessage organization API is not configured.",
    webhook_authorization_not_configured: "Neither direct webhook authorization nor the Hermes forwarding secret is configured.",
    receipt_key_not_configured: "The private receipt encryption key is not configured.",
    context_token_key_not_configured: "The reply-correlation key is not configured.",
    dedicated_sender_not_configured: "The dedicated WhatsApp sender is not configured.",
    whatsapp_channel_not_enabled: "The WhatsApp channel is not enabled.",
    whatsapp_sandbox_proof_not_verified: "The exact WhatsApp sandbox proof is not verified.",
    whatsapp_sandbox_proof_reference_not_recorded: "The reviewed sandbox proof reference is not recorded.",
    private_worker_not_attested: "The private communications worker is not attested.",
    whatsapp_template_send_not_implemented: "The exact LoopMessage proactive-template request contract is not implemented yet.",
  };
  return labels[gap] || roleName(gap);
}

function FarmerCommunicationView({ canRead }: { canRead: boolean }) {
  const [cohort, setCohort] = useState<FarmerCommunicationCohort["key"]>("all_reported_farmers");
  const [board, setBoard] = useState<FarmerCommunicationBoard | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const [exampleIndex, setExampleIndex] = useState(0);

  const load = useCallback(async (nextCohort: FarmerCommunicationCohort["key"], nextOffset = 0) => {
    if (!canRead) return;
    setLoading(true); setError(null);
    try {
      const { value } = await readJson<FarmerCommunicationBoard>(`/api/v1/trackwick/farmer-communication?cohort=${nextCohort}&offset=${nextOffset}&limit=40`);
      setBoard((current) => nextOffset > 0 && current?.selected_cohort === nextCohort
        ? { ...value, records: [...current.records, ...value.records] }
        : value);
      setOffset(nextOffset);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The campaign audience could not be read.");
    } finally { setLoading(false); }
  }, [canRead]);

  useEffect(() => { void load(cohort); }, [cohort, load]);
  useEffect(() => {
    const rotation = window.setInterval(() => setExampleIndex((current) => (current + 1) % 3), 6_000);
    return () => window.clearInterval(rotation);
  }, []);

  const choose = (next: FarmerCommunicationCohort["key"]) => {
    setCohort(next); setOffset(0); setBoard(null);
  };
  const currentCohort = board?.cohorts.find((item) => item.key === cohort);
  const sourceUnavailable = board?.source.state === "unavailable" || board?.source.state === "not_ready";
  const fallbackCohorts: FarmerCommunicationCohort[] = [
    { key: "all_reported_farmers", label: "All reported farmers", detail: "Every valid farmer in this source snapshot.", count: 0 },
    { key: "disease_reported", label: "Disease reported", detail: "At least one reported disease finding.", count: 0 },
    { key: "missing_transplant_date", label: "Missing transplant date", detail: "No transplant date is recorded.", count: 0 },
    { key: "no_reported_visit", label: "No reported visit", detail: "No reported field visit is linked.", count: 0 },
    { key: "first_spray", label: "First spray timing", detail: "40–50 days after transplanting.", minimum_days: 40, maximum_days: 50, count: 0 },
    { key: "second_spray", label: "Second spray timing", detail: "55–60 days after transplanting.", minimum_days: 55, maximum_days: 60, count: 0 },
    { key: "second_spray_vayego", label: "Second spray · Vayego reported", detail: "Applied Vayego recorded after transplanting.", minimum_days: 55, maximum_days: 60, count: 0 },
  ];
  const audienceDescription = currentCohort?.detail || "Choose a reported farmer audience.";
  const isTimingAudience = Boolean(currentCohort?.minimum_days);
  const campaignExamples = [
    "Disease follow-up — reach farmers with a reported disease finding in the source snapshot.",
    "First-spray reminder — reach farmers 40–50 days after one recorded transplant date.",
    "Record-completion nudge — ask the field team to complete missing transplant dates before the next reminder.",
  ];

  return <section className="directory-workspace communication-workspace">
    <div className="communication-heading">
      <div><p className="eyebrow">Campaign audiences · reported source</p><div className="campaign-title"><h1>Campaigns</h1><span>Beta</span></div><p>Choose the farmers for an outbound message—everyone, or a clear field-data group. This page never exposes phone numbers.</p></div>
      {board ? <span className={`communication-source ${sourceUnavailable ? "attention" : ""}`}>{sourceUnavailable ? "Source needs attention" : `Data through ${dateTime(board.source.data_through || board.source.last_synced_at)}`}</span> : null}
    </div>
    {!canRead ? <section className="communication-empty"><strong>Manager access required</strong><p>Sign in again to build private campaign audiences.</p><Link className="primary-action" href="/login?next=/campaigns">Sign in <span aria-hidden="true">→</span></Link></section> : <>
      <CommunicationsControlPanel canRead={canRead} />
      <section className="campaign-setup" aria-label="WhatsApp campaign setup">
        <div className="campaign-setup-mark" aria-label="WhatsApp"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19.1 4.9A9.6 9.6 0 0 0 3.7 16.3L2.5 21.5l5.3-1.2a9.6 9.6 0 0 0 11.3-15.4ZM12 19.5a7.5 7.5 0 0 1-3.8-1l-.3-.2-3.1.7.7-3-.2-.3A7.5 7.5 0 1 1 12 19.5Zm4.1-5.6c-.2-.1-1.3-.6-1.5-.7s-.4-.1-.5.1-.6.7-.7.8-.2.2-.4.1a6.2 6.2 0 0 1-1.8-1.1 6.8 6.8 0 0 1-1.2-1.5c-.1-.2 0-.3.1-.4l.3-.3.2-.4a.4.4 0 0 0 0-.4l-.7-1.6c-.2-.4-.4-.3-.5-.3h-.5c-.2 0-.4.1-.6.3s-.8.8-.8 1.9.8 2.1.9 2.3a8.5 8.5 0 0 0 3.2 3 11 11 0 0 0 1.1.4c.5.2 1 .2 1.3.1.4 0 1.3-.5 1.5-1s.2-.9.1-1-.2-.1-.4-.2Z" /></svg></div>
        <div><p className="eyebrow">WhatsApp · setup</p><h2>Outbound campaigns are being prepared</h2><p>Audience building is live. Sending stays off until the approved WhatsApp sender, template, and consent records are connected.</p></div>
        <div className="campaign-example" aria-live="polite"><span>Example {exampleIndex + 1} of 3</span><p>{campaignExamples[exampleIndex]}</p></div>
      </section>
      <div className="communication-summary" aria-label="Campaign audience coverage">
        <div><span>Reported farmers</span><strong>{count(board?.summary.reported_farmers)}</strong></div>
        <div><span>Disease reported</span><strong>{count(board?.summary.disease_reported)}</strong></div>
        <div><span>No reported visit</span><strong>{count(board?.summary.no_reported_visit)}</strong></div>
      </div>
      <div className="communication-cohorts" role="tablist" aria-label="Campaign audiences">
        {(board?.cohorts || fallbackCohorts).map((item) => <button key={item.key} type="button" role="tab" aria-selected={cohort === item.key} className={cohort === item.key ? "active" : ""} onClick={() => choose(item.key)} disabled={loading}>
          <span>{item.label}</span><strong>{item.minimum_days ? `${item.minimum_days}–${item.maximum_days} days` : item.detail}</strong><b>{count(item.count)}</b>
        </button>)}
      </div>
      {sourceUnavailable ? <div className="communication-warning" role="status"><strong>The latest source refresh is unavailable.</strong><span>Only the last safe snapshot is shown. Do not use an empty list as proof that no farmer is due.</span></div> : null}
      <div className="communication-list-heading"><div><p className="eyebrow">Audience: reported farmers</p><h2>{currentCohort?.label || "Campaign audience"}</h2><p>{audienceDescription}{isTimingAudience ? ` Evaluated on ${board?.evaluated_on || "—"}. “Vayego reported” means an applied pesticide record after the recorded transplant date; recommendations do not count.` : ""}</p></div><button type="button" className="quiet-button" onClick={() => void load(cohort)} disabled={loading}>{loading ? "Refreshing…" : "Refresh audience"}</button></div>
      {loading && !board ? <DirectoryLoadingState label="Building campaign audience" /> : null}
      {error ? <section className="communication-empty"><strong>The campaign audience could not be read.</strong><p>{error}</p><button type="button" className="quiet-button" onClick={() => void load(cohort)}>Try again</button></section> : null}
      {board && !board.records.length ? <section className="communication-empty"><strong>No reported farmers match this audience.</strong><p>{cohort === "missing_transplant_date" ? "No farmer is missing a transplant date in this source snapshot." : cohort === "no_reported_visit" ? "Every reported farmer has a linked field visit in this source snapshot." : "Try another audience or refresh after the next source update."}</p></section> : null}
      {board?.records.length ? <div className="communication-records" role="list">{board.records.map((record) => <article key={record.id} role="listitem">
        <div className="communication-person"><span>{record.name.slice(0, 1).toUpperCase()}</span><div><h3>{record.name}</h3><p>{record.place || (record.place_status === "multiple_reported_places" ? "Multiple reported places" : "Place not reported")}</p></div></div>
        <dl>{isTimingAudience ? <><div><dt>Transplanted</dt><dd>{record.transplanted_on || "—"}</dd></div><div><dt>Days since</dt><dd>{record.days_since_transplant ?? "—"}</dd></div></> : <><div><dt>Last field record</dt><dd>{dateTime(record.latest_field_record_at)}</dd></div><div><dt>Audience reason</dt><dd>{record.exclusion || (record.reported_disease ? `Disease reported ${record.latest_disease_reported_on || ""}` : "Reported record")}</dd></div></>}<div><dt>Open tasks</dt><dd>{count(record.open_work)}</dd></div></dl>
        <div className="communication-tags">{record.reported_vayego_applied ? <span className="reported">Vayego reported</span> : null}{record.reported_disease ? <span className="attention">Disease reported</span> : null}{record.reported_issue_since_transplant && !record.reported_disease ? <span className="attention">Issue reported</span> : null}</div>
      </article>)}</div> : null}
      {board?.page.has_more ? <button type="button" className="quiet-button directory-more" onClick={() => void load(cohort, offset + 40)} disabled={loading}>{loading ? "Loading…" : `Show 40 more (${count(board.page.total - board.records.length)} remaining)`}</button> : null}
      {board ? <p className="communication-disclaimer">{board.delivery.detail}</p> : null}
    </>}
  </section>;
}

function AgentsView({ agents }: { agents: AgentBoard | null }) {
  const enabledCount = (agents?.agents || []).filter((agent) => agent.status === "enabled").length;
  return <section className="directory-workspace agents-workspace">
    <div className="directory-toolbar people-toolbar"><div className="directory-title"><h1>Agents</h1><span>{agents ? `${count(enabledCount)} enabled · code-owned` : "Loading"}</span></div></div>
    <div className="agent-readonly-note" role="note"><strong>Configured through Codex</strong><span>Admins can inspect every rule and audience here. Creating or editing agents in the app is intentionally unavailable for now.</span></div>
    <div className="agent-list">
      {(agents?.agents || []).map((agent) => <article className="agent-row" key={agent.id}>
        <strong className="agent-count" aria-label={`${count(agent.count)} current matches`}>{count(agent.count)}</strong>
        <AgentIcon id={agent.id} />
        <div className="agent-row-main">
          <p className={`agent-state agent-state-${agent.status}`}>{agent.status}</p>
          <h3>{agent.name}</h3>
          <p>{agent.summary}</p>
          <div className="agent-meta">
            <span>{agent.trigger.label}</span>
            <span>{agent.channel === "whatsapp_direct" ? "Direct WhatsApp" : "In-app"}</span>
            <span>{agent.groups.length ? `${count(agent.groups.length)} group${agent.groups.length === 1 ? "" : "s"}` : "No groups"}</span>
            <span>{count(agent.recipient_count)} recipient{agent.recipient_count === 1 ? "" : "s"}</span>
          </div>
          {agent.groups.length ? <p className="agent-groups">Groups: {agent.groups.map((group) => group.name).join(", ")}</p> : null}
          {agent.latest_run ? <p className="agent-groups">Last run {dateTime(agent.latest_run.scheduled_for)} · {agent.latest_run.handed_off_count} handed off · {agent.latest_run.suppressed_count} suppressed</p> : <p className="agent-groups">No run recorded yet.</p>}
          {agent.blocker ? <p className="agent-blocker">{agent.blocker}</p> : null}
        </div>
        <Link href={agent.id === "disease-watch" ? "/farms?state=reported" : agent.id === "weekly-farm-reflection" ? "/campaigns" : "/farmers"} className="text-link">Inspect <span aria-hidden="true">→</span></Link>
      </article>)}
      {!agents ? <DirectoryLoadingState label="Opening agents" /> : null}
    </div>
  </section>;
}

/** A deliberately separate owner queue: canonical work is not source task status. */
function OperatingWorkView({ portfolio, board, rhythm, coverage }: {
  portfolio: Portfolio | null;
  board: TrackwickBoard | null;
  rhythm: PoRhythm | null;
  coverage: FarmerCoverage | null;
}) {
  const work = portfolio?.work;
  const canonicalActions = (portfolio?.risk_action_ledger.items || []).filter((item) => [
    "work_item", "field_information_request", "crop_stage_checkpoint", "field_signal", "exception_record",
  ].includes(item.entity.type));
  const sourceQueue = rhythm?.queue;
  const sourceAged = sourceQueue ? sourceQueue.aging.eight_to_thirty_days + sourceQueue.aging.over_thirty_days : 0;
  const coverageGaps = (coverage?.items || []).filter((item) => item.coverage_state !== "recently_visited");
  return <section className="directory-workspace insights-workspace operating-workspace">
    <header className="insights-heading"><div><p className="eyebrow">Owner queue</p><h1>Accountable work</h1><p>Only canonical work belongs here: every item has a reviewed scope, owner, due date, and audited transition. Source task status stays separate.</p></div></header>
    <section className="owner-control" aria-label="Accountable work summary"><div><p className="eyebrow">Lifecycle</p><h3>Plan → work → submit → accept.</h3><p>{work?.lifecycle.detail || "Canonical work is loading."}</p></div><dl><div><dt>Open</dt><dd>{work ? count(work.open.total_count) : "—"}</dd><span>Planned, active, blocked, submitted, or rework</span></div><div><dt>Overdue</dt><dd>{work ? count(work.overdue.total_count) : "—"}</dd><span>Past its committed due date</span></div><div><dt>Blocked</dt><dd>{work ? count(work.blocked.total_count) : "—"}</dd><span>Needs a decision to restart or cancel</span></div><div><dt>Awaiting acceptance</dt><dd>{work ? count(work.awaiting_review.total_count) : "—"}</dd><span>Submitted work is not finished yet</span></div></dl></section>
    <section className="insight-layout">
      <article className="insight-panel"><div className="insight-panel-heading"><div><p className="eyebrow">Next decisions</p><h3>Canonical action ledger</h3></div><span className="count-badge">{count(canonicalActions.length)}</span></div><ActionRows items={canonicalActions} empty="No canonical operating work needs a decision right now." /><p className="insight-method">A source observation, message, or provider status never completes this queue by itself.</p></article>
      <article className="insight-panel insight-queue-truth"><div className="insight-panel-heading"><div><p className="eyebrow">Source reference</p><h3>TrackWick task state</h3></div><Link href="/farms?activity=open_tasks" className="text-link">Inspect source <span aria-hidden="true">→</span></Link></div>{sourceQueue ? <><dl className="queue-aging"><div><dt>Marked open</dt><dd>{count(sourceQueue.open_count)}</dd></div><div><dt>Open 8+ days</dt><dd>{count(sourceAged)}</dd></div><div><dt>Follow-up date</dt><dd>{count(sourceQueue.follow_up_dated_count)}</dd></div></dl><p className="queue-callout">This is reported provider status—not proof of an owner, due commitment, or operational capacity demand.</p></> : <p className="insight-empty">Source task state appears after the field source is available.</p>}<p className="insight-method">Keep source task reporting useful for investigation, but do not use it as the accountable work queue.</p></article>
    </section>
    {coverage?.source === "available" ? <section className="insight-panel"><div className="insight-panel-heading"><div><p className="eyebrow">Coverage action</p><h3>Linked farmers outside the 14-day visit window</h3></div><span className="count-badge">{count(coverageGaps.length)} of {count(coverage.summary.linked_farmer_count)} linked</span></div>{coverageGaps.length ? <ol className="action-list">{coverageGaps.slice(0, 12).map((farmer) => <li key={farmer.id}><span className={`severity ${farmer.coverage_state === "never_visited" ? "high" : "medium"}`}>{farmer.coverage_state === "never_visited" ? "never" : "overdue"}</span><div><h3>{farmer.name}</h3><p>{farmer.last_valid_visit_at ? `Last valid visit ${dateTime(farmer.last_valid_visit_at)}` : "No valid visit is linked in the published source."}</p></div><Link href={reportedProfileHref("farmer", farmer.id)} className="text-link">Open <span aria-hidden="true">→</span></Link></li>)}</ol> : <p className="insight-empty">Every exactly linked eligible farmer has a valid visit in the current window.</p>}<p className="insight-method">{count(coverage.summary.unmatched_eligible_count)} eligible source code{coverage.summary.unmatched_eligible_count === 1 ? " remains" : "s remain"} aggregate-only until an exact private source link exists.</p></section> : null}
    {board?.inbox.length ? <section className="insight-panel"><div className="insight-panel-heading"><div><p className="eyebrow">Source examples</p><h3>Reported tasks marked open</h3></div><span className="count-badge">{count(board.inbox.length)}</span></div><SourceWorkRows items={board.inbox.slice(0, 12)} /><p className="insight-method">These are safe source references only. Promote work deliberately when a reviewed scope, owner, and commitment exist.</p></section> : null}
  </section>;
}

function AgentIcon({ id }: { id: string }) {
  if (id === "disease-watch") return <span className="agent-icon disease" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M5 18C5 9 10 4 19 4c0 9-5 14-14 14Z" /><path d="M7 16c3-3 6-5 10-7" /><circle cx="14.7" cy="8.6" r="1" /><circle cx="11.4" cy="12" r="1" /></svg></span>;
  if (id === "farmer-no-update-7d") return <span className="agent-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="7" /><path d="M12 8v4l2.8 1.8M6 5v3H3" /></svg></span>;
  return <span className="agent-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M6 19V8l6-4 6 4v11" /><path d="M9 19v-5h6v5M4 19h16" /></svg></span>;
}

function NotificationDropdown({ items, close }: { items: OperatingAgent[]; close: () => void }) {
  return <section id="notification-panel" className="notification-dropdown" aria-label="Notifications">
    <div className="menu-heading"><strong>Notifications</strong><span>{items.length ? `${items.length} active` : "All clear"}</span></div>
    {items.length ? <div className="notification-list">{items.map((item) => <Link href="/actions" key={item.id} onClick={close}>
      <AgentIcon id={item.id} />
      <span><strong>{item.name}</strong><small>{item.summary}</small></span>
      <b>{count(item.count)}</b>
    </Link>)}</div> : <p className="notification-empty">Nothing needs attention right now.</p>}
    <Link className="notification-footer" href="/actions" onClick={close}>Open agents <span aria-hidden="true">→</span></Link>
  </section>;
}

function TrackwickSourceCoverage({ counts: source }: { counts: TrackwickBoard["counts"] }) {
  return <section className="reported-source-coverage">
    <div className="surface-heading"><div><p className="eyebrow">Field activity</p><h2>What we know</h2></div></div>
    <dl className="profile-facts">
      <div><dt>Visits</dt><dd>{count(source.reported_visits)}</dd></div>
      <div><dt>Disease / pest</dt><dd>{count(source.reported_signals)}</dd></div>
      <div><dt>Crop-input events</dt><dd>{count(source.reported_input_events)}</dd></div>
      <div><dt>Locations</dt><dd>{count(source.geotagged_evidence)}</dd></div>
      <div><dt>Photos</dt><dd>{count(source.crop_photo_references)}</dd></div>
    </dl>
  </section>;
}

function SourceWorkRows({ items }: { items: TrackwickWork[] }) {
  const [visibleCount, setVisibleCount] = useState(100);
  const visible = items.slice(0, visibleCount);
  return <><ol className="action-list source-work-card-grid">{visible.map((item) => <li key={item.id}><span className="severity medium">open</span><div><h3>{item.label}</h3><p>{[item.farmer_name, item.follow_up_at ? `due ${dateTime(item.follow_up_at)}` : null].filter(Boolean).join(" · ")}</p></div></li>)}</ol>{visible.length < items.length ? <button type="button" className="quiet-button directory-more" onClick={() => setVisibleCount((current) => current + 100)}>Show 100 more ({count(items.length - visible.length)} remaining)</button> : null}</>;
}

function ReportedFieldWorkers({ workers, canOpenProfiles, openProfile }: {
  workers: TrackwickFieldWorker[];
  canOpenProfiles: boolean;
  openProfile: (id: string, kind: "field_worker", recordState: "reported", openerId: string) => Promise<void>;
}) {
  const [visibleCount, setVisibleCount] = useState(40);
  const [query, setQuery] = useState("");
  const [order, setOrder] = useState<"tasks" | "assigned" | "activity">("tasks");
  const [activity, setActivity] = useState<FarmActivityFilter[]>(["all"]);
  const matched = workers.filter((worker) => worker.name.toLowerCase().includes(query.trim().toLowerCase())
    && matchesActivityFilters(worker.latest_activity_at, worker.open_work, activity, worker.operating));
  const ordered = [...matched].sort((left, right) => order === "assigned"
    ? right.reported_farmer_reach - left.reported_farmer_reach || right.open_work - left.open_work || left.name.localeCompare(right.name)
    : order === "activity"
      ? new Date(right.latest_activity_at || 0).valueOf() - new Date(left.latest_activity_at || 0).valueOf() || left.name.localeCompare(right.name)
      : right.open_work - left.open_work || right.reported_farmer_reach - left.reported_farmer_reach || left.name.localeCompare(right.name));
  const visible = ordered.slice(0, visibleCount);
  return <section className="reported-field-workers">
    <div className="surface-heading"><div><p className="eyebrow">Field team</p><h2>Field workers</h2></div><span className="count-badge">{count(workers.length)}</span></div>
    <div className="directory-secondary-toolbar directory-secondary-toolbar-filters"><MultiFilter label="Activity" values={activity} options={[["all", "All workers"], ["disease_reported", "Disease reported"], ["open_tasks", "Open tasks"], ["updated_week", "Field activity L7D"], ["updated_month", "Field activity L30D"], ["no_recent_update", "No recent update"]]} onChange={(next) => { setActivity(next); setVisibleCount(40); }} /><SortMenu value={order} options={[["tasks", "Open tasks"], ["assigned", "Farmers assigned"], ["activity", "Latest activity"]]} onChange={(next) => { setOrder(next); setVisibleCount(40); }} /><label className="directory-find"><span className="sr-only">Find field workers</span><input type="search" value={query} onChange={(event) => { setQuery(event.target.value); setVisibleCount(40); }} placeholder="Find field worker" /></label></div>
    <div className="people-list source-card-grid">{visible.map((worker) => <button id={`profile-reported-field-worker-${worker.id}`} type="button" className="person-row compact-entity-card" key={worker.id} onClick={(event) => void openProfile(worker.id, "field_worker", "reported", event.currentTarget.id)}><span className="person-initial">{worker.name.slice(0, 1).toUpperCase()}</span><div className="person-summary"><p className="entity-card-type">Field worker</p><h3>{worker.name}</h3><div className="entity-card-metrics"><span><strong>{count(worker.reported_farmer_reach)}</strong> Farmers Assigned</span><span className={worker.open_work ? "attention" : undefined}><strong>{count(worker.open_work)}</strong> Open Tasks</span><span><strong>{count(worker.completed_work)}</strong> Completed</span></div><OperatingTags snapshot={worker.operating} limit={2} /><p className="entity-card-updated">{updatedAgo(worker.latest_activity_at)}</p></div></button>)}</div>{visible.length < ordered.length ? <button type="button" className="quiet-button directory-more" onClick={() => setVisibleCount((current) => current + 40)}>Show 40 more ({count(ordered.length - visible.length)} remaining)</button> : null}
  </section>;
}

function ReportedSignalQueue({ signals, total }: { signals: TrackwickSignal[]; total: number }) {
  const [kind, setKind] = useState<"all" | TrackwickSignal["finding_kind"]>("all");
  const [severity, setSeverity] = useState<"all" | TrackwickSignal["declared_severity"]>("all");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [visibleCount, setVisibleCount] = useState(100);
  const filtered = signals.filter((signal) => {
    const observedOn = signal.observed_at.slice(0, 10);
    return (kind === "all" || signal.finding_kind === kind)
      && (severity === "all" || signal.declared_severity === severity)
      && (!from || observedOn >= from)
      && (!to || observedOn <= to);
  });
  const visible = filtered.slice(0, visibleCount);
  return <section className="reported-signal-queue">
    <div className="surface-heading"><div><p className="eyebrow">Field watch</p><h2>Disease &amp; pest</h2></div><span className="count-badge">{count(filtered.length)} of {count(total)}</span></div>
    <div className="signal-filters" aria-label="Filter field issues">
      <label>Type<select value={kind} onChange={(event) => setKind(event.target.value as typeof kind)}><option value="all">All reports</option><option value="disease">Disease</option><option value="pest">Pest</option></select></label>
      <label>Severity<select value={severity} onChange={(event) => setSeverity(event.target.value as typeof severity)}><option value="all">All severities</option><option value="critical">Critical</option><option value="high">High</option><option value="moderate">Moderate</option><option value="low">Low</option><option value="unknown">Not declared</option></select></label>
      <label>From<input type="date" value={from} onChange={(event) => setFrom(event.target.value)} /></label>
      <label>To<input type="date" value={to} onChange={(event) => setTo(event.target.value)} /></label>
    </div>
    {filtered.length ? <><ol className="action-list reported-signal-list">{visible.map((signal) => <li key={signal.id}><span className={`severity ${signal.declared_severity}`}>{signal.declared_severity}</span><div><h3>{signal.finding_kind === "disease" ? "Disease" : "Pest"}</h3><p>{[signal.farmer_name, dateTime(signal.observed_at)].filter(Boolean).join(" · ")}</p></div></li>)}</ol>{visible.length < filtered.length ? <button type="button" className="quiet-button" onClick={() => setVisibleCount((current) => current + 100)}>Show 100 more ({count(filtered.length - visible.length)} remaining)</button> : null}</> : <p className="empty-copy">No issues match these filters.</p>}
  </section>;
}

function ActionRows({ items, empty }: { items: LedgerItem[]; empty: string }) {
  if (!items.length) return <p className="empty-copy">{empty}</p>;
  return <ol className="action-list">{items.map((item) => <li key={`${item.entity.type}-${item.entity.id}`}><span className={`severity ${item.severity}`}>{item.severity}</span><div><h3>{item.title}</h3><p>{actionLine(item)}</p></div><Link className="text-link" href={item.allocation_id ? `/farms?field=${encodeURIComponent(item.allocation_id)}` : "/actions"}>Open <span aria-hidden="true">→</span></Link></li>)}</ol>;
}

function SettingsView({ state, managerBusy, logout }: {
  state: State; managerBusy: boolean; logout: () => Promise<void>;
}) {
  const session = state.session;
  return <section className="directory-workspace settings-workspace">
    <div className="directory-toolbar people-toolbar"><div className="directory-title"><h1>Settings</h1></div></div>
    <section className="settings-account-card">
      <div><p className="eyebrow">Account</p><h2>Fortune Farms</h2><p>Private workspace</p></div>
      <div className="settings-account-actions"><span className="settings-session-status">Signed in</span><button className="quiet-button settings-logout" type="button" disabled={managerBusy} onClick={() => void logout()}>{managerBusy ? "Logging out…" : "Log out"}</button></div>
    </section>
    {session?.authenticated ? <div className="settings-options"><PasswordChanger /><AccountManager /><WhatsAppAdmins /><ContactProfiles /><AutoReplyRules /></div> : null}
  </section>;
}

type AutoReplyRule = {
  id: string;
  match_type: "any" | "exact" | "contains" | "starts_with";
  pattern: string | null;
  reply_text: string;
  is_enabled: boolean;
  position: number;
};

const AUTO_REPLY_MATCH_LABELS: Record<AutoReplyRule["match_type"], string> = {
  any: "Any message (catch-all)",
  exact: "Exactly matches",
  contains: "Contains",
  starts_with: "Starts with",
};

function AutoReplyRules() {
  const [rules, setRules] = useState<AutoReplyRule[] | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [matchType, setMatchType] = useState<AutoReplyRule["match_type"]>("contains");
  const [pattern, setPattern] = useState("");
  const [replyText, setReplyText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const response = await fetch("/api/v1/communications/auto-reply/rules", { credentials: "same-origin", cache: "no-store" });
      if (!response.ok) throw new Error("unavailable");
      const payload = await response.json() as { rules: AutoReplyRule[] };
      setRules(payload.rules); setUnavailable(false);
    } catch {
      setUnavailable(true);
    }
  }

  useEffect(() => { void load(); }, []);

  async function addRule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError(null);
    try {
      const body = { match_type: matchType, reply_text: replyText, pattern: matchType === "any" ? null : pattern };
      const response = await fetch("/api/v1/communications/auto-reply/rules", {
        method: "POST", credentials: "same-origin", headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
      });
      const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
      if (!response.ok) throw new Error(payload?.detail || "The rule could not be saved.");
      setPattern(""); setReplyText("");
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The rule could not be saved.");
    } finally { setBusy(false); }
  }

  async function toggleRule(rule: AutoReplyRule) {
    await fetch("/api/v1/communications/auto-reply/rules/" + rule.id, {
      method: "PATCH", credentials: "same-origin", headers: { "content-type": "application/json" },
      body: JSON.stringify({ is_enabled: !rule.is_enabled }),
    }).catch(() => undefined);
    await load();
  }

  async function removeRule(rule: AutoReplyRule) {
    await fetch("/api/v1/communications/auto-reply/rules/" + rule.id, { method: "DELETE", credentials: "same-origin" }).catch(() => undefined);
    await load();
  }

  return <details className="password-changer auto-reply-rules" open>
    <summary>WhatsApp auto-reply · rules</summary>
    <p className="profile-context">When someone messages Fortune, the first enabled rule that matches their text sends one automatic reply. Rules are checked top to bottom; keep a catch-all “Any message” rule last.</p>
    {rules ? (rules.length ? <ul className="entity-link-list auto-reply-rule-list">{rules.map((rule) => <li key={rule.id}><div className="context-link auto-reply-rule-row"><div><strong>{AUTO_REPLY_MATCH_LABELS[rule.match_type]}{rule.pattern ? `: “${rule.pattern}”` : ""}</strong><span>{rule.reply_text}</span></div><div className="auto-reply-rule-actions"><button type="button" className="quiet-button" aria-pressed={rule.is_enabled} onClick={() => void toggleRule(rule)}>{rule.is_enabled ? "Enabled" : "Disabled"}</button><button type="button" className="quiet-button auto-reply-delete" onClick={() => void removeRule(rule)}>Delete</button></div></div></li>)}</ul> : <p className="empty-copy">No auto-reply rules yet. Add one below.</p>) : unavailable ? <p className="empty-copy">Auto-reply rules are unavailable.</p> : <p className="empty-copy">Loading rules…</p>}
    <form className="account-form auto-reply-form" onSubmit={addRule}>
      <label htmlFor="auto-reply-match">When a message…<select id="auto-reply-match" value={matchType} onChange={(event) => setMatchType(event.target.value as AutoReplyRule["match_type"])}>{(Object.keys(AUTO_REPLY_MATCH_LABELS) as AutoReplyRule["match_type"][]).map((key) => <option key={key} value={key}>{AUTO_REPLY_MATCH_LABELS[key]}</option>)}</select></label>
      {matchType !== "any" ? <label htmlFor="auto-reply-pattern">Text<input id="auto-reply-pattern" type="text" value={pattern} onChange={(event) => setPattern(event.target.value)} maxLength={200} required placeholder="e.g. price" /></label> : null}
      <label htmlFor="auto-reply-text">Reply with<textarea id="auto-reply-text" value={replyText} onChange={(event) => setReplyText(event.target.value)} maxLength={1000} required placeholder="Thanks — Fortune received your message." /></label>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <button type="submit" className="primary-action" disabled={busy}>{busy ? "Saving…" : "Add rule"}</button>
    </form>
  </details>;
}

type ContactProfile = {
  id: string;
  phone: string;
  display_name: string | null;
  core_info: string | null;
  custom_prompt: string | null;
};

function ContactProfiles() {
  const [profiles, setProfiles] = useState<ContactProfile[] | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [phone, setPhone] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [coreInfo, setCoreInfo] = useState("");
  const [customPrompt, setCustomPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const response = await fetch("/api/v1/communications/contact-profiles", { credentials: "same-origin", cache: "no-store" });
      if (!response.ok) throw new Error("unavailable");
      const payload = await response.json() as { profiles: ContactProfile[] };
      setProfiles(payload.profiles); setUnavailable(false);
    } catch {
      setUnavailable(true);
    }
  }

  useEffect(() => { void load(); }, []);

  function edit(profile: ContactProfile) {
    setPhone(profile.phone); setDisplayName(profile.display_name ?? "");
    setCoreInfo(profile.core_info ?? ""); setCustomPrompt(profile.custom_prompt ?? "");
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setError(null);
    try {
      const response = await fetch("/api/v1/communications/contact-profiles", {
        method: "PUT", credentials: "same-origin", headers: { "content-type": "application/json" },
        body: JSON.stringify({ phone, display_name: displayName, core_info: coreInfo, custom_prompt: customPrompt }),
      });
      const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
      if (!response.ok) throw new Error(payload?.detail || "The profile could not be saved.");
      setPhone(""); setDisplayName(""); setCoreInfo(""); setCustomPrompt("");
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The profile could not be saved.");
    } finally { setBusy(false); }
  }

  async function remove(profile: ContactProfile) {
    await fetch("/api/v1/communications/contact-profiles/" + profile.id, { method: "DELETE", credentials: "same-origin" }).catch(() => undefined);
    await load();
  }

  return <details className="password-changer auto-reply-rules" open>
    <summary>Who Fortune knows · contact profiles</summary>
    <p className="profile-context">Tell the assistant who a number belongs to. It uses the name and core info to reply personally, and applies any custom instructions only for that contact.</p>
    {profiles ? (profiles.length ? <ul className="entity-link-list auto-reply-rule-list">{profiles.map((profile) => <li key={profile.id}><div className="context-link auto-reply-rule-row"><div><strong>{profile.display_name || profile.phone}{profile.display_name ? ` · ${profile.phone}` : ""}</strong>{profile.core_info ? <span>{profile.core_info}</span> : null}{profile.custom_prompt ? <span>↳ {profile.custom_prompt}</span> : null}</div><div className="auto-reply-rule-actions"><button type="button" className="quiet-button" onClick={() => edit(profile)}>Edit</button><button type="button" className="quiet-button auto-reply-delete" onClick={() => void remove(profile)}>Delete</button></div></div></li>)}</ul> : <p className="empty-copy">No contact profiles yet. Add one below.</p>) : unavailable ? <p className="empty-copy">Contact profiles are unavailable.</p> : <p className="empty-copy">Loading profiles…</p>}
    <form className="account-form auto-reply-form" onSubmit={save}>
      <label htmlFor="contact-phone">Phone (E.164)<input id="contact-phone" type="tel" value={phone} onChange={(event) => setPhone(event.target.value)} required placeholder="+16092975251" /></label>
      <label htmlFor="contact-name">Name<input id="contact-name" type="text" value={displayName} onChange={(event) => setDisplayName(event.target.value)} placeholder="Daksh Bhatia" /></label>
      <label htmlFor="contact-core">Core info the assistant should know<textarea id="contact-core" value={coreInfo} onChange={(event) => setCoreInfo(event.target.value)} maxLength={4000} placeholder="Operations lead. Handles procurement in Western UP. Prefers Hindi." /></label>
      <label htmlFor="contact-prompt">Custom instructions for this contact (optional)<textarea id="contact-prompt" value={customPrompt} onChange={(event) => setCustomPrompt(event.target.value)} maxLength={4000} placeholder="Always greet by first name and share the internal procurement dashboard link." /></label>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <button type="submit" className="primary-action" disabled={busy}>{busy ? "Saving…" : "Save profile"}</button>
    </form>
  </details>;
}

function WhatsAppAdmins() {
  const [roster, setRoster] = useState<WhatsAppAdminRoster | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => {
    let active = true;
    fetch("/api/v1/communications/admins", { credentials: "same-origin" })
      .then(async (response) => {
        if (!response.ok) throw new Error("roster unavailable");
        return await response.json() as WhatsAppAdminRoster;
      })
      .then((value) => { if (active) setRoster(value); })
      .catch(() => { if (active) setUnavailable(true); });
    return () => { active = false; };
  }, []);
  return <details className="password-changer whatsapp-admin-roster" open>
    <summary>WhatsApp updates · pilot admins</summary>
    {roster ? <><p className="profile-context">{count(roster.approved_count)} of {count(roster.capacity)} pilot positions approved{roster.over_capacity ? " · roster exceeds pilot capacity" : ""}.</p><ul className="entity-link-list">{roster.admins.map((admin) => <li key={admin.id}><div className="context-link whatsapp-admin-row"><strong>{admin.name}</strong><span>{roleName(admin.role)} · {admin.approval_status} · {roleName(admin.login_status)}{admin.phone_last4 ? ` · ••••${admin.phone_last4}` : ""}</span></div></li>)}</ul>{roster.approved_count < roster.capacity ? <p className="context-limitation">One position remains empty until a named person and confirmed phone are supplied.</p> : null}</> : unavailable ? <p className="empty-copy">The WhatsApp admin roster is unavailable.</p> : <p className="empty-copy">Loading approved admins…</p>}
  </details>;
}

function PasswordChanger() {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submitPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true); setStatus(null);
    try {
      const response = await fetch("/api/v1/identity/password", {
        method: "POST", credentials: "same-origin", headers: { "content-type": "application/json" },
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
      if (!response.ok) throw new Error(payload?.detail || "Password could not be changed.");
      setCurrentPassword(""); setNewPassword(""); setStatus("Password changed.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Password could not be changed.");
    } finally { setBusy(false); }
  }

  return <details className="password-changer">
    <summary>Change my password</summary>
    <form className="account-form" onSubmit={submitPassword}>
      <label htmlFor="current-password">Current password<input id="current-password" type="password" autoComplete="current-password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} required /></label>
      <label htmlFor="new-password">New password<input id="new-password" type="password" autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} minLength={12} required /></label>
      <button className="primary-action" disabled={busy}>{busy ? "Changing…" : "Change password"} <span aria-hidden="true">→</span></button>
    </form>
    {status ? <p className="form-error" role="status">{status}</p> : null}
  </details>;
}

function AccountManager() {
  const [accounts, setAccounts] = useState<PasswordIdentitySummary[] | null>(null);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [loginId, setLoginId] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<PasswordIdentitySummary["access_role"]>("field_worker");
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadAccounts = useCallback(async () => {
    const response = await fetch("/api/v1/identities", { credentials: "same-origin", cache: "no-store" });
    if (!response.ok) throw new Error("Accounts could not be read.");
    const payload = (await response.json()) as { items: PasswordIdentitySummary[] };
    setAccounts(payload.items);
  }, []);

  useEffect(() => {
    if (!open || accounts) return;
    void loadAccounts().catch((error: unknown) => setStatus(error instanceof Error ? error.message : "Accounts could not be read."));
  }, [accounts, loadAccounts, open]);

  async function submitAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setStatus(null);
    try {
      const response = await fetch("/api/v1/identities", {
        method: "POST", credentials: "same-origin", headers: { "content-type": "application/json" },
        body: JSON.stringify({
          access_role: role, login_id: loginId, temporary_password: password, person_name: name,
          operational_role: role === "farmer" ? "grower" : role === "field_worker" ? "field_operator" : "operations_lead",
        }),
      });
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as { detail?: string } | null;
        throw new Error(payload?.detail || "That account could not be created.");
      }
      setName(""); setLoginId(""); setPassword("");
      setStatus("Account created. Share the temporary password directly; it will not be shown again.");
      await loadAccounts();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "That account could not be created.");
    } finally {
      setBusy(false);
    }
  }

  return <details className="account-manager" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>Manage named sign-ins</summary>
    {open ? <><p className="surface-copy">Create access only for people you have confirmed.</p>
      <form className="account-form" onSubmit={submitAccount}>
        <label htmlFor="account-name">Name<input id="account-name" value={name} onChange={(event) => setName(event.target.value)} required /></label>
        <label htmlFor="account-id">Login ID<input id="account-id" value={loginId} onChange={(event) => setLoginId(event.target.value)} placeholder="e.g. ravi.grower" autoCapitalize="none" required /></label>
        <label htmlFor="account-role">Access<select id="account-role" value={role} onChange={(event) => setRole(event.target.value as PasswordIdentitySummary["access_role"])}><option value="field_worker">Field worker</option><option value="farmer">Farmer</option><option value="admin">Admin</option><option value="owner">Owner</option></select></label>
        <label htmlFor="account-password">Temporary password<input id="account-password" type="password" autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} minLength={12} required /></label>
        <button className="primary-action" disabled={busy}>{busy ? "Creating…" : "Create sign-in"} <span aria-hidden="true">→</span></button>
      </form>
      {status ? <p className="form-error" role="status">{status}</p> : null}
      {accounts ? <ul className="account-list">{accounts.map((account) => <li key={account.id}><span>{account.person_name}</span><span>{account.login_id}</span><span>{account.access_role.replaceAll("_", " ")}</span></li>)}</ul> : <p className="empty-copy">Reading named accounts…</p>}</> : null}
  </details>;
}

function EmptyState({ title, detail, focusId, action }: { title: string; detail: string; focusId?: string; action?: { href: string; label: string } }) {
  return <section id={focusId} tabIndex={focusId ? -1 : undefined} className="empty-state"><strong>{title}</strong><p>{detail}</p>{action ? <Link className="text-link" href={action.href}>{action.label} <span aria-hidden="true">→</span></Link> : null}</section>;
}

function DirectoryLoadingState({ label }: { label: string }) {
  return <section className="directory-loading" role="status" aria-live="polite" aria-label={label}>
    <p><span className="directory-loading-dot" aria-hidden="true" />{label}</p>
    <div className="directory-skeleton-grid" aria-hidden="true">
      {Array.from({ length: 8 }, (_, index) => <i className="directory-skeleton-card" key={index} />)}
    </div>
  </section>;
}

function MapLoadingState({ label }: { label: string }) {
  return <div className="map-loading" role="status" aria-live="polite" aria-label={label}>
    <div className="map-loading-content"><span className="directory-loading-dot" aria-hidden="true" /><strong>{label}</strong><p>Loading saved field activity</p></div>
  </div>;
}

function actionLine(item: LedgerItem) {
  const when = item.due_at || item.observed_at;
  const timing = when ? ` · ${dateTime(when)} IST` : "";
  return `${item.status.replaceAll("_", " ")}${item.proof_required ? " · proof required" : ""}${timing}`;
}

function errorStatus(error: unknown) {
  return error instanceof Error ? (error as Error & { status?: number }).status : undefined;
}

function requiresLaunchLogin(error: unknown) {
  return errorStatus(error) === 401;
}

function requiresReauthentication(error: unknown) {
  const status = errorStatus(error);
  return status === 401 || status === 403;
}

function profileReadError(error: unknown) {
  const status = errorStatus(error);
  return status === 401
    ? "Your workspace sign-in has ended. Sign in again to continue."
    : status === 403
    ? "Manager access has ended. Sign in again to open this record."
    : status === 404
    ? "This profile is no longer available. Return to the list and refresh the operating record."
    : status && status >= 500
    ? "The record service is unavailable right now. Try again shortly."
    : "This profile could not be read. Check your connection and try again.";
}
