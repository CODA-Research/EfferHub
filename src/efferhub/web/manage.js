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
    reply_in_thread: true,
    context_scope: "thread",
    on_new_message: "ignore",
    reply_probability: 100,
    reply_decay_limit: 0,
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
    // Refresh listener status every 10 seconds
    setInterval(() => {
      if (this.bots && this.bots.length > 0) {
        this.bots.forEach(bot => this.fetchListenerStatus(bot));
      }
    }, 10000);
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
      // Initialize listenerStatus for each bot
      this.bots.forEach(bot => {
        if (!bot.listenerStatus) {
          bot.listenerStatus = null; // Will show "Checking..."
        }
      });
      // Fetch listener status for each bot
      await Promise.all(this.bots.map(bot => this.fetchListenerStatus(bot)));
    } catch (error) {
      console.error(error);
      this.error = "Failed to load bots";
    } finally {
      this.loading = false;
    }
  },

  async fetchListenerStatus(bot) {
    try {
      const url = withBasePath(`/bots/${bot.id}/listener-status`);
      const response = await fetch(url, { credentials: "same-origin" });
      if (response.ok) {
        bot.listenerStatus = await response.json();
      } else {
        const errorText = await response.text().catch(() => response.statusText);
        console.error(`Failed to fetch listener status for bot ${bot.id} from ${url}: ${response.status} ${errorText}`);
        bot.listenerStatus = { active: false, status: "error", error: `HTTP ${response.status}: ${errorText.substring(0, 50)}` };
      }
    } catch (error) {
      console.error(`Failed to fetch listener status for bot ${bot.id}:`, error);
      bot.listenerStatus = { active: false, status: "unknown", error: error.message || "Failed to check status" };
    }
  },

  async forceListen(botId) {
    const bot = this.bots.find(b => b.id === botId);
    if (!bot) return;
    
    bot.forcingListen = true;
    try {
      const response = await this.apiFetch(`/bots/${botId}/force-listen`, { method: "POST" });
      await this.fetchListenerStatus(bot);
      this.error = null;
    } catch (error) {
      this.error = error.message;
    } finally {
      bot.forcingListen = false;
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
        reply_in_thread: true,
        context_scope: "thread",
        on_new_message: "ignore",
        reply_probability: 100,
    reply_decay_limit: 0,
        min_gap_seconds: 30,
        mode: "multi",
      };
    } catch (error) {
      this.error = error.message;
    }
  },

  async pauseBot(botId) {
    const bot = this.bots.find(b => b.id === botId);
    if (!bot) return;
    
    try {
      await this.apiFetch(`/bots/${botId}/pause`, { method: "POST" });
      bot.paused = true;
      this.error = null;
    } catch (error) {
      this.error = error.message;
    }
  },

  async resumeBot(botId) {
    const bot = this.bots.find(b => b.id === botId);
    if (!bot) return;
    
    try {
      await this.apiFetch(`/bots/${botId}/resume`, { method: "POST" });
      bot.paused = false;
      this.error = null;
    } catch (error) {
      this.error = error.message;
    }
  },

  async deleteBot(id) {
    const confirmed = window.confirm("Delete this bot? This action cannot be undone.");
    if (!confirmed) {
      return;
    }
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
  tokenInput: "",
  listenerStatus: null,
  forcingListen: false,
  channels: [],
  loadingChannels: false,
  apiFetch: buildApi(csrfToken),
  basePath,

  normalizeBoolean(value, defaultValue = false) {
    if (typeof value === "boolean") return value;
    if (typeof value === "number") return value !== 0;
    if (typeof value === "string") {
      const normalized = value.trim().toLowerCase();
      if (["true", "1", "yes", "on"].includes(normalized)) return true;
      if (["false", "0", "no", "off", ""].includes(normalized)) return false;
    }
    return defaultValue;
  },

  normalizeContextScope(value) {
    return value === "channel" ? "channel" : "thread";
  },

  normalizeOnNewMessage(value, cancelFlag) {
    if (value === "ignore" || value === "cancel" || value === "rewrite") {
      return value;
    }
    return this.normalizeBoolean(cancelFlag, false) ? "cancel" : "ignore";
  },

  buildUrl(path) {
    return withBasePath(path);
  },

  async init() {
    await Promise.all([this.fetchBot(), this.fetchListenerStatus(), this.fetchChannels()]);
    // Refresh listener status every 10 seconds
    setInterval(() => {
      this.fetchListenerStatus();
    }, 10000);
  },

  async fetchBot() {
    this.loading = true;
    try {
      const response = await fetch(withBasePath(`/bots/${botId}`), { credentials: "same-origin" });
      if (!response.ok) {
        throw new Error("Failed to fetch bot");
      }
      this.bot = await response.json();
      if (this.bot) {
        this.bot.engage_on_mention = this.normalizeBoolean(this.bot.engage_on_mention, true);
        this.bot.reply_in_thread = this.normalizeBoolean(this.bot.reply_in_thread, true);
        this.bot.context_scope = this.normalizeContextScope(this.bot.context_scope);
        this.bot.on_new_message = this.normalizeOnNewMessage(this.bot.on_new_message, this.bot.cancel_on_new_message);
      }
      this.tokenInput = "";
    } catch (error) {
      this.error = "Failed to load bot";
    } finally {
      this.loading = false;
    }
  },

  async fetchListenerStatus() {
    try {
      const response = await fetch(withBasePath(`/bots/${botId}/listener-status`), { credentials: "same-origin" });
      if (response.ok) {
        this.listenerStatus = await response.json();
      }
    } catch (error) {
      console.error(`Failed to fetch listener status:`, error);
      this.listenerStatus = { active: false, status: "unknown", error: "Failed to check status" };
    }
  },

  async forceListen() {
    this.forcingListen = true;
    try {
      await this.apiFetch(`/bots/${botId}/force-listen`, { method: "POST" });
      await this.fetchListenerStatus();
      this.success = "Listener started";
      this.error = null;
    } catch (error) {
      this.error = error.message;
    } finally {
      this.forcingListen = false;
    }
  },

  async save() {
    if (!this.bot) return;
    try {
      const payload = {
        name: this.bot.name,
        description: this.bot.description,
        default_channel_id: this.bot.default_channel_id,
        engage_on_mention: this.normalizeBoolean(this.bot.engage_on_mention, true),
        reply_probability: this.bot.reply_probability,
        reply_decay_limit: Number.isFinite(Number(this.bot.reply_decay_limit)) ? Number(this.bot.reply_decay_limit) : 0,
        min_gap_seconds: this.bot.min_gap_seconds,
        on_new_message: this.normalizeOnNewMessage(this.bot.on_new_message, this.bot.cancel_on_new_message),
        reply_in_thread: this.normalizeBoolean(this.bot.reply_in_thread, true),
        context_scope: this.normalizeContextScope(this.bot.context_scope),
        mode: this.bot.mode,
      };
      const trimmedToken = this.tokenInput.trim();
      if (trimmedToken) {
        payload.mm_token = trimmedToken;
      }
      await this.apiFetch(`/bots/${botId}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      this.success = "Saved";
      this.error = null;
      if (trimmedToken) {
        this.tokenInput = "";
      }
      // Refresh listener status after save
      await this.fetchListenerStatus();
    } catch (error) {
      this.error = error.message;
    }
  },

  async fetchChannels() {
    this.loadingChannels = true;
    try {
      const response = await fetch(withBasePath(`/bots/${botId}/channels`), { credentials: "same-origin" });
      if (response.ok) {
        const data = await response.json();
        this.channels = data.channels || [];
      } else {
        console.error("Failed to fetch channels");
        this.channels = [];
      }
    } catch (error) {
      console.error("Failed to fetch channels:", error);
      this.channels = [];
    } finally {
      this.loadingChannels = false;
    }
  },

  async simulate() {
    try {
      if (!this.simChannel || !this.simText) {
        this.error = "Please provide both Channel and Message Text";
        return;
      }
      await this.apiFetch(`/simulate`, {
        method: "POST",
        body: JSON.stringify({ bot_id: botId, channel_id: this.simChannel, text: this.simText }),
      });
      this.success = "Simulation queued";
      this.error = null;
      // Clear the form
      this.simChannel = "";
      this.simText = "";
    } catch (error) {
      this.error = error.message;
    }
  },
});

window.BotLogs = (botId, basePath = normalizedBasePath) => ({
  loading: false,
  error: null,
  logs: [],
  basePath,
  agentTagPalette: [
    "#0d6efd",
    "#6f42c1",
    "#20c997",
    "#fd7e14",
    "#d63384",
    "#198754",
    "#dc3545",
    "#0dcaf0",
    "#ffc107",
    "#6610f2",
  ],

  async init() {
    await this.fetchLogs();
    setInterval(() => {
      this.fetchLogs();
    }, 10000);
  },

  buildUrl(path) {
    return withBasePath(path);
  },

  formatDate(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) {
      return value;
    }
    return date.toLocaleString();
  },

  agentTagStyle(agentId) {
    const color = this.agentTagPalette[Math.abs(Number(agentId)) % this.agentTagPalette.length];
    return `background-color: ${color}; color: #fff;`;
  },

  async fetchLogs() {
    this.loading = true;
    try {
      const response = await fetch(withBasePath(`/bots/${botId}/agent-logs?limit=50`), {
        credentials: "same-origin",
      });
      if (!response.ok) {
        throw new Error("Failed to load agent logs");
      }
      const entries = await response.json();
      this.logs = entries.sort((a, b) => {
        return new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
      });
      this.error = null;
    } catch (error) {
      console.error(error);
      this.error = error.message || "Failed to load agent logs";
    } finally {
      this.loading = false;
    }
  },
});

window.AgentManager = (botId, csrfToken, basePath = normalizedBasePath) => ({
  agents: [],
  loading: false,
  error: null,
  success: null,
  editingAgent: null,
  apiFetch: buildApi(csrfToken),
  basePath,
  roleOptions: ["Rag", "Weather Info", "Decision", "Context", "Response", "Assistant"],
  availableModels: window.__OLLAMA_MODELS__ || [],
  loadingModels: false,

  buildUrl(path) {
    return withBasePath(path);
  },
  newAgent: {
    name: "",
    role: "Assistant",
    prompt_text: "You are a helpful agent.",
    tools_enabled: [],
    temperature: 0.8,
    top_p: 0.9,
    max_tokens: 2048,
    model: "",
    disable_thinking: false,
    order_index: null,
  },

  async init() {
    // Models are already loaded from server-side template, but try to refresh them
    await Promise.all([this.fetchAgents(), this.fetchModels()]);
  },

  async fetchModels() {
    this.loadingModels = true;
    try {
      const response = await fetch(withBasePath("/admin/ollama-models"), { credentials: "same-origin" });
      if (response.ok) {
        const data = await response.json();
        this.availableModels = data.models || [];
      } else {
        // If API fails, use the models from template if available
        if (window.__OLLAMA_MODELS__) {
          this.availableModels = window.__OLLAMA_MODELS__;
        }
      }
    } catch (error) {
      console.error("Failed to fetch Ollama models:", error);
      // Fall back to models from template if available
      if (window.__OLLAMA_MODELS__) {
        this.availableModels = window.__OLLAMA_MODELS__;
      }
    } finally {
      this.loadingModels = false;
    }
  },

  async fetchAgents() {
    this.loading = true;
    try {
      const response = await fetch(withBasePath(`/bots/${botId}/agents`), { credentials: "same-origin" });
      this.agents = await response.json();
      // Auto-calculate next order_index
      if (!this.editingAgent) {
        const maxOrder = this.agents.length > 0 
          ? Math.max(...this.agents.map(a => a.order_index))
          : -1;
        this.newAgent.order_index = maxOrder + 1;
      }
    } catch (error) {
      this.error = "Failed to load agents";
    } finally {
      this.loading = false;
    }
  },

  parseTools(raw) {
    if (!raw) return [];
    if (Array.isArray(raw)) return raw;
    return raw
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);
  },

  formatTools(tools) {
    if (!tools || !Array.isArray(tools)) return "";
    return tools.join(", ");
  },

  editAgent(agent) {
    this.editingAgent = agent.id;
    this.newAgent = {
      name: agent.name,
      role: agent.role || "Assistant",
      prompt_text: agent.prompt_text,
      tools_enabled: agent.tools_enabled || [],
      temperature: agent.temperature ?? 0.8,
      top_p: agent.top_p ?? 0.9,
      max_tokens: agent.max_tokens ?? 2048,
      model: agent.model || "",
      disable_thinking: Boolean(agent.disable_thinking),
      order_index: agent.order_index,
    };
    this.error = null;
    this.success = null;
    // Scroll to form
    document.querySelector('.card.bg-dark.border-primary').scrollIntoView({ behavior: 'smooth', block: 'start' });
  },

  cancelEdit() {
    this.editingAgent = null;
    this.newAgent = {
      name: "",
      role: "Assistant",
      prompt_text: "You are a helpful agent.",
      tools_enabled: [],
      temperature: 0.8,
      top_p: 0.9,
      max_tokens: 2048,
      model: "",
      disable_thinking: false,
      order_index: null,
    };
    this.error = null;
    this.success = null;
    this.fetchAgents(); // Refresh to get updated order_index
  },

  async createAgent() {
    try {
      this.error = null;
      this.success = null;
      const payload = {
        name: this.newAgent.name,
        role: this.newAgent.role,
        prompt_text: this.newAgent.prompt_text,
        tools_enabled: Array.isArray(this.newAgent.tools_enabled) ? this.newAgent.tools_enabled : this.parseTools(this.newAgent.tools_enabled),
        temperature: this.newAgent.temperature ?? 0.8,
        top_p: this.newAgent.top_p ?? 0.9,
        max_tokens: this.newAgent.max_tokens ?? 2048,
        model: this.newAgent.model || null,
        disable_thinking: Boolean(this.newAgent.disable_thinking),
        order_index: this.newAgent.order_index !== null ? this.newAgent.order_index : undefined,
      };
      const agent = await this.apiFetch(`/bots/${botId}/agents`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      await this.fetchAgents();
      this.success = "Agent created successfully";
      this.newAgent = {
        name: "",
        role: "Assistant",
        prompt_text: "You are a helpful agent.",
        tools_enabled: [],
        temperature: 0.8,
        top_p: 0.9,
        max_tokens: 2048,
        model: "",
        disable_thinking: false,
        order_index: null,
      };
    } catch (error) {
      this.error = error.message || "Failed to create agent";
    }
  },

  async updateAgent() {
    try {
      this.error = null;
      this.success = null;
      const payload = {
        name: this.newAgent.name,
        role: this.newAgent.role,
        prompt_text: this.newAgent.prompt_text,
        tools_enabled: Array.isArray(this.newAgent.tools_enabled) ? this.newAgent.tools_enabled : this.parseTools(this.newAgent.tools_enabled),
        temperature: this.newAgent.temperature,
        top_p: this.newAgent.top_p ?? 0.9,
        max_tokens: this.newAgent.max_tokens,
        model: this.newAgent.model || null,
        disable_thinking: Boolean(this.newAgent.disable_thinking),
        order_index: this.newAgent.order_index,
      };
      const agent = await this.apiFetch(`/agents/${this.editingAgent}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      await this.fetchAgents();
      this.success = "Agent updated successfully";
      this.cancelEdit();
    } catch (error) {
      this.error = error.message || "Failed to update agent";
    }
  },

  async deleteAgent(id) {
    if (!confirm("Are you sure you want to delete this agent?")) {
      return;
    }
    try {
      this.error = null;
      await this.apiFetch(`/agents/${id}`, { method: "DELETE" });
      await this.fetchAgents();
      this.success = "Agent deleted successfully";
    } catch (error) {
      this.error = error.message || "Failed to delete agent";
    }
  },
});

window.RagManager = (botId, csrfToken, basePath = normalizedBasePath) => ({
  files: [],
  loading: false,
  uploading: false,
  uploadStatus: "",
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
    const selected = Array.from(event.target.files || []);
    if (!selected.length || this.uploading) return;
    this.uploading = true;
    this.error = null;
    this.uploadStatus = "";
    const failures = [];
    try {
      for (let index = 0; index < selected.length; index += 1) {
        const file = selected[index];
        this.uploadStatus = `Indexing ${index + 1} of ${selected.length}: ${file.name}`;
        const formData = new FormData();
        formData.append("file", file);
        const response = await fetch(withBasePath(`/bots/${botId}/rag/upload`), {
          method: "POST",
          body: formData,
          headers: { "x-csrf-token": csrfToken },
          credentials: "same-origin",
        });
        if (!response.ok) {
          let detail = "";
          try {
            const payload = await response.json();
            detail = payload.detail || "";
          } catch (parseError) {
            detail = "";
          }
          failures.push(`${file.name}: ${detail || "Upload failed"}`);
          continue;
        }
        const record = await response.json();
        this.files.unshift(record);
      }
      event.target.value = "";
      const indexed = selected.length - failures.length;
      if (failures.length) {
        this.error = failures.join("; ");
        this.uploadStatus = indexed ? `Indexed ${indexed} of ${selected.length} files.` : "";
      } else {
        this.error = null;
        this.uploadStatus = selected.length === 1
          ? "Done. File indexed successfully."
          : `Done. ${selected.length} files indexed successfully.`;
      }
    } catch (error) {
      this.error = error.message;
      this.uploadStatus = "";
    } finally {
      this.uploading = false;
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


