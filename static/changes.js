// The Changes page: every skill, trait, rune, sigil, relic, boon and
// condition with its version history from the Guild Wars 2 Wiki.
//   /changes?doc=Elementalist&id=skill:5734
// One document per profession (skills, profession mechanics, weapon skills,
// traits), one for equipment (runes, sigils, relics), one for boons and
// conditions. Without a selection the side panel lists the recent updates.

const { h, prefs } = GW2H;
const DOCS = [...PROFESSION_ORDER.map((p) => [p, p]), ["equipment", "Equipment"], ["effects", "Boons & conditions"]];
const RECENT_UPDATES = 4;

const params = new URLSearchParams(location.search);
const state = { doc: null, id: params.get("id"), doc_data: null, query: "" };
{
  const wanted = (params.get("doc") || "").toLowerCase();
  let remembered = "";
  try { remembered = localStorage.getItem("gw2-changes-doc") || ""; } catch { /* none */ }
  state.doc = (DOCS.find(([key]) => key.toLowerCase() === wanted) || DOCS.find(([key]) => key === remembered) || DOCS[0])[0];
}

function applyTheme(profession) {
  if (profession) document.documentElement.dataset.profession = profession;
  else delete document.documentElement.dataset.profession;
  syncThemeColor();
}

function writeUrl() {
  const query = new URLSearchParams({ doc: state.doc });
  if (state.id) query.set("id", state.id);
  history.replaceState(null, "", `${location.pathname}?${query}`);
}

/** Replace a node's children (arrays flattened, null left out). */
const fill = (node, ...children) => node.replaceChildren(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
const fold = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const entryHref = (entry) => `/changes?doc=${encodeURIComponent(state.doc)}&id=${encodeURIComponent(entry.id)}`;

function icon(src, cls = "") {
  return src ? h("img", { class: `h-icon ${cls}`, src, alt: "", loading: "lazy" }) : h("span", { class: `h-icon blank ${cls}` });
}

// ---------- the pickers ----------

function renderPicker() {
  const box = document.getElementById("doc-picker");
  fill(box, ...DOCS.map(([key, label]) => {
    const isProfession = PROFESSION_ORDER.includes(key);
    return h("button", { type: "button", role: "tab", class: `doc-button ${key === state.doc ? "active" : ""}`,
      "aria-selected": String(key === state.doc), title: label,
      onclick: () => { if (key !== state.doc) { state.doc = key; state.id = null; load(); } } },
      isProfession ? h("img", { src: `/icons/tango_${key}.png`, alt: "" }) : null,
      h("span", { text: label }));
  }));
}

function renderModes() {
  const box = document.getElementById("mode-filter");
  fill(box, ...Object.entries(GW2H.MODE_LABEL).map(([key, label]) =>
    h("button", { type: "button", class: key === prefs.mode ? "active" : "",
      onclick: () => { prefs.mode = key; GW2H.savePrefs(); renderModes(); render(); } }, label)));
  const other = document.getElementById("other-toggle");
  other.checked = prefs.other;
}
document.getElementById("other-toggle").addEventListener("change", (event) => {
  prefs.other = event.target.checked;
  GW2H.savePrefs();
  render();
});
document.getElementById("search").addEventListener("input", (event) => {
  state.query = fold(event.target.value.trim());
  renderList();
});

// ---------- the list ----------

function matches(entry) {
  return !state.query || [entry.name, entry.sub, entry.desc].some((text) => fold(text).includes(state.query));
}

function renderList() {
  const box = document.getElementById("list");
  const doc = state.doc_data;
  if (!doc) {
    fill(box, h("p", { class: "hint", text: "The version histories have not been downloaded yet." }));
    return;
  }
  const blocks = [];
  for (const group of doc.groups) {
    const sections = group.sections.map((section) => {
      const shown = section.entries.filter(matches);
      if (!shown.length) return null;
      return h("div", { class: "h-section" },
        section.label ? h("h3", {}, section.icon ? icon(section.icon, "small") : null, section.label) : null,
        h("div", { class: "h-grid" }, shown.map((entry) => {
          const button = h("a", { class: `h-entry ${entry.id === state.id ? "on" : ""} ${entry.patches.length ? "" : "unchanged"}`,
            href: entryHref(entry), "aria-label": entry.name,
            onclick: (event) => { event.preventDefault(); select(entry.id); } },
          GW2H.withBadge(icon(entry.icon), entry, doc.latest));
          return GW2H.withTip(button, () => [h("b", { class: "t", text: entry.name }),
            entry.sub ? h("div", { class: "k", text: entry.sub }) : null,
            entry.desc ? h("div", { class: "h-desc", text: entry.desc }) : null]);
        })));
    }).filter(Boolean);
    if (sections.length) blocks.push(h("div", { class: "h-group" }, h("h2", { text: group.label }), sections));
  }
  fill(box, ...(blocks.length ? blocks : [h("p", { class: "hint", text: "Nothing matches the search." })]));
}

function findEntry(id) {
  for (const group of state.doc_data?.groups || []) for (const section of group.sections) {
    const entry = section.entries.find((e) => e.id === id);
    if (entry) return { entry, group, section };
  }
  return null;
}

function select(id) {
  state.id = id;
  writeUrl();
  renderList();
  renderDetail();
  if (window.matchMedia("(max-width: 900px)").matches) document.getElementById("detail").scrollIntoView({ behavior: "smooth" });
}

// ---------- the side panel ----------

function source(entry) {
  return h("p", { class: "h-source" }, "Source: ",
    h("a", { href: entry.url, target: "_blank", rel: "noopener", text: "Guild Wars 2 Wiki" }),
    ` (GFDL 1.3), checked ${GW2H.formatDate(new Date(state.doc_data.fetched * 1000).toISOString().slice(0, 10))}.`);
}

function renderDetail() {
  const box = document.getElementById("detail");
  const found = state.id ? findEntry(state.id) : null;
  document.querySelector(".changes-layout").classList.toggle("has-selection", Boolean(found));
  if (!found) { renderRecent(box); return; }
  const { entry, group, section } = found;
  document.title = `${entry.name} — Changes — GW2`;
  const shown = GW2H.visiblePatches(entry);
  const where = [group.label, section.label, entry.sub].filter(Boolean).filter((x, i, all) => all.indexOf(x) === i);
  let body;
  if (entry.missing) {
    body = h("p", { class: "hint" }, "The wiki has no page for this one. ", h("a", { href: entry.url, target: "_blank", rel: "noopener", text: "Search the wiki" }));
  } else if (!entry.patches.length) {
    body = h("p", { class: "hint", text: section.label === "" && group.label === "Sigils"
      ? "No change with numbers found in the game updates that name this sigil."
      : "No balance change with numbers on the wiki since its release (bug fixes and cosmetic changes are left out)." });
  } else if (!shown.length) {
    body = h("p", { class: "hint", text: `No ${prefs.other ? "" : "number "}changes in ${GW2H.MODE_LABEL[prefs.mode]}. Try another game mode${prefs.other ? "" : " or switch on changes without numbers"}.` });
  } else {
    body = shown.map((p) => GW2H.patchNode(p, state.doc_data.latest));
  }
  fill(box, 
    h("button", { type: "button", class: "h-close", "aria-label": "Back to the recent updates", text: "×",
      onclick: () => { state.id = null; writeUrl(); renderList(); renderDetail(); } }),
    h("div", { class: "h-head" }, GW2H.withBadge(icon(entry.icon, "big"), entry, state.doc_data.latest),
      h("div", {}, h("h2", { text: entry.name }), h("div", { class: "hint", text: where.join(" · ") }))),
    entry.desc ? h("p", { class: "h-desc", text: entry.desc }) : null,
    h("h3", { class: "h-title", text: "Version history" }),
    body,
    source(entry));
}

/** Without a selection: the last few updates and what they changed in this document. */
function renderRecent(box) {
  const doc = state.doc_data;
  document.title = `Changes — ${DOCS.find(([key]) => key === state.doc)[1]} — GW2`;
  if (!doc) { fill(box, ); return; }
  const byDate = new Map();
  for (const group of doc.groups) for (const section of group.sections) for (const entry of section.entries) {
    for (const p of GW2H.visiblePatches(entry)) {
      if (!p.date) continue;
      if (!byDate.has(p.date)) byDate.set(p.date, []);
      if (!byDate.get(p.date).some((x) => x.entry.id === entry.id)) byDate.get(p.date).push({ entry, patch: p });
    }
  }
  const dates = [...byDate.keys()].sort().reverse().slice(0, RECENT_UPDATES);
  fill(box, 
    h("h2", { text: "Recent updates" }),
    h("p", { class: "hint", text: `${GW2H.MODE_LABEL[prefs.mode]}${prefs.other ? ", all changes" : ", changes with numbers"}. Pick an icon for its whole history.` }),
    dates.length ? dates.map((date) => h("article", { class: `h-patch ${date === doc.latest ? "current" : ""}` },
      h("h3", {}, h("a", { href: GW2H.updateUrl(date), target: "_blank", rel: "noopener", text: GW2H.formatDate(date) }),
        date === doc.latest ? h("span", { class: "h-badge", text: "latest update" }) : null),
      h("ul", { class: "h-recent" }, byDate.get(date).map(({ entry, patch }) => h("li", {},
        h("a", { class: "h-recent-name", href: entryHref(entry), onclick: (event) => { event.preventDefault(); select(entry.id); } },
          icon(entry.icon, "small"), entry.name, GW2H.verdictChip(patch.verdict)),
        h("ul", {}, patch.changes.map(GW2H.lineNode)))))))
      : h("p", { class: "hint", text: "No changes in this game mode." }));
}

function render() {
  renderList();
  renderDetail();
}

async function load() {
  try { localStorage.setItem("gw2-changes-doc", state.doc); } catch { /* not kept */ }
  applyTheme(PROFESSION_ORDER.includes(state.doc) ? state.doc : "");
  writeUrl();
  renderPicker();
  const doc = state.doc;
  fill(document.getElementById("list"), h("p", { class: "hint", text: "Loading …" }));
  const data = await GW2H.loadDoc(doc);
  if (doc !== state.doc) return;
  state.doc_data = data;
  render();
}

renderModes();
load();
