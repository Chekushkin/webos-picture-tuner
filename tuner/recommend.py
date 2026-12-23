"""Recommended values per TV model and picture mode, and what differs from them. Pure: no TV here."""
import json
import re
from pathlib import Path

from . import schema

PROFILES = Path(__file__).resolve().parent.parent / "profiles" / "lg-oled.json"


def _each(modes):
    """("filmMaker", {…}), ("expert2", {…}) from {"filmMaker, expert2": {…}}."""
    for names, spec in modes.items():
        for mode in names.split(","):
            yield mode.strip(), spec


def _change(modes, changes):
    """Puts the changes over the modes; null removes a value. A mode that is not there is a slip in the file."""
    for mode, values in _each(changes):
        merged = {**modes[mode], **values}
        modes[mode] = {k: v for k, v in merged.items() if v is not None}


def _year(raw, year):
    """{mode: values} of a year, built on top of the year it is like."""
    spec = raw["years"][year]
    if "like" in spec:
        modes = _year(raw, spec["like"])
    else:
        modes = {}
        for mode, m in _each(spec["modes"]):
            modes[mode] = {k: v for block in m.get("use", []) for k, v in raw["blocks"][block].items()}
            modes[mode].update(m.get("set", {}))
    _change(modes, spec.get("change", {}))
    return {m: v for m, v in modes.items() if m not in spec.get("without", [])}


def load_profiles(path=PROFILES):
    """{"C2": {name, year, code, sources, options, without, modes}} with every value checked against the schema."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    profiles = {}
    for key, model in raw["models"].items():
        year = raw["years"][str(model["year"])]
        modes = _year(raw, str(model["year"]))
        _change(modes, model.get("change", {}))
        # The model's own guide first, then the year's, which fills its gaps.
        sources = dict.fromkeys([model["source"]] if "source" in model else [])
        sources.update(dict.fromkeys(year["sources"]))
        profiles[key] = {
            "name": f"LG {key} ({model['year']})", "year": model["year"], "code": model.get("code", key),
            "sources": [raw["sources"][s] for s in sources],
            "options": year.get("options", {}), "without": year.get("without", []),
            "modes": {m: {k: schema.picture_value(k, v) for k, v in values.items()} for m, values in modes.items()},
        }
    return profiles


SOLD_IN_2016 = ("B6", "C6", "G6")  # names of 2026 that LG had used before


def identify(profiles, about):
    """(model, sure) from what the TV says of itself, or (None, False).

    "OLED65C24LA" is a C2 for certain. Most TVs do not tell that to a paired program, only the name of their board:
    in "HE_DTV_W22O_AFABATAA" 22 is the year. O boards are in the C and G series up to 2023; from 2024 the C series has
    G boards ("W24G" is a C4) and O is the G series. That is a guess the person can correct. Other boards are in LCD
    TVs too, so then nothing is guessed."""
    board = re.search(r"_W(\d\d)([A-Z])", about.get("board") or "")
    year = 2000 + int(board[1]) if board else None
    exact = re.match(r"OLED\d\d(LX|[A-Z][0-9X])", (about.get("modelName") or "").upper())
    if exact:
        # The letters came round again: a C6 was also sold in 2016, long before this list starts. Without the year from
        # the board it could be either, so it is a guess.
        found = next((k for k, p in profiles.items() if p["code"] == exact[1] and year in (None, p["year"])), None)
        return found, bool(found) and (year is not None or exact[1] not in SOLD_IN_2016)
    series = board and {"O": "G" if year >= 2024 else "C", "G": "C"}.get(board[2])
    if series:
        return next((k for k, p in profiles.items() if p["year"] == year and k.startswith(series)), None), False
    return None, False


def advice(profile, picture):
    """{key: recommended value} for the current mode and the settings this TV has; {} when there is no advice."""
    values = (profile or {"modes": {}})["modes"].get(picture.get("pictureMode")) or {}
    values = {k: v for k, v in values.items() if k in picture}
    # Newer firmware has a second gamma 2.2, "mediumHavingLevel": a TV that uses it is already at 2.2.
    if values.get("gamma") == "medium" and picture["gamma"] == "mediumHavingLevel":
        values["gamma"] = "mediumHavingLevel"
    return values


def differences(profile, picture):
    """The advice that differs from the TV. The TV sends most numbers as text ("50") and OLED brightness as a number,
    so both compare as text."""
    return {k: v for k, v in advice(profile, picture).items() if str(picture[k]) != str(v)}
