const API_BASE = import.meta.env.DEV
  ? "/api"
  : (import.meta.env.VITE_API_URL || "/api").replace(/\/$/, "");
const COOKIE_AUTH = import.meta.env.PROD;

function cookieValue(name) {
  const prefix = `${name}=`;
  const cookie = document.cookie.split(";").map((part) => part.trim()).find((part) => part.startsWith(prefix));
  return cookie ? decodeURIComponent(cookie.slice(prefix.length)) : "";
}

function clearSession() {
  localStorage.removeItem("token");
  localStorage.removeItem("user");
  if (window.location.pathname !== "/" && window.location.pathname !== "/register") {
    window.location.assign("/");
  }
}

async function request(path, options = {}) {
  const headers = new Headers(options.headers || {});
  const token = COOKIE_AUTH ? "" : localStorage.getItem("token");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.json !== undefined) headers.set("Content-Type", "application/json");
  const method = (options.method || "GET").toUpperCase();
  if (COOKIE_AUTH && !["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrf = cookieValue("csrf_access_token");
    if (csrf) headers.set("X-CSRF-TOKEN", csrf);
  }
  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
      credentials: COOKIE_AUTH ? "include" : "same-origin",
      body: options.json !== undefined ? JSON.stringify(options.json) : options.body,
    });
  } catch {
    throw new Error("Could not connect to the server. Check that the backend is running.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const rejectedToken = response.status === 401 || (response.status === 422 && typeof data.msg === "string");
    if (rejectedToken && path !== "/login") {
      clearSession();
      throw new Error("Your session expired or is invalid. Please sign in again.");
    }
    const failure = new Error(data.message || data.msg || `Request failed (${response.status}).`);
    failure.status = response.status;
    failure.data = data;
    throw failure;
  }
  return response;
}

export const api = {
  async login(email, password) {
    const response = await request("/login", { method: "POST", json: { email, password } });
    return response.json();
  },
  async logout() {
    return (await request("/logout", { method: "POST" })).json();
  },
  async register(username, email, password) {
    const response = await request("/register", { method: "POST", json: { username, email, password } });
    return response.json();
  },
  async providers() { return (await request("/llm/providers")).json(); },
  async documents() { return (await request("/documents")).json(); },
  async upload(file) {
    const body = new FormData();
    body.append("file", file);
    return (await request("/upload", { method: "POST", body })).json();
  },
  async removeDocument(name) {
    return (await request(`/documents/${encodeURIComponent(name)}`, { method: "DELETE" })).json();
  },
  async ask(name, question) {
    return (await request(`/ask/${encodeURIComponent(name)}`, {
      method: "POST",
      json: { question },
    })).json();
  },
  async chatHistory() { return (await request("/chat-history")).json(); },
  async conversations(search = "") {
    const query = search ? `?search=${encodeURIComponent(search)}` : "";
    return (await request(`/conversations${query}`)).json();
  },
  async createConversation(payload = {}) {
    return (await request("/conversations", { method: "POST", json: payload })).json();
  },
  async getConversation(id, options = {}) {
    const query = new URLSearchParams();
    if (options.limit) query.set("limit", String(options.limit));
    if (options.beforeId) query.set("before_id", String(options.beforeId));
    const serialized = query.toString();
    const suffix = serialized ? `?${serialized}` : "";
    return (await request(`/conversations/${encodeURIComponent(id)}${suffix}`)).json();
  },
  async updateConversation(id, payload) {
    return (await request(`/conversations/${encodeURIComponent(id)}`, { method: "PATCH", json: payload })).json();
  },
  async deleteConversation(id) {
    return (await request(`/conversations/${encodeURIComponent(id)}`, { method: "DELETE" })).json();
  },
  async sendConversationMessage(id, payload) {
    return (await request(`/conversations/${encodeURIComponent(id)}/messages`, { method: "POST", json: payload })).json();
  },
  async retryConversationMessage(conversationId, messageId) {
    return (await request(`/conversations/${encodeURIComponent(conversationId)}/messages/${encodeURIComponent(messageId)}/retry`, { method: "POST" })).json();
  },
  async summarizeDocument(name, style = "summary_brief") {
    return (await request(`/documents/${encodeURIComponent(name)}/summary`, { method: "POST", json: { style } })).json();
  },
  async extractKeyPoints(name) {
    return (await request(`/documents/${encodeURIComponent(name)}/key-points`, { method: "POST", json: {} })).json();
  },
  async generate(payload) {
    return (await request("/generate", { method: "POST", json: payload })).json();
  },
  async exportDocument(payload) {
    return (await request("/export", { method: "POST", json: payload })).blob();
  },
};

export async function signOut() {
  if (COOKIE_AUTH) {
    try {
      await api.logout();
    } catch {
      // Always clear the local profile even if the server is unreachable.
    }
  }
  localStorage.removeItem("token");
  localStorage.removeItem("user");
}
