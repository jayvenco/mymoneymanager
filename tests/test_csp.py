import re
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"


def test_no_inline_event_handlers_blocked_by_csp():
    """De CSP (script-src zonder 'unsafe-inline') blokkeert onclick= e.d.; gebruik data-attributen."""
    pattern = re.compile(r"\son(click|change|submit|input|keyup|keydown|load|focus|blur)\s*=", re.I)
    offenders = [
        f"{p.relative_to(TEMPLATES)}:{i}"
        for p in TEMPLATES.rglob("*.html")
        for i, line in enumerate(p.read_text().splitlines(), 1)
        if pattern.search(line)
    ]
    assert offenders == []


def test_modal_has_cancel_and_close_hooks(configured):
    for url in (
        "/transacties/nieuw",
        "/rekeningen/nieuw",
        "/budgetten/nieuw",
        "/spaardoelen/nieuw",
    ):
        html = configured.get(url).get_data(as_text=True)
        assert html.count("data-close-modal") >= 2, url  # kruisje + annuleren
        assert "onclick" not in html
    assert "Content-Security-Policy" in configured.get("/").headers
