"""Unit tests for MediaWiki metrics export."""

from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, override_settings

from report.wiki_export import (
    MediaWikiAPIError,
    MediaWikiClient,
    export_metrics_to_wiki,
    format_metrics_wikitext,
    resolve_wiki_page_title,
)


class FormatMetricsWikitextTests(SimpleTestCase):
    """Tests for converting export_metrics() rows into MediaWiki table syntax."""

    @patch("report.wiki_export.export_metrics")
    def test_formats_wikitable_and_escapes_pipes(self, mock_export_metrics):
        mock_export_metrics.return_value = [
            ["ID", "Metric", "Activity"],
            [1, "Editors", "Wiki | Workshop"],
        ]

        wikitext = format_metrics_wikitext(report_id=42)

        mock_export_metrics.assert_called_once()
        self.assertIn('{| class="wikitable sortable"', wikitext)
        self.assertIn("! ID !! Metric !! Activity", wikitext)
        self.assertIn("| 1 || Editors || Wiki &#124; Workshop", wikitext)
        self.assertTrue(wikitext.endswith("|}"))

    @patch("report.wiki_export.export_metrics", return_value=[])
    def test_empty_metrics_returns_empty_string(self, _mock_export_metrics):
        self.assertEqual(format_metrics_wikitext(), "")


class MediaWikiClientTests(SimpleTestCase):
    """Tests for MediaWikiClient token, login, and edit API calls."""

    def _mock_response(self, payload):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = payload
        return resp

    @patch("report.wiki_export.requests.Session")
    def test_login_and_edit_page_success(self, mock_session_cls):
        session = MagicMock()
        mock_session_cls.return_value = session
        session.request.side_effect = [
            self._mock_response({"query": {"tokens": {"logintoken": "login123"}}}),
            self._mock_response({"login": {"result": "Success"}}),
            self._mock_response({"query": {"tokens": {"csrftoken": "csrf456"}}}),
            self._mock_response({"edit": {"result": "Success", "title": "User:Bot/Test"}}),
        ]

        client = MediaWikiClient(api_url="https://meta.wikimedia.beta.wmcloud.org/w/api.php")
        login_res = client.login("bot@user", "secret")
        edit_res = client.edit_page("User:Bot/Test", "{| |}")

        self.assertEqual(login_res["result"], "Success")
        self.assertEqual(edit_res["title"], "User:Bot/Test")
        self.assertEqual(session.request.call_count, 4)

    @patch("report.wiki_export.requests.Session")
    def test_api_error_raises_mediawiki_api_error(self, mock_session_cls):
        session = MagicMock()
        mock_session_cls.return_value = session
        session.request.return_value = self._mock_response(
            {"error": {"code": "badtoken", "info": "Invalid CSRF token."}}
        )

        client = MediaWikiClient(api_url="https://meta.wikimedia.beta.wmcloud.org/w/api.php")
        with self.assertRaises(MediaWikiAPIError):
            client.get_token("csrf")


class ExportMetricsToWikiTests(SimpleTestCase):
    """Tests for the export_metrics_to_wiki orchestration helper."""

    @override_settings(
        MEDIAWIKI_API_URL="https://meta.wikimedia.beta.wmcloud.org/w/api.php",
        MEDIAWIKI_BOT_USERNAME="bot@sara",
        MEDIAWIKI_BOT_PASSWORD="secret",
        MEDIAWIKI_METRICS_PAGE="User:Bot/SARA_Metrics",
    )
    @patch("report.wiki_export.MediaWikiClient")
    @patch("report.wiki_export.format_metrics_wikitext", return_value="{| |}")
    def test_export_metrics_to_wiki_uses_settings(self, mock_fmt, mock_client_cls):
        client = MagicMock()
        client.edit_page.return_value = {"result": "Success", "title": "User:Bot/SARA_Metrics"}
        mock_client_cls.return_value = client

        result = export_metrics_to_wiki(report_id=10)

        mock_fmt.assert_called_once()
        client.login.assert_called_once_with("bot@sara", "secret")
        client.edit_page.assert_called_once_with(
            "User:Bot/SARA_Metrics", "{| |}", summary="Update metrics from SARA"
        )
        self.assertEqual(result["result"], "Success")


class ResolveWikiPageTitleTests(SimpleTestCase):
    """Tests for dynamic page title resolution matching issue #4."""

    def test_resolves_metric_by_year(self):
        self.assertEqual(
            resolve_wiki_page_title(chapter="Wikimedia Colombia", metric="Editors", year="2026"),
            "Wikimedia Colombia/Metrics/Editors/2026",
        )

    def test_resolves_monthly_report(self):
        self.assertEqual(
            resolve_wiki_page_title(chapter="Wikimedia Colombia", year="2026", month="May"),
            "Wikimedia Colombia/Reports/2026/May",
        )

    def test_resolves_program_by_year(self):
        self.assertEqual(
            resolve_wiki_page_title(
                chapter="Wikimedia Colombia", program="Wiki Loves Earth", year="2026"
            ),
            "Wikimedia Colombia/Programs/Wiki Loves Earth/2026",
        )

    def test_resolves_custom_template(self):
        self.assertEqual(
            resolve_wiki_page_title(
                page_template="{chapter}/Custom/{metric}/{year}",
                chapter="Wikimedia Brasil",
                metric="Uploads",
                year="2026",
            ),
            "Wikimedia Brasil/Custom/Uploads/2026",
        )
