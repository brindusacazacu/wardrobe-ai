"""Wear / wash rules. Pure functions so they are easy to test."""


def apply_wear(item: dict) -> dict:
    """Return the fields to update on an item after it was worn once."""
    wears = int(item.get("wears_since_wash") or 0) + 1
    wash_after = int(item.get("wash_after") or 2)
    return {"wears_since_wash": wears, "is_clean": wears < wash_after}


def apply_wash() -> dict:
    return {"wears_since_wash": 0, "is_clean": True}
