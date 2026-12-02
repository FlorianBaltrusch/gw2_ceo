"""Version histories from the Guild Wars 2 Wiki (wiki.py, history.py): which
lines are kept, their game modes and directions, and the Changes page's routes."""
import json

from gw2ceo import wiki

GLYPH_OF_STORMS = """
{{Version history table header|elementalist}}
{{Version history table row|2020-07-07|Elementalist}}
* This skill will now correctly put all attunement variants on interrupt cooldown when interrupted.
{{Version history table row|2018-07-24|Elementalist}}
* Fixed a bug that limited the maximum damage to 120% rather than 130%.
{{Version history table row|2018-02-06|Elementalist}}
* Reduced the recharge of Firestorm from 60 seconds to 25 seconds.
* All storm glyph variants go on cooldown whenever one glyph is cast.
{{Version history table row|2016-04-19|Elementalist}}
* This skill now has new icons for each attunement for better visibility.
{{Version history table row|2013-10-15|Elementalist}}
* This skill now properly displays the duration of each spell. Added AoE rings to the fire and earth skills.
** Firestorm: Reduced the number of maximum targets per impact from 10 to 5. Added an AoE ring.
{{Version history table row|release|r=y}}
|}
"""


def test_bug_fixes_and_cosmetic_lines_are_dropped():
    patches = wiki.parse_history(GLYPH_OF_STORMS)
    assert [p["date"] for p in patches] == ["2018-02-06", "2013-10-15"]
    recharge, cooldown = patches[0]["changes"]
    assert recharge["kind"] == "number" and recharge["dir"] == 1          # less recharge is better
    assert cooldown["kind"] == "other"
    # the bug-fix line goes, its sub-line moves up
    (targets,) = patches[1]["changes"]
    assert "maximum targets" in targets["html"] and targets["dir"] == -1 and not targets["children"]


def test_directions():
    assert wiki.direction("Increased projectile power coefficient from 0.275 to 0.4 in PvE only.") == 1
    assert wiki.direction("Reduced the power coefficient from 2.0 to 1.5.") == -1
    assert wiki.direction("Increased cooldown from 6 seconds to 8 seconds.") == -1
    assert wiki.direction("This skill's recharge has been reduced from 25 seconds to 20 seconds.") == 1
    assert wiki.direction("Burning has been adjusted from 3 stacks for 3 seconds to 1 stack for 10 seconds.") == 1
    assert wiki.direction("This skill now applies 3 stacks of burning.") == 0
    assert wiki.direction("This trait now also grants 1 stack of might for 10 seconds.") == 1
    assert wiki.direction("Normalized the trait's aura duration by decreasing it from 5 seconds to 4 seconds.") == -1
    assert wiki.direction("Normalized this trait to increase the effectiveness of warhorn skills by 50%.") == 1
    assert wiki.direction("This trait now grants swiftness instead of reducing the weapon-swap cooldown.") == 0
    assert wiki.direction("Now stacks multiplicatively with other damage-reducing effects.") == 0


def test_game_modes():
    assert wiki.modes("Reduced burning duration from 10 seconds to 5 seconds in PvP only.") == {"pvp"}
    assert wiki.modes("(Competitive split) Reduced power coefficient from 2.25 to 2.0.") == {"pvp", "wvw"}
    assert wiki.modes("Reduced power coefficient from 2.0 to 1.5 in PvP and WvW.") == {"pvp", "wvw"}
    assert wiki.modes("Increased the duration in all game modes.") == {"pve", "wvw", "pvp"}
    assert wiki.modes("Reduced the recharge.") is None
    # a line with a sentence per mode becomes one line per mode
    parts = wiki.split_by_mode("Reduced the power coefficient from 1.5 to 1.15 in WvW only. "
                               "Increased the number of boons removed from 2 to 3 in PvE and PvP.")
    assert len(parts) == 2 and wiki.modes(parts[1]) == {"pve", "pvp"}


def test_sub_lines_inherit_modes_and_rune_bonuses_are_numbered():
    text = """{{Version history table row|2023-08-22|Structured Player vs. Player}}
* Increased the damage from 10% to 15%.
{{Version history table row|2014-04-15}} Rune rework update:
# Unchanged.
# Increased power from 90 to 100.
{{Version history table row|2012-11-15|PvE}}
* PvP:
** Reduced might duration from 10 seconds to 8 seconds.
"""
    newest, rune, nested = wiki.parse_history(text)
    assert newest["changes"][0]["modes"] == ["pvp"]
    assert rune["note"] == "Rune rework update:"
    assert rune["changes"][0]["html"].startswith("(2) Increased power")
    assert nested["changes"][0]["children"][0]["modes"] == ["pvp"]


def test_templates_render_safely():
    assert wiki.render("{{skill icon|Glyph of Storms}}: <x>") == '<b class="wk-name">Glyph of Storms</b>: &lt;x&gt;'
    assert wiki.render("{{sic|PvP only}}. Reduced") == "PvP only. Reduced"
    assert wiki.render("[[Might|might]] and [[File:X.png]]{{Burning}}") == "might and Burning"


def test_sigils_from_game_updates():
    pages = {"2018-11-13": "== Update ==\n=== Items ===\n* [[Sigil of Force]]: Reduced the damage from 5% to 3%.\n"
                           "* Unrelated line.\n=== Guild Wars 2 Wiki Notes ===\n* Sigil of Force: wiki note\n"}
    (patch,) = wiki.sigil_history("Superior Sigil of Force", pages)
    assert patch["date"] == "2018-11-13" and len(patch["changes"]) == 1 and patch["changes"][0]["dir"] == -1


def test_changes_page_and_documents(client):
    assert b"doc-picker" in client.get("/changes").data
    assert b"/changes" in client.get("/builds").data
    assert client.get("/api/history/no-such-doc").status_code == 404
    response = client.get("/api/history/elementalist")
    if response.status_code == 404:          # not downloaded in this checkout
        return
    doc = json.loads(response.data)
    labels = [g["label"] for g in doc["groups"]]
    assert labels[0] == "Skills" and "Weapon skills" in labels and "Traits" in labels
    entries = {e["id"]: e for g in doc["groups"] for s in g["sections"] for e in s["entries"]}
    storms = entries["skill:5734"]
    assert storms["name"] == "Glyph of Storms" and storms["url"].endswith("/Glyph_of_Storms")
    assert any(p["date"] == "2018-02-06" for p in storms["patches"])


def test_read_serves_the_newer_of_the_committed_and_the_workers_copy(tmp_path):
    import os

    from gw2ceo import history

    committed, live = tmp_path / "committed", tmp_path / "live"
    committed.mkdir()
    live.mkdir()
    (committed / "mesmer.json").write_text('{"from": "git"}')
    assert history.read("Mesmer", (committed, live)) == '{"from": "git"}'
    (live / "mesmer.json").write_text('{"from": "worker"}')
    os.utime(committed / "mesmer.json", (1, 1))
    assert history.read("mesmer", (committed, live)) == '{"from": "worker"}'
    os.utime(live / "mesmer.json", (0, 0))                  # a pull after the worker's last run
    assert history.read("mesmer", (committed, live)) == '{"from": "git"}'
    assert history.read("no-such-doc", (committed, live)) is None
    assert history.read("thief", (committed, live)) is None


def test_worker_writes_into_its_own_folder(tmp_path, monkeypatch):
    from gw2ceo import history, updater

    doc = {"key": "mesmer", "groups": [{"label": "Skills", "sections": [{"label": "", "entries": [
        {"id": "skill:1", "icon": "/icons/skill_1.png"}, {"id": "skill:2", "icon": "/icons/skill_2.png"}]}]}]}
    monkeypatch.setattr(history, "collect", lambda offline, progress: {"mesmer": doc})
    monkeypatch.setattr(history, "LIVE", tmp_path / "live")
    import gw2ceo.icons
    monkeypatch.setattr(gw2ceo.icons, "ensure_icon", lambda name: name == "skill_1.png")

    assert updater.update() == "2 entries in 1 documents, 2 icons (1 not found)"
    assert json.loads((tmp_path / "live" / "mesmer.json").read_text())["key"] == "mesmer"
