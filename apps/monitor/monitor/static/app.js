/* The dashboard. No framework: three pages drawn from three JSON endpoints.
   All text goes in with textContent, so nothing from the database can run as HTML. */
(() => {
  "use strict";

  const root = document.getElementById("root");
  const SVG = "http://www.w3.org/2000/svg";
  const RANGES = [["24h", "24 hours"], ["7d", "7 days"], ["30d", "30 days"]];
  const NAMES = { api: "API", web: "Web app", worker: "Worker", database: "Database", sync: "Clinic data sync", rules: "Daily rules" };
  const EVENTS = {
    send_failed: "Send failed", send_retry: "Send retried", delivery_failed: "Delivery failed", ai_failed: "AI call failed",
    sync_failed: "Sync failed", webhook_event_failed: "Webhook not processed", webhook_rejected: "Webhook rejected",
    dispatch_failed: "Queue hand-off failed", job_start_failed: "Job did not start", job_finished: "Job finished", send_unconfirmed: "Send not confirmed",
    whatsapp_disconnected: "WhatsApp disconnected", whatsapp_reconnected: "WhatsApp reconnected",
    whatsapp_template_failed: "WhatsApp template failed", whatsapp_template_stopped: "WhatsApp template stopped",
    unhandled_error: "Unexpected error", http_5xx: "Server error", container_error: "Service crashed",
  };
  const state = { me: null, range: "24h", clinic: "", tab: "rules", logs: { service: "", name: "", severity: "" }, open: 0 };
  let timer = null;
  let drawn = 0; // a slow answer for an old page must not draw over a new one

  // ---------- helpers ----------

  function h(tag, attrs, ...children) {
    const el = tag.startsWith("svg:") ? document.createElementNS(SVG, tag.slice(4)) : document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === false || v === null || v === undefined) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat(Infinity)) {
      if (c === null || c === undefined || c === false) continue;
      el.append(c.nodeType ? c : document.createTextNode(String(c)));
    }
    return el;
  }

  async function api(path, options) {
    const res = await fetch(path, { credentials: "same-origin", headers: { "Content-Type": "application/json" }, ...options });
    if (res.status === 401 && path !== "/api/me") { state.me = null; showLogin(); throw new Error("Please sign in again"); }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
    return body;
  }

  function toast(text, bad) {
    const el = h("div", { class: `msg${bad ? " msg--bad" : ""}` }, text);
    document.getElementById("toast").append(el);
    setTimeout(() => el.remove(), 4000);
  }

  const num = (n) => (n ?? 0).toLocaleString("en-US");
  const when = (iso) => (iso ? new Date(iso).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "Never");
  const clock = (iso) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const bucketLabel = (iso, bucket) => (bucket === "hour" ? clock(iso) : new Date(iso).toLocaleDateString("en-GB", { day: "2-digit", month: "short" }));
  const icon = (name) => h("i", { class: `ti ${name}`, "aria-hidden": "true" });
  const pill = (kind, text) => h("span", { class: `state-pill state-pill--${kind}` }, text);
  const empty = (title, text) => h("div", { class: "state" }, h("div", { class: "state__title" }, title), text);

  function select(label, value, options, onChange) {
    const el = h("select", { class: "select", "aria-label": label, onchange: (e) => onChange(e.target.value) },
      options.map(([v, t]) => h("option", { value: v }, t)));
    el.value = value;
    return el;
  }

  const rangeChips = (redraw) => h("div", { class: "chips", role: "group", "aria-label": "Time range" },
    RANGES.map(([key, label]) => h("button", {
      class: `chip${state.range === key ? " chip--active" : ""}`, "aria-pressed": String(state.range === key),
      onclick: () => { state.range = key; redraw(); },
    }, label)));

  const header = (crumb, title, sub, side) => h("div", { class: "head" },
    h("div", {}, h("div", { class: "crumb" }, crumb), h("h1", { class: "h1" }, title), h("div", { class: "sub" }, sub)), side);

  function table(columns, rows, emptyText) {
    if (!rows.length) return empty(emptyText[0], emptyText[1]);
    return h("div", { class: "table-wrap" }, h("table", { class: "table table--tight" },
      h("thead", {}, h("tr", {}, columns.map(([label, cls]) => h("th", { class: cls }, label)))),
      h("tbody", {}, rows.map((cells) => h("tr", {}, cells.map((c, i) => h("td", { class: columns[i][1] }, c)))))));
  }

  // ---------- charts ----------

  function frame(points, bucket, max, draw) {
    const W = 640, H = 200, left = 34, bottom = 22, top = 8;
    const innerW = W - left - 4, innerH = H - top - bottom, step = innerW / points.length;
    const top_ = Math.max(4, Math.ceil(max / 4) * 4);
    const y = (v) => top + innerH - (v / top_) * innerH;
    const svg = h("svg:svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img" });
    for (let i = 0; i <= 4; i += 2) {
      const v = (top_ / 4) * i;
      svg.append(h("svg:line", { class: "gridline", x1: left, x2: W - 4, y1: y(v), y2: y(v) }),
        h("svg:text", { x: left - 8, y: y(v) + 4, "text-anchor": "end" }, v));
    }
    const every = Math.ceil(points.length / 7);
    points.forEach((p, i) => {
      if ((points.length - 1 - i) % every === 0) {
        svg.append(h("svg:text", { x: left + step * i + step / 2, y: H - 6, "text-anchor": "middle" }, bucketLabel(p.t, bucket)));
      }
    });
    draw(svg, { left, step, y, base: y(0), top, innerH });
    return svg;
  }

  function barChart(series, bucket) {
    const max = Math.max(...series.map((p) => p.sent + p.failed + p.queued));
    if (!max) return h("div", { class: "empty-chart" }, "No messages were sent in this time.");
    return frame(series, bucket, max, (svg, g) => {
      series.forEach((p, i) => {
        const w = Math.min(g.step * 0.62, 34), x = g.left + g.step * i + (g.step - w) / 2;
        const group = h("svg:g", {}, h("svg:title", {}, `${bucketLabel(p.t, bucket)}: ${p.sent} sent, ${p.failed} failed, ${p.queued} waiting`),
          h("svg:rect", { class: "hit", x: g.left + g.step * i, y: g.top, width: g.step, height: g.innerH }));
        let base = g.base;
        for (const [key, cls] of [["sent", "bar-sent"], ["failed", "bar-failed"], ["queued", "bar-queued"]]) {
          if (!p[key]) continue;
          const height = g.base - g.y(p[key]);
          base -= height;
          group.append(h("svg:rect", { class: cls, x, y: base, width: w, height, rx: 2 }));
        }
        svg.append(group);
      });
    });
  }

  function lineChart(series, bucket, label) {
    if (!series.length) return h("div", { class: "empty-chart" }, "No readings yet. Queue depth is read from Google Cloud, so it shows only after deployment.");
    const max = Math.max(...series.map((p) => p.depth));
    return frame(series, bucket, max, (svg, g) => {
      const xy = series.map((p, i) => [g.left + g.step * i + g.step / 2, g.y(p.depth)]);
      const path = xy.map(([x, y], i) => `${i ? "L" : "M"}${x} ${y}`).join(" ");
      svg.append(h("svg:path", { class: "area", d: `${path} L${xy.at(-1)[0]} ${g.base} L${xy[0][0]} ${g.base} Z` }),
        h("svg:path", { class: "line", d: path }));
      series.forEach((p, i) => svg.append(h("svg:circle", { class: "dot", cx: xy[i][0], cy: xy[i][1], r: 3 },
        h("svg:title", {}, `${bucketLabel(p.t, bucket)}: ${p.depth} ${label}`))));
    });
  }

  // ---------- dashboard ----------

  const metric = (label, value, note, bad) => h("div", { class: `metric${bad ? " metric--bad" : ""}` },
    h("div", { class: "metric__label" }, label), h("div", { class: "metric__value" }, num(value)),
    note && h("div", { class: "metric__delta", style: "color:var(--ink-muted)" }, note));

  function alertRow(a) {
    return h("div", { class: `alert alert--${a.severity}` }, icon(a.severity === "critical" ? "ti-alert-octagon" : "ti-alert-triangle"),
      h("div", { class: "alert__body" }, h("div", { class: "alert__title" }, a.where ? `${a.title} · ${a.where}` : a.title),
        h("div", { class: "alert__detail" }, a.detail)),
      h("div", { class: "alert__time" }, `since ${when(a.opened_at)}`));
  }

  function healthCard(s) {
    const [kind, text] = { up: ["ok", "Healthy"], down: ["bad", "Down"], unknown: ["idle", "No data"] }[s.state];
    return h("div", { class: "metric" },
      h("div", { class: "health__top" }, h("span", { class: "health__name" }, NAMES[s.name]), pill(kind, text)),
      h("div", { class: "health__meta" }, h("strong", {}, s.uptime === null ? "–" : `${s.uptime}%`),
        `uptime${s.ms !== null ? ` · ${s.ms} ms` : ""}`));
  }

  function dashboardPage(d) {
    const { sms, email, whatsapp } = d.messages.channels;
    const total = (k) => sms[k] + email[k] + whatsapp[k];
    const work = d.work;
    const label = RANGES.find((r) => r[0] === d.range)[1];
    return [
      header("Observability", "Dashboard", "Is the app working, and what has it done.",
        h("div", { class: "updated" }, `Updated ${clock(d.generated_at)} · refreshes every 30 seconds`)),
      h("div", { class: "filters" }, rangeChips(render),
        select("Clinic", state.clinic, [["", "All clinics"], ...d.clinics.map((c) => [c.id, c.name])], (v) => { state.clinic = v; render(); })),

      h("h2", { class: "h2" }, "Open alerts"),
      d.alerts.length ? d.alerts.map(alertRow) : h("div", { class: "clear" }, icon("ti-circle-check"), "No open alerts"),

      h("h2", { class: "h2" }, "System health"),
      h("div", { class: "health" }, d.health.map(healthCard)),

      h("h2", { class: "h2" }, `Messages, last ${label}`),
      h("div", { class: "stats" },
        metric("SENT", total("sent") + total("delivered"), "accepted by the provider"),
        metric("DELIVERED", total("delivered"), "confirmed by a receipt"),
        metric("FAILED", total("failed"), "not sent or not delivered", total("failed") > 0),
        metric("REPLIES", d.messages.replies, "from patients")),
      h("div", { class: "grid" },
        h("div", { class: "card" }, h("div", { class: "card__head" }, h("span", { class: "card__name" }, `Sent per ${d.bucket}`),
          h("div", { class: "legend" }, h("span", {}, "Sent"), h("span", { class: "l-failed" }, "Failed"), h("span", { class: "l-queued" }, "Waiting"))),
          barChart(d.series, d.bucket)),
        h("div", { class: "card" }, h("div", { class: "card__head" }, h("span", { class: "card__name" }, "By channel")),
          table([["Channel"], ["Waiting", "num"], ["Sent", "num"], ["Delivered", "num"], ["Failed", "num"]],
            [["SMS", sms], ["Email", email], ["WhatsApp", whatsapp]].map(([name, c]) => [h("strong", {}, name), num(c.queued), num(c.sent + c.delivered), num(c.delivered),
              h("span", { class: c.failed ? "bad-num" : "" }, num(c.failed))]), ["", ""]))),

      h("h2", { class: "h2" }, "Work in progress"),
      h("div", { class: "stats" },
        metric("AI DRAFTS", work.drafts, work.fallbacks ? `${num(work.fallbacks)} used a template` : `written, last ${label}`),
        metric("AWAITING APPROVAL", work.awaiting, `${num(work.replies_awaiting)} are replies`),
        metric("LATE SENDS", work.late_sends, "approved, not sent", work.late_sends > 0),
        metric("DRAFTS STUCK", work.ai_stuck, `${num(work.writing)} being written`, work.ai_stuck > 0),
        metric("REPLIES UNREAD", work.replies_stuck, "the agent has not read them", work.replies_stuck > 0)),

      h("h2", { class: "h2" }, "Task queues"),
      d.queues.length ? h("div", { class: "grid" }, d.queues.map((q) => h("div", { class: "card" },
        h("div", { class: "card__head" }, h("span", { class: "card__name" }, q.name),
          h("span", { class: "card__note" }, q.depth === null ? "Depth not available" : `${num(q.depth)} waiting now`)),
        lineChart(q.series, d.bucket, "tasks")))) : empty("No queues are set up", "Set QUEUE_NAMES to watch queues."),

      h("h2", { class: "h2" }, "Jobs and clinic connections"),
      h("div", { class: "grid" },
        h("div", {}, table([["Job"], ["Last run"], ["Result"]],
          d.jobs.map((j) => [h("strong", {}, NAMES[j.name]), when(j.last_run),
            j.ok === null ? pill("idle", "Not seen yet") : j.ok ? pill("ok", "Succeeded") : pill("bad", "Failed")]), ["No jobs", ""])),
        h("div", {}, table([["Clinic"], ["System"], ["Last sync"], ["State"]],
          d.connections.map((c) => [c.clinic, c.provider, when(c.last_synced_at),
            c.status === "error" ? pill("bad", "Error") : pill("ok", "Active")]),
          ["No clinic connections", "Connected booking systems show here."]))),

      !state.clinic && [h("h2", { class: "h2" }, "Clinics"),
        table([["Clinic"], ["Sent", "num"], ["Failed", "num"], ["Replies", "num"], ["Open alerts", "num"]],
          d.clinic_rows.map((c) => [
            h("a", { href: "#dashboard", onclick: (e) => { e.preventDefault(); state.clinic = c.id; render(); window.scrollTo(0, 0); } }, c.name),
            num(c.sent), h("span", { class: c.failed ? "bad-num" : "" }, num(c.failed)), num(c.replies),
            c.alerts ? pill("bad", String(c.alerts)) : "0"]),
          ["No clinics yet", ""])],
    ];
  }

  // ---------- alerts ----------

  function ruleRow(rule, channels) {
    const save = h("button", { class: "table__btn", disabled: true }, "Save");
    const input = (value, label) => h("input", { class: "rule-input", type: "number", min: "0", value, "aria-label": `${rule.title}: ${label}`,
      oninput: () => { save.disabled = false; } });
    const toggle = (checked, label, off) => {
      const box = h("input", { type: "checkbox", checked, disabled: off, "aria-label": `${rule.title}: ${label}`, onchange: () => { save.disabled = false; } });
      return [h("label", { class: "switch", title: off ? `${label} is not set up` : label }, box, h("span", {})), box];
    };
    const threshold = input(rule.threshold, "threshold");
    const minutes = rule.has_window ? input(rule.window_minutes, "window in minutes") : null;
    const [onEl, on] = toggle(rule.enabled, "Rule on");
    const [slackEl, slack] = toggle(rule.slack, "Slack", !channels.slack);
    const [emailEl, email] = toggle(rule.email, "Email", !channels.email);
    save.addEventListener("click", async () => {
      save.disabled = true;
      try {
        await api(`/api/rules/${rule.key}`, { method: "PUT", body: JSON.stringify({
          threshold: threshold.value === "" ? -1 : Number(threshold.value), window_minutes: minutes ? Number(minutes.value) || null : null,
          enabled: on.checked, slack: slack.checked, email: email.checked }) });
        toast(`Saved: ${rule.title}`);
      } catch (e) { save.disabled = false; toast(e.message.startsWith("Request failed") ? "Check the numbers in this rule" : e.message, true); }
    });
    return [
      h("div", {}, h("div", { class: "table__name" }, rule.title),
        h("div", { class: "table__sub" }, `${rule.group} · ${rule.severity === "critical" ? "Critical" : "Warning"}`)),
      rule.unit ? h("div", {}, h("div", { class: "rule-field" }, rule.prefix && h("span", { class: "rule-unit" }, rule.prefix), threshold),
        h("span", { class: "rule-unit" }, rule.unit)) : h("span", { class: "rule-unit" }, "Any failure"),
      minutes ? h("div", {}, minutes, h("span", { class: "rule-unit" }, "minutes")) : "–",
      onEl, slackEl, emailEl, save,
    ];
  }

  function alertsPage(d) {
    const open = d.history.filter((a) => !a.resolved_at).length;
    const tab = (key, text) => h("button", { class: `tabs__item${state.tab === key ? " tabs__item--active" : ""}`, role: "tab",
      "aria-selected": String(state.tab === key), onclick: () => { state.tab = key; render(); } }, text);
    const test = h("button", { class: "table__btn table__btn--ghost", disabled: !d.channels.slack && !d.channels.email, onclick: async () => {
      test.disabled = true;
      try {
        const r = await api("/api/test-alert", { method: "POST" });
        r.errors.length ? toast(`Not sent: ${r.errors.join(", ")}`, true) : toast(`Test sent to ${r.sent.join(" and ")}`);
      } catch (e) { toast(e.message, true); }
      test.disabled = false;
    } }, "Send test alert");
    const change = async (path, email, done) => {
      try {
        await api(path, { method: "POST", body: JSON.stringify({ email }) });
        toast(done);
        render();
      } catch (e) { toast(e.message.startsWith("Request failed") ? "Enter a valid email address" : e.message, true); }
    };
    const address = h("input", { class: "input", type: "email", required: true, maxlength: "254", placeholder: "name@company.com", "aria-label": "Email address to add" });
    const people = h("div", { class: "card recipients" },
      h("div", { class: "card__head" }, h("span", { class: "card__name" }, "Who gets alert email"),
        !d.channels.sendgrid && h("span", { class: "card__note" }, "Email is not sent until SendGrid is set up")),
      d.recipients.length ? h("ul", { class: "recipients__list" }, d.recipients.map((p) => h("li", {},
        h("span", { class: "recipients__email" }, p.email),
        h("span", { class: "card__note" }, p.fixed ? "Set at deployment" : `Added by ${p.added_by}`),
        !p.fixed && h("button", { class: "table__btn table__btn--ghost", "aria-label": `Remove ${p.email}`,
          onclick: () => { if (window.confirm(`Stop alert email to ${p.email}?`)) change("/api/recipients/remove", p.email, "Removed"); } }, "Remove"))))
        : h("p", { class: "card__note" }, "No one yet. Add an address to get alerts by email."),
      h("form", { class: "recipients__add", onsubmit: (e) => { e.preventDefault(); change("/api/recipients", address.value.trim(), "Added"); } },
        address, h("button", { class: "table__btn", type: "submit" }, "Add")));
    return [
      header("Observability", "Alerts", "One message when a problem starts, one when it ends."),
      h("div", { class: "tabs", role: "tablist", style: "margin-top:24px" }, tab("rules", "Rules"), tab("history", `History${open ? ` · ${open} open` : ""}`)),
      state.tab === "rules" ? [
        h("div", { class: "channels" }, h("div", { class: "channels__list" }, "Alerts go to:",
          pill(d.channels.slack ? "ok" : "idle", d.channels.slack ? "Slack is set up" : "Slack is not set up"),
          pill(d.channels.email ? "ok" : "idle", d.channels.email ? "Email is set up" : "Email is not set up")), test),
        people,
        table([["Rule"], ["Alert when"], ["Within"], ["On"], ["Slack"], ["Email"], [""]],
          d.rules.map((r) => ruleRow(r, d.channels)), ["No rules", ""]),
      ] : table([["Alert"], ["Detail"], ["Started"], ["Ended"], ["Told"]],
        d.history.map((a) => [
          h("div", {}, h("div", { class: "table__name" }, a.title), h("div", { class: "table__sub" }, a.where || "All clinics")),
          a.detail, h("span", { class: "nowrap" }, when(a.opened_at)),
          a.resolved_at ? h("span", { class: "nowrap" }, when(a.resolved_at)) : pill(a.severity === "critical" ? "bad" : "warn", "Open"),
          a.sent.length ? a.sent.join(", ") : h("span", { class: "table__sub" }, a.notify_error || "Not sent")]),
        ["No alerts yet", "When a rule is broken, the alert and its history show here."]),
    ];
  }

  // ---------- logs ----------

  function logRows(events) {
    return events.map((e) => [
      h("span", { class: "nowrap" }, when(e.ts)),
      h("div", {}, h("div", { class: "table__name" }, EVENTS[e.name] || e.name), h("div", { class: "table__sub code" }, e.name)),
      pill(e.severity === "ERROR" || e.severity === "CRITICAL" ? "bad" : e.severity === "WARNING" ? "warn" : "idle", e.severity.toLowerCase()),
      e.service.replace(/^retention-[a-z]+-/, ""),
      e.clinic || "–",
      h("span", { class: "code" }, [e.channel, e.job && `${e.job} ${e.ok ? "ok" : "failed"}`, e.error].filter(Boolean).join(" · ") || "–"),
      e.link ? h("a", { href: e.link, target: "_blank", rel: "noopener noreferrer" }, "Open") : h("span", { class: "code", title: "Record id" }, e.ref ? e.ref.slice(0, 8) : "–"),
    ]);
  }

  function logsUrl(before) {
    const q = new URLSearchParams({ range: state.range });
    if (state.clinic) q.set("clinic", state.clinic);
    for (const [k, v] of Object.entries(state.logs)) if (v) q.set(k, v);
    if (before) q.set("before", before);
    return `/api/logs?${q}`;
  }

  function logsPage(d) {
    let events = d.events;
    const columns = [["Time"], ["Event"], ["Severity"], ["Service"], ["Clinic"], ["Detail"], ["Record"]];
    const holder = h("div", {}, table(columns, logRows(events), ["No events", "Nothing matches these filters. That is good news."]));
    const more = h("button", { class: "table__btn table__btn--ghost", style: `margin-top:16px;display:${d.more ? "inline-flex" : "none"}`, onclick: async () => {
      clearInterval(timer); // a refresh must not throw away the older rows being read
      try {
        const next = await api(logsUrl(events.at(-1).ts));
        events = events.concat(next.events);
        holder.replaceChildren(table(columns, logRows(events), ["No events", ""]));
        if (!next.more) more.style.display = "none";
      } catch (e) { toast(e.message, true); }
    } }, "Show older events");
    const filter = (label, key, all, values, names) => select(label, state.logs[key],
      [["", all], ...values.map((v) => [v, names?.[v] || v])], (v) => { state.logs[key] = v; render(); });
    return [
      header("Observability", "Logs", "Events the app reported. No names, numbers or message text are stored.",
        h("div", { class: "updated" }, `${num(d.total)} events`)),
      h("div", { class: "filters" }, rangeChips(render),
        select("Clinic", state.clinic, [["", "All clinics"], ...d.clinics.map((c) => [c.id, c.name])], (v) => { state.clinic = v; render(); }),
        filter("Service", "service", "All services", d.services),
        filter("Event", "name", "All events", d.names, EVENTS),
        filter("Severity", "severity", "All severities", ["INFO", "WARNING", "ERROR"])),
      holder, more,
    ];
  }

  // ---------- shell ----------

  const PAGES = {
    dashboard: { icon: "ti-layout-dashboard", text: "Dashboard", url: () => `/api/overview?range=${state.range}${state.clinic ? `&clinic=${state.clinic}` : ""}`, draw: dashboardPage, refresh: true },
    alerts: { icon: "ti-bell", text: "Alerts", url: () => "/api/alerts", draw: alertsPage, refresh: false }, // a refresh would wipe half-typed thresholds
    logs: { icon: "ti-list-details", text: "Logs", url: () => logsUrl(), draw: logsPage, refresh: true },
  };
  const current = () => (PAGES[location.hash.slice(1)] ? location.hash.slice(1) : "dashboard");

  function setOpenCount(n) {
    state.open = n;
    const el = document.getElementById("open-count");
    if (el) { el.textContent = n; el.style.display = n ? "" : "none"; }
  }

  function drawer(open) {
    document.querySelector(".sidebar")?.classList.toggle("sidebar--open", open);
    document.querySelector(".drawer-backdrop")?.classList.toggle("drawer-backdrop--open", open);
  }

  function shell() {
    const brand = () => h("div", { class: "brand" }, h("div", { class: "brand__mark" }, "∞"), h("div", { class: "brand__name" }, "avishkar"));
    root.replaceChildren(
      h("div", { class: "topbar" }, h("button", { class: "topbar__btn", "aria-label": "Open menu", onclick: () => drawer(true) }, icon("ti-menu-2")), brand()),
      h("div", { class: "drawer-backdrop", onclick: () => drawer(false) }),
      h("div", { class: "shell" },
        h("aside", { class: "sidebar" }, brand(),
          h("div", { class: "workspace" }, h("div", { class: "workspace__dot" }, "M"),
            h("div", { class: "workspace__text" }, h("div", { class: "workspace__name" }, "Retention monitor"),
              h("div", { class: "workspace__role" }, `Environment: ${state.me.env}`))),
          h("div", { class: "nav__label" }, "Observability"),
          Object.entries(PAGES).map(([key, p]) => h("a", { class: "nav__item", href: `#${key}`, "data-page": key }, icon(p.icon), p.text,
            key === "alerts" && h("span", { class: "nav__count", id: "open-count", style: "display:none" }))),
          h("div", { class: "nav__footer" }, h("button", { class: "workspace", style: "width:100%;border:none;cursor:pointer;text-align:left;font:inherit;margin:0",
            "aria-label": "Sign out", onclick: async () => { await api("/api/auth/logout", { method: "POST" }); state.me = null; showLogin(); } },
            h("div", { class: "workspace__dot" }, state.me.email[0].toUpperCase()),
            h("div", { class: "workspace__text" }, h("div", { class: "workspace__name", style: "overflow:hidden;text-overflow:ellipsis" }, state.me.email),
              h("div", { class: "workspace__role" }, "Sign out"))))),
        h("main", { class: "main" }, h("div", { class: "page page--active", id: "page" }))));
  }

  async function render(quiet) {
    if (!state.me) return;
    const key = current(), page = PAGES[key], turn = ++drawn;
    const target = document.getElementById("page");
    clearInterval(timer);
    drawer(false);
    for (const a of document.querySelectorAll("a.nav__item")) a.classList.toggle("nav__item--active", a.dataset.page === key);
    if (target.dataset.page !== key) {
      target.dataset.page = key;
      target.replaceChildren(h("div", { class: "skeleton", style: "height:120px;margin-bottom:16px" }), h("div", { class: "skeleton", style: "height:260px" }));
    }
    try {
      const data = await api(page.url());
      if (turn !== drawn) return;
      const y = window.scrollY;
      target.replaceChildren(...page.draw(data).flat(Infinity).filter(Boolean));
      if (quiet === true) window.scrollTo(0, y);
      if (key === "dashboard" && !state.clinic) setOpenCount(data.alerts.length);
      if (key === "alerts") setOpenCount(data.history.filter((a) => !a.resolved_at).length);
    } catch (e) {
      if (turn !== drawn || !state.me) return;
      if (quiet === true) toast(`Could not refresh: ${e.message}`, true); // keep the last good data on screen
      else target.replaceChildren(h("div", { class: "state state--error", role: "alert" },
        h("div", { class: "state__title" }, "Could not load this page"), e.message,
        h("div", {}, h("button", { class: "table__btn", onclick: () => render() }, "Try again"))));
    }
    if (page.refresh) timer = setInterval(() => { if (!document.hidden && document.activeElement?.tagName !== "SELECT") render(true); }, 30000);
  }

  // ---------- sign in ----------

  async function showLogin() {
    clearInterval(timer);
    drawn++;
    const config = await fetch("/api/auth/config").then((r) => r.json()).catch(() => null);
    const error = h("div", { class: "state state--error", role: "alert", style: "display:none;margin-top:16px;padding:12px" });
    const fail = (message) => { error.textContent = message; error.style.display = ""; };
    const card = h("div", { class: "login__card" },
      h("div", { class: "brand" }, h("div", { class: "brand__mark" }, "∞"), h("div", { class: "brand__name" }, "avishkar")),
      h("h1", { class: "h1" }, "Sign in"), h("p", { class: "login__tag" }, "Retention monitor · team only"));
    root.replaceChildren(h("div", { class: "login" }, card));
    if (!config) { card.append(error); return fail("The monitor is not answering. Reload the page."); }

    if (config.mode === "dev") {
      const email = h("input", { class: "input", type: "email", value: "owner@radiance.test", autocomplete: "username" });
      card.append(h("form", { onsubmit: async (e) => {
        e.preventDefault();
        try { await api("/api/auth/dev-login", { method: "POST", body: JSON.stringify({ email: email.value }) }); start(); } catch (x) { fail(x.message); }
      } }, h("label", { class: "field" }, "Email (local sign-in)", email), h("button", { class: "table__btn", type: "submit" }, "Sign in")), error);
      return;
    }
    function secondStep(mfa) {
      error.style.display = "none";
      const code = h("input", { class: "input", inputmode: "numeric", autocomplete: "one-time-code", maxlength: "10", required: "" });
      const form = h("form", { onsubmit: async (e) => {
        e.preventDefault();
        try { await api("/api/auth/mfa", { method: "POST", body: JSON.stringify({ ticket: mfa.ticket, code: code.value }) }); start(); } catch (x) { fail(x.message); }
      } },
        mfa.step === "enroll" ? h("div", null,
          h("p", null, "Scan this with an authenticator app, then type the 6-digit code."),
          h("img", { src: mfa.qr, alt: "QR code for your authenticator app", style: "display:block;margin:0 auto" }),
          h("p", { style: "word-break:break-all" }, "Or type this key: " + mfa.secret)) : null,
        h("label", { class: "field" }, "Code from your authenticator app", code),
        h("button", { class: "table__btn", type: "submit" }, "Sign in"),
        h("button", { class: "table__btn table__btn--ghost", type: "button", onclick: showLogin }, "Start again"));
      button.replaceWith(form);
      code.focus();
    }
    const button = h("div", { style: "display:flex;justify-content:center;min-height:44px" });
    card.append(button, error);
    const script = h("script", { src: "https://accounts.google.com/gsi/client" });
    script.onload = () => {
      window.google.accounts.id.initialize({ client_id: config.google_client_id, callback: async ({ credential }) => {
        try {
          const res = await api("/api/auth/google", { method: "POST", body: JSON.stringify({ credential }) });
          if (res.mfa) secondStep(res.mfa); else start();
        } catch (x) { fail(x.message); }
      } });
      window.google.accounts.id.renderButton(button, { theme: "outline", size: "large", width: 320 });
    };
    script.onerror = () => fail("Google sign-in did not load.");
    document.head.append(script);
  }

  async function start() {
    try { state.me = await api("/api/me"); } catch { return showLogin(); }
    shell();
    await render();
    if (current() === "logs") api("/api/alerts").then((d) => setOpenCount(d.history.filter((a) => !a.resolved_at).length)).catch(() => {});
  }

  window.addEventListener("hashchange", () => { window.scrollTo(0, 0); render(); });
  start();
})();
