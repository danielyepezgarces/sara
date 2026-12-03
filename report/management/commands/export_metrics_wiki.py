"""Django management command to export SARA metrics to MediaWiki."""

from django.core.management.base import BaseCommand, CommandError

from report.wiki_export import MediaWikiAPIError, export_metrics_to_wiki


class Command(BaseCommand):
    """Export metrics to a MediaWiki page using Bot Password authentication."""

    help = "Export SARA metrics as wikitext to the configured MediaWiki instance."

    def add_arguments(self, parser):
        parser.add_argument(
            "--page",
            type=str,
            default=None,
            help="Target wiki page title (defaults to settings.MEDIAWIKI_METRICS_PAGE).",
        )
        parser.add_argument(
            "--report-id",
            type=int,
            default=None,
            help="Optional Report ID to export metrics for a single report.",
        )
        parser.add_argument(
            "--summary",
            type=str,
            default="Update metrics from SARA",
            help="Edit summary for the MediaWiki revision.",
        )
        parser.add_argument("--chapter", type=str, default=None, help="Chapter name (e.g. 'Wikimedia Colombia').")
        parser.add_argument("--year", type=str, default=None, help="Report/metric year (e.g. '2026').")
        parser.add_argument("--month", type=str, default=None, help="Report month (e.g. 'May').")
        parser.add_argument("--metric", type=str, default=None, help="Filter by metric name (e.g. 'Editors').")
        parser.add_argument("--program", type=str, default=None, help="Program name (e.g. 'Wiki Loves Earth').")
        parser.add_argument(
            "--page-template",
            type=str,
            default=None,
            help="Custom page template using {chapter}, {year}, {month}, {metric}, {program}.",
        )

    def handle(self, *args, **options):
        try:
            result = export_metrics_to_wiki(
                page_title=options["page"],
                report_id=options["report_id"],
                summary=options["summary"],
                page_template=options["page_template"],
                chapter=options["chapter"],
                year=options["year"],
                month=options["month"],
                metric=options["metric"],
                program=options["program"],
            )
        except (ValueError, MediaWikiAPIError) as exc:
            raise CommandError(str(exc)) from exc

        title = result.get("title", options["page"] or "wiki page")
        self.stdout.write(
            self.style.SUCCESS(f"Successfully exported metrics to '{title}'.")
        )
