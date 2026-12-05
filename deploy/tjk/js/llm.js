/* llm.js: OPTIONAL summary module, disabled unless APP_CONFIG.llm.enabled is true.
   Author: Oliver Fletcher-Burgess

   - The user pastes their own OpenAI or Anthropic API key. It is stored in sessionStorage
     only (cleared when the tab closes) and never written to config, cookies or localStorage.
   - The request goes to the Cloudflare Worker passthrough (/worker), which holds the fixed
     system prompt, forwards the call and does not log keys or prompts.
   - The model receives the structured query result and writes a short summary. It does not
     create, change or position any map data. */
(function () {
  "use strict";
  var t = function (k, v) { return window.I18N.t(k, v); };
  var KEY = "llm_user_key", PROV = "llm_provider";
  var store = {
    get: function (k) { try { return sessionStorage.getItem(k) || ""; } catch (e) { return ""; } },
    set: function (k, v) { try { sessionStorage.setItem(k, v); } catch (e) {} },
    del: function (k) { try { sessionStorage.removeItem(k); } catch (e) {} }
  };

  var LLM = {
    enabled: false,

    init: function () {
      var cfg = (window.APP_CONFIG || {}).llm || {};
      this.enabled = cfg.enabled === true && !!cfg.workerUrl;
      if (!this.enabled) { return; }
      var self = this;
      document.getElementById("llmCard").style.display = "";
      document.getElementById("aiBtn").style.display = "";
      document.getElementById("llm-provider").value = store.get(PROV) || "openai";
      document.getElementById("llm-save").onclick = function () {
        var k = document.getElementById("llm-key").value.trim();
        if (k) { store.set(KEY, k); store.set(PROV, document.getElementById("llm-provider").value); }
        document.getElementById("llm-key").value = "";
        self.refresh();
      };
      document.getElementById("llm-clear").onclick = function () { store.del(KEY); store.del(PROV); self.refresh(); };
      document.getElementById("aiBtn").onclick = function () { self.summarise(); };
      this.refresh();
    },

    refresh: function () {
      if (!this.enabled) { return; }
      var has = !!store.get(KEY), q = window.Query && window.Query.last;
      document.getElementById("llm-status").textContent = has ? t("llm.haskey") : t("llm.nokey");
      document.getElementById("aiBtn").disabled = !(has && q && q.rows.length);
    },

    payload: function () {
      var q = window.Query.last, cfg = window.APP_CONFIG.llm, provider = store.get(PROV) || "openai";
      return {
        provider: provider,
        model: (cfg.models || {})[provider],
        lang: window.I18N.lang,
        synthetic: !!window.App.manifest.synthetic,
        query: q.params,
        stats: window.Query.stats(),
        rows: q.rows.slice(0, 60).map(function (f) {
          var a = f.properties;
          return { name: a.name, type: a.asset_type, subtype: a.subtype, district: a.adm2, max_class: a.max_class,
                   debris_flow_runout: a.in_runout_debris_flow, mudflow_runout: a.in_runout_mudflow,
                   length_km: a.length_km, length_km_exposed: a.length_km_exposed };
        })
      };
    },

    summarise: function () {
      var out = document.getElementById("aiOut"), btn = document.getElementById("aiBtn"), self = this;
      var url = window.APP_CONFIG.llm.workerUrl.replace(/\/$/, "") + "/llm";
      btn.disabled = true;
      out.innerHTML = '<div class="note">' + window.App.esc(t("llm.working")) + "</div>";
      fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-User-Api-Key": store.get(KEY) },
        body: JSON.stringify(this.payload())
      }).then(function (r) {
        return r.json().then(function (d) { return { ok: r.ok, d: d }; });
      }).then(function (res) {
        if (!res.ok || !res.d.text) { throw new Error(res.d && res.d.error ? res.d.error : "request failed"); }
        var box = document.createElement("div");
        box.className = "aiout";
        box.textContent = res.d.text;                       // plain text only, never HTML
        var note = document.createElement("div");
        note.className = "note";
        note.textContent = t("llm.generated");
        out.innerHTML = "";
        out.appendChild(box);
        out.appendChild(note);
      }).catch(function (err) {
        out.innerHTML = '<div class="note">' + window.App.esc(t("llm.error") + " (" + err.message + ")") + "</div>";
      }).then(function () { self.refresh(); });
    }
  };
  window.LLM = LLM;
})();
