import { config } from "@/lib/config";
import type {
  ApprovalDecisionValue,
  ApprovalRequest,
  Artifact,
  ArtifactType,
  AuditRecord,
  Blocker,
  BlockerResolution,
  Dashboard,
  ExecutionEvent,
  Objective,
  ObjectiveCreated,
  Plan,
  PlanEdit,
  PlanStarted,
  Task,
  UserPreferences,
  Uuid,
  VerificationRecord,
} from "@/lib/types";

/** Non-2xx response. `detail` is the FastAPI `detail` payload (string or object). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: unknown,
    readonly body: unknown = undefined,
  ) {
    super(detailMessage(detail, status));
    this.name = "ApiError";
  }
}

export function detailMessage(detail: unknown, status: number): string {
  if (typeof detail === "string" && detail) return detail;
  if (detail && typeof detail === "object") {
    const m = (detail as { message?: unknown }).message;
    if (typeof m === "string" && m) return m;
  }
  return `Request failed (${status}).`;
}

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null) sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export function createApiClient(baseUrl: string = config.apiBaseUrl, fetchImpl?: FetchLike) {
  const doFetch: FetchLike = fetchImpl ?? ((i, init) => fetch(i, init));

  async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const res = await doFetch(`${baseUrl}${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
    let payload: unknown = undefined;
    const text = await res.text();
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = text;
      }
    }
    if (!res.ok) {
      const detail =
        payload && typeof payload === "object" && "detail" in payload
          ? (payload as { detail: unknown }).detail
          : payload;
      throw new ApiError(res.status, detail, payload);
    }
    return payload as T;
  }

  const get = <T>(p: string) => request<T>("GET", p);
  const post = <T>(p: string, b?: unknown) => request<T>("POST", p, b ?? {});
  const put = <T>(p: string, b: unknown) => request<T>("PUT", p, b);

  return {
    // Objectives
    createObjective: (text: string) => post<ObjectiveCreated>("/objectives", { text }),
    listObjectives: () => get<Objective[]>("/objectives"),
    getObjective: (id: Uuid) => get<Objective>(`/objectives/${id}`),
    // Plans
    getPlan: (id: Uuid, version?: number) =>
      get<Plan>(`/objectives/${id}/plan${buildQuery({ version })}`),
    listPlanVersions: (id: Uuid) => get<Plan[]>(`/objectives/${id}/plan/versions`),
    editPlan: (id: Uuid, edit: PlanEdit) => put<Plan>(`/objectives/${id}/plan`, edit),
    startPlan: (id: Uuid) => post<PlanStarted>(`/objectives/${id}/plan/start`),
    // Tasks
    listTasks: (id: Uuid) => get<Task[]>(`/objectives/${id}/tasks`),
    getTask: (taskId: Uuid) => get<Task>(`/tasks/${taskId}`),
    listVerificationRecords: (taskId: Uuid) =>
      get<VerificationRecord[]>(`/tasks/${taskId}/verification-records`),
    // Audit records
    listTaskAuditRecords: (taskId: Uuid) => get<AuditRecord[]>(`/tasks/${taskId}/audit-records`),
    listObjectiveAuditRecords: (id: Uuid) =>
      get<AuditRecord[]>(`/objectives/${id}/audit-records`),
    // Blockers
    listBlockers: (id: Uuid, includeResolved = false) =>
      get<Blocker[]>(`/objectives/${id}/blockers${buildQuery({ include_resolved: includeResolved })}`),
    supplyBlockerInformation: (id: Uuid, taskId: Uuid, information: Record<string, unknown>) =>
      post<BlockerResolution>(`/objectives/${id}/tasks/${taskId}/blocker-information`, {
        information,
      }),
    // Approvals
    listApprovals: (decision?: ApprovalDecisionValue) =>
      get<ApprovalRequest[]>(`/approvals${buildQuery({ decision })}`),
    getApproval: (id: Uuid) => get<ApprovalRequest>(`/approvals/${id}`),
    decideApproval: (id: Uuid, decision: "approved" | "rejected", reason?: string | null) =>
      post<ApprovalRequest>(`/approvals/${id}/decision`, { decision, reason: reason ?? null }),
    // Artifacts
    listArtifacts: (id: Uuid, type?: ArtifactType) =>
      get<Artifact[]>(`/objectives/${id}/artifacts${buildQuery({ type })}`),
    getArtifact: (id: Uuid, version?: number) =>
      get<Artifact>(`/artifacts/${id}${buildQuery({ version })}`),
    getArtifactVerification: (id: Uuid) =>
      get<VerificationRecord>(`/artifacts/${id}/verification-record`),
    // Dashboard, preferences, Demo_Mode
    getDashboard: (objectiveId?: Uuid) =>
      get<Dashboard>(`/dashboard${buildQuery({ objective_id: objectiveId })}`),
    getPreferences: () => get<UserPreferences>("/preferences"),
    updatePreferences: (p: { time_zone: string; working_hours: [string, string] }) =>
      put<UserPreferences>("/preferences", p),
    getDemoMode: () => get<{ enabled: boolean }>("/settings/demo-mode"),
    setDemoMode: (enabled: boolean) => put<{ enabled: boolean }>("/settings/demo-mode", { enabled }),
    // Non-streaming event backfill
    listEvents: (id: Uuid, after?: Uuid) =>
      get<ExecutionEvent[]>(`/objectives/${id}/events${buildQuery({ after })}`),
  };
}

export type ApiClient = ReturnType<typeof createApiClient>;

export const api: ApiClient = createApiClient();
