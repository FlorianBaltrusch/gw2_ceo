"""Version histories from the Guild Wars 2 Wiki (wiki.guildwars2.com; the
wiki's own text is under the GNU FDL 1.3, game text belongs to ArenaNet).

Skill, trait, rune and relic pages end in a table of dated changes:

    == Version history ==
    {{Version history table header|elementalist}}
    {{Version history table row|2023-02-14|Elementalist}}
    * Reduced power coefficient from 2.0 to 1.5 in PvP and WvW.
    {{Version history table row|2018-11-13}} Rune update:
    # Unchanged.
    # Increased power from 90 to 100.
    {{Version history table row|release|r=y}}
    |}

Sigil pages have none; their changes are in the dated game-update pages
("Game updates/2018-11-13"), so for sigils the lines that name the sigil are
taken from there (sigil_history).

Only balance changes with numbers are kept by default: every line is judged by
its words (classify):

    bug fix   "Fixed a bug ...", "... now correctly ...", "as intended"  -> dropped
    minor     tooltips, icons, visuals, sounds, renames, skill facts     -> dropped
    number    a change with a number in it                               -> kept
    other     a change without a number ("Removed recharge.")            -> kept, shown on request

Every kept line gets the game modes it applies to (modes: "in PvP only",
"in PvP and WvW", "(Competitive split)"; none named = every mode, inherited
from the parent line) and a direction (direction): 1 buff, -1 nerf, 0 neither
or unclear. "Reduced the recharge from 25 seconds to 20 seconds" is a buff:
less is better for recharges, cast times and costs.

The raw pages are cached in assets/cache/wiki/ (gitignored) with their
revision ids; sweep() re-downloads only pages whose revision changed, 50 pages
per request, at most one request per second.
"""
from __future__ import annotations

import html
import json
import re
import time
from pathlib import Path

import requests

from gw2ceo import paths

API = "https://wiki.guildwars2.com/api.php"
PAGE_URL = "https://wiki.guildwars2.com/wiki/"
HEADERS = {"User-Agent": "gw2ceo-wiki-reader/0.1 (personal build site; cached, 1 request/s)"}
DELAY = 1.0
BATCH = 50
CACHE = paths.ASSETS / "cache" / "wiki"

MODES = ("pve", "wvw", "pvp")

_session = requests.Session()
_session.headers.update(HEADERS)
_last = 0.0


# ---------- brace-aware scanning ----------

def find_close(text: str, start: int, opening: str, closing: str) -> int:
    """Index of the `closing` that matches the `opening` at `start`, or -1."""
    depth, i = 0, start
    while i < len(text):
        if text.startswith(opening, i):
            depth += 1
            i += len(opening)
        elif text.startswith(closing, i):
            depth -= 1
            if depth == 0:
                return i
            i += len(closing)
        else:
            i += 1
    return -1


def split_args(inner: str) -> list[str]:
    """'name|a|[[x|y]]|{{t|z}}' -> ['name', 'a', '[[x|y]]', '{{t|z}}']."""
    parts, depth_t, depth_l, current, i = [], 0, 0, [], 0
    while i < len(inner):
        two = inner[i:i + 2]
        if two in ("{{", "}}", "[[", "]]"):
            depth_t += {"{{": 1, "}}": -1}.get(two, 0)
            depth_l += {"[[": 1, "]]": -1}.get(two, 0)
            current.append(two)
            i += 2
            continue
        if inner[i] == "|" and depth_t == 0 and depth_l == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(inner[i])
        i += 1
    parts.append("".join(current))
    return parts


_NAMED = re.compile(r"^\s*([\w ]+?)\s*=(.*)$", re.S)


def template_call(inner: str) -> tuple[str, list[str], dict[str, str]]:
    """The text between {{ and }} -> (lowercased name, positional args, named args)."""
    parts = split_args(inner)
    name = parts[0].strip().replace("_", " ").lower()
    positional, named = [], {}
    for part in parts[1:]:
        match = _NAMED.match(part)
        if match and "{{" not in match.group(1):
            named[match.group(1).strip().lower()] = match.group(2).strip()
        else:
            positional.append(part)
    return name, positional, named


def infobox_param(text: str, param: str) -> str | None:
    """A named parameter of the page's first infobox ({{... infobox | id = 123 ...}})."""
    match = re.search(r"\{\{\s*[\w ]*infobox\b", text, re.I)
    if not match:
        return None
    end = find_close(text, match.start(), "{{", "}}")
    if end < 0:
        return None
    return template_call(text[match.start() + 2:end])[2].get(param.lower())


def section(text: str, heading: str) -> str | None:
    """The body of the == heading == section (up to the next heading of the same or a higher level)."""
    match = re.search(r"^(=+)\s*" + re.escape(heading) + r"\s*\1\s*$", text, re.M | re.I)
    if not match:
        return None
    level = len(match.group(1))
    rest = text[match.end():]
    end = re.search(r"^={1,%d}[^=].*?=+\s*$" % level, rest, re.M)
    return rest[:end.start()] if end else rest


# ---------- wikitext -> safe HTML ----------

# templates that show nothing in a change line
_SILENT = {"clear", "-", "anchor", "cite", "ref", "citation needed", "verify", "unverified", "tocright", "toc"}
# a size argument: {{scourge|small}} is the Scourge icon
_SIZES = {"small", "medium", "large", "big", "tango", "icon"}


def render_template(inner: str) -> str:
    name, args, named = template_call(inner)
    arg = lambda i: args[i].strip() if len(args) > i else ""   # noqa: E731
    if name.startswith("#") or name in _SILENT or (name == "sic" and not arg(0)):
        return ""
    if name.endswith(" icon") or name in ("skill", "trait", "effect", "item", "boon", "condition"):
        # {{skill icon|Glyph of Storms}}, {{effect icon|Might|5}} -> the name
        shown = named.get("text") or arg(0) or name.removesuffix(" icon")
        if name == "effect icon" and arg(1):
            shown = f"{arg(1)} {shown}"
        return f'<b class="wk-name">{render(shown)}</b>'
    if name in ("pve", "pvp", "wvw", "gw2 pve", "gw2 pvp", "gw2 wvw"):
        return {"pve": "PvE", "pvp": "PvP", "wvw": "WvW"}[name.split()[-1]]
    if name in ("gold", "coin"):
        return html.escape(arg(0))
    if name in ("tooltip", "abbr", "hover"):
        return render(arg(0))
    if name in ("color", "colour", "nowrap", "small", "smaller", "big", "em", "strong", "nobr"):
        return render(args[-1]) if args else ""
    if not args or arg(0).lower() in _SIZES:     # {{Burning}}, {{scourge|small}}: the name
        return html.escape(name.capitalize())
    for value in args:                            # unknown templates ({{sic|..}}, {{gray|..}}): their first argument
        if value.strip():
            return render(value).strip()
    return ""


_SPECIAL = re.compile(r"\{\{|\[\[|'''|''|\x00|\[https?://")


def render(text: str) -> str:
    """Wikitext (one line or a template argument) -> safe HTML."""
    out, pos, bold, italic = [], 0, False, False
    while pos < len(text):
        match = _SPECIAL.search(text, pos)
        if not match:
            out.append(html.escape(text[pos:], quote=False))
            break
        out.append(html.escape(text[pos:match.start()], quote=False))
        token, start = match.group(0), match.start()
        if token == "{{":
            end = find_close(text, start, "{{", "}}")
            if end < 0:
                out.append("{{")
                pos = start + 2
                continue
            out.append(render_template(text[start + 2:end]))
            pos = end + 2
        elif token == "[[":
            end = find_close(text, start, "[[", "]]")
            if end < 0:
                out.append("[[")
                pos = start + 2
                continue
            parts = split_args(text[start + 2:end])
            target = parts[0].strip().lstrip(":")
            if re.match(r"w:|wikipedia:", target, re.I):
                target = target.partition(":")[2]
            if not re.match(r"(file|image|category|media|[a-z]{2}):", target, re.I):
                out.append(render(parts[-1]) if len(parts) > 1 else html.escape(target.split("#")[0]))
            pos = end + 2
        elif token.startswith("[http"):
            end = text.find("]", start)
            if end < 0:
                out.append("[")
                pos = start + 1
                continue
            out.append(html.escape(text[start + 1:end].partition(" ")[2]))
            pos = end + 1
        elif token == "'''":
            out.append("</b>" if bold else "<b>")
            bold = not bold
            pos = start + 3
        elif token == "''":
            out.append("</i>" if italic else "<i>")
            italic = not italic
            pos = start + 2
        else:                                     # \x00 marks a <br>
            out.append("<br>")
            pos = start + 1
    if italic:
        out.append("</i>")
    if bold:
        out.append("</b>")
    return "".join(out)


def clean_source(text: str) -> str:
    """Drop comments, references and HTML tags (keeping <br> as \\x00) and decode entities."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<(s|del|strike)>.*?</\1>", "", text, flags=re.S | re.I)   # struck out: no longer true
    text = re.sub(r"<ref[^>/]*/>", "", text)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    text = re.sub(r"<br\s*/?>", "\x00", text, flags=re.I)
    text = re.sub(r"</?[a-zA-Z][^>]*>", "", text)
    return html.unescape(text)


def text_of(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


# ---------- what a line is ----------

NUMBER, OTHER, BUGFIX, MINOR = "number", "other", "bugfix", "minor"

_BUG = re.compile(
    r"\bbugs?\b|\bfix(?:ed|es|ing)?\b|\bissues?\b|\bcorrectly\b|\bproperly\b|\bintended\b|\berroneous|"
    r"\bproper\b|\bmissing\b|\bincorrect|\bunintended|\bexploit|\bmistaken|\bshould now\b|\bno longer (?:incorrectly|erroneously)\b|"
    r"\bas expected\b|\bwas not\b|\bwere not\b|\bfailed to\b|\bcould sometimes\b|\bcrash", re.I)
_MINOR = re.compile(
    r"tool ?tips?|\bdescriptions?\b|\bicons?\b|visual|animation|\bsounds?\b|\baudio\b|\btext\b|\brenamed\b|"
    r"\bnames?\b|\bdisplay|\bindicators?\b|\bfacts?\b|reflect the introduction|clarif|\bvfx\b|cosmetic|wording|"
    r"locali[sz]ation|\bparticles?\b|appearance|\bmodels?\b|\bcolou?rs?\b|\bglow|\bspell ?effects?\b|"
    r"\bunchanged\b|\bpreview\b|wiki notes|\b(?:has been|is now|now) split\b|\bsplit (?:between|across)\b", re.I)
# a number that is a change, not an ordinal ("6th bonus"), a date or a tier name
_DIGIT = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)?(?!st\b|nd\b|rd\b|th\b|-\d\d-)(?:%|\b)")


def classify(own: str) -> str:
    """bugfix / minor / number / other for the plain text of one line."""
    if _BUG.search(own):
        return BUGFIX
    if _MINOR.search(own) and not re.search(r"\bfrom\b.*\bto\b|\bby \d", own):
        return MINOR
    if _DIGIT.search(re.sub(r"\b(?:19|20)\d\d-\d\d-\d\d\b", "", own)):
        return NUMBER
    return OTHER


_PVP = r"(?:s|structured )?pvp|player vs\.? player"
_WVW = r"wvw|world vs\.? world"
_PVE = r"pve"


def modes(text: str) -> set[str] | None:
    """The game modes a line names, or None when it names none (it applies
    to what its parent applies to, at the top: every mode)."""
    lower = text.lower()
    if re.search(r"\ball (?:game )?modes\b", lower):
        return set(MODES)
    found = set()
    if re.search(r"\bcompetitive\b", lower):
        found |= {"pvp", "wvw"}
    if re.search(r"\b(?:" + _PVP + r")\b", lower):
        found.add("pvp")
    if re.search(r"\b(?:" + _WVW + r")\b", lower):
        found.add("wvw")
    if re.search(r"\b" + _PVE + r"\b", lower):
        found.add("pve")
    return found or None


# less is better for these
LOWER_BETTER = re.compile(
    r"recharge|cool ?down|cast(?:ing)? time|activation|after ?cast|\bcosts?\b|initiative|\bdelay|"
    r"charge time|arming time|\binterval|channel(?:ing)? time|self[- ]damage|health cost|endurance cost|"
    r"time (?:it takes|required|needed)|time to|damage taken|incoming damage", re.I)
# (not after a hyphen: "damage-reducing effects" names something, it changes nothing)
_VERB = re.compile(r"(?<![-\w])(increas(?:ed?|ing)|reduc(?:ed?|ing)|decreas(?:ed?|ing)|lower(?:ed|ing)|rais(?:ed|ing)|improved|"
                   r"shortened|lengthened|extended|changed|adjusted|normalized|lessened|doubled|halved)\b", re.I)
_FROM_TO = re.compile(r"\bfrom\s+(.*?)\s+to\s+(.*?)(?=\s+(?:in|on|at|when|while|and|but|per)\b|[.;,](?:\s|$)|\(|$)", re.I)
_SIGN = {"increase": 1, "increased": 1, "raised": 1, "improved": 1, "lengthened": 1, "extended": 1, "doubled": 1,
         "reduce": -1, "reduced": -1, "decrease": -1, "decreased": -1, "lowered": -1, "shortened": -1,
         "lessened": -1, "halved": -1,
         "increasing": 1, "raising": 1, "reducing": -1, "decreasing": -1, "lowering": -1}


def _numbers(text: str) -> list[float]:
    return [float(x.replace(",", "")) for x in re.findall(r"\d+(?:[.,]\d+)?", text or "")]


def _clause_direction(clause: str) -> int | None:
    """1 / -1 / 0 for one sentence with a change verb, None without one."""
    # "instead of reducing the cooldown", "the old effect of increasing ...":
    # what it did before, not the change
    verbs = [m for m in _VERB.finditer(clause)
             if not (m.group(1).lower().endswith("ing") and re.search(r"\bof\s*$", clause[:m.start()], re.I))]
    if not verbs:
        return None
    # "Normalized this trait to increase ...": the verb with a direction wins
    verb = next((m for m in verbs if _SIGN.get(m.group(1).lower())), verbs[0])
    word = verb.group(1).lower()
    if word == "improved":
        return 1
    span = _FROM_TO.search(clause, verb.start()) or _FROM_TO.search(clause)
    direction = 0
    if span:
        old, new = _numbers(span.group(1)), _numbers(span.group(2))
        if old and new and sum(new) / len(new) != sum(old) / len(old):
            direction = 1 if sum(new) / len(new) > sum(old) / len(old) else -1
    if not direction:
        direction = _SIGN.get(word, 0)
    if not direction:
        return 0
    subject = clause[:span.start()] if span else clause
    if LOWER_BETTER.search(subject):
        direction = -direction
    return direction


def direction(own: str) -> int:
    """1 buff, -1 nerf, 0 a change without a clear direction."""
    found = [d for d in (_clause_direction(c) for c in re.split(r"(?<=[.;])\s+", own)) if d is not None]
    if not found and re.search(r"\bnow also\b|\bin addition to its\b|\badditionally\b", own, re.I):
        return 1                      # "This trait now also grants ...": something more
    if found and all(d == 1 for d in found):
        return 1
    if found and all(d == -1 for d in found):
        return -1
    return 0


# ---------- the version history ----------

_ROW = re.compile(r"\{\{\s*version history table row\s*\|", re.I)


def _logical_lines(text: str) -> list[str]:
    """Lines, with a template that spans several lines joined into one."""
    lines, buffer = [], ""
    for line in text.splitlines():
        buffer = f"{buffer} {line}" if buffer else line
        if buffer.count("{{") <= buffer.count("}}"):
            lines.append(buffer)
            buffer = ""
    if buffer:
        lines.append(buffer)
    return lines


def _section_modes(name: str) -> set[str] | None:
    """The game-update section a row points to ("Structured Player vs. Player")."""
    lower = name.lower()
    if re.search(r"player vs\.? player|\bs?pvp\b", lower):
        return {"pvp"}
    if re.search(r"world vs\.? world|\bwvw\b", lower):
        return {"wvw"}
    return None


def sentences(content: str) -> list[str]:
    """Wikitext split after ". " outside links and templates."""
    out, depth, start, i = [], 0, 0, 0
    while i < len(content):
        two = content[i:i + 2]
        if two in ("{{", "[["):
            depth += 1
            i += 2
            continue
        if two in ("}}", "]]"):
            depth = max(0, depth - 1)
            i += 2
            continue
        if depth == 0 and content[i] in ".!" and re.match(r"\s+[A-Z(\[{']", content[i + 1:i + 3]):
            out.append(content[start:i + 1].strip())
            start = i + 1
        i += 1
    out.append(content[start:].strip())
    return [x for x in out if x]


def split_by_mode(content: str) -> list[str]:
    """A line whose sentences name different game modes, as one piece per mode:
    "Reduced X in WvW only. Increased Y in PvE and PvP." -> two lines.
    A sentence that names no mode stays with the one before it."""
    pieces: list[tuple[list[str], set[str] | None]] = []
    for sentence in sentences(content):
        found = modes(text_of(render(sentence)))
        if pieces and (found is None or pieces[-1][1] is None or found == pieces[-1][1]):
            pieces[-1][0].append(sentence)
            if pieces[-1][1] is None:
                pieces[-1] = (pieces[-1][0], found)
        else:
            pieces.append(([sentence], found))
    return [" ".join(part) for part, _ in pieces] if len(pieces) > 1 else [content]


def _node(content: str, parent_modes: set[str] | None) -> dict | None:
    line_html = render(content).strip()
    own = text_of(line_html)
    if not own:
        return None
    found = modes(own)
    return {"html": line_html, "text": own, "kind": classify(own),
            "dir": None, "modes": found if found is not None else parent_modes, "children": []}


def _finish(nodes: list[dict]) -> list[dict]:
    """Drop bug fixes and minor lines (their sub-lines move up a level),
    set the direction of the rest, write the modes as a sorted list."""
    out = []
    for node in nodes:
        children = _finish(node["children"])
        if node["kind"] in (BUGFIX, MINOR):
            out += children
            continue
        if node["kind"] == OTHER and children and not _VERB.search(node["text"]):
            node["kind"] = "heading"              # "Firestorm:" over its own changes
        node["dir"] = direction(node["text"]) if node["kind"] in (NUMBER, OTHER) else None
        node["children"] = children
        node["modes"] = sorted(node["modes"], key=MODES.index) if node["modes"] and set(node["modes"]) != set(MODES) else None
        del node["text"]
        out.append(node)
    return out


def parse_history(text: str) -> list[dict]:
    """The wikitext of a Version history section -> [{date, section, note,
    release, changes}], newest first as on the wiki. Rune bonuses ("#" lines)
    get their number: "(6) Changed from ..."; "Unchanged." bonuses are left out."""
    patches: list[dict] = []
    stack: list[tuple[int, list, set[str] | None]] = []
    counter: dict[int, int] = {}
    for line in _logical_lines(clean_source(text)):
        stripped = line.strip()
        if patches and stripped.startswith("|}"):
            break                     # the end of the table: navigation boxes follow
        if not stripped or stripped.startswith(("{|", "|-")) or re.match(r"\{\{\s*version history table header", stripped, re.I):
            continue
        row = _ROW.match(stripped)
        if row:
            end = find_close(stripped, 0, "{{", "}}")
            _, args, named = template_call(stripped[2:end])
            date = args[0].strip() if args else ""
            label = args[1].strip() if len(args) > 1 else ""
            note = stripped[end + 2:].strip()
            release = date.lower() == "release" or named.get("r", "").lower() in ("y", "yes")
            patch_modes = _section_modes(label) or modes(text_of(render(note)))
            patches.append({"date": date if re.fullmatch(r"\d{4}-\d\d-\d\d", date) else None,
                            "section": label, "note": render(note).strip(), "release": release,
                            "changes": [], "_modes": patch_modes})
            stack = [(0, patches[-1]["changes"], patch_modes)]
            counter = {}
            continue
        if not patches or re.match(r"^=+.*=+$", stripped):
            if patches and re.match(r"^=+.*=+$", stripped):
                break
            continue
        bullets = re.match(r"^([*#:]+)\s*(.*)$", stripped)
        depth = len(bullets.group(1)) if bullets else 1
        content = bullets.group(2) if bullets else stripped
        for deeper in [d for d in counter if d > depth]:
            del counter[deeper]
        if bullets and bullets.group(1).endswith("#"):
            counter[depth] = counter.get(depth, 0) + 1
            if re.fullmatch(r"\s*unchanged\.?\s*", content, re.I):
                continue
            content = f"({counter[depth]}) {content}"
        while len(stack) > 1 and stack[-1][0] >= depth:
            stack.pop()
        nodes = [n for n in (_node(piece, stack[-1][2]) for piece in split_by_mode(content)) if n]
        if not nodes:
            continue
        stack[-1][1].extend(nodes)
        stack.append((depth, nodes[-1]["children"], nodes[-1]["modes"]))
    for patch in patches:
        del patch["_modes"]
        patch["changes"] = [] if patch["release"] else _finish(patch["changes"])   # the release describes, changes nothing
    return [p for p in patches if p["changes"]]


def history_section(wikitext: str) -> str | None:
    return section(wikitext, "Version history")


# ---------- sigils: the lines of the game-update pages that name them ----------

def update_lines(wikitext: str, date: str) -> list[tuple[str, str, int]]:
    """A game-update page -> [(heading path, line, depth)] of its bullet lines,
    without the wiki's own notes."""
    found, headings = [], []
    skip_level = None
    for line in _logical_lines(clean_source(wikitext)):
        stripped = line.strip()
        heading = re.match(r"^(=+)\s*(.*?)\s*\1$", stripped)
        if heading:
            level = len(heading.group(1))
            title = text_of(render(heading.group(2)))
            headings = [h for h in headings if h[0] < level] + [(level, title)]
            if skip_level is not None and level <= skip_level:
                skip_level = None
            if re.search(r"wiki notes|bug fix|preview", title, re.I):
                skip_level = level
            continue
        if skip_level is not None:
            continue
        bullets = re.match(r"^([*#]+)\s*(.*)$", stripped)
        if bullets:
            found.append((" / ".join(h[1] for h in headings), bullets.group(2), len(bullets.group(1))))
    return found


def sigil_history(name: str, pages: dict[str, str]) -> list[dict]:
    """The changes of one sigil, from the game-update pages {date: wikitext}:
    every line that names it ("Sigil of Force" or "Superior Sigil of Force",
    not "Minor/Major Sigil of Force"), with the lines below it."""
    short = re.sub(r"^superior\s+", "", name, flags=re.I)
    pattern = re.compile(r"(?<!minor )(?<!major )(?<!lesser )\b(?:superior\s+)?" + re.escape(short) + r"\b", re.I)
    patches = []
    for date in sorted(pages, reverse=True):
        changes: list[dict] = []
        parent = None                 # (depth, node) of the last line that named the sigil
        for heading, line, depth in update_lines(pages[date], date):
            plain = text_of(render(line))
            if parent and depth > parent[0]:
                parent[1]["children"] += [n for n in (_node(piece, parent[1]["modes"]) for piece in split_by_mode(line)) if n]
                continue
            parent = None
            if not pattern.search(plain) or len(pattern.sub("", plain).strip(" :.-")) < 3:
                continue              # not this sigil, or only its name in a list
            nodes = [n for n in (_node(piece, _section_modes(heading)) for piece in split_by_mode(line)) if n]
            changes += nodes
            if nodes:
                parent = (depth, nodes[-1])
        changes = _finish(changes)
        if changes:
            patches.append({"date": date, "section": "", "note": "", "release": False, "changes": changes})
    return patches


# ---------- network and cache ----------

def _api(**params) -> dict:
    global _last
    params.update(format="json", formatversion="2")
    for attempt in range(4):
        wait = DELAY - (time.monotonic() - _last)
        if wait > 0:
            time.sleep(wait)
        _last = time.monotonic()
        try:
            response = _session.post(API, data=params, timeout=60)
            if response.status_code == 200:
                return response.json()
        except requests.RequestException:
            if attempt == 3:
                raise
        time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"wiki API failed: {params.get('action')}")


def page_url(title: str) -> str:
    return PAGE_URL + title.replace(" ", "_")


def cache_path(title: str, cache_dir: Path = CACHE) -> Path:
    return cache_dir / (re.sub(r"[^\w.-]", "_", title) + ".json")


def read_cached(title: str, cache_dir: Path = CACHE) -> dict | None:
    path = cache_path(title, cache_dir)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _store(record: dict, cache_dir: Path) -> None:
    path = cache_path(record["title"], cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")


def _query_pages(titles: list[str], content: bool) -> dict[str, dict]:
    """title as asked -> {resolved, revid, wikitext?} (missing pages: revid None)."""
    params = {"action": "query", "prop": "revisions", "redirects": "1", "titles": "|".join(titles),
              "rvprop": "ids|content" if content else "ids"}
    if content:
        params["rvslots"] = "main"
    data = _api(**params)
    query = data.get("query", {})
    alias = {t: t for t in titles}
    for entry in query.get("normalized", []):
        for title, now in alias.items():
            if now == entry["from"]:
                alias[title] = entry["to"]
    redirects = {entry["from"]: entry["to"] for entry in query.get("redirects", [])}
    pages = {page["title"]: page for page in query.get("pages", [])}
    result = {}
    for title in titles:
        resolved = redirects.get(alias[title], alias[title])
        page = pages.get(resolved, {})
        revision = (page.get("revisions") or [{}])[0]
        result[title] = {"resolved": resolved, "revid": revision.get("revid"),
                         "wikitext": revision.get("slots", {}).get("main", {}).get("content", "")}
    return result


def sweep(titles: list[str], cache_dir: Path = CACHE, progress=print) -> int:
    """Download the pages that aren't cached or whose revision changed.
    Returns the number of pages downloaded."""
    titles = sorted(set(titles))
    cached = {t: read_cached(t, cache_dir) for t in titles}
    stale = [t for t in titles if cached[t] is None]
    known = [t for t in titles if cached[t] is not None]
    for start in range(0, len(known), BATCH):
        batch = known[start:start + BATCH]
        for title, now in _query_pages(batch, content=False).items():
            if now["revid"] != cached[title].get("revid"):
                stale.append(title)
    for start in range(0, len(stale), BATCH):
        batch = stale[start:start + BATCH]
        for title, now in _query_pages(batch, content=True).items():
            _store({"title": title, "resolved": now["resolved"], "revid": now["revid"],
                    "fetched": int(time.time()), "wikitext": now["wikitext"],
                    "missing": now["revid"] is None}, cache_dir)
        progress(f"wiki: {min(start + BATCH, len(stale))}/{len(stale)} pages downloaded")
    return len(stale)


def titles_by_game_id(context: str, ids: list[int]) -> dict[int, str]:
    """Game id -> wiki page, from the wiki's semantic data ("Has game id",
    "Has context" = Skill / Trait / Item). A page section ("Page#Part") only
    when there is no whole page for the id."""
    found: dict[int, str] = {}
    for start in range(0, len(ids), BATCH):
        batch = ids[start:start + BATCH]
        query = (f"[[Has context::{context}]][[Has game id::" + "||".join(str(i) for i in batch) + "]]"
                 f"|?Has game id|limit={BATCH * 4}")
        data = _api(action="ask", query=query)
        results = data.get("query", {}).get("results") or {}
        for title, row in (results.items() if isinstance(results, dict) else []):
            for game_id in row.get("printouts", {}).get("Has game id", []):
                game_id = int(game_id)
                if game_id not in found or ("#" in found[game_id] and "#" not in title):
                    found[game_id] = title
    return {game_id: title.split("#")[0] for game_id, title in found.items()}


def category_members(category: str) -> list[str]:
    titles, cont = [], {}
    while True:
        data = _api(action="query", list="categorymembers", cmtitle=f"Category:{category}",
                    cmlimit="500", cmnamespace="0", **cont)
        titles += [m["title"] for m in data.get("query", {}).get("categorymembers", [])]
        if "continue" not in data:
            return titles
        cont = {"cmcontinue": data["continue"]["cmcontinue"]}


def search_titles(query: str, limit: int = 500) -> list[str]:
    titles, offset = [], 0
    while offset < limit:
        data = _api(action="query", list="search", srsearch=query, srlimit="50", sroffset=str(offset),
                    srnamespace="0", srwhat="text")
        found = data.get("query", {}).get("search", [])
        titles += [entry["title"] for entry in found]
        if "continue" not in data or not found:
            break
        offset = data["continue"]["sroffset"]
    return titles
