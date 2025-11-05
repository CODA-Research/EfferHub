window.deferLoadingAlpine = true;

console.debug("[bot_service] manage.js loaded");
window.__BOT_DASHBOARD_SCRIPT_LOADED__ = true;

const rawBasePath = window.__BOT_DASHBOARD_BASE_PATH__ || "";
const normalizedBasePath = (() => {
  if (!rawBasePath || rawBasePath === "/") {
    return "";
  }
  return `/${rawBasePath.replace(/^\/+/, "").replace(/\/+$/, "")}`;
})();

const withBasePath = (path = "/") => {
  if (typeof path !== "string" || /^https?:\/\//i.test(path)) {
    return path;
  }
  if (!normalizedBasePath) {
    return path;
  }
  if (path === "/") {
    return `${normalizedBasePath}/`;
  }
  const ensured = path.startsWith("/") ? path : `/${path}`;
  return `${normalizedBasePath}${ensured}`;
};

const buildApi = (csrfToken) => async (path, options = {}) => {
  const opts = Object.assign(
    {
      headers: {
        "Content-Type": "application/json",
        "x-csrf-token": csrfToken,
      },
      credentials: "same-origin",
    },
    options
  );
  const response = await fetch(withBasePath(path), opts);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || response.statusText);
  }
  if (response.status === 204) {
    return null;
  }
  return response.json();
};

window.BotDashboard = (csrfToken, basePath = normalizedBasePath) => ({
  bots: [],
  loading: false,
  error: null,
  newBot: {
    name: "",
    description: "",
    default_channel_id: "",
    mm_token: "",
    engage_on_mention: true,
    reply_probability: 100,
    min_gap_seconds: 30,
    mode: "multi",
  },
  csrfToken,
  basePath,

  buildUrl(path) {
    return withBasePath(path);
  },

  async init() {
    await this.fetchBots();
  },

  async apiFetch(path, options = {}) {
    const opts = Object.assign(
      {
        headers: {
          "Content-Type": "application/json",
          "x-csrf-token": this.csrfToken,
        },
        credentials: "same-origin",
      },
      options
    );
    const response = await fetch(withBasePath(path), opts);
    if (!response.ok) {
      const text = await response.text();
      throw new Error(text || response.statusText);
    }
    if (response.status === 204) {
      return null;
    }
    return response.json();
  },

  async fetchBots() {
    this.loading = true;
    try {
      const response = await fetch(withBasePath("/bots"), { credentials: "same-origin" });
      if (!response.ok) {
        throw new Error("Failed to load bots");
      }
      this.bots = await response.json();
    } catch (error) {
      console.error(error);
      this.error = "Failed to load bots";
    } finally {
      this.loading = false;
    }
  },

  async createBot() {
    try {
      const payload = Object.assign({}, this.newBot);
      const response = await this.apiFetch("/bots", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      this.bots.push(response);
      this.newBot = {
        name: "",
        description: "",
        default_channel_id: "",
        mm_token: "",
        engage_on_mention: true,
        reply_probability: 100,
        min_gap_seconds: 30,
        mode: "multi",
      };
    } catch (error) {
      this.error = error.message;
    }
  },

  async deleteBot(id) {
    try {
      await this.apiFetch(`/bots/${id}`, { method: "DELETE" });
      this.bots = this.bots.filter((bot) => bot.id !== id);
    } catch (error) {
      this.error = error.message;
    }
  },
});

window.BotDetail = (botId, csrfToken, basePath = normalizedBasePath) => ({
  bot: null,
  loading: false,
  error: null,
  success: null,
  simChannel: "",
  simText: "",
  apiFetch: buildApi(csrfToken),
  basePath,

  buildUrl(path) {
    return withBasePath(path);
  },

  async init() {
    await this.fetchBot();
  },

  async fetchBot() {
    this.loading = true;
    try {
      const response = await fetch(withBasePath(`/bots/${botId}`), { credentials: "same-origin" });
      if (!response.ok) {
        throw new Error("Failed to fetch bot");
      }
      this.bot = await response.json();
    } catch (error) {
      this.error = "Failed to load bot";
    } finally {
      this.loading = false;
    }
  },

  async save() {
    if (!this.bot) return;
    try {
      const payload = {
        name: this.bot.name,
        description: this.bot.description,
        default_channel_id: this.bot.default_channel_id,
        engage_on_mention: this.bot.engage_on_mention,
        reply_probability: this.bot.reply_probability,
        min_gap_seconds: this.bot.min_gap_seconds,
        mode: this.bot.mode,
      };
      await this.apiFetch(`/bots/${botId}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      this.success = "Saved";
      this.error = null;
    } catch (error) {
      this.error = error.message;
    }
  },

  async simulate(channelId, text) {
    try {
      await this.apiFetch(`/simulate`, {
        method: "POST",
        body: JSON.stringify({ bot_id: botId, channel_id: channelId, text }),
      });
      this.success = "Simulation queued";
      this.error = null;
    } catch (error) {
      this.error = error.message;
    }
  },
});

window.AgentManager = (botId, csrfToken, basePath = normalizedBasePath) => ({
  agents: [],
  loading: false,
  error: null,
  apiFetch: buildApi(csrfToken),
  basePath,

  buildUrl(path) {
    return withBasePath(path);
  },
  newAgent: {
    name: "",
    role: "assistant",
    prompt_text: "You are a helpful agent.",
    tools_enabled: "rag",
    temperature: 0.5,
    max_tokens: 512,
    order_index: 0,
  },

  async init() {
    await this.fetchAgents();
  },

  async fetchAgents() {
    this.loading = true;
    try {
      const response = await fetch(withBasePath(`/bots/${botId}/agents`), { credentials: "same-origin" });
      this.agents = await response.json();
    } catch (error) {
      this.error = "Failed to load agents";
    } finally {
      this.loading = false;
    }
  },

  parseTools(raw) {
    if (!raw) return [];
    return raw
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
  },

  async createAgent() {
    try {
      const payload = Object.assign({}, this.newAgent, {
        tools_enabled: this.parseTools(this.newAgent.tools_enabled),
      });
      const agent = await this.apiFetch(`/bots/${botId}/agents`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      this.agents.push(agent);
      this.newAgent = {
        name: "",
        role: "assistant",
        prompt_text: "You are a helpful agent.",
        tools_enabled: "rag",
        temperature: 0.5,
        max_tokens: 512,
        order_index: 0,
      };
    } catch (error) {
      this.error = error.message;
    }
  },

  async deleteAgent(id) {
    try {
      await this.apiFetch(`/agents/${id}`, { method: "DELETE" });
      this.agents = this.agents.filter((agent) => agent.id !== id);
    } catch (error) {
      this.error = error.message;
    }
  },
});

window.RagManager = (botId, csrfToken, basePath = normalizedBasePath) => ({
  files: [],
  loading: false,
  error: null,
  apiFetch: buildApi(csrfToken),
  basePath,

  buildUrl(path) {
    return withBasePath(path);
  },

  async init() {
    await this.fetchFiles();
  },

  async fetchFiles() {
    this.loading = true;
    try {
      const response = await fetch(withBasePath(`/bots/${botId}/rag`), { credentials: "same-origin" });
      this.files = await response.json();
    } catch (error) {
      this.error = "Failed to load files";
    } finally {
      this.loading = false;
    }
  },

  async upload(event) {
    const file = event.target.files[0];
    if (!file) return;
    const formData = new FormData();
    formData.append("file", file);
    try {
      const response = await fetch(withBasePath(`/bots/${botId}/rag/upload`), {
        method: "POST",
        body: formData,
        headers: { "x-csrf-token": csrfToken },
        credentials: "same-origin",
      });
      if (!response.ok) {
        const text = await response.text();
        throw new Error(text || "Upload failed");
      }
      const record = await response.json();
      this.files.push(record);
      event.target.value = "";
    } catch (error) {
      this.error = error.message;
    }
  },

  async deleteFile(id) {
    try {
      await this.apiFetch(`/bots/${botId}/rag/${id}`, { method: "DELETE" });
      this.files = this.files.filter((file) => file.id !== id);
    } catch (error) {
      this.error = error.message;
    }
  },
});

const startAlpineWhenReady = () => {
  if (!window.Alpine) {
    window.requestAnimationFrame(startAlpineWhenReady);
    return;
  }
  if (!startAlpineWhenReady.__started) {
    startAlpineWhenReady.__started = true;
    window.Alpine.start();
  }
};

startAlpineWhenReady();


