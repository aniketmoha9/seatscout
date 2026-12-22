from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class CityMapping:
    display_name: str
    bookmyshow_slug: str
    district_slug: str


KNOWN_CITIES: list[CityMapping] = [
    CityMapping("Bengaluru", "bengaluru", "bengaluru"),
    CityMapping("Mumbai", "mumbai", "mumbai"),
    CityMapping("Delhi-NCR", "national-capital-region-ncr", "delhi-ncr"),
    CityMapping("Hyderabad", "hyderabad", "hyderabad"),
    CityMapping("Chennai", "chennai", "chennai"),
    CityMapping("Pune", "pune", "pune"),
    CityMapping("Kolkata", "kolkata", "kolkata"),
    CityMapping("Ahmedabad", "ahmedabad", "ahmedabad"),
    CityMapping("Chandigarh", "chandigarh", "chandigarh"),
    CityMapping("Kochi", "kochi", "kochi"),
    CityMapping("Jaipur", "jaipur", "jaipur"),
    CityMapping("Lucknow", "lucknow", "lucknow"),
    CityMapping("Surat", "surat", "surat"),
    CityMapping("Indore", "indore", "indore"),
    CityMapping("Goa", "goa", "goa"),
]

_CITY_ALIASES: dict[str, CityMapping] = {}
for _c in KNOWN_CITIES:
    _CITY_ALIASES[_c.display_name.lower()] = _c
    _CITY_ALIASES[_c.bookmyshow_slug.lower()] = _c
    _CITY_ALIASES[_c.district_slug.lower()] = _c

for _alias, _canonical in [
    ("bangalore", "bengaluru"),
    ("blr", "bengaluru"),
    ("delhi", "delhi-ncr"),
    ("ncr", "delhi-ncr"),
    ("new delhi", "delhi-ncr"),
    ("gurugram", "delhi-ncr"),
    ("gurgaon", "delhi-ncr"),
    ("noida", "delhi-ncr"),
    ("bombay", "mumbai"),
    ("madras", "chennai"),
    ("calcutta", "kolkata"),
    ("cochin", "kochi"),
]:
    _CITY_ALIASES[_alias] = _CITY_ALIASES[_canonical]


def resolve_city(city_input: str) -> CityMapping:
    """Resolve user-provided city name to BookMyShow and District URL slugs."""
    cleaned = re.sub(r"\s+", " ", city_input.strip())
    key = cleaned.lower()
    if key in _CITY_ALIASES:
        return _CITY_ALIASES[key]

    slug = re.sub(r"[^a-z0-9]+", "-", key).strip("-")
    if slug in _CITY_ALIASES:
        return _CITY_ALIASES[slug]

    return CityMapping(display_name=cleaned, bookmyshow_slug=slug, district_slug=slug)
