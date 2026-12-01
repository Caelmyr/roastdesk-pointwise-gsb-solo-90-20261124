"""Unit checks for tracer pose geometry and the signing verdict.

Run: python -I verify-scripts/verify_geometry.py
"""

import site
import sys
from pathlib import Path

_DEPENDENCIES = Path("/opt/pointwise-env/site-packages")
if _DEPENDENCIES.is_dir():
    site.addsitedir(str(_DEPENDENCIES))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from roastdesk import tracing  # noqa: E402

CENTER = [450.0, 320.0]
ORIGIN = {"T1": [200, 180], "T2": [450, 180], "T3": [330, 420]}


def half_turn(point, translation):
    rotated = [2 * CENTER[0] - point[0], 2 * CENTER[1] - point[1]]
    return [round(rotated[0] + translation[0], 2),
            round(rotated[1] + translation[1], 2)]


def beans(points, prefix="r"):
    return {tid: [{"bean": f"{prefix}-{tid}", "center": point}]
            for tid, point in points.items()}


def poses_for(points):
    return tracing.enumerate_poses(ORIGIN, beans(points), 2.5, CENTER)


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("  ok:", message)


def main():
    # 1. Original orientation with one shared translation.
    shift = [40, -25]
    shifted = {tid: [p[0] + shift[0], p[1] + shift[1]] for tid, p in ORIGIN.items()}
    poses = poses_for(shifted)
    check(len(poses) == 1 and poses[0]["orientation"] == 0, "0-degree pose detected")
    check(poses[0]["translation"] == shift, "shared translation recovered exactly")
    check(poses[0]["max_residual"] == 0.0, "zero residual on exact fit")

    # 2. Half-turn orientation.
    turned = {tid: half_turn(point, shift) for tid, point in ORIGIN.items()}
    poses = poses_for(turned)
    check(len(poses) == 1 and poses[0]["orientation"] == 180, "180-degree pose detected")
    recovered = poses[0]["translation"]
    check(all(abs(recovered[i] - shift[i]) <= 0.01 for i in range(2)),
          "half-turn translation recovered")

    # 3. Non-uniform measurement noise inside tolerance still yields one pose.
    noisy = dict(shifted)
    noisy["T3"] = [noisy["T3"][0] + 1.2, noisy["T3"][1] - 1.0]
    poses = poses_for(noisy)
    check(len(poses) == 1 and 0 < poses[0]["max_residual"] <= 2.5,
          "sub-tolerance center noise accepted")
    noisy_bad = dict(shifted)
    noisy_bad["T3"] = [noisy_bad["T3"][0] + 8.0, noisy_bad["T3"][1]]
    check(poses_for(noisy_bad) == [], "over-tolerance center noise rejected")

    # 4. A per-bean offset on one bean breaks the shared-translation rule.
    broken = dict(shifted)
    broken["T3"] = [broken["T3"][0] + 30, broken["T3"][1]]
    poses = poses_for(broken)
    check(poses == [], "inconsistent per-bean translation rejected")

    # 5. Two explainable beans and an unexplained third never form a pose.
    partial = beans(shifted)
    partial["T3"] = []
    check(tracing.enumerate_poses(ORIGIN, partial, 2.5, CENTER) == [],
          "missing third tracer cannot be signed by two matched beans")

    # 6. One received bean occupying two candidates yields no injective pose.
    shared_bean = {"T1": [{"bean": "same", "center": shifted["T1"]}],
                   "T2": [{"bean": "same", "center": shifted["T2"]}],
                   "T3": [{"bean": "r-T3", "center": shifted["T3"]}]}
    check(tracing.enumerate_poses(ORIGIN, shared_bean, 2.5, CENTER) == [],
          "one bean cannot occupy two candidates in one pose")

    # 7. Two genuinely distinct legal poses (ambiguous handover).
    ambiguous = {
        "T1": [{"bean": "a1", "center": shifted["T1"]},
               {"bean": "b1", "center": turned["T1"]}],
        "T2": [{"bean": "a2", "center": shifted["T2"]},
               {"bean": "b2", "center": turned["T2"]}],
        "T3": [{"bean": "a3", "center": shifted["T3"]},
               {"bean": "b3", "center": turned["T3"]}],
    }
    poses = tracing.enumerate_poses(ORIGIN, ambiguous, 2.5, CENTER)
    orientations = sorted(pose["orientation"] for pose in poses)
    check(orientations == [0, 180], "both orientations remain as separate legal poses")
    check(all(len({a["bean"] for a in pose["assignment"]}) == 3 for pose in poses),
          "every surviving pose is injective")

    # 8. Frame check: identical marks vs moved marks.
    marks = [[60, 60], [840, 580]]
    frame = tracing.frame_check(marks, marks)
    check(frame["spread"] == 0 and frame["drift"] == [0.0, 0.0], "steady base frame")
    moved = tracing.frame_check(marks, [[70, 60], [850, 590]])
    check(not tracing.frame_in_place(moved, 2.5), "drifted base frame fails in-place check")
    check(tracing.frame_in_place(frame, 2.5), "steady base frame passes in-place check")

    # 9. Certify: full evidence from one pose signs; mixed evidence never does.
    legal = tracing.enumerate_poses(ORIGIN, ambiguous, 2.5, CENTER)
    saved = {tid: {entry["bean"] for entry in ambiguous[tid]} for tid in ORIGIN}
    findings_zero = [
        {"tracer": "T1", "bean": "a1", "code": "C1", "expected_code": "C1"},
        {"tracer": "T2", "bean": "a2", "code": "C2", "expected_code": "C2"},
        {"tracer": "T3", "bean": "a3", "code": "C3", "expected_code": "C3"},
    ]
    verdict = tracing.certify(legal, findings_zero, saved, frame, 2.5)
    check(verdict["signed"] and verdict["matching_pose_ids"] == ["pose-1"],
          "single-pose full evidence signs")

    mixed = [dict(findings_zero[0]), dict(findings_zero[1]),
             {"tracer": "T3", "bean": "b3", "code": "C3", "expected_code": "C3"}]
    verdict = tracing.certify(legal, mixed, saved, frame, 2.5)
    check(not verdict["signed"] and "no_single_legal_pose" in verdict["failures"],
          "points stitched from different legal poses do not sign")

    wrong_code = [dict(item, code="ZZ") for item in findings_zero]
    verdict = tracing.certify(legal, wrong_code, saved, frame, 2.5)
    check("bottom_code_mismatch" in verdict["failures"] and not verdict["signed"],
          "wrong bottom code refuses to sign")

    missing = findings_zero[:2]
    verdict = tracing.certify(legal, missing, saved, frame, 2.5)
    check("missing_sighting_or_code" in verdict["failures"], "missing sighting refuses to sign")

    verdict = tracing.certify(legal, findings_zero, saved, moved, 2.5)
    check("base_marks_moved" in verdict["failures"] and not verdict["signed"],
          "moved machine base refuses to sign")

    outside = [dict(findings_zero[0], bean="ghost"),
               *findings_zero[1:]]
    verdict = tracing.certify(legal, outside, saved, frame, 2.5)
    check("bean_not_a_saved_candidate" in verdict["failures"],
          "bean outside saved candidates refuses to sign")

    print("ALL GEOMETRY CHECKS PASSED")


if __name__ == "__main__":
    main()
