"""Tracer bean chain-of-custody geometry.

The removable inner tray can only come back in one of two orientations:
its original orientation, or half a turn (180 degrees) about the marked tray
center, followed by one shared horizontal and vertical translation.

In the shared table frame (both camera positions were aligned to the same
ruler grid) a legal tray pose must therefore explain all three tracer beans
at once with one orientation and one translation.  Matching two beans is never
enough, and fitting each bean with its own offset or orientation is rejected.

Coordinates are the actual connected-component bean centers measured on the
original source pixels, never hand-picked pixels.
"""

ORIENTATIONS = (0, 180)
TRACER_COUNT = 3
DEFAULT_TOLERANCE = 2.5


def rotate_about(point, center, orientation):
    """Rotate a point about the marked tray center by a legal orientation."""
    x, y = point
    if orientation == 0:
        return [x, y]
    cx, cy = center
    return [2 * cx - x, 2 * cy - y]


def default_center(tracers):
    """Fallback tray center: centroid of the three tracer bean centers.

    The preferred evidence is the tray's own marked center, but when it has not
    been clicked yet the three tracer centers still define a working center.
    """
    points = list(tracers.values())
    return [round(sum(point[0] for point in points) / len(points), 2),
            round(sum(point[1] for point in points) / len(points), 2)]


def _delta(origin, received, center, orientation):
    """Translation implied by one tracer pair under one orientation."""
    rx, ry = rotate_about(origin, center, orientation)
    return [received[0] - rx, received[1] - ry]


def _residual(first, second):
    return (abs(first[0] - second[0]) + abs(first[1] - second[1])) / 2.0


def enumerate_poses(tracers, candidates, tolerance, center=None):
    """Return every legal pose that explains all three tracer beans at once.

    ``tracers`` maps a tracer id to its center on the origin photo.
    ``candidates`` maps a tracer id to a list of possible same-color received
    beans, each with a measured center.  One received bean can never occupy two
    candidates, so only injective assignments (distinct received bean ids) are
    considered.  A pose survives only when the same orientation and one shared
    translation (about the marked tray ``center``) fit every pair within
    ``tolerance`` pixels.
    """
    if center is None:
        center = default_center(tracers)
    ids = list(tracers)
    options = [candidates.get(tracer_id, []) for tracer_id in ids]
    if any(len(choices) == 0 for choices in options):
        return []
    poses = []
    seen = set()
    for assignment in _assignments(options):
        pairs = [(ids[index], assignment[index]) for index in range(len(ids))]
        used = tuple(pair[1]["bean"] for pair in pairs)
        if len(set(used)) != TRACER_COUNT:
            continue
        for orientation in ORIENTATIONS:
            # A pose is one orientation applied to one injective bean assignment.
            dedup_key = (orientation, used)
            if dedup_key in seen:
                continue
            deltas = [_delta(tracers[tracer_id], choice["center"], center, orientation)
                      for tracer_id, choice in pairs]
            baseline = deltas[0]
            residuals = [_residual(delta, baseline) for delta in deltas[1:]]
            if residuals and max(residuals) > tolerance:
                continue
            seen.add(dedup_key)
            translation = [round(sum(delta[0] for delta in deltas) / len(deltas), 2),
                           round(sum(delta[1] for delta in deltas) / len(deltas), 2)]
            poses.append({
                "id": f"pose-{len(poses) + 1}",
                "orientation": orientation,
                "center": center,
                "translation": translation,
                "max_residual": round(max([0.0] + residuals), 2),
                "tolerance": tolerance,
                "assignment": [
                    {"tracer": tracer_id, "bean": choice["bean"],
                     "center": choice["center"], "delta": delta}
                    for (tracer_id, choice), delta in zip(pairs, deltas)
                ],
            })
    poses.sort(key=lambda pose: (pose["max_residual"], pose["orientation"],
                                 pose["translation"]))
    for index, pose in enumerate(poses):
        pose["id"] = f"pose-{index + 1}"
    return poses


def _assignments(options):
    """Yield every Cartesian choice across the tracer candidate lists."""
    if len(options) == 1:
        for choice in options[0]:
            yield (choice,)
        return
    for choice in options[0]:
        for rest in _assignments(options[1:]):
            yield (choice, *rest)


def frame_check(origin_marks, return_marks):
    """Compare the two fixed machine-base fiducials across camera sessions.

    The base marks never move, so any displacement is camera/grid drift.
    The two marks are matched either directly or swapped, since an operator may
    click them in either order.  Returns the per-point and shared displacement
    in pixels plus the smaller achievable spread.
    """
    if len(origin_marks) != 2 or len(return_marks) != 2:
        return None

    def shifts_for(order):
        return [
            [round(return_marks[j][0] - origin_marks[i][0], 2),
             round(return_marks[j][1] - origin_marks[i][1], 2)]
            for i, j in enumerate(order)
        ]

    direct = shifts_for((0, 1))
    swapped = shifts_for((1, 0))
    shifts = direct if _residual(*direct) <= _residual(*swapped) else swapped
    drift = [round((shifts[0][0] + shifts[1][0]) / 2, 2),
             round((shifts[0][1] + shifts[1][1]) / 2, 2)]
    spread = round(_residual(shifts[0], shifts[1]), 2)
    return {"shifts": shifts, "drift": drift, "spread": spread}


def frame_in_place(frame, tolerance):
    if frame is None:
        return False
    if frame["spread"] > tolerance:
        return False
    return all(abs(value) <= tolerance for shift in frame["shifts"] for value in shift)


def certify(legal_poses, findings, saved_candidates, frame, tolerance):
    """Decide whether the post-flip evidence signs the original tracer beans.

    All three bottom codes must be present and match the expected code, every
    found bean must be one of that tracer's saved candidates, the machine base
    must still be in place, and the three findings must all belong to one and
    the same previously legal tray pose.  Mixing points from different legal
    poses, a wrong or missing code, or a missing sighting can never sign.
    """
    failures = []
    if not frame_in_place(frame, tolerance):
        failures.append("base_marks_moved")

    complete = len(findings) == TRACER_COUNT and all(
        str(item.get("code", "")).strip() for item in findings)
    if not complete:
        failures.append("missing_sighting_or_code")

    if any(str(item.get("code", "")).strip()
           and str(item.get("expected_code", "")).strip()
           and str(item["code"]).strip() != str(item["expected_code"]).strip()
           for item in findings):
        failures.append("bottom_code_mismatch")

    outside_candidates = any(
        item.get("bean") not in saved_candidates.get(item.get("tracer"), [])
        for item in findings if item.get("bean"))
    if outside_candidates:
        failures.append("bean_not_a_saved_candidate")

    matching = []
    if complete and not outside_candidates:
        matching = [pose for pose in legal_poses if _pose_covers_findings(pose, findings)]
        if not matching:
            failures.append("no_single_legal_pose")
        elif len(matching) > 1:
            failures.append("ambiguous_pose")

    signed = not failures and len(matching) == 1
    return {
        "signed": signed,
        "failures": failures,
        "matching_pose_ids": [pose["id"] for pose in matching],
        "frame_check": frame,
    }


def _pose_covers_findings(pose, findings):
    if len(findings) != TRACER_COUNT:
        return False
    assigned = {item["tracer"]: item["bean"] for item in pose["assignment"]}
    for finding in findings:
        tracer_id = finding.get("tracer")
        if tracer_id not in assigned or assigned[tracer_id] != finding.get("bean"):
            return False
    return True


def color_distance(first, second):
    """Mean RGB distance used only for same-color candidate suggestions."""
    return round(sum(abs(a - b) for a, b in zip(first, second)) / 3.0, 2)


def suggest_candidates(bean_rows, target_rgb, limit=6, threshold=24.0):
    """Rank measured beans by color likeness; suggestions never assign beans."""
    ranked = sorted(
        ({"bean": row["id"], "center": row["center"], "rgb": row["rgb"],
          "distance": color_distance(target_rgb, row["rgb"])}
         for row in bean_rows if not row.get("excluded")),
        key=lambda item: item["distance"],
    )
    return [item for item in ranked if item["distance"] <= threshold][:limit] or ranked[:limit]
