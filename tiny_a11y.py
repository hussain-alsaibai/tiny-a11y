"""tiny-a11y -- zero-dependency accessibility checks driven by PERSONAS.

The idea, in one line: a page that passes a rule-based scanner can still be
unusable for a specific person. So instead of asking "does this page violate
WCAG 2.2 AA?", this asks "what breaks for someone who cannot hover, cannot
see colour, cannot use a keyboard, is deaf, or is distracted?"

Each PERSONA is a set of concrete checks. Each check produces a Finding that
names the persona, the rule, the element, and -- critically -- the
CONSEQUENCE ("a keyboard user cannot reach the buy button"), because a rule
ID without a consequence is not actionable.

Zero dependencies. Pure Python stdlib. The browser, if you want one, is
yours to pass in (see `audit_html` for a static, no-browser path).

MIT.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

__version__ = "0.1.0"

__all__ = [
    "PERSONAS",
    "Finding",
    "AuditResult",
    "audit_html",
    "audit_elements",
    "audit_file",
    "persona_ids",
    "get_persona",
    "format_report",
    "Severity",
]


# ---------------------------------------------------------------------------
# Severity
# ---------------------------------------------------------------------------


class Severity:
    """Severity levels, ordered. BLOCKER breaks the persona outright."""

    BLOCKER = "blocker"
    SERIOUS = "serious"
    MODERATE = "moderate"
    MINOR = "minor"

    ORDER = (BLOCKER, SERIOUS, MODERATE, MINOR)

    @classmethod
    def rank(cls, severity: str) -> int:
        try:
            return cls.ORDER.index(severity)
        except ValueError:
            return len(cls.ORDER)


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    """One problem, seen through one persona's eyes.

    Attributes:
        persona: the persona id the problem was found for ("keyboard", ...).
        rule: a stable, short rule id ("a11y-keyboard-trap", ...).
        severity: one of Severity.*.
        message: what is wrong, in plain words.
        consequence: what a person in this persona CANNOT DO because of it.
            This is the field that makes the finding worth acting on; a rule
            id on its own is a checklist, not a diagnosis.
        element: a CSS-ish selector or snippet identifying the element.
        wcag: the WCAG 2.2 success criterion, when one applies.
        fix: what to do about it.
        snippet: the offending source, truncated.
    """

    persona: str
    rule: str
    severity: str
    message: str
    consequence: str
    element: str = ""
    wcag: str = ""
    fix: str = ""
    snippet: str = ""

    def to_dict(self) -> Dict[str, str]:
        return {
            "persona": self.persona,
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "consequence": self.consequence,
            "element": self.element,
            "wcag": self.wcag,
            "fix": self.fix,
            "snippet": self.snippet,
        }

    def __str__(self) -> str:  # pragma: no cover - formatting only
        loc = f" [{self.element}]" if self.element else ""
        return f"{self.severity.upper()} {self.persona}/{self.rule}{loc}: {self.message}"


@dataclass
class AuditResult:
    """The result of one audit run."""

    findings: List[Finding] = field(default_factory=list)
    personas_audited: List[str] = field(default_factory=list)
    elements_seen: int = 0
    source: str = ""

    @property
    def blockers(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == Severity.BLOCKER]

    @property
    def ok(self) -> bool:
        """True when nothing BLOCKER was found.

        Serious findings do NOT make an audit fail. A persona-based audit
        reports what it found; it is not a gate that only knows pass/fail.
        """
        return not self.blockers

    def by_persona(self) -> Dict[str, List[Finding]]:
        out: Dict[str, List[Finding]] = {}
        for f in self.findings:
            out.setdefault(f.persona, []).append(f)
        return out

    def by_severity(self) -> Dict[str, int]:
        counts = {s: 0 for s in Severity.ORDER}
        for f in self.findings:
            counts[f.severity] = counts.get(f.severity, 0) + 1
        return counts

    def to_dict(self) -> Dict:
        return {
            "source": self.source,
            "elements_seen": self.elements_seen,
            "personas_audited": list(self.personas_audited),
            "ok": self.ok,
            "counts_by_severity": self.by_severity(),
            "findings": [f.to_dict() for f in self.findings],
        }


# ---------------------------------------------------------------------------
# Element model
# ---------------------------------------------------------------------------


@dataclass
class Element:
    """A minimal element extracted from HTML.

    Deliberately tiny: a tag, a dict of attributes, the inner text, and a
    rough position so findings can be located in a file.
    """

    tag: str
    attrs: Dict[str, str] = field(default_factory=dict)
    text: str = ""
    index: int = 0
    snippet: str = ""
    children: List["Element"] = field(default_factory=list)

    @property
    def selector(self) -> str:
        """A CSS-ish selector good enough to find the element again."""
        base = self.tag
        eid = self.attrs.get("id")
        if eid:
            return f"#{eid}"
        cls = self.attrs.get("class", "").strip()
        if cls:
            first = cls.split()[0]
            return f"{base}.{first}"
        return f"{base}[{self.index}]"

    def descendants(self) -> Iterable["Element"]:
        for child in self.children:
            yield child
            for sub in child.descendants():
                yield sub


# ---------------------------------------------------------------------------
# HTML parsing (stdlib only)
# ---------------------------------------------------------------------------


_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}

# Elements that carry meaning for a keyboard user even without a visible
# label: if these have no accessible name, the persona is blocked.
_INTERACTIVE_TAGS = {"a", "button", "input", "select", "textarea", "summary"}


def _parse_attrs(raw: str) -> Dict[str, str]:
    attrs: Dict[str, str] = {}
    for m in re.finditer(r"([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", raw):
        name = m.group(1).lower()
        value = m.group(2).strip()
        if value[:1] in ('"', "'"):
            value = value[1:-1]
        attrs[name] = html.unescape(value)
    # boolean attributes (e.g. disabled, checked) have no value
    for m in re.finditer(r"\s([a-zA-Z-]+)(?=[\s/>])", raw):
        attrs.setdefault(m.group(1).lower(), "")
    return attrs


def parse_html(source: str) -> List[Element]:
    """Parse HTML into a small element tree. Good enough for a11y checks.

    This is NOT a spec-compliant parser. It is a scanner that sees the tags,
    attributes and text that matter for accessibility, without pulling in a
    dependency. It reads `script`/`style` bodies as opaque text.
    """
    roots: List[Element] = []
    stack: List[Element] = []
    index = 0
    pos = 0
    pattern = re.compile(r"<!--.*?-->|<[^>]+>", re.S)

    for match in pattern.finditer(source):
        text = source[pos:match.start()]
        if text.strip() and stack:
            stack[-1].text += html.unescape(text)
        pos = match.end()

        token = match.group(0)
        if token.startswith("<!--"):
            continue

        if token.startswith("</"):
            name = token[2:-1].strip().lower().split()[0] if token[2:-1].strip() else ""
            for i in range(len(stack) - 1, -1, -1):
                if stack[i].tag == name:
                    del stack[i:]
                    break
            continue

        inner = token[1:-1].strip()
        if not inner:
            continue
        if inner.startswith("/"):
            continue

        name_match = re.match(r"([a-zA-Z][-a-zA-Z0-9:_]*)", inner)
        if not name_match:
            continue
        tag = name_match.group(1).lower()
        attrs = _parse_attrs(inner[name_match.end():])
        index += 1
        element = Element(
            tag=tag,
            attrs=attrs,
            text="",
            index=index,
            snippet=token[:160],
        )
        if stack:
            stack[-1].children.append(element)
        else:
            roots.append(element)
        if tag not in _VOID_TAGS and not inner.rstrip().endswith("/"):
            stack.append(element)

    return roots


def iter_elements(roots: Sequence[Element]) -> Iterable[Element]:
    for root in roots:
        yield root
        for sub in root.descendants():
            yield sub


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------


def _visible_text(element: Element) -> str:
    return re.sub(r"\s+", " ", (element.text or "")).strip()


def _accessible_name(element: Element) -> str:
    """The best available accessible name for an element.

    Order follows the accessibility name computation closely enough for a
    scanner: aria-label, aria-labelledby (resolved), the associated <label>,
    alt text, title, then the element's own text content.
    """
    aria_label = element.attrs.get("aria-label", "").strip()
    if aria_label:
        return aria_label

    labelledby = element.attrs.get("aria-labelledby", "").strip()
    if labelledby:
        return "[aria-labelledby -> " + labelledby + "]"

    if element.tag == "input":
        itype = element.attrs.get("type", "text").lower()
        if itype == "submit":
            return element.attrs.get("value", "Submit")
        if itype == "image":
            return element.attrs.get("alt", "")
        if itype in ("button", "reset"):
            return element.attrs.get("value", "")

    if element.tag == "img":
        return element.attrs.get("alt", "")

    if element.tag in ("button", "a", "summary"):
        text = _visible_text(element)
        if text:
            return text

    title = element.attrs.get("title", "").strip()
    if title:
        return title

    return _visible_text(element)


def _is_hidden(element: Element) -> bool:
    """Hidden from assistive tech (aria-hidden, hidden attr, display:none)."""
    if element.attrs.get("aria-hidden", "").lower() == "true":
        return True
    if "hidden" in element.attrs:
        return True
    style = element.attrs.get("style", "").replace(" ", "").lower()
    if "display:none" in style:
        return True
    if "visibility:hidden" in style:
        return True
    return False


# ---------------------------------------------------------------------------
# Audit context
# ---------------------------------------------------------------------------


class _Context:
    """Everything a check needs, computed once per audit."""

    def __init__(self, roots: Sequence[Element], source: str = "") -> None:
        self.roots = list(roots)
        self.source = source
        self.elements: List[Element] = list(iter_elements(self.roots))
        self.by_id: Dict[str, Element] = {
            e.attrs["id"]: e for e in self.elements if e.attrs.get("id")
        }
        self.labels: Dict[str, str] = {}
        self._collect_labels()

    def _collect_labels(self) -> None:
        for el in self.elements:
            if el.tag != "label":
                continue
            text = _visible_text(el)
            target = el.attrs.get("for", "").strip()
            if target:
                self.labels[target] = text
            else:
                # a wrapping label labels the first input inside it
                for child in el.descendants():
                    if child.tag in ("input", "select", "textarea"):
                        child.attrs.setdefault("_labelled_by", text)
                        break

    def label_for(self, element: Element) -> str:
        """The label text for a form control, from any source."""
        eid = element.attrs.get("id", "").strip()
        if eid and eid in self.labels:
            return self.labels[eid]
        wrapped = element.attrs.get("_labelled_by", "").strip()
        if wrapped:
            return wrapped
        if element.attrs.get("aria-label", "").strip():
            return element.attrs["aria-label"].strip()
        if element.attrs.get("aria-labelledby", "").strip():
            return element.attrs["aria-labelledby"].strip()
        if element.tag == "input":
            itype = element.attrs.get("type", "text").lower()
            if itype in ("submit", "button"):
                return element.attrs.get("value", "")
            if itype == "image":
                return element.attrs.get("alt", "")
        if element.tag == "textarea":
            return element.attrs.get("placeholder", "")
        return ""

    def has_focusable(self) -> bool:
        return any(
            e.tag in _INTERACTIVE_TAGS or "tabindex" in e.attrs for e in self.elements
        )

    def meta_content(self, name: str) -> str:
        for el in self.elements:
            if el.tag == "meta" and el.attrs.get("name", "").lower() == name.lower():
                return el.attrs.get("content", "")
        return ""

    def html_element(self) -> Optional[Element]:
        for el in self.elements:
            if el.tag == "html":
                return el
        return None


# ---------------------------------------------------------------------------
# Colour helpers (low_vision / color_blind)
# ---------------------------------------------------------------------------


def _parse_color(value: str) -> Optional[Tuple[int, int, int]]:
    """Parse #rgb, #rrggbb, rgb(), rgba() into an (r, g, b) tuple."""
    v = (value or "").strip().lower()
    if not v:
        return None
    if v.startswith("#"):
        h = v[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) != 6:
            return None
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except ValueError:
            return None
    m = re.match(r"rgba?\(([^)]+)\)", v)
    if m:
        parts = [p.strip() for p in m.group(1).split(",")]
        if len(parts) >= 3:
            try:
                return (int(parts[0]), int(parts[1]), int(parts[2]))
            except ValueError:
                return None
    return None


def _relative_luminance(rgb: Tuple[int, int, int]) -> float:
    def channel(c: int) -> float:
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg: Tuple[int, int, int], bg: Tuple[int, int, int]) -> float:
    """WCAG contrast ratio between two colours (1.0 to 21.0)."""
    l1 = _relative_luminance(fg)
    l2 = _relative_luminance(bg)
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


def _style_map(element: Element) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for decl in (element.attrs.get("style", "") or "").split(";"):
        if ":" in decl:
            k, val = decl.split(":", 1)
            out[k.strip().lower()] = val.strip()
    return out


# ---------------------------------------------------------------------------
# Persona checks
# ---------------------------------------------------------------------------


def _check_keyboard(ctx: _Context) -> List[Finding]:
    """KEYBOARD: can a person who never uses a mouse complete the task?

    The checks are about REACH and NAME, because those are the two ways a
    keyboard user is stopped: they cannot get to the control, or they get to
    it and cannot tell what it is.
    """
    out: List[Finding] = []

    # 1. A control with no accessible name is unusable.
    for el in ctx.elements:
        if el.tag not in _INTERACTIVE_TAGS:
            continue
        if _is_hidden(el):
            continue
        itype = el.attrs.get("type", "").lower()
        if el.tag == "input" and itype in ("hidden",):
            continue
        # Form controls are named by an associated <label>, which
        # _accessible_name cannot see (it has no context). Use the context's
        # label_for, which resolves <label for=...>, a wrapping <label>, and
        # aria-label/aria-labelledby in one place.
        if el.tag in ("input", "select", "textarea"):
            name = ctx.label_for(el) or _accessible_name(el)
        else:
            name = _accessible_name(el)
        if not name.strip():
            out.append(Finding(
                persona="keyboard",
                rule="a11y-keyboard-unnamed-control",
                severity=Severity.BLOCKER,
                message=f"<{el.tag}> has no accessible name",
                consequence=(
                    "A keyboard user can focus this control but hears nothing, "
                    "so they cannot know what pressing it will do."
                ),
                element=el.selector,
                wcag="4.1.2 Name, Role, Value",
                fix="Add text inside the element, an aria-label, or an associated <label>.",
                snippet=el.snippet,
            ))

    # 2. A positive tabindex takes focus OUT of document order.
    for el in ctx.elements:
        raw = el.attrs.get("tabindex", "").strip()
        if not raw:
            continue
        try:
            value = int(raw)
        except ValueError:
            continue
        if value > 0:
            out.append(Finding(
                persona="keyboard",
                rule="a11y-keyboard-positive-tabindex",
                severity=Severity.SERIOUS,
                message=f"tabindex=\"{value}\" on <{el.tag}>",
                consequence=(
                    "This control is focused before everything else, so the "
                    "keyboard user has to tab through it repeatedly on every "
                    "page to reach the content they came for."
                ),
                element=el.selector,
                wcag="2.4.3 Focus Order",
                fix="Remove the positive tabindex, or use 0 so the element stays in document order.",
                snippet=el.snippet,
            ))

    # 3. A click handler on a non-interactive element is a mouse-only path.
    for el in ctx.elements:
        if el.tag in _INTERACTIVE_TAGS:
            continue
        has_click = "onclick" in el.attrs or "role" in el.attrs and el.attrs.get("role", "").lower() == "button"
        if not has_click:
            continue
        if el.tag in ("body", "html", "div", "span", "p", "li"):
            out.append(Finding(
                persona="keyboard",
                rule="a11y-keyboard-mouse-only-handler",
                severity=Severity.SERIOUS,
                message=f"<{el.tag}> carries a click handler but is not focusable",
                consequence=(
                    "A keyboard user cannot trigger this at all -- the action "
                    "exists only for the mouse."
                ),
                element=el.selector,
                wcag="2.1.1 Keyboard",
                fix="Use a <button> or <a>, or add tabindex=\"0\" plus a key handler for Enter and Space.",
                snippet=el.snippet,
            ))

    # 4. Skip links: the standard way back for a keyboard user.
    if ctx.has_focusable():
        has_skip = any(
            el.tag == "a" and "skip" in _accessible_name(el).lower()
            for el in ctx.elements
        )
        if not has_skip:
            out.append(Finding(
                persona="keyboard",
                rule="a11y-keyboard-no-skip-link",
                severity=Severity.MODERATE,
                message="no skip link to the main content",
                consequence=(
                    "A keyboard user must tab through every navigation item on "
                    "every page before reaching the content."
                ),
                element="document",
                wcag="2.4.1 Bypass Blocks",
                fix='Add <a href="#main" class="skip-link">Skip to content</a> as the first focusable element.',
                snippet="",
            ))

    return out


def _check_low_vision(ctx: _Context) -> List[Finding]:
    """LOW_VISION: can a person who cannot read small print use this?

    Focuses on text size and contrast, the two things a static scanner can
    actually measure without a rendered page.
    """
    out: List[Finding] = []

    # 1. Text smaller than 12px is a real barrier for low vision.
    for el in ctx.elements:
        style = _style_map(el)
        raw = style.get("font-size", "").strip().lower()
        if not raw:
            continue
        m = re.match(r"([0-9.]+)px", raw)
        if not m:
            continue
        size = float(m.group(1))
        if size < 12 and el.tag in ("p", "span", "small", "label", "li", "td", "div"):
            out.append(Finding(
                persona="low_vision",
                rule="a11y-low-vision-tiny-text",
                severity=Severity.SERIOUS,
                message=f"font-size: {size}px on <{el.tag}>",
                consequence=(
                    "A person with low vision cannot read this text without "
                    "zooming, and zooming breaks the layout around it."
                ),
                element=el.selector,
                wcag="1.4.4 Resize Text",
                fix="Use at least 16px for body text, or express the size in rem so it scales with the user's font size.",
                snippet=el.snippet,
            ))

    # 2. Text colour vs background colour, when both are known.
    body = ctx.html_element()
    default_bg = _parse_color(ctx.meta_content("theme-color")) if ctx.meta_content("theme-color") else None
    default_bg = default_bg or (255, 255, 255)
    for el in ctx.elements:
        style = _style_map(el)
        fg_raw = style.get("color", "")
        bg_raw = style.get("background-color", "") or style.get("background", "")
        fg = _parse_color(fg_raw)
        bg = _parse_color(bg_raw) if bg_raw else default_bg
        if fg is None or bg is None:
            continue
        ratio = contrast_ratio(fg, bg)
        if ratio < 4.5:
            out.append(Finding(
                persona="low_vision",
                rule="a11y-low-vision-contrast",
                severity=Severity.SERIOUS if ratio < 3 else Severity.MODERATE,
                message=f"contrast {ratio:.2f}:1 ({fg_raw} on {bg_raw})",
                consequence=(
                    "A person with low vision cannot read this text against "
                    "its background at all."
                ),
                element=el.selector,
                wcag="1.4.3 Contrast (Minimum)",
                fix="Raise the contrast to at least 4.5:1 for body text, or 3:1 for large text.",
                snippet=el.snippet,
            ))

    # 3. Text that can only be read at one fixed width (a hard pixel width
    #    on a text container) breaks when the user enlarges text.
    for el in ctx.elements:
        style = _style_map(el)
        width = style.get("width", "").strip().lower()
        if width.endswith("px") and el.tag in ("p", "div", "span", "td"):
            out.append(Finding(
                persona="low_vision",
                rule="a11y-low-vision-fixed-width-text",
                severity=Severity.MINOR,
                message=f"fixed width: {width} on <{el.tag}>",
                consequence=(
                    "When this person enlarges their text, the fixed width "
                    "clips it instead of reflowing it."
                ),
                element=el.selector,
                wcag="1.4.10 Reflow",
                fix="Use max-width or a percentage instead of a fixed pixel width.",
                snippet=el.snippet,
            ))

    return out


def _check_color_blind(ctx: _Context) -> List[Finding]:
    """COLOR_BLIND: can a person who cannot distinguish red from green read it?

    The check that matters is not the colours themselves but whether colour
    is the ONLY thing carrying the meaning.
    """
    out: List[Finding] = []

    green = (0, 128, 0)
    red = (255, 0, 0)
    for el in ctx.elements:
        style = _style_map(el)
        colour = _parse_color(style.get("color", ""))
        if colour is None:
            continue
        # Distinguishability under deuteranopia: R and G collapse toward the
        # same value, so a red/green pair becomes indistinguishable.
        def collapse(c: Tuple[int, int, int]) -> float:
            r, g, b = c
            return 0.625 * r + 0.375 * g

        def distance(c1: Tuple[int, int, int], c2: Tuple[int, int, int]) -> float:
            return abs(collapse(c1) - collapse(c2))

        if distance(colour, green) < 40 and distance(colour, red) < 40:
            out.append(Finding(
                persona="color_blind",
                rule="a11y-color-blind-red-green",
                severity=Severity.MODERATE,
                message=f"colour {style.get('color')} is red-green ambiguous",
                consequence=(
                    "A person with red-green colour blindness cannot tell "
                    "this apart from the other red/green element on the page."
                ),
                element=el.selector,
                wcag="1.4.1 Use of Color",
                fix="Add a second signal: an icon, a word, a shape, or a pattern.",
                snippet=el.snippet,
            ))

    # Colour-only signalling: an element that carries meaning via colour
    # class names and nothing else.
    for el in ctx.elements:
        cls = el.attrs.get("class", "").lower()
        if not cls:
            continue
        colour_words = (
            # hue names
            "red", "green", "yellow", "blue", "orange", "purple", "grey", "gray",
            # and the state words, which encode a visual state just as surely
            "error", "success", "warning", "danger", "invalid", "disabled",
        )
        has_colour = any(w in cls for w in colour_words)
        # Note: "text" is NOT in this list. "error-text" contains it,
        # and a class name is not evidence that the element has a text
        # alternative -- the element's own CONTENT is. That is has_words.
        has_other = any(w in cls for w in ("icon", "label", "sr-only", "visually-hidden"))
        # The element must ALSO have no textual alternative. A span whose
        # class says "error" but whose text says "Bad" is fine -- the word
        # carries the meaning and the colour is decoration. A span with a
        # colour class and NO content is colour-alone, which is the finding.
        has_words = bool(_visible_text(el)) or bool(el.attrs.get("aria-label", "").strip())
        if has_colour and not has_other and not has_words and el.tag in ("span", "i", "div", "p"):
            out.append(Finding(
                persona="color_blind",
                rule="a11y-color-blind-colour-only-meaning",
                severity=Severity.MODERATE,
                message=f"class=\"{el.attrs.get('class')}\" carries meaning by colour alone",
                consequence=(
                    "A person with colour blindness cannot tell what state this "
                    "element is in -- the colour was the only signal."
                ),
                element=el.selector,
                wcag="1.4.1 Use of Color",
                fix="Pair the colour with text or an icon, and mark the text for screen readers.",
                snippet=el.snippet,
            ))

    return out


def _check_deaf(ctx: _Context) -> List[Finding]:
    """DEAF: can a person who cannot hear get the same information?

    Captions on video, and text alternatives for audio.
    """
    out: List[Finding] = []

    for el in ctx.elements:
        if el.tag == "video":
            has_caption = el.attrs.get("captions") or el.attrs.get("data-captions")
            if not has_caption:
                out.append(Finding(
                    persona="deaf",
                    rule="a11y-deaf-video-no-captions",
                    severity=Severity.BLOCKER,
                    message="<video> with no captions track",
                    consequence=(
                        "A deaf person cannot hear the dialogue or the audio "
                        "description, so they cannot follow the video at all."
                    ),
                    element=el.selector,
                    wcag="1.2.2 Captions (Prerecorded)",
                    fix="Add a <track kind=\"captions\"> child with a WebVTT file.",
                    snippet=el.snippet,
                ))
        if el.tag == "audio":
            out.append(Finding(
                persona="deaf",
                rule="a11y-deaf-audio-no-transcript",
                severity=Severity.SERIOUS,
                message="<audio> with no text alternative",
                consequence=(
                    "A deaf person gets nothing from this audio -- there is no "
                    "transcript to read."
                ),
                element=el.selector,
                wcag="1.2.1 Audio-only and Video-only (Prerecorded)",
                fix="Provide a transcript or a description next to the audio.",
                snippet=el.snippet,
            ))

    return out


def _check_cognitive(ctx: _Context) -> List[Finding]:
    """COGNITIVE: can a person who is distracted or tired finish the task?

    Timeless reading, consistent language, and no motion that will not stop.
    """
    out: List[Finding] = []

    for el in ctx.elements:
        style = _style_map(el)
        anim = style.get("animation", "").lower()
        if "infinite" in anim:
            out.append(Finding(
                persona="cognitive",
                rule="a11y-cognitive-infinite-animation",
                severity=Severity.SERIOUS,
                message=f"animation: {anim}",
                consequence=(
                    "This animation never stops, so a person with an attention "
                    "difference or a vestibular disorder cannot read the page."
                ),
                element=el.selector,
                wcag="2.2.2 Pause, Stop, Hide",
                fix="Run the animation at most three times, or honour prefers-reduced-motion.",
                snippet=el.snippet,
            ))

        if style.get("animation-duration", "").strip().lower().endswith("ms"):
            try:
                ms = float(style["animation-duration"].strip()[:-2])
            except ValueError:
                ms = 0
            if ms > 5000:
                out.append(Finding(
                    persona="cognitive",
                    rule="a11y-cognitive-long-animation",
                    severity=Severity.MINOR,
                    message=f"animation-duration: {ms:.0f}ms",
                    consequence=(
                        "This content moves for longer than five seconds, so a "
                        "person reading slowly loses their place."
                    ),
                    element=el.selector,
                    wcag="2.2.2 Pause, Stop, Hide",
                    fix="Shorten the animation or give the reader a way to pause it.",
                    snippet=el.snippet,
                ))

    return out


def _check_screen_reader(ctx: _Context) -> List[Finding]:
    """SCREEN_READER: can a person using a screen reader navigate this?

    Structure: landmarks, headings in order, and a page title.
    """
    out: List[Finding] = []

    if not ctx.meta_content("description") and not any(
        e.tag == "meta" and e.attrs.get("name", "").lower() == "description" for e in ctx.elements
    ):
        out.append(Finding(
            persona="screen_reader",
            rule="a11y-screen-reader-no-meta-description",
            severity=Severity.MINOR,
            message="no <meta name=\"description\">",
            consequence=(
                "A screen reader user searching by content has nothing to "
                "match against."
            ),
            element="document",
            wcag="1.3.1 Info and Relationships",
            fix="Add <meta name=\"description\" content=\"...\"> describing the page.",
            snippet="",
        ))

    landmarks = {
        "main", "nav", "header", "footer", "aside", "form", "section",
    }
    has_landmark = any(
        e.tag in landmarks or e.attrs.get("role") in landmarks for e in ctx.elements
    )
    if not has_landmark:
        out.append(Finding(
            persona="screen_reader",
            rule="a11y-screen-reader-no-landmarks",
            severity=Severity.MODERATE,
            message="no landmark elements or roles",
            consequence=(
                "A screen reader user has to read the whole page linearly, "
                "because there is nothing to jump between."
            ),
            element="document",
            wcag="1.3.1 Info and Relationships",
            fix="Wrap the content in <main>, the nav in <nav>, and so on.",
            snippet="",
        ))

    headings = [e for e in ctx.elements if re.match(r"^h[1-6]$", e.tag)]
    if not headings:
        out.append(Finding(
            persona="screen_reader",
            rule="a11y-screen-reader-no-headings",
            severity=Severity.MODERATE,
            message="no headings on the page",
            consequence=(
                "A screen reader user cannot skim the page by heading, so "
                "they must read all of it to find the section they want."
            ),
            element="document",
            wcag="1.3.1 Info and Relationships",
            fix="Use h1-h6 in order to describe the structure of the page.",
            snippet="",
        ))
    else:
        levels = [int(e.tag[1]) for e in headings]
        for prev, nxt in zip(levels, levels[1:]):
            if nxt > prev + 1:
                out.append(Finding(
                    persona="screen_reader",
                    rule="a11y-screen-reader-heading-skip",
                    severity=Severity.MODERATE,
                    message=f"heading level jumps from h{prev} to h{nxt}",
                    consequence=(
                        "A screen reader user navigating by heading level skips a "
                        "level, which makes the outline they are reading look "
                        "broken."
                    ),
                    element="document",
                    wcag="1.3.1 Info and Relationships",
                    fix=f"Use an h{prev + 1} heading between them, or renumber the headings.",
                    snippet="",
                ))
                break

    # Form controls need a programmatic label, not just a placeholder.
    for el in ctx.elements:
        if el.tag not in ("input", "select", "textarea"):
            continue
        itype = el.attrs.get("type", "text").lower()
        if itype in ("hidden", "submit", "button", "reset", "image"):
            continue
        if _is_hidden(el):
            continue
        label = ctx.label_for(el)
        placeholder = el.attrs.get("placeholder", "").strip()
        if not label and placeholder:
            out.append(Finding(
                persona="screen_reader",
                rule="a11y-screen-reader-placeholder-as-label",
                severity=Severity.SERIOUS,
                message=f"<{el.tag}> has a placeholder but no label",
                consequence=(
                    "A screen reader user hears no label for this field -- the "
                    "placeholder is not a label, and it disappears the moment "
                    "they type."
                ),
                element=el.selector,
                wcag="3.3.2 Labels or Instructions",
                fix="Add a <label for=...> or aria-label; keep the placeholder as a hint only.",
                snippet=el.snippet,
            ))
        elif not label:
            out.append(Finding(
                persona="screen_reader",
                rule="a11y-screen-reader-unlabelled-field",
                severity=Severity.BLOCKER,
                message=f"<{el.tag}> has no label at all",
                consequence=(
                    "A screen reader user hears an unlabelled field and has "
                    "no way to know what to put in it."
                ),
                element=el.selector,
                wcag="3.3.2 Labels or Instructions",
                fix="Add a <label for=...> or aria-label.",
                snippet=el.snippet,
            ))

    return out


# ---------------------------------------------------------------------------
# Persona registry
# ---------------------------------------------------------------------------


@dataclass
class Persona:
    """A persona: an id, a description of the person, and their checks."""

    id: str
    name: str
    description: str
    check: Callable[[_Context], List[Finding]]

    def to_dict(self) -> Dict[str, str]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
        }


PERSONAS: Dict[str, Persona] = {
    p.id: p
    for p in (
        Persona(
            id="keyboard",
            name="Keyboard user",
            description="Navigates everything with a keyboard; never reaches for the mouse.",
            check=_check_keyboard,
        ),
        Persona(
            id="screen_reader",
            name="Screen reader user",
            description="Hears the page rather than sees it; navigates by structure.",
            check=_check_screen_reader,
        ),
        Persona(
            id="low_vision",
            name="Low vision",
            description="Needs larger or higher-contrast text; may zoom the page.",
            check=_check_low_vision,
        ),
        Persona(
            id="color_blind",
            name="Colour blind",
            description="Cannot rely on hue; needs a second signal for meaning.",
            check=_check_color_blind,
        ),
        Persona(
            id="deaf",
            name="Deaf or hard of hearing",
            description="Cannot hear audio; needs captions or a transcript.",
            check=_check_deaf,
        ),
        Persona(
            id="cognitive",
            name="Cognitive difference",
            description="Easily distracted; needs content that stays still and reads fast.",
            check=_check_cognitive,
        ),
    )
}


def persona_ids() -> List[str]:
    return list(PERSONAS)


def get_persona(persona_id: str) -> Persona:
    try:
        return PERSONAS[persona_id]
    except KeyError:
        raise KeyError(
            f"unknown persona {persona_id!r}; known: {', '.join(PERSONAS)}"
        ) from None


# ---------------------------------------------------------------------------
# The audit
# ---------------------------------------------------------------------------


def audit_elements(
    elements: Sequence[Element],
    personas: Optional[Iterable[str]] = None,
    source: str = "",
) -> AuditResult:
    """Audit an element tree against the given personas."""
    ctx = _Context(list(elements), source=source)
    ids = list(personas) if personas is not None else persona_ids()
    result = AuditResult(personas_audited=ids, elements_seen=len(ctx.elements), source=source)
    for pid in ids:
        persona = get_persona(pid)
        for finding in persona.check(ctx):
            result.findings.append(finding)
    # Worst first, then by persona, so the report leads with what blocks.
    result.findings.sort(
        key=lambda f: (Severity.rank(f.severity), f.persona, f.rule, f.element)
    )
    return result


def audit_html(
    source: str,
    personas: Optional[Iterable[str]] = None,
    source_name: str = "",
) -> AuditResult:
    """Audit an HTML string against the given personas."""
    return audit_elements(parse_html(source), personas=personas, source=source_name)


def audit_file(
    path: str,
    personas: Optional[Iterable[str]] = None,
) -> AuditResult:
    """Audit an HTML file on disk."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        content = fh.read()
    return audit_html(content, personas=personas, source_name=path)


def format_report(result: AuditResult) -> str:
    """A readable report. The consequence comes first, because that is the
    part that tells the reader why they should care."""
    lines: List[str] = []
    lines.append(f"tiny-a11y {__version__}")
    if result.source:
        lines.append(f"source: {result.source}")
    lines.append(
        f"elements: {result.elements_seen} | personas: "
        f"{', '.join(result.personas_audited)}"
    )
    counts = result.by_severity()
    lines.append(
        "findings: " + ", ".join(f"{counts[s]} {s}" for s in Severity.ORDER if counts.get(s))
        if any(counts.values())
        else "findings: none"
    )
    lines.append("")
    if not result.findings:
        lines.append("No findings for the personas audited.")
        return "\n".join(lines)

    current_persona = None
    for finding in result.findings:
        if finding.persona != current_persona:
            current_persona = finding.persona
            persona = PERSONAS.get(current_persona)
            lines.append("=" * 68)
            lines.append(f"{current_persona}: {persona.name if persona else ''}")
            if persona:
                lines.append(f"  {persona.description}")
            lines.append("=" * 68)
        lines.append(f"\n[{finding.severity.upper()}] {finding.rule}")
        if finding.element:
            lines.append(f"  element: {finding.element}")
        lines.append(f"  what:     {finding.message}")
        lines.append(f"  so what:  {finding.consequence}")
        if finding.wcag:
            lines.append(f"  wcag:     {finding.wcag}")
        if finding.fix:
            lines.append(f"  fix:      {finding.fix}")
        if finding.snippet:
            lines.append(f"  snippet:  {finding.snippet[:120]}")
    return "\n".join(lines)
