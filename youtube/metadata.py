"""Builds the request body. Privacy is deliberately a constant, not a setting."""
from datetime import timezone

PRIVACY_STATUS = "public"


def request_body(meta, settings, publish_at=None, private=False):
    """publish_at (aware datetime): YouTube keeps the video private and publishes it then."""
    options = settings["youtube"]
    return {
        "snippet": {"title": meta["title"].replace("<", "").replace(">", "")[:100], "description": meta["description"], "tags": meta["tags"],
                    "categoryId": options["category_id"], "defaultLanguage": "ar", "defaultAudioLanguage": "ar"},
        "status": {"privacyStatus": "private" if publish_at or private else PRIVACY_STATUS,
                   **({"publishAt": publish_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
                      if publish_at else {}), "selfDeclaredMadeForKids": options["made_for_kids"],
                   "containsSyntheticMedia": options["contains_synthetic_media"]},
        "paidProductPlacementDetails": {"hasPaidProductPlacement": False},
    }
