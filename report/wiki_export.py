"""Utilities to format SARA metrics as wikitext and publish them to MediaWiki."""

from datetime import datetime, timezone

import requests
from django.conf import settings
from django.db.models import Q

from report.export_utils import export_metrics

DEFAULT_MEDIAWIKI_API_URL = "https://meta.wikimedia.beta.wmcloud.org/w/api.php"


class MediaWikiAPIError(Exception):
    """Raised when a MediaWiki API request fails or returns an error payload."""


def _escape_wikitext_cell(value):
    """Escape pipe characters and newlines so a cell does not break wikitext tables."""
    if value is None:
        return ""
    return str(value).replace("\n", " ").replace("|", "&#124;")


def resolve_wiki_page_title(
    page_title=None,
    page_template=None,
    chapter=None,
    year=None,
    month=None,
    metric=None,
    program=None,
):
    """Resolve the target wiki page title from an explicit title or issue #4 parameters."""
    if page_title:
        return page_title

    context = {
        "chapter": chapter or "",
        "year": year or "",
        "month": month or "",
        "metric": metric or "",
        "program": program or "",
    }

    if page_template:
        resolved = page_template.format(**context).strip("/")
        while "//" in resolved:
            resolved = resolved.replace("//", "/")
        return resolved

    if chapter:
        if program and year:
            return f"{chapter}/Programs/{program}/{year}"
        if metric and year:
            return f"{chapter}/Metrics/{metric}/{year}"
        if metric:
            return f"{chapter}/Metrics/{metric}"
        if year and month:
            return f"{chapter}/Reports/{year}/{month}"
        if year:
            return f"{chapter}/Reports/{year}"
        return f"{chapter}/Dashboard"

    return getattr(settings, "MEDIAWIKI_METRICS_PAGE", "")


def _filter_metric_columns(rows, metric=None):
    """Keep base identifier columns plus any columns matching the requested metric."""
    if not rows or not metric:
        return rows

    header = rows[0]
    metric_lower = metric.lower()
    base_indices = [0, 1, 2, 3, 4]  # ID, Metric, Activity ID, Activity, Activity code
    matched_indices = [
        idx
        for idx, col in enumerate(header)
        if idx in base_indices or metric_lower in str(col).lower()
    ]
    if len(matched_indices) <= len(base_indices):
        return rows

    return [[row[idx] for idx in matched_indices] for row in rows]


def format_metrics_wikitext(report_id=None, custom_query=Q(), metric=None, title=None):
    """Render SARA metrics from export_metrics() as a sortable MediaWiki table."""
    rows = export_metrics(report_id=report_id, custom_query=custom_query)
    rows = _filter_metric_columns(rows, metric=metric)
    if not rows:
        return ""

    header = rows[0]
    data_rows = rows[1:]
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = []
    if title:
        lines.extend([f"== {title} ==", ""])
    lines.extend([
        f"''Last updated automatically from SARA on {timestamp}.''",
        "",
        '{| class="wikitable sortable"',
        "! " + " !! ".join(_escape_wikitext_cell(col) for col in header),
    ])

    for row in data_rows:
        lines.append("|-")
        lines.append("| " + " || ".join(_escape_wikitext_cell(cell) for cell in row))

    lines.append("|}")
    return "\n".join(lines)


class MediaWikiClient:
    """Minimal MediaWiki Action API client using Bot Password authentication."""

    def __init__(self, api_url=None, user_agent=None, timeout=30):
        self.api_url = api_url or getattr(
            settings, "MEDIAWIKI_API_URL", DEFAULT_MEDIAWIKI_API_URL
        )
        self.timeout = timeout
        self.session = requests.Session()
        ua = user_agent or getattr(settings, "USER_AGENT", "SARA-Metrics-Exporter/1.0")
        self.session.headers.update({"User-Agent": ua})

    def _request(self, method, data=None, params=None):
        response = self.session.request(
            method,
            self.api_url,
            data=data,
            params=params,
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        if "error" in payload:
            err = payload["error"]
            raise MediaWikiAPIError(
                f"{err.get('code', 'unknown')}: {err.get('info', 'Unknown API error')}"
            )
        return payload

    def get_token(self, token_type="csrf"):
        """Fetch a login or csrf token from MediaWiki."""
        payload = self._request(
            "GET",
            params={
                "action": "query",
                "meta": "tokens",
                "type": token_type,
                "format": "json",
            },
        )
        tokens = payload.get("query", {}).get("tokens", {})
        key = f"{token_type}token"
        if key not in tokens:
            raise MediaWikiAPIError(f"Missing '{key}' in MediaWiki token response.")
        return tokens[key]

    def login(self, username, password):
        """Authenticate the session using a MediaWiki Bot Password."""
        login_token = self.get_token("login")
        payload = self._request(
            "POST",
            data={
                "action": "login",
                "lgname": username,
                "lgpassword": password,
                "lgtoken": login_token,
                "format": "json",
            },
        )
        login_result = payload.get("login", {})
        if login_result.get("result") != "Success":
            raise MediaWikiAPIError(
                f"MediaWiki login failed: {login_result.get('reason', login_result)}"
            )
        return login_result

    def edit_page(self, title, text, summary="Update metrics from SARA", bot=True):
        """Create or overwrite a wiki page with the given wikitext."""
        csrf_token = self.get_token("csrf")
        data = {
            "action": "edit",
            "title": title,
            "text": text,
            "summary": summary,
            "token": csrf_token,
            "format": "json",
        }
        if bot:
            data["bot"] = "1"
        payload = self._request("POST", data=data)
        edit_result = payload.get("edit", {})
        if edit_result.get("result") != "Success":
            raise MediaWikiAPIError(f"MediaWiki edit failed: {edit_result}")
        return edit_result


def export_metrics_to_wiki(
    page_title=None,
    report_id=None,
    custom_query=Q(),
    summary="Update metrics from SARA",
    page_template=None,
    chapter=None,
    year=None,
    month=None,
    metric=None,
    program=None,
):
    """Format metrics as wikitext and publish them to the configured MediaWiki."""
    target_page = resolve_wiki_page_title(
        page_title=page_title,
        page_template=page_template,
        chapter=chapter,
        year=year,
        month=month,
        metric=metric,
        program=program,
    )
    if not target_page:
        raise ValueError("A target wiki page title is required.")

    username = getattr(settings, "MEDIAWIKI_BOT_USERNAME", "")
    password = getattr(settings, "MEDIAWIKI_BOT_PASSWORD", "")
    if not username or not password:
        raise ValueError(
            "MEDIAWIKI_BOT_USERNAME and MEDIAWIKI_BOT_PASSWORD must be configured."
        )

    wikitext = format_metrics_wikitext(
        report_id=report_id,
        custom_query=custom_query,
        metric=metric,
        title=target_page,
    )
    client = MediaWikiClient()
    client.login(username, password)
    return client.edit_page(target_page, wikitext, summary=summary)
