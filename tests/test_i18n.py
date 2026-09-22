"""The dashboard in Portuguese.

The page is translated by exact substring, which is the cheap way and the
brittle way. These tests are what makes it safe: a stale key is named, a
replacement that would leave a string literal unterminated is refused, and
the whole script is parsed in both languages.
"""

from __future__ import annotations

import re
import shutil
import subprocess

import pytest

from metic import i18n, settings, web


def script_of(page: str) -> str:
    return page[page.index("<script>") + len("<script>"):page.index("</script>")]


# --- the keys stay attached to the page ----------------------------------

def test_every_page_key_still_matches():
    """The cost of translating by substring: edit the English and the
    Portuguese silently reverts. This is where that becomes loud."""
    stale = i18n.missing(web.PAGE)
    assert not stale, ("these phrases are no longer in the page, so their "
                       "translation does nothing:\n  " + "\n  ".join(stale))


def test_no_translation_leaves_a_literal_unterminated():
    """The cheap structural guard, which matters because `node --check` below
    skips on a machine without node. A replacement may add a concatenated
    segment and two quotes with it; adding or dropping ONE ends the string
    literal somewhere else."""
    bad = [k[:60] for k, v in i18n.PAGE_PT.items() if i18n.odd_quotes(k, v)]
    assert not bad, f"translations with an odd quote change: {bad}"


def test_every_setting_has_portuguese():
    """He reads the tooltips - that is where every measurement and every
    caveat in this project lives. An English one in a Portuguese dashboard is
    a caveat that does not get applied."""
    absent = i18n.untranslated_fields(f.key for f in settings.FIELDS)
    assert not absent, f"settings with no Portuguese yet: {absent}"


def test_every_group_has_portuguese():
    assert not [g for g in settings.GROUPS if g not in i18n.GROUPS_PT]


# --- the translation itself ----------------------------------------------

def test_english_is_returned_untouched():
    assert i18n.translate_page(web.PAGE, "en") == web.PAGE


def test_an_unknown_language_falls_back_to_english():
    """A dashboard in a language nobody chose is worse than one in English."""
    assert i18n.normalise("de") == "en"
    assert i18n.normalise(None) == "en"
    assert i18n.normalise("PT-BR") == "pt"
    assert i18n.translate_page(web.PAGE, "de") == web.PAGE


def test_the_portuguese_page_is_actually_translated():
    page = i18n.translate_page(web.PAGE, "pt")
    assert 'lang="pt"' in page
    assert "<h2>Entradas abertas</h2>" in page
    assert "<h2>Configuracoes</h2>" in page
    assert "Nada aberto. O runner entra quando um token passa no piso." in page


def test_translating_twice_changes_nothing_more():
    """Longest-key-first ordering has to be stable. If a Portuguese string
    contained an English key, a second pass would keep rewriting it."""
    once = i18n.translate_page(web.PAGE, "pt")
    assert i18n.translate_page(once, "pt") == once


def test_the_language_button_flips():
    """It says the language you would switch TO, so it must not say
    português on a page that is already in Portuguese."""
    assert ">português</button>" in web.PAGE
    assert ">english</button>" in i18n.translate_page(web.PAGE, "pt")


# --- the settings payload -------------------------------------------------

def test_field_labels_and_help_are_swapped():
    fields = i18n.translate_fields(settings.describe(), "pt")
    trail = next(f for f in fields if f["key"] == "TRAIL_PCT")
    assert trail["label"] == "Stop movel"
    assert "pico comeca na entrada" in trail["help"]


def test_translating_fields_does_not_mutate_the_originals():
    """settings.describe() is rebuilt per request, but a shared dict that got
    written through would serve Portuguese to an English reader."""
    original = settings.describe()
    before = next(f for f in original if f["key"] == "TRAIL_PCT")["label"]
    i18n.translate_fields(original, "pt")
    assert next(f for f in original if f["key"] == "TRAIL_PCT")["label"] == before


def test_an_untranslated_field_keeps_its_english():
    """A new setting should appear in English until somebody translates it,
    never blank and never missing."""
    fields = i18n.translate_fields(
        [{"key": "INVENTED_SETTING", "label": "Invented", "help": "Hello."}], "pt")
    assert fields[0]["label"] == "Invented"


def test_groups_are_translated():
    assert i18n.translate_groups(["Exit", "Floor"], "pt") == ["Saida", "Piso"]
    assert i18n.translate_groups(["Exit"], "en") == ["Exit"]


# --- the page still works -------------------------------------------------

@pytest.mark.parametrize("lang", ["en", "pt"])
def test_the_script_parses(lang):
    """The dashboard went blank twice from a quoting mistake, and a
    translation pass is a quoting mistake waiting to happen. This is the check
    that catches it, and it has to run for every language."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    page = i18n.translate_page(web.PAGE, lang)
    result = subprocess.run([node, "--check", "-"],
                            input=script_of(page), capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_every_renderer_is_called_on_load(lang):
    """The silent version of the same bug: a renderer that exists but was
    never wired in."""
    script = script_of(i18n.translate_page(web.PAGE, lang))
    defined = set(re.findall(r"function (render\w+)", script))
    called = set(re.findall(r"(render\w+)\(\)", script))
    assert defined <= called, f"never called: {defined - called}"


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_the_page_is_balanced(lang):
    page = i18n.translate_page(web.PAGE, lang)
    assert page.count("<script>") == 1 and page.count("</script>") == 1
    assert page.count("<h2>") == page.count("</h2>")


# --- the headings and what they index have to agree ----------------------

@pytest.mark.parametrize("lang", ["en", "pt"])
def test_every_group_heading_has_fields_under_it(lang):
    """The dashboard buckets fields by `group` and then walks `groups` to
    render them. Translate one and not the other and `byGroup[group]` is
    undefined, `.map` throws, and the page dies after the first heading -
    which is what shipped, and it survived to production because the first
    heading is "Capital", the one word identical in both languages.
    """
    groups = i18n.translate_groups(settings.GROUPS, lang)
    fields = i18n.translate_fields(settings.describe(), lang)
    buckets = {f["group"] for f in fields}
    orphans = [g for g in groups if g not in buckets]
    assert not orphans, f"headings with no fields under them in {lang}: {orphans}"


@pytest.mark.parametrize("lang", ["en", "pt"])
def test_no_field_lands_in_a_group_the_page_never_renders(lang):
    """The other direction: a field whose group is not in the list is a
    setting that silently cannot be edited."""
    groups = set(i18n.translate_groups(settings.GROUPS, lang))
    fields = i18n.translate_fields(settings.describe(), lang)
    lost = sorted({f["group"] for f in fields} - groups)
    assert not lost, f"fields in a group that is never rendered in {lang}: {lost}"


def test_the_settings_renderer_survives_an_unknown_group():
    """Belt and braces. A mismatch should cost one empty heading, never the
    whole page - this dashboard has gone blank three times now."""
    script = script_of(web.PAGE)
    assert "(byGroup[group] || [])" in script


# --- the preset buttons --------------------------------------------------

def test_every_preset_has_portuguese():
    """A preset's `why` is the claim the button is making. Leaving it in
    English defeats the reason the buttons carry it."""
    from metic import presets
    absent = [k for k in presets.PRESETS if k not in i18n.PRESETS_PT]
    assert not absent, f"presets with no Portuguese yet: {absent}"


def test_a_preset_is_translated():
    from metic import presets
    rows = i18n.translate_presets(presets.describe(), "pt")
    measured = next(r for r in rows if r["key"] == "measured")
    assert measured["label"] == "Medida"
    assert "teto de liquidez" in measured["why"]


def test_an_untranslated_preset_keeps_its_english():
    rows = i18n.translate_presets(
        [{"key": "invented", "label": "Invented", "why": "Because."}], "pt")
    assert rows[0]["label"] == "Invented"


def test_translating_presets_does_not_mutate_the_originals():
    from metic import presets
    original = presets.describe()
    before = next(r for r in original if r["key"] == "measured")["label"]
    i18n.translate_presets(original, "pt")
    assert next(r for r in original if r["key"] == "measured")["label"] == before
