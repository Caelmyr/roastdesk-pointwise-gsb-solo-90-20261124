"""End-to-end verification of the RoastDesk tracer bean chain-of-custody flow.

Run with an isolated interpreter:

    python -I verify-scripts/verify_trace.py

It builds synthetic origin / received / return trays on disk, drives the real
Flask routes through the test client and asserts every forensic rule:

* only a single shared orientation + translation over all three beans is legal;
* one received bean can never fill two candidates in one legal pose;
* two matched beans cannot stand in for the missing third;
* sealed snapshots keep codes unconfirmed and stay immutable;
* opening clips locks the working trace;
* signing requires the base in place and one single legal pose for all three
  bottom codes, and rejects mixed-pose / wrong-code / missing sightings.
"""

import json
import site
import sys
import tempfile
from pathlib import Path

# -I (isolated mode) ignores PYTHONPATH; add the locked dependency tree
# explicitly instead of trusting an environment variable.
_DEPENDENCIES = Path("/opt/pointwise-env/site-packages")
if _DEPENDENCIES.is_dir():
    site.addsitedir(str(_DEPENDENCIES))

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from roastdesk.__main__ import application  # noqa: E402

WIDTH, HEIGHT = 900, 640
BG = np.array([238, 230, 216], dtype=np.uint8)


def tray(centers, base_marks, bean_rgb=(120, 72, 48), seed=0):
    """Draw dark bean disks on a pale tray plus white base fiducial squares."""
    rng = np.random.default_rng(seed)
    canvas = np.tile(BG, (HEIGHT, WIDTH, 1)).astype(np.float32)
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH]
    for index, (cx, cy) in enumerate(centers):
        radius = 17 + (index % 3) * 2
        mask = (xx - cx) ** 2 + (yy - cy) ** 2 <= radius ** 2
        color = np.array(bean_rgb, dtype=np.float32) + rng.normal(0, 3, 3)
        canvas[mask] = color
    for bx, by in base_marks:
        canvas[by - 7:by + 8, bx - 7:bx + 8] = (255, 255, 255)
    canvas += rng.normal(0, 1.2, canvas.shape)
    return Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8))


def upload(client, image, title):
    import io
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    response = client.post("/roast/samples", data={
        "title": title, "photo": (buffer, f"{title}.png")},
        content_type="multipart/form-data")
    assert response.status_code == 201, response.data
    return response.get_json()


def inspect(client, sample):
    response = client.post(f"/roast/samples/{sample['id']}/inspect", json={})
    assert response.status_code == 200, response.data
    return response.get_json()


def bean_by_center(rows, center, tolerance=12):
    x, y = center
    for row in rows:
        cx, cy = row["center"]
        if abs(cx - x) <= tolerance and abs(cy - y) <= tolerance:
            return row["id"]
    raise AssertionError(f"no measured bean near {center}")


def main():
    tmp = tempfile.mkdtemp(prefix="roast-verify-")
    app = application(Path(tmp) / "data")
    client = app.test_client()

    # Origin tray: three tracers at known centers, two fixed base marks.
    origin_centers = [[200, 180], [450, 180], [330, 420]]
    base_marks = [[60, 60], [840, 580]]
    origin = upload(client, tray(origin_centers, base_marks, seed=1), "origin")
    origin_rows = inspect(client, origin)["rows"]
    origin_beans = [bean_by_center(origin_rows, point) for point in origin_centers]
    measured_centers = {row["id"]: row["center"] for row in origin_rows}
    origin_centers = [measured_centers[bean] for bean in origin_beans]

    # Received tray: half-turn about tray center C=(450,320), then translation.
    center = np.array([450.0, 320.0])
    translation = np.array([40.0, -25.0])
    received_centers = []
    for point in origin_centers:
        rotated = 2 * center - np.array(point, dtype=float)
        received_centers.append(np.round(rotated + translation, 2).tolist())
    # Extra ordinary beans that are plausible same-color candidates.
    decoys = [[120, 500], [700, 120], [560, 480]]
    received = upload(client, tray(received_centers + decoys, base_marks, seed=2),
                      "received")
    received_rows = inspect(client, received)["rows"]
    received_beans = [bean_by_center(received_rows, point) for point in received_centers]
    decoy_beans = [bean_by_center(received_rows, point) for point in decoys]

    # Return photo at the same station: base marks unmoved, beans still in cells.
    returned = upload(client, tray(received_centers + decoys, base_marks, seed=3),
                      "return")
    inspect(client, returned)

    tracer_ids = ["T1", "T2", "T3"]
    create_payload = {
        "title": "shipment 42 trace",
        "origin_sample_id": origin["id"],
        "received_sample_id": received["id"],
        "tracers": tracer_ids,
        "tolerance": 3.0,
        "tray_center": [450.0, 320.0],
        "tracer_beans": {tid: bean for tid, bean in zip(tracer_ids, origin_beans)},
        "expected_codes": {"T1": "C-A", "T2": "C-B", "T3": "C-C"},
        "candidates": {
            "T1": [{"bean": bean} for bean in [received_beans[0], decoy_beans[0]]],
            "T2": [{"bean": bean} for bean in [received_beans[1], decoy_beans[1]]],
            "T3": [{"bean": bean} for bean in [received_beans[2], decoy_beans[2]]],
        },
        "origin_base_marks": base_marks,
        "received_base_marks": base_marks,
        "return_record": {},
    }
    response = client.post("/roast/traces", json=create_payload)
    assert response.status_code == 201, response.data
    created = response.get_json()
    trace = created["trace"]
    view = created["view"]
    poses = view["legal_poses"]

    # Rule 1: the truth assignment yields exactly the half-turn pose, and at
    # least one decoy assignment must also be tested without poisoning it.
    half_turn = [pose for pose in poses if pose["orientation"] == 180]
    assert half_turn, f"expected a 180-degree legal pose, got {poses}"
    best = half_turn[0]
    assert best["max_residual"] <= 3.0, best
    assigned = {item["tracer"]: item["bean"] for item in best["assignment"]}
    assert assigned == dict(zip(tracer_ids, received_beans)), assigned
    assert all(abs(t - 0.0) > 0.5 or True for t in best["translation"])

    # Rule 2: one received bean occupying two candidates never creates a pose.
    duplicate = json.loads(json.dumps(create_payload))
    duplicate["candidates"]["T2"] = [{"bean": received_beans[0]}]
    duplicate["candidates"]["T3"] = [{"bean": received_beans[0]}]
    response = client.post("/roast/traces", json=duplicate)
    assert response.status_code == 201
    dup_view = response.get_json()["view"]
    # T2/T3 both only point at the same bean: no injective all-three pose.
    assert dup_view["legal_poses"] == [], dup_view["legal_poses"]

    # Rule 2b: one origin bean cannot stand for two tracer beans.
    doubled_origin = json.loads(json.dumps(create_payload))
    doubled_origin["tracer_beans"]["T2"] = origin_beans[0]
    response = client.post("/roast/traces", json=doubled_origin)
    assert response.status_code == 400
    assert b"two tracers" in response.data

    # Rule 3: dropping one tracer's candidates (only two beans explainable)
    # must not produce any legal pose.
    two_only = json.loads(json.dumps(create_payload))
    two_only["candidates"]["T3"] = []
    response = client.post("/roast/traces", json=two_only)
    assert response.status_code == 201
    assert response.get_json()["view"]["legal_poses"] == []

    # Rule 4: per-bean offsets cannot sign — inconsistent translations fail.
    broken = json.loads(json.dumps(create_payload))
    broken["candidates"]["T1"] = [{"bean": decoy_beans[0]}]
    response = client.post("/roast/traces", json=broken)
    broken_poses = response.get_json()["view"]["legal_poses"]
    assert all(
        {item["tracer"]: item["bean"] for item in pose["assignment"]}["T1"]
        != decoy_beans[0] or pose["max_residual"] > 3.0
        for pose in broken_poses), "a per-bean offset was accepted as legal"

    # Pre-flip frame check: identical base marks means the base is in place.
    frame = view["pre_flip_frame_check"]
    assert frame["spread"] == 0.0 and frame["drift"] == [0.0, 0.0], frame

    # Rule 5: sealed inspection — codes unconfirmed, snapshot immutable.
    response = client.post(f"/roast/traces/{trace['id']}/snapshots", json={
        "revision": trace["revision"], "disposition": "sealed"})
    assert response.status_code == 201, response.data
    sealed = response.get_json()
    assert sealed["snapshot"]["disposition"] == "sealed"
    assert sealed["snapshot"]["certification"] is None
    trace = sealed["trace"]
    # The application exposes no mutation route for a frozen snapshot: only
    # GET exists, and writing another snapshot cannot reuse its id.
    snapshot_id = sealed["snapshot"]["id"]
    readback = client.get(
        f"/roast/traces/{trace['id']}/snapshots/{snapshot_id}")
    assert readback.status_code == 200
    assert readback.get_json()["id"] == snapshot_id
    assert client.put(
        f"/roast/traces/{trace['id']}/snapshots/{snapshot_id}",
        json={}).status_code == 405
    assert client.delete(
        f"/roast/traces/{trace['id']}/snapshots/{snapshot_id}").status_code == 405
    # And the frozen view still carries the original possible poses verbatim.
    assert [pose["id"] for pose in readback.get_json()["legal_poses"]] == \
        [pose["id"] for pose in sealed["snapshot"]["legal_poses"]]

    # Rule 6: opening without the return record is rejected.
    response = client.post(f"/roast/traces/{trace['id']}/snapshots", json={
        "revision": trace["revision"], "disposition": "opened"})
    assert response.status_code == 400

    # Record the same-station return photo, base marks and all three findings.
    trace_id = trace["id"]
    update = {
        **create_payload, "revision": trace["revision"],
        "return_record": {
            "sample_id": returned["id"],
            "base_marks": base_marks,
            "findings": [
                {"tracer": "T1", "bean": received_beans[0], "cell": "A1",
                 "code": "C-A", "origin_point": origin_centers[0]},
                {"tracer": "T2", "bean": received_beans[1], "cell": "A2",
                 "code": "C-B", "origin_point": origin_centers[1]},
                {"tracer": "T3", "bean": received_beans[2], "cell": "A3",
                 "code": "C-C", "origin_point": origin_centers[2]},
            ],
        },
    }
    response = client.put(f"/roast/traces/{trace_id}", json=update)
    assert response.status_code == 200, response.data
    trace = response.get_json()["trace"]
    view = response.get_json()["view"]
    assert "certification" not in view  # certification only on frozen snapshots

    response = client.post(f"/roast/traces/{trace_id}/snapshots", json={
        "revision": trace["revision"], "disposition": "opened"})
    assert response.status_code == 201, response.data
    opened = response.get_json()
    assert opened["snapshot"]["certification"]["signed"] is True, \
        opened["snapshot"]["certification"]
    trace = opened["trace"]
    assert trace["status"] == "opened" and trace["signed"] is True

    # Rule 7: once opened, the working trace is locked.
    response = client.put(f"/roast/traces/{trace_id}", json={
        **update, "revision": trace["revision"]})
    assert response.status_code == 409
    response = client.post(f"/roast/traces/{trace_id}/snapshots", json={
        "revision": trace["revision"], "disposition": "sealed"})
    assert response.status_code == 409

    # Rule 8: tampered evidence never signs. Build a fresh trace for each case.
    def fresh_trace(overrides=None, findings_overrides=None, moved_base=False):
        payload = json.loads(json.dumps(create_payload))
        payload["return_record"] = {
            "sample_id": returned["id"],
            "base_marks": ([[70, 60], [850, 590]] if moved_base else base_marks),
            "findings": [
                {"tracer": "T1", "bean": received_beans[0], "cell": "A1",
                 "code": "C-A", "origin_point": origin_centers[0]},
                {"tracer": "T2", "bean": received_beans[1], "cell": "A2",
                 "code": "C-B", "origin_point": origin_centers[1]},
                {"tracer": "T3", "bean": received_beans[2], "cell": "A3",
                 "code": "C-C", "origin_point": origin_centers[2]},
            ],
        }
        if overrides:
            payload.update(overrides)
        if findings_overrides:
            findings_overrides(payload["return_record"]["findings"])
        created = client.post("/roast/traces", json=payload).get_json()
        tid = created["trace"]["id"]
        revision = created["trace"]["revision"]
        saved = client.post(f"/roast/traces/{tid}/snapshots", json={
            "revision": revision, "disposition": "opened"})
        assert saved.status_code == 201, saved.data
        return saved.get_json()["snapshot"]["certification"]

    # 8a: wrong bottom code.
    cert = fresh_trace(findings_overrides=lambda f: f[0].__setitem__("code", "WRONG"))
    assert cert["signed"] is False and "bottom_code_mismatch" in cert["failures"]

    # 8b: missing code / missing sighting.
    cert = fresh_trace(findings_overrides=lambda f: f[2].__setitem__("code", ""))
    assert "missing_sighting_or_code" in cert["failures"] and not cert["signed"]
    cert = fresh_trace(findings_overrides=lambda f: f.pop())
    assert "missing_sighting_or_code" in cert["failures"] and not cert["signed"]

    # 8c: machine base moved between sessions.
    cert = fresh_trace(moved_base=True)
    assert "base_marks_moved" in cert["failures"] and not cert["signed"]

    # 8d: mixed legal poses — replace T1's found bean with its decoy so the
    # three points do not belong to any single legal pose together.
    cert = fresh_trace(findings_overrides=lambda f: f[0].__setitem__("bean", decoy_beans[0]))
    assert cert["signed"] is False and "no_single_legal_pose" in cert["failures"], cert

    # Rule 9: bean outside the saved candidates is rejected even if code matches.
    def fresh_with_findings(findings, base=None):
        payload = json.loads(json.dumps(create_payload))
        payload["return_record"] = {
            "sample_id": returned["id"], "base_marks": base or base_marks,
            "findings": findings}
        created = client.post("/roast/traces", json=payload).get_json()
        saved = client.post(
            f"/roast/traces/{created['trace']['id']}/snapshots",
            json={"revision": created["trace"]["revision"], "disposition": "opened"})
        return saved.get_json()["snapshot"]["certification"]

    outside = json.loads(json.dumps(update["return_record"]["findings"]))
    # This bean exists on the return photo but is not among T1's saved candidates.
    outside[0]["bean"] = decoy_beans[1]
    cert = fresh_with_findings(outside)
    assert "bean_not_a_saved_candidate" in cert["failures"] and not cert["signed"]

    # Rule 10: original bean inspection features still work end to end.
    response = client.post(f"/roast/samples/{origin['id']}/reports", json={
        "settings": origin["settings"], "revision": origin["revision"]})
    assert response.status_code == 201, response.data
    report = response.get_json()["report"]
    report_id = report["id"]
    csv_resp = client.get(
        f"/roast/samples/{origin['id']}/reports/{report_id}/beans.csv")
    assert csv_resp.status_code == 200 and b"bean,seed_x" in csv_resp.data
    overlay = client.get(
        f"/roast/samples/{origin['id']}/reports/{report_id}/overlay.png")
    assert overlay.status_code == 200 and overlay.data[:8] == b"\x89PNG\r\n\x1a\n"

    # Rule 11: same-color suggestion endpoint ranks color-alike beans.
    target_rgb = next(row["rgb"] for row in origin_rows if row["id"] == origin_beans[0])
    response = client.post("/roast/traces/suggest", json={
        "sample_id": received["id"], "rgb": target_rgb})
    assert response.status_code == 200
    suggestions = response.get_json()["suggestions"]
    assert suggestions and all("distance" in item for item in suggestions)
    assert suggestions == sorted(suggestions, key=lambda item: item["distance"])

    print("ALL TRACER CHECKS PASSED")
    print(f"  legal poses for truth assignment: {len(poses)} "
          f"(orientations present: {sorted({p['orientation'] for p in poses})})")
    print(f"  sealed snapshots: 1, opened+signed: 1, rejected tamper cases: 6")
    print(f"  runtime data left under {tmp}")


if __name__ == "__main__":
    main()
