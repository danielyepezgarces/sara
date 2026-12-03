"""Participant registration, CampaignEvents sync, and activity retention helpers."""

import hashlib
from urllib.parse import urlparse

import requests
from django.conf import settings

from metrics.models import ActivityAttendance, Participant

DEFAULT_WIKI_REST_BASE = "https://meta.wikimedia.beta.wmcloud.org/w/rest.php"


def normalize_email_hash(email):
    """Return a SHA-256 hex digest of a normalized email without storing raw PII."""
    if not email:
        return None
    normalized = email.strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def get_or_register_participant(
    display_name=None,
    email=None,
    wiki_username=None,
    wiki_user_id=None,
    source=Participant.SOURCE_MANUAL,
):
    """Find an existing Participant or create a new one so returning users need no re-entry."""
    if wiki_username:
        participant, created = Participant.objects.get_or_create(
            wiki_username=wiki_username,
            defaults={
                "display_name": display_name or wiki_username,
                "wiki_user_id": wiki_user_id,
                "source": source,
            },
        )
        return participant, created

    email_hash = normalize_email_hash(email)
    if email_hash:
        participant, created = Participant.objects.get_or_create(
            email_hash=email_hash,
            defaults={
                "display_name": display_name or "Anonymous",
                "source": source,
            },
        )
        return participant, created

    if not display_name:
        raise ValueError("Provide at least display_name, email, or wiki_username.")

    participant, created = Participant.objects.get_or_create(
        display_name=display_name,
        email_hash__isnull=True,
        wiki_username__isnull=True,
        defaults={"source": source},
    )
    return participant, created


def _get_rest_base_url():
    api_url = getattr(settings, "MEDIAWIKI_API_URL", "")
    if api_url:
        parsed = urlparse(api_url)
        return f"{parsed.scheme}://{parsed.netloc}/w/rest.php"
    return DEFAULT_WIKI_REST_BASE


def sync_campaign_event_participants(
    activity,
    campaign_event_id,
    attended_at,
    rest_base_url=None,
    timeout=30,
):
    """Fetch participants from MediaWiki CampaignEvents REST API and record attendance."""
    base = (rest_base_url or _get_rest_base_url()).rstrip("/")
    url = f"{base}/campaignevents/v0/event_registration/{campaign_event_id}/participants"
    ua = getattr(settings, "USER_AGENT", "SARA-CampaignEvents-Sync/1.0")

    response = requests.get(url, headers={"User-Agent": ua}, timeout=timeout)
    response.raise_for_status()
    participants_data = response.json()

    synced = []
    for entry in participants_data:
        username = entry.get("user_name")
        user_id = entry.get("user_id")
        if not username:
            continue
        participant, _ = get_or_register_participant(
            display_name=username,
            wiki_username=username,
            wiki_user_id=user_id,
            source=Participant.SOURCE_CAMPAIGN_EVENTS,
        )
        attendance, _ = ActivityAttendance.objects.get_or_create(
            activity=activity,
            participant=participant,
            attended_at=attended_at,
            defaults={"campaign_event_id": campaign_event_id},
        )
        synced.append(attendance)
    return synced


def calculate_retention(t0_start, t0_end, t1_start, t1_end):
    """Calculate activity attendance retention between an initial window t0 and follow-up t1."""
    t0_ids = set(
        ActivityAttendance.objects.filter(
            attended_at__gte=t0_start,
            attended_at__lte=t0_end,
        ).values_list("participant_id", flat=True)
    )
    if not t0_ids:
        return {"t0_count": 0, "retained_count": 0, "retention_rate": 0.0}

    t1_ids = set(
        ActivityAttendance.objects.filter(
            attended_at__gte=t1_start,
            attended_at__lte=t1_end,
            participant_id__in=t0_ids,
        ).values_list("participant_id", flat=True)
    )
    retained = len(t1_ids)
    total = len(t0_ids)
    return {
        "t0_count": total,
        "retained_count": retained,
        "retention_rate": round((retained / total) * 100, 2),
    }
