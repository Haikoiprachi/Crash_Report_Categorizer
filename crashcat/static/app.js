"use strict";

const $ = (id) => document.getElementById(id);
const STATUS_LETTER = { new: "N", ongoing: "O", back: "B", quiet: "Q" };

let state = { files: [], issues: [], as_of: null };
let openIssue = null;

async function api(path, options) {
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || response.statusText);
  return body;
}

function element(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else node[key] = value;
  }
  node.append(...children);
  return node;
}

function say(text, isError = false) {
  const message = $("message");
  message.textContent = text;
  message.className = isError ? "error" : "";
}

const number = (n) => n.toLocaleString();
const when = (iso) => iso.replace("T", " ").slice(0, 16);

function badge(status) {
  return element("span", { class: `badge ${status}`, textContent: status });
}

function historyStrip(history) {
  const list = element("ul", { class: "history", ariaLabel: "Status in each file" });
  history.forEach((status, index) => {
    const label = `Week ${index + 1}: ${status || "not seen yet"}`;
    const item = element("li", {
      class: status || "none",
      textContent: status ? STATUS_LETTER[status] : "–",
      title: label,
    });
    item.setAttribute("aria-label", label);
    list.append(item);
  });
  return list;
}

function renderFiles() {
  $("files-section").hidden = state.files.length === 0;
  const body = $("files-table").tBodies[0];
  body.replaceChildren(...state.files.map((f) => {
    const invalid = Object.entries(f.invalid_reasons).map(([k, v]) => `${k}: ${v}`).join("; ");
    return element("tr", {},
      element("th", { scope: "row", textContent: f.name }),
      element("td", { class: "num", textContent: number(f.added) }),
      element("td", { class: "num", textContent: number(f.duplicates) }),
      element("td", { class: "num", textContent: number(f.invalid), title: invalid }),
      element("td", { class: "num", textContent: number(f.new_issues) }),
      element("td", { class: "num", textContent: number(f.merged_issues) }));
  }));
}

function renderPicker() {
  const picker = $("week-picker");
  picker.hidden = state.files.length < 2;
  const select = $("as-of");
  select.replaceChildren(...state.files.map((f, i) =>
    element("option", { value: String(i), textContent: `${f.name} (week ${i + 1})` })));
  if (state.as_of !== null) select.value = String(state.as_of);
}

function renderIssues() {
  const has = state.issues.length > 0;
  $("issues-table").hidden = !has;
  $("empty").hidden = has;
  $("issues-summary").textContent = has
    ? `${state.issues.length} issues, most affected users first. "Now" means the selected file.`
    : "";
  const body = $("issues-table").tBodies[0];
  body.replaceChildren(...state.issues.map((issue) => {
    const open = element("button", { type: "button", class: "link", textContent: issue.title });
    open.setAttribute("aria-label", `${issue.title}, issue ${issue.id}. Show details`);
    open.addEventListener("click", () => showIssue(issue.id));
    return element("tr", {},
      element("td", { class: "num", textContent: String(issue.rank) }),
      element("th", { scope: "row", class: "title" }, open,
        element("div", { class: "id", textContent: issue.id })),
      element("td", {}, badge(issue.status)),
      element("td", { class: "num", textContent: `${number(issue.users_now)} / ${number(issue.users_total)}` }),
      element("td", { class: "num", textContent: `${number(issue.reports_now)} / ${number(issue.reports_total)}` }),
      element("td", { textContent: issue.releases.join(", ") }),
      element("td", {}, historyStrip(issue.history)));
  }));
}

function render() {
  renderFiles();
  renderPicker();
  renderIssues();
}

async function refresh() {
  state = await api("/api/state");
  render();
  if (openIssue && state.issues.some((i) => i.id === openIssue)) await showIssue(openIssue, false);
  else closeDetail();
}

async function changeWeek() {
  state = await api(`/api/state?as_of=${$("as-of").value}`);
  renderIssues();
  if (openIssue) await showIssue(openIssue, false);
}

async function importFiles(event) {
  event.preventDefault();
  const files = [...$("files").files].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  const form = event.target.querySelector("button[type=submit]");
  form.disabled = true;
  try {
    for (const [index, file] of files.entries()) {
      say(`Importing ${file.name} (${index + 1} of ${files.length})…`);
      const result = await api(`/api/files?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
      state = result;
      render();
      var last = result.summary;
    }
    say(summaryText(last, files.length));
    $("files").value = "";
    $("issues-heading").focus();
  } catch (error) {
    say(`Import failed: ${error.message}`, true);
  } finally {
    form.disabled = false;
  }
}

function summaryText(summary, count) {
  const prefix = count > 1 ? `Imported ${count} files. Last file, ` : "";
  if (summary.already_imported) return `${prefix}${summary.name}: already imported, nothing changed.`;
  return `${prefix}${summary.name}: ${number(summary.added)} reports added, ${number(summary.duplicates)} duplicates, ` +
    `${number(summary.invalid)} invalid, ${summary.new_issues} new issues.`;
}

async function resetAll() {
  if (!confirm("Delete all imported data?")) return;
  state = await api("/api/reset", { method: "POST" });
  openIssue = null;
  render();
  closeDetail();
  say("All data cleared.");
}

async function showIssue(id, moveFocus = true) {
  try {
    const query = state.as_of === null ? "" : `?as_of=${state.as_of}`;
    const issue = await api(`/api/issues/${encodeURIComponent(id)}${query}`);
    openIssue = id;
    renderDetail(issue, moveFocus);
  } catch (error) {
    closeDetail();
    say(error.message, true);
  }
}

function renderDetail(issue, moveFocus) {
  $("detail").hidden = false;
  $("detail-heading").textContent = `${issue.id}: ${issue.title}`;
  const facts = [
    ["Status", issue.status], ["Rank score", issue.impact.toFixed(2)],
    ["Users now / total", `${number(issue.users_now)} / ${number(issue.users_total)}`],
    ["Reports now / total", `${number(issue.reports_now)} / ${number(issue.reports_total)}`],
    ["First seen", when(issue.first_seen)], ["Last seen", when(issue.last_seen)],
    ["Releases", issue.releases.join(", ")],
  ];
  $("detail-facts").replaceChildren(...facts.flatMap(([k, v]) =>
    [element("dt", { textContent: k }), element("dd", { textContent: v })]));
  $("detail-trace").textContent = issue.example.trace;
  $("reports-table").tBodies[0].replaceChildren(...issue.reports.map((r) =>
    element("tr", {},
      element("th", { scope: "row", textContent: r.id }),
      element("td", { textContent: when(r.time) }),
      element("td", { textContent: r.release }),
      element("td", { textContent: r.user || "(none)" }),
      element("td", { textContent: r.crashed ? "yes" : "no" }),
      element("td", { textContent: r.device }))));
  $("reports-note").textContent = issue.reports_total_listed < issue.reports_total
    ? `Showing the first ${number(issue.reports_total_listed)} of ${number(issue.reports_total)} reports.` : "";
  if (moveFocus) {
    $("detail").scrollIntoView();
    $("detail-heading").focus();
  }
}

function closeDetail() {
  const wasOpen = !$("detail").hidden;
  openIssue = null;
  $("detail").hidden = true;
  if (wasOpen) $("issues-heading").focus();
}

$("import-form").addEventListener("submit", importFiles);
$("reset").addEventListener("click", resetAll);
$("as-of").addEventListener("change", changeWeek);
$("close-detail").addEventListener("click", closeDetail);
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("detail").hidden) closeDetail(); });
refresh().catch((error) => say(`Could not load data: ${error.message}`, true));
