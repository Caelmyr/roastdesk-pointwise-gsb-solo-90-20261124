"""Validate tracer review payloads: marks, candidates, tolerances and findings."""

from image_lab.validation import Invalid

from .tracing import DEFAULT_TOLERANCE, TRACER_COUNT


def trace_document(value):
    if not isinstance(value, dict):
        raise Invalid("Expected a tracer review object.")
    return value


def text(value, default="", maximum=120):
    value = str(value or "").strip()
    if len(value) > maximum:
        raise Invalid("Text is too long.")
    return value or default


def code(value, label="Bottom code", required=False):
    if value is None:
        if required:
            raise Invalid(f"{label} is required.")
        return ""
    if not isinstance(value, str) or any(ord(char) < 32 for char in value):
        raise Invalid(f"{label} must be text.")
    value = value.strip()
    if len(value) > 40:
        raise Invalid(f"{label} is too long.")
    if required and not value:
        raise Invalid(f"{label} is required.")
    return value


def point(value, width, height, label="Point"):
    if not isinstance(value, list) or len(value) != 2:
        raise Invalid(f"{label} must be an [x, y] point.")
    coords = []
    for axis, name in zip(value, ("X", "Y")):
        if isinstance(axis, bool) or not isinstance(axis, (int, float)):
            raise Invalid(f"{label} {name} must be a number.")
        coords.append(round(float(axis), 2))
    if not (0 <= coords[0] < width and 0 <= coords[1] < height):
        raise Invalid(f"{label} is outside the photo.")
    return coords


def tolerance(value):
    if value is None:
        return DEFAULT_TOLERANCE
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Invalid("Tolerance must be a number of pixels.")
    value = float(value)
    if not 0.1 <= value <= 200:
        raise Invalid("Tolerance must be between 0.1 and 200 pixels.")
    return round(value, 2)


def tray_center(value, width, height):
    """The marked center of the removable tray on the origin photo."""
    if value is None:
        return None
    return point(value, width, height, "Tray center")


def base_marks(value, width, height):
    """The two fixed machine-base fiducials marked on one photo."""
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 2:
        raise Invalid("Mark exactly the two fixed machine-base points.")
    marks = [point(item, width, height, f"Base mark {index + 1}")
             for index, item in enumerate(value)]
    if marks and len(marks) != 2:
        raise Invalid("Mark both machine-base points or neither.")
    if len(marks) == 2 and marks[0] == marks[1]:
        raise Invalid("The two machine-base points must be distinct.")
    return marks


def tracer_list(value):
    """Three tracer ids, unique, stable short strings."""
    if not isinstance(value, list) or len(value) != TRACER_COUNT:
        raise Invalid(f"A trace needs exactly {TRACER_COUNT} tracer beans.")
    ids = []
    for item in value:
        tracer_id = text(item, "", 24)
        if not tracer_id:
            raise Invalid("Each tracer needs an id.")
        ids.append(tracer_id)
    if len(set(ids)) != TRACER_COUNT:
        raise Invalid("Tracer ids must be distinct.")
    return ids


def candidate_map(value, tracer_ids):
    """Candidate bean ids per tracer.  Candidates overlap only via distinct beans:
    one received bean may never be assigned to two tracers in one legal pose."""
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise Invalid("Candidates must be an object keyed by tracer id.")
    result = {}
    for tracer_id in tracer_ids:
        entries = value.get(tracer_id, [])
        if not isinstance(entries, list) or len(entries) > 64:
            raise Invalid(f"Candidate list for tracer {tracer_id} is invalid.")
        beans = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("bean"), str) \
                    or not 1 <= len(entry["bean"]) <= 24:
                raise Invalid("Each candidate needs a measured bean id.")
            beans.append(entry["bean"])
        if len(beans) != len(set(beans)):
            raise Invalid(f"Duplicate candidate on tracer {tracer_id}.")
        result[tracer_id] = beans
    return result


def findings_list(value, tracer_ids, expected_codes, width, height):
    """Post-flip sightings: found bean, its kept cell, the code read there."""
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > TRACER_COUNT:
        raise Invalid("Post-flip findings are invalid.")
    seen = set()
    findings = []
    for entry in value:
        if not isinstance(entry, dict):
            raise Invalid("Each finding needs a tracer, bean, cell and code.")
        tracer_id = text(entry.get("tracer"), "", 24)
        if tracer_id not in tracer_ids:
            raise Invalid("Finding references an unknown tracer.")
        if tracer_id in seen:
            raise Invalid("Each tracer can have only one finding.")
        seen.add(tracer_id)
        bean = text(entry.get("bean"), "", 24)
        if not bean:
            raise Invalid("Choose the bean where the bottom code was found.")
        findings.append({
            "tracer": tracer_id,
            "bean": bean,
            "cell": text(entry.get("cell"), "", 40),
            "code": code(entry.get("code")),
            "expected_code": expected_codes.get(tracer_id, ""),
            "origin_point": point(entry["origin_point"], width, height,
                                  "Original photo position")
            if entry.get("origin_point") is not None else None,
        })
    return findings
