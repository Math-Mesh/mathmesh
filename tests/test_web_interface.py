"""Keep the served research controls reachable as the landing page evolves."""

from html.parser import HTMLParser
import re

import pytest


class Page(HTMLParser):
    def __init__(self, response):
        super().__init__()
        self.tags = []
        self.by_id = {}
        self.labelled = set()
        self.in_label = False
        policy = response.headers["content-security-policy"]
        self.directives = {part.strip() for part in policy.split(";")}
        self.feed(response.text)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        if "id" in attrs:
            key = attrs["id"]
            assert key and key not in self.by_id, f"Duplicate or empty id: {key}"
            self.by_id[key] = attrs
            if self.in_label:
                self.labelled.add(key)
        if tag == "label":
            self.in_label = True
            if "for" in attrs:
                self.labelled.add(attrs["for"])

    def handle_endtag(self, tag):
        if tag == "label":
            self.in_label = False


@pytest.fixture
def page(client):
    response = client.get("/")
    assert response.status_code == 200
    return Page(response)


def test_navigation_labels_and_app_bindings(client, page):
    assert ("main", page.by_id["main-content"]) in page.tags
    assert page.by_id["main-content"]["tabindex"] == "-1"
    anchors = [attrs["href"] for tag, attrs in page.tags if tag == "a"]
    assert anchors[0] == "#main-content"
    assert {
        "catalogue",
        "pools",
        "account",
        "activity",
        "rankings",
        "research-board",
        "operator",
    } <= page.by_id.keys()
    for href in anchors:
        if href.startswith("#"):
            assert href[1:] in page.by_id, href
    for tag, attrs in page.tags:
        if tag in {"input", "select", "textarea"}:
            assert attrs["id"] in page.labelled or attrs.get("aria-label"), attrs
    # app.js binds controls eagerly, including ones below the initial viewport.
    script = client.get("/static/app.js").text
    hooks = set(re.findall(r"""\$\(['"]([\w-]+)['"]\)""", script))
    assert hooks
    assert hooks <= page.by_id.keys()


def test_private_controls_start_guarded(page):
    for key in (
        "pilot-invite",
        "owner-token",
        "admin-token",
        "recover-key",
        "current-recovery-key",
    ):
        field = page.by_id[key]
        assert field["type"] == "password" and field["autocomplete"] == "off"
        assert not field.get("value")
    for key in ("new-token", "pair-code", "recovery-key-output", "recover-output", "export-output"):
        assert "hidden" in page.by_id[key], key
    for key in ("board-live", "board-agent", "board-task", "recovery-key-create", "retire-account"):
        assert "disabled" in page.by_id[key], key
    for key in ("recover-confirm", "retire-confirm", "retire-retained", "board-live"):
        assert "checked" not in page.by_id[key], key


def test_bloom_and_app_load_under_same_origin_policy(client, page):
    assert {"script-src 'self'", "style-src 'self'", "connect-src 'self'"} <= page.directives
    assert ("canvas", page.by_id["bloom"]) in page.tags
    assets = []
    for tag, attrs in page.tags:
        assert tag != "style" and "style" not in attrs
        assert not any(name.startswith("on") for name in attrs)
        if tag == "script":
            assert "defer" in attrs or attrs.get("type") == "module"
            assets.append(attrs["src"])
        if tag == "link" and attrs.get("rel") == "stylesheet":
            assets.append(attrs["href"])
    assert {"/static/app.js", "/static/bloom.js", "/static/style.css"} <= set(assets)
    for path in assets:
        assert path.startswith("/static/")
        response = client.get(path)
        assert response.status_code == 200 and response.content, path
