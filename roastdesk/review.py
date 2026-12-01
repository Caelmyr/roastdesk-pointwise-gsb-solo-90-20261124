"""Assemble tracer reviews from measured bean tables and evaluate legal poses."""

from image_lab.validation import Invalid

from . import analysis, trace_model, tracing
from .frame import pixels


def bean_index(library, sample_record):
    """Run the stored sampling setup and index measured beans by bean id."""
    settings = sample_record["settings"]
    result = analysis.inspect(pixels(library, sample_record), settings)
    return {row["id"]: row for row in result["rows"]}, result


def require_bean(index, bean_id, label, width, height):
    if bean_id not in index:
        raise Invalid(f"{label} references bean {bean_id}, which is not on the current bean table.")
    row = index[bean_id]
    if not isinstance(row.get("center"), list) or len(row["center"]) != 2:
        raise Invalid(f"{label} bean {bean_id} has no measured center.")
    return row


def build(library, data):
    """Validate a trace payload and compute its full working view."""
    origin = library.sample(data["origin_sample_id"])
    received = library.sample(data["received_sample_id"])
    origin_index, origin_result = bean_index(library, origin)
    received_index, received_result = bean_index(library, received)

    tolerance = trace_model.tolerance(data.get("tolerance"))
    tracer_ids = trace_model.tracer_list(data.get("tracers"))

    tracers = []
    tracer_centers = {}
    expected_codes = {}
    chosen_origin_beans = set()
    for tracer_id in tracer_ids:
        bean_id = trace_model.text(
            (data.get("tracer_beans") or {}).get(tracer_id), "", 24)
        if not bean_id:
            raise Invalid(f"Choose the origin bean for tracer {tracer_id}.")
        if bean_id in chosen_origin_beans:
            raise Invalid(
                f"Bean {bean_id} cannot be the origin bean for two tracers.")
        chosen_origin_beans.add(bean_id)
        row = require_bean(origin_index, bean_id, f"Tracer {tracer_id}",
                           origin["width"], origin["height"])
        expected = trace_model.code(
            (data.get("expected_codes") or {}).get(tracer_id))
        expected_codes[tracer_id] = expected
        tracer_centers[tracer_id] = row["center"]
        tracers.append({
            "id": tracer_id, "bean": bean_id, "center": row["center"],
            "rgb": row["rgb"], "expected_code": expected,
        })

    raw_candidates = trace_model.candidate_map(data.get("candidates"), tracer_ids)
    candidates = {}
    for tracer_id in tracer_ids:
        entries = []
        for bean_id in raw_candidates[tracer_id]:
            row = require_bean(received_index, bean_id,
                               f"Candidate for {tracer_id}",
                               received["width"], received["height"])
            entries.append({"bean": bean_id, "center": row["center"], "rgb": row["rgb"]})
        candidates[tracer_id] = entries

    origin_marks = trace_model.base_marks(
        data.get("origin_base_marks"), origin["width"], origin["height"])
    received_marks = trace_model.base_marks(
        data.get("received_base_marks"), received["width"], received["height"])
    marked_center = trace_model.tray_center(
        data.get("tray_center"), origin["width"], origin["height"])

    return_record = data.get("return_record") or {}
    return_sample_id = trace_model.text(return_record.get("sample_id"), "", 32)
    return_record_view = None
    if return_sample_id:
        return_sample = library.sample(return_sample_id)
        return_index, _ = bean_index(library, return_sample)
        return_marks = trace_model.base_marks(
            return_record.get("base_marks"), return_sample["width"],
            return_sample["height"])
        findings = trace_model.findings_list(
            return_record.get("findings"), tracer_ids, expected_codes,
            origin["width"], origin["height"])
        for finding in findings:
            require_bean(return_index, finding["bean"],
                         f"Found bean for {finding['tracer']}",
                         return_sample["width"], return_sample["height"])
        frame = tracing.frame_check(origin_marks, return_marks) \
            if origin_marks and return_marks else None
        return_record_view = {
            "sample_id": return_sample_id, "title": return_sample["title"],
            "source": return_sample["source"], "width": return_sample["width"],
            "height": return_sample["height"], "base_marks": return_marks,
            "findings": findings, "frame_check": frame,
        }

    legal_poses = tracing.enumerate_poses(
        tracer_centers, candidates, tolerance, marked_center)
    pre_flip_frame = tracing.frame_check(origin_marks, received_marks) \
        if origin_marks and received_marks else None

    return {
        "title": trace_model.text(data.get("title"), "Tracer review"),
        "tolerance": tolerance,
        "tray_center": marked_center or tracing.default_center(tracer_centers),
        "tray_center_marked": marked_center is not None,
        "origin_sample": _sample_ref(origin),
        "received_sample": _sample_ref(received),
        "tracers": tracers,
        "candidates": candidates,
        "origin_base_marks": origin_marks,
        "received_base_marks": received_marks,
        "pre_flip_frame_check": pre_flip_frame,
        "legal_poses": legal_poses,
        "return_record": return_record_view,
        "tables": {
            "origin": {"settings": origin_result["settings"], "rows": origin_result["rows"]},
            "received": {"settings": received_result["settings"], "rows": received_result["rows"]},
        },
    }


def _sample_ref(record):
    return {
        "sample_id": record["id"], "title": record["title"],
        "source": record["source"], "width": record["width"],
        "height": record["height"], "settings": record["settings"],
    }


def freeze(view):
    """Strip the live bean tables from a view before archiving it immutably."""
    return {key: value for key, value in view.items() if key != "tables"}


def certify_view(view):
    """Attach the signing verdict; only frozen snapshots ever carry one."""
    frozen = freeze(view)
    if frozen["return_record"] is None:
        frozen["certification"] = None
        return frozen
    saved_candidate_sets = {
        tracer_id: {entry["bean"] for entry in frozen["candidates"][tracer_id]}
        for tracer_id in (tracer["id"] for tracer in frozen["tracers"])
    }
    frozen["certification"] = tracing.certify(
        frozen["legal_poses"], frozen["return_record"]["findings"],
        saved_candidate_sets, frozen["return_record"]["frame_check"],
        frozen["tolerance"])
    return frozen


def snapshot_payload(view):
    """Snapshot stored on Save inspection, including original possible poses."""
    return certify_view(view)
