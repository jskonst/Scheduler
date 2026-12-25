import type {
  AdminIdentity,
  ServiceLogPage,
  AuditLogView,
  Dashboard,
  EditorSchedule,
  EditorLesson,
  GroupDeletionResult,
  GroupView,
  GroupIdentityConflict,
  LessonView,
  LessonMutationPayload,
  Page,
  ParserSnapshot,
  SnapshotPreview,
  SnapshotScheduleComparison,
  ParseLogView,
  SourceView,
  SupportRequestView,
  UniversityOption,
  UserView,
  UserRestrictions,
  ConnectorClient,
  ConnectorCredentials,
  ConnectorRun,
  ConnectorStatus,
  IntegrationMode,
  ManagedParserCatalogItem,
  SourceQualityPolicy,
} from "../model";

export class APIError extends Error {
  status: number;
  code: string;
  requestID: string;

  constructor(status: number, message: string, code = "", requestID = "") {
    const guidance =
      status === 401
        ? "Сессия истекла. Войдите снова."
        : status === 403
          ? "Нет права на это действие."
          : status >= 500
            ? "Сервис временно недоступен. Повторите попытку."
            : message;
    super(`${guidance}${requestID ? ` · Запрос ${requestID}` : ""}`);
    this.status = status;
    this.code = code;
    this.requestID = requestID;
  }
}

let csrfToken = "";
const requestTimeoutMS = 25_000;

export function getCSRFToken(): string {
  return csrfToken;
}

export async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const method = (options.method ?? "GET").toUpperCase();
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData))
    headers.set("Content-Type", "application/json");
  if (!["GET", "HEAD", "OPTIONS"].includes(method) && csrfToken) {
    headers.set("X-CSRF-Token", csrfToken);
  }

  const controller = new AbortController();
  let timedOut = false;
  let requestID = "";
  const abortFromCaller = () => controller.abort();
  if (options.signal?.aborted) abortFromCaller();
  else
    options.signal?.addEventListener("abort", abortFromCaller, { once: true });
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, requestTimeoutMS);

  try {
    const response = await fetch(path, {
      ...options,
      headers,
      credentials: "include",
      signal: controller.signal,
    });
    requestID = response.headers.get("X-Request-ID") ?? "";
    if (response.status === 401 && !path.startsWith("/api/auth/")) {
      window.dispatchEvent(new CustomEvent("scheduler:session-expired"));
    }
    if (!response.ok) {
      let message = `Ошибка ${response.status}`;
      let code = "";
      try {
        const payload = (await response.json()) as {
          error?: string;
          code?: string;
          request_id?: string;
        };
        if (payload.error) message = payload.error;
        if (payload.code) code = payload.code;
        if (payload.request_id) requestID = payload.request_id;
      } catch {
        // Апи всё ещё может возвращать пустой ответ для ошибок уровня прокси.
      }
      throw new APIError(response.status, message, code, requestID);
    }
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  } catch (caught) {
    if (timedOut) {
      const recovery = ["GET", "HEAD", "OPTIONS"].includes(method)
        ? "Повторите загрузку."
        : "Проверьте результат перед повтором действия.";
      throw new APIError(
        408,
        `Сервер не ответил за 25 секунд. ${recovery}`,
        "request_timeout",
        requestID,
      );
    }
    throw caught;
  } finally {
    window.clearTimeout(timer);
    options.signal?.removeEventListener("abort", abortFromCaller);
  }
}

function rememberUser(user: AdminIdentity): AdminIdentity {
  csrfToken = user.csrf_token;
  return user;
}

export const api = {
  authConfig: () =>
    request<{ access_key_enabled: boolean }>("/api/auth/config"),
  async me() {
    const payload = await request<{ user: AdminIdentity }>("/api/auth/me");
    return rememberUser(payload.user);
  },

  async loginWithAccessKey(accessKey: string) {
    const payload = await request<{ user: AdminIdentity }>(
      "/api/auth/access-key",
      {
        method: "POST",
        body: JSON.stringify({ access_key: accessKey }),
      },
    );
    return rememberUser(payload.user);
  },

  async loginWithTelegram(initData: string) {
    const payload = await request<{ user: AdminIdentity }>(
      "/api/auth/telegram",
      {
        method: "POST",
        body: JSON.stringify({ init_data: initData }),
      },
    );
    return rememberUser(payload.user);
  },

  async logout() {
    await request<void>("/api/auth/logout", { method: "POST" });
    csrfToken = "";
  },

  dashboard: async () => {
    const data = await request<Dashboard>("/api/dashboard");
    return {
      ...data,
      sources: data.sources ?? [],
      recent_logs: data.recent_logs ?? [],
      trend: data.trend ?? [],
      universities: data.universities ?? [],
    };
  },
  sources: async () =>
    (await request<{ items: SourceView[] }>("/api/sources")).items,
  updateSource: (
    id: string,
    settings: { update_interval?: number; is_enabled?: boolean },
  ) =>
    request(`/api/sources/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(settings),
    }),
  deleteSource: (id: string) =>
    request(`/api/sources/${encodeURIComponent(id)}`, { method: "DELETE" }),
  restoreSource: (id: string) =>
    request(`/api/sources/${encodeURIComponent(id)}/restore`, {
      method: "POST",
    }),
  syncSource: (id: string) =>
    request(`/api/sources/${encodeURIComponent(id)}/sync`, { method: "POST" }),
  resolveGroupIdentityConflict: (
    sourceID: string,
    conflictID: string,
    resolution: "rename" | "new_group",
  ) =>
    request<GroupIdentityConflict>(
      `/api/sources/${encodeURIComponent(sourceID)}/group-identity-conflicts/${encodeURIComponent(conflictID)}/resolve`,
      {
        method: "POST",
        body: JSON.stringify({ resolution }),
      },
    ),
  rollbackSource: (id: string) =>
    request<ParserSnapshot>(`/api/sources/${encodeURIComponent(id)}/rollback`, {
      method: "POST",
    }),
  parserSnapshots: async (source = "", status = "") => {
    const query = new URLSearchParams({ limit: "100" });
    if (source) query.set("source", source);
    if (status) query.set("status", status);
    return (
      await request<{ items: ParserSnapshot[] }>(
        `/api/parser-snapshots?${query}`,
      )
    ).items;
  },
  parserSnapshotPreview: (id: string) =>
    request<SnapshotPreview>(
      `/api/parser-snapshots/${encodeURIComponent(id)}/preview`,
    ),
  parserSnapshotSchedule: (id: string, groupID: string) => {
    const query = new URLSearchParams({ group: groupID });
    return request<SnapshotScheduleComparison>(
      `/api/parser-snapshots/${encodeURIComponent(id)}/schedule?${query}`,
    );
  },
  publishParserSnapshot: (id: string, reviewNote = "") =>
    request<ParserSnapshot>(
      `/api/parser-snapshots/${encodeURIComponent(id)}/publish`,
      {
        method: "POST",
        body: JSON.stringify({ review_note: reviewNote }),
      },
    ),
  rejectParserSnapshot: (id: string, reviewNote: string) =>
    request<{ status: string }>(
      `/api/parser-snapshots/${encodeURIComponent(id)}/reject`,
      {
        method: "POST",
        body: JSON.stringify({ review_note: reviewNote }),
      },
    ),
  logs: async (source = "", status = "") => {
    const query = new URLSearchParams({ limit: "150" });
    if (source) query.set("source", source);
    if (status) query.set("status", status);
    return (await request<{ items: ParseLogView[] }>(`/api/logs?${query}`))
      .items;
  },
  serviceLogs: async (filters: Record<string, string>) => {
    const page = await request<ServiceLogPage>(
      `/api/service-logs?${new URLSearchParams(filters)}`,
    );
    if (
      !page ||
      ![page.entries, page.components, page.modules, page.warnings].every(
        Array.isArray,
      )
    ) {
      throw new Error("Сервер вернул некорректный журнал. Повторите загрузку.");
    }
    return page;
  },
  universities: async () =>
    (await request<{ items: UniversityOption[] }>("/api/universities")).items,
  groups: async (params: {
    page: number;
    q?: string;
    university?: string;
    status?: "active" | "inactive" | "all";
    order?: "name" | "newest" | "oldest";
    pageSize?: number;
    selector?: boolean;
  }) => {
    const query = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.pageSize ?? 30),
    });
    if (params.q) query.set("q", params.q);
    if (params.university) query.set("university", params.university);
    if (params.status) query.set("status", params.status);
    if (params.order && params.order !== "name")
      query.set("order", params.order);
    if (params.selector) query.set("selector", "true");
    const page = await request<Page<GroupView>>(`/api/groups?${query}`);
    return { ...page, items: page.items ?? [] };
  },
  updateGroup: (id: string, isActive: boolean) =>
    request<GroupView>(`/api/groups/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: isActive }),
    }),
  deleteGroup: (id: string) =>
    request<GroupDeletionResult>(`/api/groups/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  lessons: async (params: {
    page: number;
    q?: string;
    university?: string;
    group?: string;
  }) => {
    const query = new URLSearchParams({
      page: String(params.page),
      page_size: "30",
    });
    if (params.q) query.set("q", params.q);
    if (params.university) query.set("university", params.university);
    if (params.group) query.set("group", params.group);
    const page = await request<Page<LessonView>>(`/api/lessons?${query}`);
    return { ...page, items: page.items ?? [] };
  },
  editorSchedule: (groupID: string) =>
    request<EditorSchedule>(
      `/api/editor/schedule?group=${encodeURIComponent(groupID)}`,
    ),
  previewEditorLesson: (
    lesson: LessonMutationPayload,
    from: string,
    days = 112,
    lessonID?: string,
  ) =>
    request<{ dates: string[] }>("/api/editor/preview", {
      method: "POST",
      body: JSON.stringify({ lesson, from, days, lesson_id: lessonID }),
    }),
  editorCalendar: (group: string, from: string, days: number) =>
    request<{ content: string }>(
      `/api/editor/calendar?${new URLSearchParams({ group, from, days: String(days) })}`,
    ),
  createEditorLesson: (lesson: LessonMutationPayload) =>
    request<{ id: string }>("/api/editor/lessons", {
      method: "POST",
      body: JSON.stringify(lesson),
    }),
  updateEditorLesson: (id: string, lesson: LessonMutationPayload) =>
    request<{ id: string }>(`/api/editor/lessons/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(lesson),
    }),
  deleteEditorLesson: (
    lesson: Pick<EditorLesson, "id" | "updated_at" | "subject" | "group_id">,
  ) =>
    request<void>(`/api/editor/lessons/${encodeURIComponent(lesson.id)}`, {
      method: "DELETE",
      body: JSON.stringify({
        expected_updated_at: lesson.updated_at,
        subject: lesson.subject,
        group_id: lesson.group_id,
      }),
    }),
  restoreEditorLesson: (lesson: EditorLesson) =>
    request<{ status: string }>(
      `/api/editor/lessons/${encodeURIComponent(lesson.id)}/restore`,
      {
        method: "POST",
        body: JSON.stringify({ expected_updated_at: lesson.updated_at }),
      },
    ),
  users: async (q = "") => {
    const query = new URLSearchParams({ limit: "200" });
    if (q) query.set("q", q);
    return (await request<{ items: UserView[] }>(`/api/users?${query}`)).items;
  },
  updateUser: (id: string, adminRole: UserView["admin_role"]) =>
    request(`/api/users/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify({ admin_role: adminRole }),
    }),
  updateUserRestrictions: (id: string, patch: Partial<UserRestrictions>) =>
    request<UserRestrictions>(
      `/api/users/${encodeURIComponent(id)}/restrictions`,
      {
        method: "PATCH",
        body: JSON.stringify(patch),
      },
    ),
  connectors: async () =>
    (await request<{ items: ConnectorClient[] }>("/api/connectors")).items,
  connectorCatalog: async () =>
    (
      await request<{ items: ManagedParserCatalogItem[] }>(
        "/api/connectors/catalog",
      )
    ).items,
  createConnector: (payload: {
    integration_mode: IntegrationMode;
    parser_id: string;
    declarative_url: string;
    update_interval: number;
    university_id: string;
    university_name: string;
    university_full_name: string;
    schedule_url: string;
    timezone: string;
    locale: string;
    display_name: string;
    description: string;
    maintainer_name: string;
    maintainer_url: string;
  }) =>
    request<{
      connector: ConnectorClient;
      credentials?: ConnectorCredentials;
      credentials_warning: string;
    }>("/api/connectors", { method: "POST", body: JSON.stringify(payload) }),
  connectorActivation: (id: string) =>
    request<SnapshotPreview>(
      `/api/connectors/${encodeURIComponent(id)}/activation`,
    ),
  updateConnector: (
    id: string,
    payload: {
      status?: ConnectorStatus;
      quality_policy?: SourceQualityPolicy;
      snapshot_id?: string;
      expected_current_snapshot_id?: string;
    },
  ) =>
    request<{ connector: ConnectorClient }>(
      `/api/connectors/${encodeURIComponent(id)}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    ),
  rotateConnectorKey: (id: string) =>
    request<{
      credentials: ConnectorCredentials;
      credentials_warning: string;
    }>(`/api/connectors/${encodeURIComponent(id)}/rotate-key`, {
      method: "POST",
    }),
  connectorRuns: async (id: string) =>
    (
      await request<{ items: ConnectorRun[] }>(
        `/api/connectors/${encodeURIComponent(id)}/runs`,
      )
    ).items,
  supportRequests: async (
    params: { status?: string; type?: string; q?: string } = {},
  ) => {
    const query = new URLSearchParams({ limit: "200" });
    if (params.status) query.set("status", params.status);
    if (params.type) query.set("type", params.type);
    if (params.q) query.set("q", params.q);
    return (
      await request<{ items: SupportRequestView[] }>(
        `/api/support-requests?${query}`,
      )
    ).items;
  },
  deleteSupportRequest: (id: string, status: SupportRequestView["status"]) =>
    request<{ deleted: boolean }>(
      `/api/support-requests/${encodeURIComponent(id)}?status=${status}`,
      { method: "DELETE" },
    ),
  resolveSupportRequest: (
    id: string,
    status: "approved" | "rejected",
    reviewNote: string,
  ) =>
    request<{ status: string }>(
      `/api/support-requests/${encodeURIComponent(id)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ status, review_note: reviewNote }),
      },
    ),
  audit: async () =>
    (await request<{ items: AuditLogView[] }>("/api/audit?limit=200")).items,
};
