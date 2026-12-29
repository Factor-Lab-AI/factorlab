"""Static Chinese operations page: structure, CSP safety and client behaviours."""
from __future__ import annotations

import re
from html.parser import HTMLParser

from conftest import start_session

REQUIRED_WORKSPACES = {
    "data": "数据",
    "factor": "因子",
    "model": "模型",
    "strategy": "策略",
    "simulation": "模拟",
    "trace": "任务与追溯",
}
REQUIRED_IDS = {
    "nav-workspaces",
    "view-data", "view-factor", "view-model", "view-strategy", "view-simulation", "view-trace",
    "sim-start-form", "sim-strategy", "sim-initial-cash", "sim-symbols", "sim-start",
    "sim-end-excl", "sim-frequency", "sim-benchmark", "sim-fee-bps", "sim-slippage-bps",
    "sim-demo-fill", "sim-precheck", "sim-precheck-result", "sim-start-submit",
    "sim-pause", "sim-resume", "sim-stop", "sim-command-status", "sim-status-cards",
    "sim-nav-chart", "sim-positions", "sim-fills", "sim-orders", "sim-config",
    "sim-metrics-note", "tasks-list", "commands-list",
    "trace-version-select", "trace-run", "trace-result",
    "fill-trace-select", "fill-trace-run", "fill-trace-result",
    "global-banner", "refresh-all",
}
REQUIRED_INPUT_NAMES = {
    "strategy", "initial_cash", "symbols", "start", "end_excl", "frequency", "benchmark",
    "fee_bps", "slippage_bps",
}


class _Inspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.ids: list[str] = []
        self.duplicates: list[str] = []
        self.script_texts: list[str] = []
        self.style_texts: list[str] = []
        self.text_chunks: list[str] = []
        self._stack: list[str] = []

    def handle_starttag(self, tag, attrs):
        mapping = {name.lower(): value for name, value in attrs}
        self.tags.append((tag.lower(), mapping))
        if "id" in mapping and mapping["id"]:
            if mapping["id"] in self.ids:
                self.duplicates.append(mapping["id"])
            self.ids.append(mapping["id"])
        if tag.lower() not in {"meta", "link", "input", "br", "hr", "img", "source"}:
            self._stack.append(tag.lower())

    def handle_startendtag(self, tag, attrs):
        mapping = {name.lower(): value for name, value in attrs}
        self.tags.append((tag.lower(), mapping))

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in self._stack:
            self._stack.reverse()
            index = self._stack.index(tag)
            self._stack = list(reversed(self._stack[index + 1:]))

    def handle_data(self, data):
        if not data:
            return
        current = self._stack[-1] if self._stack else ""
        if current == "script":
            self.script_texts.append(data)
        elif current == "style":
            self.style_texts.append(data)
        if data.strip():
            self.text_chunks.append(data.strip())


def _inspect(client):
    start_session(client)
    response = client.get("/")
    assert response.status_code == 200
    inspector = _Inspector()
    inspector.feed(response.text)
    return response, inspector


def test_home_html_is_chinese_six_workspace_operations_page(app_client):
    response, inspector = _inspect(app_client)
    html = response.text
    assert 'lang="zh-CN"' in html
    assert '<meta charset="utf-8">' in html.lower() or 'charset="utf-8"' in html.lower()
    assert 'name="viewport"' in html
    assert "FactorLab" in html and "本地管理台" in html
    assert "本机模拟" in html
    assert 'href="/static/style.css"' in html
    assert 'src="/static/app.js"' in html
    assert inspector.duplicates == []
    missing_ids = REQUIRED_IDS - set(inspector.ids)
    assert not missing_ids, sorted(missing_ids)

    tag_map = {}
    for tag, attrs in inspector.tags:
        tag_map.setdefault(tag, []).append(attrs)

    nav_buttons = [attrs for attrs in tag_map.get("button", []) if attrs.get("data-workspace")]
    assert {attrs["data-workspace"] for attrs in nav_buttons} == set(REQUIRED_WORKSPACES)
    for workspace_id, label in REQUIRED_WORKSPACES.items():
        assert any(attrs.get("data-workspace") == workspace_id for attrs in nav_buttons)
        assert label in "".join(inspector.text_chunks + [html])

    inputs = {attrs.get("name") for attrs in tag_map.get("input", []) if attrs.get("name")}
    assert REQUIRED_INPUT_NAMES <= inputs
    assert tag_map.get("form") is not None
    assert any(attrs.get("id") == "sim-start-form" and attrs.get("method") == "post" for attrs in tag_map.get("form", []))
    labels = "".join(inspector.text_chunks)
    for text in (
        "数据", "因子", "模型", "策略", "模拟", "任务与追溯",
        "预检", "开盘", "暂停", "恢复", "停止", "填入首条联调样例",
        "成交", "订单", "持仓", "版本血缘", "成交追溯", "命令回执",
    ):
        assert text in labels, text

    demo_button = next(attrs for attrs in tag_map["button"] if attrs.get("id") == "sim-demo-fill")
    assert demo_button.get("data-demo-strategy") == "strategy/demo_strategy/v1"
    assert demo_button.get("data-demo-initial-cash") == "100000"
    assert demo_button.get("data-demo-symbols") == "B,C,D"
    assert demo_button.get("data-demo-start") == "2025-04-25"
    assert demo_button.get("data-demo-end-excl") == "2025-05-28"
    assert demo_button.get("data-demo-frequency") == "1d"
    assert demo_button.get("data-demo-benchmark") == "B"
    assert demo_button.get("data-demo-fee-bps") == "3"
    assert demo_button.get("data-demo-slippage-bps") == "2"
    assert any(attrs.get("id") == "sim-nav-chart" for attrs in tag_map.get("div", []) + tag_map.get("section", []))


def test_home_html_has_no_inline_script_style_handlers_or_external_urls(app_client):
    response, inspector = _inspect(app_client)
    assert inspector.script_texts == []
    assert inspector.style_texts == []
    for tag, attrs in inspector.tags:
        assert tag != "style"
        if tag == "script":
            assert attrs.get("src") == "/static/app.js"
        for name, value in attrs.items():
            assert not name.startswith("on"), (tag, name)
            assert name != "style", (tag, attrs)
            if name in {"href", "src", "action", "formaction"} and value:
                assert not value.startswith(("http://", "https://", "//", "javascript:")), (tag, value)
            if name in {"method"} and value:
                assert value.lower() in {"get", "post"}
        if tag == "form":
            assert attrs.get("action") is None or attrs.get("action", "").startswith("/")
    assert "http://" not in response.text and "https://" not in response.text
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", response.text, re.IGNORECASE)


def test_static_css_is_refined_responsive_and_local_only(app_client):
    start_session(app_client)
    response = app_client.get("/static/style.css")
    assert response.status_code == 200
    css = response.text
    assert len(css) > 2500
    assert "--" in css and "@media" in css
    assert "font-family" in css and "PingFang SC" in css
    assert "chart-line-nav" in css and "chart-line-bench" in css
    assert ".workspace" in css and ".card" in css and ".btn" in css and ".table" in css
    assert "@import" not in css and "http://" not in css and "https://" not in css
    assert "url(" not in css
    assert ".hidden" in css or "[hidden]" in css


def test_static_js_api_contract_security_idempotency_charts_and_traces(app_client):
    start_session(app_client)
    response = app_client.get("/static/app.js")
    assert response.status_code == 200
    js = response.text
    assert len(js) > 4000
    for route in (
        "/api/session", "/api/workspaces", "/api/artifacts", "/api/artifacts/detail",
        "/api/artifacts/table", "/api/simulation/status", "/api/simulation/commands",
        "/api/trace", "/api/trace/fill",
    ):
        assert route in js, route
    for token in (
        "X-CSRF-Token", "credentials", "same-origin", "command_id", "replayed",
        "pendingCommands", "crypto.randomUUID", "fee_bps", "slippage_bps",
        "strategy_sha", "refs", "decision", "target_id", "lineage_complete", "row_trace",
        "expected_revision", "status.account_id",
        "createElementNS", "polyline", "chart-line-nav", "chart-line-bench",
        "textContent", "AbortController",
        "上一页", "下一页", "加载中", "暂无", "重试",
        "renderArtifactWorkspace", "renderStatus", "renderLineage", "renderFillTrace",
        "sim-demo-fill", "data-demo-strategy",
    ):
        assert token in js, token
    for forbidden in (
        "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write",
        "eval(", "new Function", "localStorage", "sessionStorage",
        "fetch(\"http", "fetch('http", "XMLHttpRequest",
        ".style.", "setAttribute(\"style\"", "setAttribute('style'",
        "SELECT ", "DROP ", "INSERT ",
    ):
        assert forbidden not in js, forbidden
    urls = re.findall(r"https?://[^\s\"'<>)]+", js)
    assert set(urls) <= {"http://www.w3.org/2000/svg"}
    # The demo shortcut must read its values from the HTML data attributes.
    assert "dataset.demoStrategy" in js and "dataset.demoSymbols" in js
    assert "dataset.demoFeeBps" in js and "dataset.demoSlippageBps" in js
    # Results must be rendered inside the selected release to avoid mixing versions.
    assert "release_sha256" in js and "versionToken" in js
