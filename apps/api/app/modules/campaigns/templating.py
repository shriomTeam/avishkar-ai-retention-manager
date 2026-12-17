"""Email templates: placeholders, HTML cleaning and rendering.

Only {first_name} and {clinic_name} exist. Anything else in braces that looks like a placeholder is rejected before
anything is sent, and a rendered message can never contain a raw placeholder.
"""

import html as htmllib
import re
from html.parser import HTMLParser

PLACEHOLDERS = ("first_name", "clinic_name")
MAX_SUBJECT = 150  # leaves room for the demo label and still fits the messages table
MAX_BODY = 200_000
MAX_SMS = 400  # characters, before the "Reply STOP" line the send path adds
_TOKEN = re.compile(r"\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}")  # {first_name}. CSS such as {color:red} is not a placeholder

NEUTRAL = {"en": "there", "fr": "à vous"}  # "Hi there," / "Bonjour à vous,"
_GREETING_FR = re.compile(r"\b(Bonjour|Bonsoir|Salut|Cher|Chère|Chere)\s+\{\s*first_name\s*\}", re.I)
_GREETING_EN_DEAR = re.compile(r"\b(Dear)\s+\{\s*first_name\s*\}", re.I)


class TemplateError(ValueError):
    pass


def placeholders_in(text: str) -> list[str]:
    return _TOKEN.findall(text or "")


def check(subject: str, body: str) -> list[str]:
    """Problems with a template, in plain words. Empty list = fine."""
    errors = []
    if not (subject or "").strip():
        errors.append("The subject is empty")
    elif "\n" in subject or "\r" in subject:
        errors.append("The subject must be one line")
    elif len(subject) > MAX_SUBJECT:
        errors.append(f"The subject is longer than {MAX_SUBJECT} characters")
    if not (body or "").strip():
        errors.append("The message is empty")
    elif len(body) > MAX_BODY:
        errors.append("The message is too long")
    both = f"{subject}\n{body}"
    if "{{" in both or "}}" in both:
        errors.append("Use single braces for placeholders, like {first_name}")
    unknown = sorted({p for p in placeholders_in(both) if p not in PLACEHOLDERS})
    if unknown:
        errors.append("Unknown placeholder: " + ", ".join("{" + p + "}" for p in unknown)
                      + ". You can use {first_name} and {clinic_name}")
    return errors


def check_sms(body: str) -> list[str]:
    """Problems with a text-message template. Same placeholders as the email."""
    errors = []
    if not (body or "").strip():
        errors.append("The text message is empty")
    elif len(body) > MAX_SMS:
        errors.append(f"The text message is longer than {MAX_SMS} characters")
    if "{{" in (body or "") or "}}" in (body or ""):
        errors.append("Use single braces for placeholders, like {first_name}")
    unknown = sorted({p for p in placeholders_in(body) if p not in PLACEHOLDERS})
    if unknown:
        errors.append("Unknown placeholder: " + ", ".join("{" + p + "}" for p in unknown)
                      + ". You can use {first_name} and {clinic_name}")
    return errors


def has_raw_placeholder(text: str) -> bool:
    return bool(_TOKEN.search(text or "")) or "{{" in (text or "")


def first_name_or_none(first_name: str | None) -> str | None:
    """A usable first name, or None (empty, or no letters at all). Braces are dropped so a name cannot inject a token."""
    name = re.sub(r"[{}]", "", (first_name or "")).strip()
    return name if re.search(r"[^\W\d_]", name) else None


def render(template: str, *, first_name: str | None, clinic_name: str, lang: str, as_html: bool = False) -> str:
    """Fill the placeholders. A missing first name gets a neutral greeting, never a raw {first_name}."""
    name = first_name_or_none(first_name)
    clinic = re.sub(r"[{}]", "", clinic_name or "").strip()
    out = template
    if name is None:
        out = _GREETING_FR.sub("Bonjour", out) if lang == "fr" else _GREETING_EN_DEAR.sub("Hello", out)
    values = {"first_name": name or NEUTRAL.get(lang, NEUTRAL["en"]), "clinic_name": clinic}
    esc = (lambda v: htmllib.escape(v, quote=True)) if as_html else (lambda v: v)
    return _TOKEN.sub(lambda m: esc(values[m.group(1)]) if m.group(1) in values else m.group(0), out)


# ---------- HTML ----------

_ALLOWED_TAGS = {"a", "b", "strong", "i", "em", "u", "br", "p", "div", "span", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol",
                 "li", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "img", "hr", "blockquote", "center", "font",
                 "small", "big", "sub", "sup", "s", "strike"}
_DROP_WITH_CONTENT = {"script", "style", "head", "title", "iframe", "object", "embed", "noscript", "template", "svg", "math",
                      "form", "select", "textarea", "button", "applet", "frameset"}
_VOID = {"br", "hr", "img"}
_ALLOWED_ATTRS = {"href", "src", "alt", "title", "width", "height", "style", "align", "valign", "bgcolor", "color", "border",
                  "cellpadding", "cellspacing", "colspan", "rowspan", "face", "size"}
_SAFE_URL = re.compile(r"^(https?://|mailto:|tel:)", re.I)
_BAD_STYLE = re.compile(r"expression|javascript|vbscript|url\s*\(|@import|behavior|-moz-binding", re.I)


class _Cleaner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in _DROP_WITH_CONTENT:
            self._skip += 1
            return
        if self._skip or tag not in _ALLOWED_TAGS:
            return
        kept = []
        for k, v in attrs:
            k, v = k.lower(), (v or "")
            if k not in _ALLOWED_ATTRS:
                continue
            if k == "href" and not (_SAFE_URL.match(v.strip()) or _TOKEN.fullmatch(v.strip())):
                continue
            if k == "src" and not re.match(r"^https?://", v.strip(), re.I):
                continue
            if k == "style" and _BAD_STYLE.search(v):
                continue
            kept.append(f' {k}="{htmllib.escape(v, quote=True)}"')
        self.out.append(f"<{tag}{''.join(kept)}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in _DROP_WITH_CONTENT:
            self._skip = max(self._skip - 1, 0)
            return
        if not self._skip and tag in _ALLOWED_TAGS and tag not in _VOID:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self._skip:
            self.out.append(htmllib.escape(data, quote=False))


def sanitize_html(markup: str) -> str:
    """Keep ordinary email markup. Scripts, styles blocks, forms, frames, event handlers and unsafe links are removed."""
    c = _Cleaner()
    c.feed(markup or "")
    c.close()
    return "".join(c.out).strip()


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "blockquote", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._href: str | None = None
        self._link_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href, self._link_text = dict(attrs).get("href"), []
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            text = "".join(self._link_text).strip()
            if self._href and text != self._href:
                self.out.append(f" ({self._href})")
            self._href = None
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        self.out.append(data)
        if self._href is not None:
            self._link_text.append(data)


def html_to_text(markup: str) -> str:
    """A plain-text version of an HTML message, for mail apps that show text and as the fallback."""
    p = _Text()
    p.feed(markup or "")
    p.close()
    text = re.sub(r"[ \t]+", " ", "".join(p.out))
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", re.sub(r" *\n *", "\n", text)).strip()
