// Version histories from the Guild Wars 2 Wiki (/api/history/<doc>,
// written by fetch_history.py): shared by the Changes page and
// the build pages.
//
// Every kept line carries
//   kind   "number" (a change with a number), "other" (no number: shown on
//          request) or "heading" (a skill name over its own lines)
//   dir    1 buff, -1 nerf, 0 neither / unclear (read from the wording)
//   modes  the game modes it applies to, null = every mode
// Bug fixes and cosmetic lines were dropped when the documents were written.
// The arrows of an icon show the last update with a visible change in the
// chosen game mode; a gold ring: that update is the latest one in the data.

const GW2H = (() => {
  const MODE_LABEL = { pve: "PvE", wvw: "WvW", pvp: "PvP", all: "All modes" };
  const VERDICT_LABEL = { buff: "Buff", nerf: "Nerf", adjusted: "Adjusted" };
  const DIR_VERDICT = { 1: "buff", "-1": "nerf", 0: "adjusted" };
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  // what to show, remembered in this browser
  const prefs = { mode: "pve", other: false };
  try { Object.assign(prefs, JSON.parse(localStorage.getItem("gw2-history") || "{}")); } catch { /* defaults */ }
  if (!(prefs.mode in MODE_LABEL)) prefs.mode = "pve";
  function savePrefs() { try { localStorage.setItem("gw2-history", JSON.stringify(prefs)); } catch { /* not kept */ } }

  // small element builder: h("span", {class: "x", text: "y"}, child, ...)
  function h(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "html") node.innerHTML = value;      // only for the documents' own escaped HTML
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : value);
    }
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  const docs = {};
  function loadDoc(name) {
    const key = String(name).toLowerCase();
    return (docs[key] ||= fetch(`/api/history/${encodeURIComponent(key)}`)
      .then((r) => (r.ok ? r.json() : null)).catch(() => null));
  }

  function formatDate(date) {
    const m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(date || "");
    return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : (date || "");
  }
  const updateUrl = (date) => `https://wiki.guildwars2.com/wiki/Game_updates/${date}`;

  // ---------- which lines are shown ----------

  function inMode(node) {
    return prefs.mode === "all" || !node.modes || node.modes.includes(prefs.mode);
  }
  function visibleNodes(nodes) {
    const out = [];
    for (const n of nodes || []) {
      if (!inMode(n)) continue;
      const children = visibleNodes(n.children);
      if (n.kind === "heading" && !children.length) continue;
      if (n.kind === "other" && !prefs.other && !children.length) continue;
      out.push({ ...n, children, hiddenSelf: n.kind === "other" && !prefs.other });
    }
    return out;
  }
  function dirsOf(nodes, found = []) {
    for (const n of nodes) {
      if (!n.hiddenSelf && n.kind !== "heading" && n.dir !== null && n.dir !== undefined) found.push(n.dir);
      dirsOf(n.children || [], found);
    }
    return found;
  }
  function combine(dirs) {
    if (!dirs.length) return null;
    if (dirs.every((d) => d === 1)) return "buff";
    if (dirs.every((d) => d === -1)) return "nerf";
    return "adjusted";
  }
  /** The updates as shown, each with the verdict of what is left. */
  function visiblePatches(entry) {
    return (entry?.patches || []).map((p) => {
      const changes = visibleNodes(p.changes);
      return { ...p, changes, verdict: combine(dirsOf(changes)) };
    }).filter((p) => p.changes.length);
  }
  /** The last update with a shown change: {verdict, date, current, patch, recent}, or null. */
  function lastChange(entry, latest) {
    const shown = visiblePatches(entry).filter((p) => p.date);
    if (!shown.length) return null;
    const p = shown[0];
    return { verdict: p.verdict || "adjusted", date: p.date, current: Boolean(latest) && p.date === latest, patch: p,
             recent: shown.slice(1, 6).map((x) => ({ date: x.date, verdict: x.verdict || "adjusted" })) };
  }

  // ---------- drawing ----------

  const SVG_NS = "http://www.w3.org/2000/svg";
  const ARROW_PATHS = { buff: "M6 2 11 10H1Z", nerf: "M6 10 1 2h10Z",
                        adjusted: "M1 6 4.5 2.5V5h3V2.5L11 6 7.5 9.5V7h-3v2.5Z" };
  function arrowGlyph(verdict) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 12 12");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", ARROW_PATHS[verdict] || ARROW_PATHS.adjusted);
    path.setAttribute("fill", "currentColor");
    svg.append(path);
    return svg;
  }
  function dirMark(node) {
    if (node.kind === "heading" || node.dir === null || node.dir === undefined) return null;
    const v = DIR_VERDICT[node.dir];
    return h("span", { class: `h-dirmark ${v}`, title: VERDICT_LABEL[v] }, arrowGlyph(v));
  }
  function verdictChip(verdict) {
    return verdict ? h("span", { class: `h-chip ${verdict}` }, arrowGlyph(verdict), VERDICT_LABEL[verdict]) : null;
  }
  function modeTags(node) {
    if (!node.modes) return null;
    return h("span", { class: "h-modes" }, node.modes.map((m) => h("span", { class: `h-mode ${m}`, text: MODE_LABEL[m] })));
  }
  /** One change line with its sub-lines. */
  function lineNode(node) {
    const own = node.hiddenSelf ? null : [dirMark(node), h("span", { class: node.kind === "heading" ? "head" : "", html: node.html }), modeTags(node)];
    return h("li", { class: node.hiddenSelf ? "h-collapsed" : "" }, own,
      node.children.length ? h("ul", {}, node.children.map(lineNode)) : null);
  }
  /** One update: its date (a link to the wiki's game-update page), verdict and lines. */
  function patchNode(p, latest) {
    const date = p.date ? h("a", { href: updateUrl(p.date), target: "_blank", rel: "noopener", text: formatDate(p.date) })
                        : h("span", { text: p.section || "Undated" });
    return h("article", { class: `h-patch ${p.date && p.date === latest ? "current" : ""}` },
      h("h3", {}, date, verdictChip(p.verdict),
        p.date && p.date === latest ? h("span", { class: "h-badge", text: "latest update" }) : null,
        p.note ? h("span", { class: "h-note", html: p.note }) : null),
      h("ul", {}, p.changes.map(lineNode)));
  }

  // ---------- tooltip: any element with a tip builder; hover or keyboard focus ----------

  const TIPS = new WeakMap();
  let tipNode = null;
  function withTip(node, build) { TIPS.set(node, build); node.classList.add("h-has-tip"); return node; }
  function showTip(target) {
    const build = TIPS.get(target);
    if (!build) return;
    if (!tipNode) { tipNode = h("div", { class: "h-tip", role: "tooltip" }); document.body.append(tipNode); }
    tipNode.replaceChildren(...[build()].flat(Infinity).filter(Boolean));
    tipNode.hidden = false;
    const box = target.getBoundingClientRect();
    const tip = tipNode.getBoundingClientRect();
    const left = Math.min(window.innerWidth - tip.width - 8, Math.max(8, box.left + box.width / 2 - tip.width / 2));
    let top = box.top - tip.height - 8;
    if (top < 8) top = box.bottom + 8;
    tipNode.style.left = `${left}px`;
    tipNode.style.top = `${top}px`;
  }
  function hideTip() { if (tipNode) tipNode.hidden = true; }
  for (const type of ["mouseover", "focusin"]) {
    document.addEventListener(type, (event) => {
      const target = event.target.closest?.(".h-has-tip");
      if (target) showTip(target); else hideTip();
    });
  }
  document.addEventListener("scroll", hideTip, true);

  /** The tooltip of an arrow: the last update's lines and the ones before it. */
  function changeTip(name, last) {
    return [h("b", { class: "t", text: name }), changeBody(last)];
  }
  function changeBody(last) {
    const lines = last.patch.changes;
    return [
      h("div", { class: "h-tip-line" }, verdictChip(last.verdict), " on ", h("b", { text: formatDate(last.date) }),
        last.current ? h("span", { class: "k", text: " (the latest update)" }) : null),
      h("ul", { class: "h-tip-lines" }, lines.slice(0, 6).map(lineNode),
        lines.length > 6 ? h("li", { class: "k", text: `… and ${lines.length - 6} more` }) : null),
      last.recent.length ? h("div", { class: "k h-earlier" }, "Before: ",
        last.recent.map((r) => h("span", { class: `h-dirmark ${r.verdict}`, title: VERDICT_LABEL[r.verdict] }, arrowGlyph(r.verdict), formatDate(r.date)))) : null,
      h("div", { class: "k" }, `${MODE_LABEL[prefs.mode]}${prefs.mode === "all" ? "" : " changes"}, read from the wording of the wiki's version history.`),
    ];
  }

  /** The arrow for one entry, or null when nothing shown ever changed. */
  function badge(entry, latest, href) {
    const last = lastChange(entry, latest);
    if (!last) return null;
    const node = h(href ? "a" : "span", { class: `h-arrow ${last.verdict} ${last.current ? "now" : ""}`, href, tabindex: href ? null : 0,
      role: href ? null : "img", "aria-label": `${entry.name}: ${VERDICT_LABEL[last.verdict]} on ${formatDate(last.date)}` },
      arrowGlyph(last.verdict));
    return withTip(node, () => changeTip(entry.name, last));
  }
  /** The tooltip of a trait or skill icon (in place of its plain title):
   *  name, a sub line, the description, then the last change in the chosen
   *  game mode. base = {name, sub, desc}; entry may be missing (no history). */
  function iconTip(node, entry, latest, base = {}) {
    node.removeAttribute("title");
    if (!node.matches("a, button, input, [tabindex]")) node.tabIndex = 0;   // keyboard and touch: focus shows it
    return withTip(node, () => {
      const last = entry ? lastChange(entry, latest) : null;
      return [
        h("b", { class: "t", text: base.name || entry?.name || "" }),
        base.sub ? h("div", { class: "k", text: base.sub }) : null,
        base.desc ? h("div", { class: "h-desc", text: base.desc }) : null,
        entry ? h("div", { class: "h-tip-history" },
          last ? changeBody(last)
               : h("div", { class: "k", text: `No ${prefs.other ? "" : "number "}change in ${MODE_LABEL[prefs.mode]} on the wiki.` }))
          : null,
      ];
    });
  }
  /** iconTip with name and description from a "Name (sub)\n\nDescription" title. */
  function iconTipFromTitle(node, entry, latest) {
    const [head, ...rest] = (node.title || "").split("\n\n");
    const match = /^(.*?) \(([^()]*)\)$/.exec(head);
    return iconTip(node, entry, latest, { name: match ? match[1] : head, sub: match ? match[2] : "", desc: rest.join("\n\n") });
  }

  /** An icon with its arrow in the top right corner. */
  function withBadge(iconNode, entry, latest, href) {
    const arrow = entry ? badge(entry, latest, href) : null;
    return arrow ? h("span", { class: "h-wrap" }, iconNode, arrow) : iconNode;
  }

  /** Every entry of a document by id ("skill:5734", "trait:1503", "item:24615") and by name. */
  function index(doc) {
    const byId = new Map();
    const byName = new Map();
    for (const group of doc?.groups || []) for (const section of group.sections) for (const entry of section.entries) {
      byId.set(entry.id, entry);
      byName.set(entry.name.toLowerCase(), entry);
    }
    return { byId, byName };
  }

  return { MODE_LABEL, VERDICT_LABEL, prefs, savePrefs, h, loadDoc, formatDate, updateUrl, visiblePatches,
           lastChange, arrowGlyph, verdictChip, patchNode, lineNode, withTip, badge, withBadge, iconTip, iconTipFromTitle, index };
})();
