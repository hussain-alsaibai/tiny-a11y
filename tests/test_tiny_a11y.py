"""Tests for tiny-a11y.

Two properties matter more than the individual checks:

1. A finding names a CONSEQUENCE. A rule id with no "so what" is a
   checklist, not a diagnosis -- so every finding must carry one.
2. The checks are NARROW. A finding that fires on clean markup is worse than
   no finding, because it teaches people to ignore the tool. So there is a
   control for every check: a page that should be quiet.
"""

import re
import sys
import os

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tiny_a11y as a11y


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

CLEAN_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="A small shop that sells lamps.">
  <title>Lamps</title>
</head>
<body>
  <a href="#main" class="skip-link">Skip to content</a>
  <header>
    <nav aria-label="Main">
      <a href="/">Home</a>
      <a href="/lamps">Lamps</a>
    </nav>
  </header>
  <main id="main">
    <h1>Lamps</h1>
    <p style="font-size: 18px; color: #222222; background-color: #ffffff;">
      We sell lamps. They are good lamps.
    </p>
    <img src="lamp.jpg" alt="A brass desk lamp">
    <form action="/buy" method="post">
      <label for="qty">Quantity</label>
      <input id="qty" name="qty" type="number" value="1">
      <button type="submit">Buy</button>
    </form>
  </main>
  <footer><p>&copy; 2026</p></footer>
</body>
</html>
"""


def rules_of(result):
    return {f.rule for f in result.findings}


def findings_for(result, rule):
    return [f for f in result.findings if f.rule == rule]


# ---------------------------------------------------------------------------
# The core contract
# ---------------------------------------------------------------------------


def test_every_finding_names_a_consequence():
    """A finding without a consequence is a checklist entry, not a finding."""
    result = a11y.audit_html(
        '<button></button><img src="x.png"><input type="text">'
        '<video src="v.mp4"></video><p style="font-size:8px">tiny</p>'
    )
    assert result.findings, "the deliberately broken page must produce findings"
    for f in result.findings:
        assert f.consequence.strip(), f"{f.rule} has no consequence"
        assert f.message.strip(), f"{f.rule} has no message"
        assert f.severity in a11y.Severity.ORDER
        assert f.persona in a11y.PERSONAS


def test_findings_are_sorted_worst_first():
    result = a11y.audit_html(
        '<button></button><p style="font-size:8px">tiny</p><img src="x.png">'
    )
    ranks = [a11y.Severity.rank(f.severity) for f in result.findings]
    assert ranks == sorted(ranks), "findings must lead with the worst severity"


def test_clean_page_is_quiet():
    """THE CONTROL. A finding on clean markup teaches people to ignore us."""
    result = a11y.audit_html(CLEAN_HTML)
    assert result.findings == [], (
        "clean markup produced findings: "
        + "; ".join(f"{f.rule} ({f.element})" for f in result.findings)
    )


def test_ok_is_false_only_on_blockers():
    result = a11y.audit_html(CLEAN_HTML)
    assert result.ok is True

    # a minor finding alone does not fail the audit
    minor_only = a11y.audit_html(
        '<!DOCTYPE html><html lang="en"><head><meta name="description" content="x">'
        '<title>t</title></head><body><main><h1>t</h1>'
        '<a href="#m" class="skip-link">Skip</a>'
        '<p style="font-size:18px;color:#222;background-color:#fff">ok</p>'
        '<img src="a.png" alt="a"></main></body></html>',
        personas=["cognitive"],
    )
    assert minor_only.ok is True

    blocker = a11y.audit_html('<button></button>', personas=["keyboard"])
    assert blocker.ok is False
    assert blocker.blockers


# ---------------------------------------------------------------------------
# Keyboard
# ---------------------------------------------------------------------------


def test_unnamed_button_blocks_the_keyboard_persona():
    result = a11y.audit_html('<button></button>', personas=["keyboard"])
    f = findings_for(result, "a11y-keyboard-unnamed-control")[0]
    assert f.severity == a11y.Severity.BLOCKER
    assert "nothing" in f.consequence or "cannot" in f.consequence


def test_named_button_is_fine():
    result = a11y.audit_html('<button>Buy</button>', personas=["keyboard"])
    assert "a11y-keyboard-unnamed-control" not in rules_of(result)


def test_aria_label_counts_as_a_name():
    result = a11y.audit_html(
        '<button aria-label="Add to cart">+</button>', personas=["keyboard"]
    )
    assert "a11y-keyboard-unnamed-control" not in rules_of(result)


def test_positive_tabindex_is_flagged():
    result = a11y.audit_html(
        '<button tabindex="3">Later</button>', personas=["keyboard"]
    )
    f = findings_for(result, "a11y-keyboard-positive-tabindex")[0]
    assert f.severity == a11y.Severity.SERIOUS
    assert f.wcag == "2.4.3 Focus Order"


def test_zero_and_negative_tabindex_are_not_flagged():
    for value in ("0", "-1"):
        result = a11y.audit_html(
            f'<button tabindex="{value}">x</button>', personas=["keyboard"]
        )
        assert "a11y-keyboard-positive-tabindex" not in rules_of(result)


def test_mouse_only_click_handler_is_flagged():
    result = a11y.audit_html(
        '<div onclick="buy()">Buy</div>', personas=["keyboard"]
    )
    assert "a11y-keyboard-mouse-only-handler" in rules_of(result)


def test_real_button_with_click_handler_is_not_flagged():
    result = a11y.audit_html(
        '<button onclick="buy()">Buy</button>', personas=["keyboard"]
    )
    assert "a11y-keyboard-mouse-only-handler" not in rules_of(result)


def test_missing_skip_link_is_flagged():
    result = a11y.audit_html(
        '<button>Go</button>', personas=["keyboard"]
    )
    assert "a11y-keyboard-no-skip-link" in rules_of(result)


def test_skip_link_present_is_quiet():
    result = a11y.audit_html(
        '<a href="#main" class="skip-link">Skip to content</a><button>Go</button>',
        personas=["keyboard"],
    )
    assert "a11y-keyboard-no-skip-link" not in rules_of(result)


# ---------------------------------------------------------------------------
# Screen reader
# ---------------------------------------------------------------------------


def test_unlabelled_field_is_a_blocker_for_screen_reader():
    result = a11y.audit_html('<input type="text">', personas=["screen_reader"])
    f = findings_for(result, "a11y-screen-reader-unlabelled-field")[0]
    assert f.severity == a11y.Severity.BLOCKER


def test_associated_label_satisfies_the_field():
    result = a11y.audit_html(
        '<label for="q">Qty</label><input id="q" type="text">',
        personas=["screen_reader"],
    )
    assert "a11y-screen-reader-unlabelled-field" not in rules_of(result)


def test_placeholder_is_not_a_label():
    """A placeholder disappears the moment they type. It is not a label."""
    result = a11y.audit_html(
        '<input type="text" placeholder="Quantity">', personas=["screen_reader"]
    )
    f = findings_for(result, "a11y-screen-reader-placeholder-as-label")[0]
    assert f.severity == a11y.Severity.SERIOUS


def test_missing_headings_are_flagged():
    result = a11y.audit_html('<p>just text</p>', personas=["screen_reader"])
    assert "a11y-screen-reader-no-headings" in rules_of(result)


def test_heading_level_skip_is_flagged():
    result = a11y.audit_html(
        "<h1>One</h1><h3>Three</h3>", personas=["screen_reader"]
    )
    assert "a11y-screen-reader-heading-skip" in rules_of(result)


def test_sequential_headings_are_quiet():
    result = a11y.audit_html(
        "<h1>One</h1><h2>Two</h2><h3>Three</h3>", personas=["screen_reader"]
    )
    assert "a11y-screen-reader-heading-skip" not in rules_of(result)


def test_missing_landmarks_are_flagged():
    result = a11y.audit_html('<h1>x</h1>', personas=["screen_reader"])
    assert "a11y-screen-reader-no-landmarks" in rules_of(result)


# ---------------------------------------------------------------------------
# Low vision
# ---------------------------------------------------------------------------


def test_tiny_text_is_flagged():
    result = a11y.audit_html(
        '<p style="font-size:9px">tiny</p>', personas=["low_vision"]
    )
    f = findings_for(result, "a11y-low-vision-tiny-text")[0]
    assert f.severity == a11y.Severity.SERIOUS


def test_normal_text_size_is_quiet():
    result = a11y.audit_html(
        '<p style="font-size:16px">fine</p>', personas=["low_vision"]
    )
    assert "a11y-low-vision-tiny-text" not in rules_of(result)


def test_low_contrast_is_flagged():
    result = a11y.audit_html(
        '<p style="color:#cccccc; background-color:#ffffff">faint</p>',
        personas=["low_vision"],
    )
    f = findings_for(result, "a11y-low-vision-contrast")[0]
    assert f.severity in (a11y.Severity.SERIOUS, a11y.Severity.MODERATE)
    assert f.wcag == "1.4.3 Contrast (Minimum)"


def test_good_contrast_is_quiet():
    result = a11y.audit_html(
        '<p style="color:#222222; background-color:#ffffff">fine</p>',
        personas=["low_vision"],
    )
    assert "a11y-low-vision-contrast" not in rules_of(result)


def test_contrast_ratio_maths():
    assert a11y.contrast_ratio((0, 0, 0), (255, 255, 255)) == pytest.approx(21.0, abs=0.01)
    assert a11y.contrast_ratio((120, 120, 120), (120, 120, 120)) == pytest.approx(1.0, abs=0.001)
    # #767676 on white is the classic 4.54:1 boundary case
    assert a11y.contrast_ratio((0x76, 0x76, 0x76), (255, 255, 255)) == pytest.approx(4.54, abs=0.05)


def test_colour_parsers():
    assert a11y._parse_color("#fff") == (255, 255, 255)
    assert a11y._parse_color("#222222") == (34, 34, 34)
    assert a11y._parse_color("rgb(1, 2, 3)") == (1, 2, 3)
    assert a11y._parse_color("rgba(1, 2, 3, 0.5)") == (1, 2, 3)
    assert a11y._parse_color("not-a-colour") is None
    assert a11y._parse_color("") is None


# ---------------------------------------------------------------------------
# Colour blindness
# ---------------------------------------------------------------------------


def test_colour_only_meaning_is_flagged():
    """A colour class with NO content at all: the colour is the only signal.

    The first version of this test used '<span class="error-text">Bad</span>'
    and asserted a finding. That was wrong: the word "Bad" carries the
    meaning, and the colour is decoration. The rule was also matching the
    substring "text" inside the class name, which is not evidence of
    anything.
    """
    result = a11y.audit_html(
        '<span class="error"></span>', personas=["color_blind"]
    )
    assert "a11y-color-blind-colour-only-meaning" in rules_of(result)


def test_colour_plus_words_is_quiet():
    """THE CONTROL. The word carries the meaning, so the colour is decoration."""
    result = a11y.audit_html(
        '<span class="error-text">Bad</span>', personas=["color_blind"]
    )
    assert "a11y-color-blind-colour-only-meaning" not in rules_of(result)


def test_colour_plus_icon_is_quiet():
    result = a11y.audit_html(
        '<span class="error icon-alert"></span>', personas=["color_blind"]
    )
    assert "a11y-color-blind-colour-only-meaning" not in rules_of(result)


# ---------------------------------------------------------------------------
# Deaf
# ---------------------------------------------------------------------------


def test_video_without_captions_blocks_the_deaf_persona():
    result = a11y.audit_html('<video src="v.mp4"></video>', personas=["deaf"])
    f = findings_for(result, "a11y-deaf-video-no-captions")[0]
    assert f.severity == a11y.Severity.BLOCKER


def test_video_with_captions_is_quiet():
    result = a11y.audit_html(
        '<video src="v.mp4" data-captions="v.vtt"></video>', personas=["deaf"]
    )
    assert "a11y-deaf-video-no-captions" not in rules_of(result)


def test_audio_without_transcript_is_flagged():
    result = a11y.audit_html('<audio src="a.mp3"></audio>', personas=["deaf"])
    assert "a11y-deaf-audio-no-transcript" in rules_of(result)


# ---------------------------------------------------------------------------
# Cognitive
# ---------------------------------------------------------------------------


def test_infinite_animation_is_flagged():
    result = a11y.audit_html(
        '<div style="animation: spin 1s linear infinite">spinner</div>',
        personas=["cognitive"],
    )
    f = findings_for(result, "a11y-cognitive-infinite-animation")[0]
    assert f.severity == a11y.Severity.SERIOUS
    assert f.wcag == "2.2.2 Pause, Stop, Hide"


def test_finite_animation_is_quiet():
    result = a11y.audit_html(
        '<div style="animation: spin 1s linear 3">spinner</div>',
        personas=["cognitive"],
    )
    assert "a11y-cognitive-infinite-animation" not in rules_of(result)


# ---------------------------------------------------------------------------
# Persona selection and API
# ---------------------------------------------------------------------------


def test_only_requested_personas_are_audited():
    result = a11y.audit_html('<video src="v.mp4"></video>', personas=["deaf"])
    assert result.personas_audited == ["deaf"]
    assert {f.persona for f in result.findings} == {"deaf"}


def test_unknown_persona_raises_a_helpful_error():
    with pytest.raises(KeyError) as exc:
        a11y.get_persona("wizard")
    assert "known" in str(exc.value)


def test_all_personas_are_audited_by_default():
    result = a11y.audit_html("<p>x</p>")
    assert set(result.personas_audited) == set(a11y.persona_ids())


def test_result_serialises_to_json_ready_dicts():
    import json

    result = a11y.audit_html('<button></button>')
    payload = result.to_dict()
    json.dumps(payload)  # must not raise
    assert payload["ok"] is False
    assert payload["findings"][0]["consequence"]


def test_by_persona_groups_findings():
    result = a11y.audit_html('<button></button><video src="v.mp4"></video>')
    grouped = result.by_persona()
    assert "keyboard" in grouped
    assert "deaf" in grouped


def test_audit_file_reads_from_disk(tmp_path):
    p = tmp_path / "page.html"
    p.write_text('<button></button>', encoding="utf-8")
    result = a11y.audit_file(str(p), personas=["keyboard"])
    assert result.source == str(p)
    assert "a11y-keyboard-unnamed-control" in rules_of(result)


def test_format_report_leads_with_the_consequence():
    result = a11y.audit_html('<button></button>', personas=["keyboard"])
    report = a11y.format_report(result)
    assert "so what:" in report
    assert "keyboard" in report


def test_format_report_says_none_when_clean():
    result = a11y.audit_html(CLEAN_HTML)
    assert "No findings" in a11y.format_report(result)
