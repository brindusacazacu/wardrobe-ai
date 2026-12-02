"""Wear / wash rules. Pure functions so they are easy to test."""


def apply_wear(item: dict) -> dict:
    """Return the fields to update on an item after it was worn once."""
    wears = int(item.get("wears_since_wash") or 0) + 1
    wash_after = item.get("wash_after")
    wash_after = 2 if wash_after is None else int(wash_after)
    if wash_after == 0:  # "never" (bags, belts, jewelry): counts wears but stays clean
        return {"wears_since_wash": wears, "is_clean": True}
    return {"wears_since_wash": wears, "is_clean": wears < wash_after}


def apply_wash() -> dict:
    return {"wears_since_wash": 0, "is_clean": True}
