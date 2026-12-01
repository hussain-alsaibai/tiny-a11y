"""Tests for the tiny-a11y command line.

The exit code IS the CI contract, so it is tested like one: 0 for clean,
1 for a finding at or above the threshold, 2 for "could not run". A tool
that returns 0 when it could not even read the file is a tool people stop
trusting.
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tiny_a11y_cli as cli


CLEAN = """<!DOCTYPE html><html lang="en"><head><meta name="description" content="x">
<title>t</title></head><body><a href="#m" class="skip-link">Skip</a><main id="m">
<h1>t</h1><p style="font-size:18px;color:#222;background-color:#fff">ok</p>
<img src="a.png" alt="a"></main></body></html>"""

BROKEN = '<button></button>'


def test_missing_file_exits_2(tmp_path):
    assert cli.main([str(tmp_path / "nope.html")]) == 2


def test_clean_page_exits_0(tmp_path):
    p = tmp_path / "ok.html"
    p.write_text(CLEAN, encoding="utf-8")
    assert cli.main([str(p)]) == 0


def test_blocker_exits_1(tmp_path):
    p = tmp_path / "bad.html"
    p.write_text(BROKEN, encoding="utf-8")
    assert cli.main([str(p), "--personas", "keyboard"]) == 1


def test_threshold_is_respected(tmp_path):
    """A moderate finding is 1 at --fail-on moderate and 0 at blocker."""
    p = tmp_path / "mod.html"
    p.write_text("<p>text</p>", encoding="utf-8")
    assert cli.main([str(p), "--personas", "screen_reader", "--fail-on", "moderate"]) == 1
    assert cli.main([str(p), "--personas", "screen_reader", "--fail-on", "blocker"]) == 0


def test_unknown_persona_is_an_error(tmp_path, capsys):
    p = tmp_path / "x.html"
    p.write_text(CLEAN, encoding="utf-8")
    with pytest.raises(SystemExit):
        cli.main([str(p), "--personas", "wizard"])
    err = capsys.readouterr().err
    assert "wizard" in err
    assert "keyboard" in err  # it lists the known ones


def test_json_output_is_valid_json(tmp_path, capsys):
    p = tmp_path / "bad.html"
    p.write_text(BROKEN, encoding="utf-8")
    cli.main([str(p), "--personas", "keyboard", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["findings"][0]["consequence"]


def test_text_output_contains_the_consequence(tmp_path, capsys):
    p = tmp_path / "bad.html"
    p.write_text(BROKEN, encoding="utf-8")
    cli.main([str(p), "--personas", "keyboard"])
    out = capsys.readouterr().out
    assert "so what:" in out
    assert "wcag:" in out
    assert "fix:" in out
