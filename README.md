# tiny-a11y

> **Accessibility checks driven by PERSONAS, not by rule ids.** Every finding
> answers one question: *what does this break for a specific person?* Pure
> Python stdlib, one file, MIT.

```
# From GitHub (recommended -- not yet on PyPI)
pip install git+https://github.com/hussain-alsaibai/tiny-a11y.git
```
or just copy `tiny_a11y.py` into your project.

---

## The idea

A rule-based scanner asks: *does this page violate WCAG 2.2 AA?*

A person-driven audit asks: **what breaks for someone who cannot hover, cannot
see colour, cannot use a keyboard, is deaf, or is distracted?**

Those are different questions, and the second one produces a different kind
of finding. A rule id (`1.4.3`) is a checklist entry. A consequence is a
diagnosis:

```
[BLOCKER] a11y-keyboard-unnamed-control
  element: button.cart-btn
  what:     <button> has no accessible name
  so what:  A keyboard user can focus this control but hears nothing, so
            they cannot know what pressing it will do.
  wcag:     4.1.2 Name, Role, Value
  fix:      Add text inside the element, an aria-label, or an associated <label>.
```

The `so what` line is the product. It is what a rule id cannot say.

---

## The personas

| id | the person | what breaks for them |
|---|---|---|
| `keyboard` | never reaches for the mouse | cannot reach a control, or reaches it and cannot tell what it is |
| `screen_reader` | hears the page rather than sees it | cannot skim it, cannot find a field, cannot jump between sections |
| `low_vision` | needs larger or higher-contrast text | cannot read the text, cannot read it when they zoom |
| `color_blind` | cannot rely on hue | cannot tell two states apart |
| `deaf` | cannot hear audio | gets nothing from a video with no captions |
| `cognitive` | easily distracted | cannot read content that moves, or that never stops |

---

## Quick start

```python
from tiny_a11y import audit_html, format_report

result = audit_html(open("page.html").read())
print(format_report(result))

# or just the machine-readable form
for finding in result.findings:
    print(finding.persona, finding.rule, finding.consequence)
```

### Command line

```
python -m tiny_a11y_cli page.html
python -m tiny_a11y_cli page.html --personas keyboard,screen_reader
python -m tiny_a11y_cli page.html --json
python -m tiny_a11y_cli https://example.com
python -m tiny_a11y_cli page.html --fail-on serious   # a CI gate
```

Exit codes: **0** nothing at or above the threshold, **1** something was
found, **2** the target could not be read. A tool that returns 0 when it
could not even open the file is a tool people stop trusting.

---

## What it checks

**keyboard**
- a control with no accessible name (blocker)
- `tabindex` greater than zero (focus order)
- a click handler on a non-focusable element (a mouse-only path)
- no skip link on a page that has focusable content

**screen_reader**
- a form field with no label (blocker)
- a placeholder used as a label -- a placeholder is not a label
- no headings, or a heading level that skips
- no landmark elements or roles
- no `<meta name="description">`

**low_vision**
- text below 12px
- text/background contrast below 4.5:1 (the ratio is computed, WCAG-style)
- a fixed pixel width on a text container (breaks on reflow)

**color_blind**
- colour as the only carrier of meaning
- a red/green ambiguous text colour

**deaf**
- `<video>` with no captions track (blocker)
- `<audio>` with no transcript

**cognitive**
- an animation that repeats forever
- an animation longer than five seconds

---

## See it, don't read about it

This library *asks* what breaks for a person. The sibling extension
[`tiny-a11y-extension`](https://github.com/hussain-alsaibai/tiny-a11y-extension)
*shows* them: it simulates the six personas on the page you are looking at,
so you can see what they see and what they cannot do. It also reads the live
DOM, so it catches what a static parse cannot - the computed contrast against
the background that is actually behind the text, the rendered font size, a
background image that makes the colour underneath unknown.

## Scope, honestly

This is a **static** auditor. It reads HTML, not a rendered page. That means:

- it cannot see contrast that comes from a stylesheet, only from an inline
  `style` attribute or a `meta theme-color`
- it cannot see focus order in practice, only the `tabindex` attribute
- it cannot run a real accessibility tree

What it CAN do is catch the defects that a person would notice in five
seconds and that a rule list will not prioritise: an unnamed control, a
placeholder pretending to be a label, a video with no captions, colour doing a
job that a word should be doing.

It is not a replacement for axe-core or a manual audit. It is the ten minutes
you spend *before* the manual audit, pointing at the right things.

---

## Why a persona audit and not another rule checker

Rule checkers are good at "does this page violate WCAG". They are bad at
prioritisation, because a rule has no notion of a person: WCAG 1.4.3
(conformance, AA) and WCAG 1.4.10 (reflow, AA) are the same severity, and
one of them costs a person their reading and the other costs them a scrollbar.

A persona audit has a built-in priority: *the keyboard user cannot complete
the purchase* outranks *the metadata description is missing* because only one
of them stops the task.

That is why every finding here carries a `consequence`, and why the severity
is about the person's ability to complete the task, not about the rule number.

---

## Design notes

- **Zero dependencies.** The HTML parser is 60 lines of regex over tags,
  attributes and text. It is not a spec-compliant parser and does not pretend
  to be; it reads the parts that matter for accessibility.
- **Every check has a control.** Each rule ships with a test that shows it
  firing on broken markup *and* staying quiet on correct markup. A finding
  that fires on clean code teaches people to ignore the tool, which is worse
  than shipping nothing.
- **`ok` is false only on blockers.** Serious findings do not fail an audit.
  This is a report, not a gate that only knows pass and fail.

---

## Tests

```
python -m pytest -v
```

49 tests. The suite runs on Python 3.8 through 3.12.

---

## License

MIT. See [LICENSE](LICENSE).
