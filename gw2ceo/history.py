"""What has a version history, and the documents the Changes page reads.

    one per profession   skills (healing, utility, elite), profession mechanics,
                         weapon skills by weapon, traits by specialization
    equipment            runes, sigils, relics
    effects              boons and conditions

Professions, skills and traits come from the GW2 API cache (assets/api-cache,
the same data the builds use), their wiki pages from the wiki's own id lookup
(wiki.titles_by_game_id). Runes, relics, boons and conditions are the members
of the wiki's categories; sigils, which have no history on their pages, are
looked up in the dated game-update pages that name a sigil.

    write(offline=False)   look up titles, sweep the wiki, write assets/history/*.json
    write(offline=True)    only re-parse the cached pages (after changing the parser)

Two copies of the documents:

    OUT    assets/history/, committed: what a fresh checkout serves
    LIVE   assets/cache/history/, written by history_worker.py every 6 hours
           on the server (deploy/gw2ceo-history.service)

read() serves whichever is newer. The raw pages are not committed either
(assets/cache/ is gitignored).
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from gw2ceo import paths
from gw2ceo import general_data as gd
from gw2ceo import wiki
from gw2ceo.api import get_api_data, get_api_data_bulk

OUT = paths.ASSETS / "history"
LIVE = paths.ASSETS / "cache" / "history"
TITLES = paths.ASSETS / "cache" / "wiki-titles.json"
DOCS = [*gd.PROFESSION_ORDER, "equipment", "effects"]

SKILL_GROUPS = [("Heal", "Healing skills"), ("Utility", "Utility skills"), ("Elite", "Elite skills"),
                ("Profession", "Profession mechanics")]


def plain(text: str | None) -> str:
    """API descriptions carry <c=@reminder> tags and <br>."""
    return re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "\n", text or "")).strip()


# ---------- what has a history ----------

def _spec_names(profession: dict) -> dict[int, dict]:
    specs = get_api_data_bulk("specializations", profession["specializations"])
    return {spec["id"]: spec for spec in specs}


def profession_entries(name: str) -> list[dict]:
    """[{group, section, section_icon, id, kind, game_id, name, icon, sub, desc}] in page order."""
    profession = get_api_data(f"professions/{name}")
    specs = _spec_names(profession)
    order = {spec_id: i for i, spec_id in enumerate(profession["specializations"])}
    entries = []

    listed = profession["skills"]
    skills = {s["id"]: s for s in get_api_data_bulk("skills", [s["id"] for s in listed])}
    for type_, label in SKILL_GROUPS:
        members = [skills[s["id"]] for s in listed if s["type"] == type_ and s["id"] in skills]
        members.sort(key=lambda s: (order.get(s.get("specialization"), -1), s["name"]))
        for skill in members:
            spec = specs.get(skill.get("specialization"))
            slot = skill.get("slot", "").replace("_", " ")
            sub = " · ".join(x for x in (slot if type_ == "Profession" else "", skill.get("attunement", ""),
                                         spec["name"] if spec else "") if x)
            entries.append({"group": "Skills" if type_ != "Profession" else label,
                            "section": label if type_ != "Profession" else "",
                            "kind": "skill", "game_id": skill["id"], "name": skill["name"],
                            "icon": f"/icons/skill_{skill['id']}.png", "sub": sub,
                            "desc": plain(skill.get("description"))})

    for weapon, data in sorted(profession["weapons"].items()):
        ids = [s["id"] for s in data["skills"]]
        found = {s["id"]: s for s in get_api_data_bulk("skills", ids)}
        spec = specs.get(data.get("specialization"))
        for listed_skill in sorted(data["skills"], key=lambda s: (s["slot"], s.get("attunement", ""), s.get("offhand", ""))):
            skill = found.get(listed_skill["id"])
            if not skill:
                continue
            slot = listed_skill["slot"].replace("Weapon_", "")
            sub = " · ".join(x for x in (f"{weapon} {slot}", listed_skill.get("attunement", ""),
                                         f"with {listed_skill['offhand']}" if listed_skill.get("offhand") else "",
                                         spec["name"] if spec else "") if x)
            entries.append({"group": "Weapon skills", "section": weapon, "kind": "skill",
                            "game_id": skill["id"], "name": skill["name"],
                            "icon": f"/icons/skill_{skill['id']}.png", "sub": sub,
                            "desc": plain(skill.get("description"))})

    for spec_id in profession["specializations"]:
        spec = specs[spec_id]
        ids = spec["minor_traits"] + spec["major_traits"]
        traits = {t["id"]: t for t in get_api_data_bulk("traits", ids)}
        for trait_id in ids:
            trait = traits.get(trait_id)
            if not trait:
                continue
            tier = ["", "Adept", "Master", "Grandmaster"][trait.get("tier", 0)]
            sub = f"{tier} {trait.get('slot', '').lower()}".strip()
            entries.append({"group": "Traits", "section": spec["name"],
                            "section_icon": f"/icons/spec_{spec_id}.png",
                            "kind": "trait", "game_id": trait["id"], "name": trait["name"],
                            "icon": f"/icons/trait_{trait['id']}.png", "sub": sub,
                            "desc": plain(trait.get("description"))})
    # one icon per name in a section: the attunements, overloads and dual
    # attacks come under several ids with the same name and page
    seen, unique = set(), []
    for entry in entries:
        key = (entry["group"], entry["section"], entry["name"])
        if key not in seen:
            seen.add(key)
            entry["id"] = f"{entry['kind']}:{entry['game_id']}"
            unique.append(entry)
    return unique


EQUIPMENT = [("Runes", "Runes", r"^Superior Rune of "), ("Sigils", "Sigils", r"^Superior Sigil of "),
             ("Relics", "Relics", r"^Relic of ")]
EFFECTS = [("Boons", "Boons"), ("Conditions", "Conditions")]
# the players' boons and conditions (the categories also hold overview pages and NPC effects)
EFFECT_NAMES = {
    "Boons": ["Aegis", "Alacrity", "Fury", "Might", "Protection", "Quickness", "Regeneration", "Resistance",
              "Resolution", "Stability", "Swiftness", "Vigor"],
    "Conditions": ["Bleeding", "Blinded", "Burning", "Chilled", "Confusion", "Crippled", "Fear", "Immobile",
                   "Poisoned", "Slow", "Taunt", "Torment", "Vulnerability", "Weakness"],
}


def _item_entries(titles_by_group: list[tuple[str, list[str]]], pages: dict[str, dict]) -> list[dict]:
    """Runes, sigils and relics: the item id from the page's infobox, icon and
    description from the GW2 API."""
    ids = {}
    for _, titles in titles_by_group:
        for title in titles:
            raw = wiki.infobox_param((pages.get(title) or {}).get("wikitext", ""), "id") or ""
            match = re.match(r"\s*(\d+)", raw)
            if match:
                ids[title] = int(match.group(1))
    items = {item["id"]: item for item in get_api_data_bulk("items", sorted(set(ids.values())))}
    entries = []
    for group, titles in titles_by_group:
        for title in titles:
            item = items.get(ids.get(title))
            desc = ""
            if item:
                details = item.get("details", {})
                bonuses = details.get("bonuses")
                buff = ((details.get("infix_upgrade") or {}).get("buff") or {}).get("description")
                desc = "\n".join(f"({i}) {plain(b)}" for i, b in enumerate(bonuses, 1)) if bonuses else \
                    plain(buff or item.get("description"))
            entries.append({"group": group, "section": "", "kind": "item", "game_id": ids.get(title),
                            "id": f"item:{ids[title]}" if title in ids else f"page:{title}",
                            "name": title, "title": title,
                            "icon": f"/icons/item_{ids[title]}.png" if item else None,
                            "sub": "", "desc": desc})
    return entries


# ---------- titles ----------

def _load_titles() -> dict:
    try:
        return json.loads(TITLES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def lookup_titles(entries: list[dict], offline: bool) -> dict[str, str]:
    """entry id -> wiki title; remembered in the cache, so a run only asks the
    wiki for ids it hasn't seen."""
    known = _load_titles()
    for kind, context in (("skill", "Skill"), ("trait", "Trait")):
        missing = sorted({e["game_id"] for e in entries if e["kind"] == kind and f"{kind}:{e['game_id']}" not in known})
        if missing and not offline:
            found = wiki.titles_by_game_id(context, missing)
            for game_id in missing:
                known[f"{kind}:{game_id}"] = found.get(game_id)
    if not offline:
        TITLES.parent.mkdir(parents=True, exist_ok=True)
        TITLES.write_text(json.dumps(known, indent=0, sort_keys=True), encoding="utf-8")
    return {e["id"]: e.get("title") or known.get(e["id"]) or e["name"] for e in entries}


# ---------- the documents ----------

def _parsed(title: str, cache: dict) -> tuple[list[dict], dict | None]:
    if title not in cache:
        record = wiki.read_cached(title)
        text = wiki.history_section(record["wikitext"]) if record and not record.get("missing") else None
        cache[title] = (wiki.parse_history(text) if text else [], record)
    return cache[title]


def _entry(entry: dict, title: str, cache: dict, sigil_pages: dict | None = None) -> dict:
    if entry["group"] == "Sigils" and sigil_pages is not None:
        patches, record = wiki.sigil_history(entry["name"], sigil_pages), wiki.read_cached(title)
    else:
        patches, record = _parsed(title, cache)
    resolved = (record or {}).get("resolved") or title
    out = {key: entry[key] for key in ("id", "name", "icon", "sub", "desc") if entry.get(key)}
    out["url"] = wiki.page_url(resolved)
    out["patches"] = patches
    if not record or record.get("missing"):
        out["missing"] = True
    return out


def _grouped(entries: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for entry in entries:
        if not groups or groups[-1]["label"] != entry["source"]["group"]:
            groups.append({"label": entry["source"]["group"], "sections": []})
        sections = groups[-1]["sections"]
        if not sections or sections[-1]["label"] != entry["source"]["section"]:
            sections.append({"label": entry["source"]["section"], "icon": entry["source"].get("section_icon"),
                             "entries": []})
        sections[-1]["entries"].append(entry["out"])
    for group in groups:
        for sec in group["sections"]:
            if not sec["icon"]:
                del sec["icon"]
    return groups


def _update_pages(offline: bool) -> dict[str, str]:
    """The game-update pages that mention a sigil: {date: wikitext}."""
    listing = paths.ASSETS / "cache" / "sigil-update-pages.json"
    if offline and listing.exists():
        titles = json.loads(listing.read_text(encoding="utf-8"))
    else:
        titles = [t for t in wiki.search_titles('"Sigil of" intitle:"Game updates"')
                  if re.fullmatch(r"Game updates/\d{4}-\d\d-\d\d", t)]
        listing.parent.mkdir(parents=True, exist_ok=True)
        listing.write_text(json.dumps(sorted(titles)), encoding="utf-8")
        wiki.sweep(titles)
    pages = {}
    for title in titles:
        record = wiki.read_cached(title)
        if record and not record.get("missing"):
            pages[title.rsplit("/", 1)[1]] = record["wikitext"]
    return pages


def collect(offline: bool = False, progress=print) -> dict[str, dict]:
    """doc name -> document (not yet written)."""
    sources: dict[str, list[dict]] = {}
    for profession in gd.PROFESSION_ORDER:
        sources[profession] = profession_entries(profession)

    listing = paths.ASSETS / "cache" / "category-members.json"
    if offline and listing.exists():
        members = json.loads(listing.read_text(encoding="utf-8"))
    else:
        members = {cat: wiki.category_members(cat) for cat, _, _ in EQUIPMENT}
        members |= {cat: wiki.category_members(cat) for cat, _ in EFFECTS}
        listing.parent.mkdir(parents=True, exist_ok=True)
        listing.write_text(json.dumps(members, indent=0), encoding="utf-8")
    equipment_titles = [(label, sorted(t for t in members[cat] if re.match(pattern, t)))
                        for cat, label, pattern in EQUIPMENT]
    effect_titles = [(label, [t for t in EFFECT_NAMES[label] if t in members[cat]]) for cat, label in EFFECTS]

    all_titles = [t for _, titles in equipment_titles + effect_titles for t in titles]
    if not offline:
        wiki.sweep(all_titles, progress=progress)
    pages = {t: wiki.read_cached(t) for t in all_titles}
    sources["equipment"] = _item_entries(equipment_titles, pages)
    sources["effects"] = [{"group": label, "section": "", "kind": "effect", "id": f"page:{title}",
                           "name": title, "title": title, "icon": f"/icons/effect_{title.replace(' ', '_')}.png",
                           "sub": "", "desc": ""} for label, titles in effect_titles for title in titles]

    every = [e for entries in sources.values() for e in entries]
    titles = lookup_titles(every, offline)
    if not offline:
        wiki.sweep([titles[e["id"]] for e in every if e["kind"] in ("skill", "trait")], progress=progress)
    sigil_pages = _update_pages(offline)

    cache: dict = {}
    docs = {}
    for name, entries in sources.items():
        built = [{"source": e, "out": _entry(e, titles[e["id"]], cache, sigil_pages)} for e in entries]
        docs[name] = {"key": name, "groups": _grouped(built)}
    dates = [p["date"] for doc in docs.values() for g in doc["groups"] for s in g["sections"]
             for e in s["entries"] for p in e["patches"] if p["date"] and any(c["kind"] == wiki.NUMBER for c in p["changes"])]
    latest = max(dates) if dates else None
    for doc in docs.values():
        doc["latest"] = latest
        doc["fetched"] = int(time.time())
    return docs


def write(offline: bool = False, progress=print, out: Path = OUT) -> dict[str, int]:
    docs = collect(offline, progress)
    out.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name, doc in docs.items():
        path = out / f"{name.lower()}.json"
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, path)
        counts[name] = sum(len(s["entries"]) for g in doc["groups"] for s in g["sections"])
    return counts


def icons(out: Path = OUT, progress=print) -> tuple[int, list[str]]:
    """Download every icon the documents name (the static site serves only
    assets/icons). Returns (count, the ones that could not be found)."""
    from gw2ceo.icons import ensure_icon
    names = set()
    for path in out.glob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for group in doc["groups"]:
            for sec in group["sections"]:
                for url in [sec.get("icon")] + [e.get("icon") for e in sec["entries"]]:
                    if url and url.startswith("/icons/"):
                        names.add(url.removeprefix("/icons/"))
    failed = []
    for count, name in enumerate(sorted(names), 1):
        if not ensure_icon(name):
            failed.append(name)
        if count % 250 == 0:
            progress(f"icons: {count}/{len(names)}")
    return len(names), failed


def read(name: str, folders: tuple[Path, ...] | None = None) -> str | None:
    """A written document's text (the newest of the committed and the
    worker's copy), or None."""
    if name.lower() not in {d.lower() for d in DOCS}:
        return None
    found = [path for folder in (folders or (OUT, LIVE)) if (path := folder / f"{name.lower()}.json").is_file()]
    if not found:
        return None
    return max(found, key=lambda path: path.stat().st_mtime).read_text(encoding="utf-8")
