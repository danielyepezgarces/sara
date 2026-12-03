"""Unit tests for participant registration, CampaignEvents sync, and retention."""

from datetime import date
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from metrics.retention import (
    calculate_retention,
    get_or_register_participant,
    normalize_email_hash,
    sync_campaign_event_participants,
)


class NormalizeEmailHashTests(SimpleTestCase):
    """Tests for privacy-preserving email normalization."""

    def test_normalizes_case_and_whitespace(self):
        self.assertEqual(
            normalize_email_hash("  User@Example.COM "),
            normalize_email_hash("user@example.com"),
        )

    def test_empty_email_returns_none(self):
        self.assertIsNone(normalize_email_hash(""))
        self.assertIsNone(normalize_email_hash(None))


class ParticipantAndRetentionTests(SimpleTestCase):
    """Tests for participant deduplication, CampaignEvents sync, and retention math."""

    @patch("metrics.retention.Participant.objects.get_or_create")
    def test_reuses_offline_participant_by_email_hash(self, mock_get_or_create):
        fake_participant = MagicMock()
        mock_get_or_create.return_value = (fake_participant, True)

        participant, created = get_or_register_participant(
            display_name="AKA_Luna",
            email="Luna@Example.org",
        )

        self.assertTrue(created)
        self.assertEqual(participant, fake_participant)
        _, kwargs = mock_get_or_create.call_args
        self.assertEqual(kwargs["email_hash"], normalize_email_hash("luna@example.org"))
        self.assertEqual(kwargs["defaults"]["display_name"], "AKA_Luna")

    @patch("metrics.retention.ActivityAttendance.objects.get_or_create")
    @patch("metrics.retention.get_or_register_participant")
    @patch("metrics.retention.requests.get")
    def test_sync_campaign_event_participants(
        self, mock_get, mock_register, mock_attendance
    ):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = [{"user_id": 101, "user_name": "WikiUser1"}]
        mock_get.return_value = resp
        mock_register.return_value = (MagicMock(), True)
        mock_attendance.return_value = (MagicMock(), True)

        activity = MagicMock()
        synced = sync_campaign_event_participants(
            activity=activity,
            campaign_event_id=55,
            attended_at=date(2026, 5, 1),
        )

        self.assertEqual(len(synced), 1)
        mock_register.assert_called_once()
        mock_attendance.assert_called_once()

    @patch("metrics.retention.ActivityAttendance.objects.filter")
    def test_calculate_retention_rate(self, mock_filter):
        t0_qs = MagicMock()
        t0_qs.values_list.return_value = [1, 2, 3, 4]
        t1_qs = MagicMock()
        t1_qs.values_list.return_value = [1, 3]
        mock_filter.side_effect = [t0_qs, t1_qs]

        result = calculate_retention(
            date(2026, 1, 1),
            date(2026, 1, 31),
            date(2026, 2, 1),
            date(2026, 2, 28),
        )

        self.assertEqual(result["t0_count"], 4)
        self.assertEqual(result["retained_count"], 2)
        self.assertEqual(result["retention_rate"], 50.0)
