const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:5000";

export class ApiError extends Error {
  constructor(message, status, data = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.data = data;
  }
}

async function request(path, options = {}) {
  const { headers = {}, ...rest } = options;
  let res;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      headers,
      ...rest,
    });
  } catch (err) {
    throw new ApiError(
      `Network error: unable to reach backend at ${API_BASE_URL}`,
      0,
      null
    );
  }

  let data = null;
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await res.json().catch(() => null);
  }

  if (!res.ok) {
    const msg =
      data?.message || data?.error || `Request failed with status ${res.status}`;
    throw new ApiError(msg, res.status, data);
  }
  return data;
}

export const api = {
  baseUrl: API_BASE_URL,
  getHealth: () => request("/api/health"),
  getDashboardStats: () => request("/api/dashboard/stats"),
  getWorkerStatus: () => request("/api/worker/status"),
  getStudents: () => request("/api/students"),

  getDrives: () => request("/api/drives"),
  getDrive: (id) => request(`/api/drives/${id}`),
  createDriveText: (payload) =>
    request("/api/drives", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  createDriveFile: (formData) =>
    request("/api/drives", {
      method: "POST",
      body: formData,
    }),

  getDriveRequirements: (id) => request(`/api/drives/${id}/requirements`),
  getDriveEligibility: (id, params = {}) => {
    const qs = new URLSearchParams();
    if (params.status) qs.set("status", params.status);
    if (params.department) qs.set("department", params.department);
    const q = qs.toString();
    return request(`/api/drives/${id}/eligibility${q ? `?${q}` : ""}`);
  },
  getDriveEligibilitySummary: (id) =>
    request(`/api/drives/${id}/eligibility/summary`),
  getDriveNotifications: (id) => request(`/api/drives/${id}/notifications`),
  getDriveCalendarPreview: (id) =>
    request(`/api/drives/${id}/calendar-preview`),
  getDriveArtifacts: (id) => request(`/api/drives/${id}/artifacts`),

  getJobs: () => request("/api/jobs"),
  getJob: (id) => request(`/api/jobs/${id}`),
  getJobProgress: (id) => request(`/api/jobs/${id}/progress`),
  getJobPlan: (id) => request(`/api/jobs/${id}/plan`),
  getJobTools: (id) => request(`/api/jobs/${id}/tools`),
  getJobLogs: (id) => request(`/api/jobs/${id}/logs`),
  getJobApprovals: (id) => request(`/api/jobs/${id}/approvals`),
  getJobReport: (id) => request(`/api/jobs/${id}/report`),

  retryJob: (id, token) =>
    request(`/api/jobs/${id}/retry`, {
      method: "POST",
      headers: { "X-Coordinator-Token": token || "" },
    }),
  cancelJob: (id, token) =>
    request(`/api/jobs/${id}/cancel`, {
      method: "POST",
      headers: { "X-Coordinator-Token": token || "" },
    }),

  getPendingApprovals: () => request("/api/approvals/pending"),
  approveAction: (id, token, body = {}) =>
    request(`/api/approvals/${id}/approve`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Coordinator-Token": token || "",
      },
      body: JSON.stringify(body),
    }),
  rejectAction: (id, token, body = {}) =>
    request(`/api/approvals/${id}/reject`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Coordinator-Token": token || "",
      },
      body: JSON.stringify(body),
    }),

  getArtifactDownloadUrl: (artifactId) =>
    `${API_BASE_URL}/api/artifacts/${artifactId}/download`,
};
