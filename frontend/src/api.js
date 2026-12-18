function formatApiError(data, fallback) {
  if (!data) return fallback;
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    return data.detail
      .map((err) => {
        const field = Array.isArray(err.loc) ? err.loc[err.loc.length - 1] : "";
        return field ? `${field}: ${err.msg}` : err.msg;
      })
      .join(" • ");
  }
  return fallback;
}

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");

async function apiFetch(path, { method = "GET", body, idToken } = {}) {
  const headers = {};
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (idToken) {
    headers["Authorization"] = `Bearer ${idToken}`;
  }

  const url = path.startsWith("http") ? path : `${API_BASE_URL}${path}`;
  const response = await fetch(url, {
    method,
    headers,
    credentials: "include",
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  const isJson = response.headers.get("content-type")?.includes("application/json");
  const data = isJson ? await response.json() : null;

  if (!response.ok) {
    const error = new Error(formatApiError(data, `Request failed (${response.status})`));
    error.status = response.status;
    error.data = data;
    throw error;
  }

  return data;
}

export function getPublicConfig() {
  return apiFetch("/api/auth/config");
}

export function createBackendSession(idToken, eventId = "default-event") {
  return apiFetch(`/api/auth/session?event_id=${encodeURIComponent(eventId)}`, {
    method: "POST",
    body: { id_token: idToken },
  });
}

export function getSessionMe(idToken, eventId = "default-event") {
  return apiFetch(`/api/auth/me?event_id=${encodeURIComponent(eventId)}`, { idToken });
}

export function logoutBackend() {
  return apiFetch("/api/auth/logout", { method: "POST" });
}

export function listEvents(idToken) {
  return apiFetch("/api/events", { idToken });
}

export function createAdminEvent(payload, idToken) {
  return apiFetch("/api/admin/events", {
    method: "POST",
    idToken,
    body: payload,
  });
}

export function updateEvent(eventId, payload, idToken) {
  return apiFetch(`/api/events/${encodeURIComponent(eventId)}`, {
    method: "PATCH",
    idToken,
    body: payload,
  });
}

export function registerForEvent(eventId, payload, idToken) {
  return apiFetch(`/api/events/${encodeURIComponent(eventId)}/register`, {
    method: "POST",
    idToken,
    body: {
      name: payload.name,
      roll_number: payload.roll_number,
      branch: payload.branch,
      email: payload.email || null,
      phone: payload.phone || null,
      year: payload.year || null,
    },
  });
}

export function getMyEventPass(eventId, idToken) {
  return apiFetch(`/api/events/${encodeURIComponent(eventId)}/my-pass`, { idToken });
}

export function cancelEventRegistration(eventId, idToken) {
  return apiFetch(`/api/events/${encodeURIComponent(eventId)}/cancel`, {
    method: "POST",
    idToken,
  });
}

export function submitEventFeedback(eventId, payload, idToken) {
  return apiFetch(`/api/events/${encodeURIComponent(eventId)}/feedback`, {
    method: "POST",
    idToken,
    body: payload,
  });
}

export function listOrganizerRegistrations(
  eventId,
  { q = "", status = "", limit = 200, offset = 0 } = {},
  idToken
) {
  const params = new URLSearchParams();
  if (q.trim()) params.set("q", q.trim());
  if (status) params.set("status", status);
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  return apiFetch(
    `/api/organizer/events/${encodeURIComponent(eventId)}/registrations?${params.toString()}`,
    { idToken }
  );
}

export function checkInByIdentifier(eventId, identifier, idToken) {
  return apiFetch(`/api/organizer/events/${encodeURIComponent(eventId)}/check-in`, {
    method: "POST",
    idToken,
    body: { identifier },
  });
}

export function checkInById(eventId, registrationId, idToken) {
  return apiFetch(
    `/api/organizer/events/${encodeURIComponent(eventId)}/registrations/${encodeURIComponent(registrationId)}/check-in`,
    {
      method: "POST",
      idToken,
    }
  );
}

export function undoCheckInById(eventId, registrationId, idToken) {
  return apiFetch(
    `/api/organizer/events/${encodeURIComponent(eventId)}/registrations/${encodeURIComponent(registrationId)}/undo-check-in`,
    {
      method: "POST",
      idToken,
    }
  );
}

export function batchOfflineCheckIn(eventId, scans, idToken) {
  return apiFetch(`/api/organizer/events/${encodeURIComponent(eventId)}/check-in/batch`, {
    method: "POST",
    idToken,
    body: { scans },
  });
}

export async function downloadAttendanceCsv(eventId, idToken) {
  const headers = {};
  if (idToken) headers["Authorization"] = `Bearer ${idToken}`;
  const resp = await fetch(
    `/api/organizer/events/${encodeURIComponent(eventId)}/export.csv`,
    { headers, credentials: "include" }
  );
  if (!resp.ok) {
    throw new Error(`CSV export failed (${resp.status})`);
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${eventId}-attendance.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function getAnalyticsOverview(idToken) {
  return apiFetch("/api/organizer/analytics", { idToken });
}
