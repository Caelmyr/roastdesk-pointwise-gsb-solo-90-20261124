"""Connect tray photos, interactive analysis and inspection archives."""

from io import BytesIO
from pathlib import Path

from flask import Blueprint, Response, jsonify, render_template, request, send_file

from image_lab.validation import Invalid

from . import analysis, demo, frame, model, output, review, trace_model, tracing
from .store import Library


def install(app, root):
    library = Library(root)
    desk = Blueprint("roast", __name__, url_prefix="/roast")

    def body():
        return model.document(request.get_json(silent=True))

    def _trace_payload(record):
        return {
            "title": record["title"],
            "origin_sample_id": record["origin_sample_id"],
            "received_sample_id": record["received_sample_id"],
            "tolerance": record["tolerance"],
            "tray_center": record.get("tray_center"),
            "tracers": record["tracers"],
            "tracer_beans": record.get("tracer_beans", {}),
            "expected_codes": record.get("expected_codes", {}),
            "candidates": record.get("candidates", {}),
            "origin_base_marks": record.get("origin_base_marks", []),
            "received_base_marks": record.get("received_base_marks", []),
            "return_record": record.get("return_record", {}),
        }

    def inspect(record, data):
        return analysis.inspect(frame.pixels(library, record), model.settings(record, data.get("settings", {})))

    @app.get("/")
    def home():
        return render_template("roastdesk.html")

    @desk.get("/health")
    def health():
        return jsonify(status="ready", service="roastdesk")

    @desk.get("/samples")
    def samples():
        return jsonify(library.list())

    @desk.post("/demo")
    def practice():
        return jsonify(demo.create(library)), 201

    @desk.post("/samples")
    def upload():
        picture = request.files.get("photo")
        if not picture or not picture.filename:
            raise Invalid("Choose a tray photo in PNG or JPEG format.")
        filename = model.text(Path(picture.filename).name)
        image = frame.decode(picture.stream.read(model.MAX_UPLOAD + 1))
        title = model.text(request.form.get("title"), Path(filename).stem)
        return jsonify(library.create(title, image, filename, model.defaults(*image.size))), 201

    @desk.post("/prepared")
    def prepared_sample():
        chosen = body()
        project = model.text(chosen.get("project"))
        result_id = model.text(chosen.get("result"))
        preparation = app.extensions["results"]
        meta = preparation.metadata(project, result_id)
        if meta["stale"]:
            raise Invalid("Run preparation again before sending this result to RoastDesk.")
        path = preparation.image_path(project, "image", result_id)
        image = frame.decode(path.read_bytes())
        record = library.create(model.text(meta.get("name"), "Prepared tray"), image, "prepared-tray.png",
                                model.defaults(*image.size), prepared={"project": project, "result": result_id})
        return jsonify(record), 201

    @desk.get("/samples/<sample_id>")
    def sample(sample_id):
        return jsonify(library.sample(sample_id))

    @desk.get("/samples/<sample_id>/source.png")
    def source(sample_id):
        saved = request.args.get("report")
        record = library.report(sample_id, saved) if saved else library.sample(sample_id)
        return send_file(library.source(record), mimetype="image/png",
                         as_attachment="download" in request.args, download_name="tray-source.png", max_age=0)

    @desk.post("/samples/<sample_id>/inspect")
    def preview(sample_id):
        return jsonify(inspect(library.sample(sample_id), body()))

    @desk.put("/samples/<sample_id>/settings")
    def revise(sample_id):
        data = body()
        record = library.sample(sample_id)
        settings = model.settings(record, data.get("settings", {}))
        return jsonify(library.revise(sample_id, data.get("revision"), settings))

    @desk.post("/samples/<sample_id>/point")
    def probe(sample_id):
        data = body()
        saved = data.get("report")
        record = library.report(sample_id, saved) if saved else library.sample(sample_id)
        settings = record["settings"] if saved else model.settings(record, data.get("settings", {}))
        point = model.point(data.get("point"), record["width"], record["height"])
        return jsonify(analysis.locate(frame.pixels(library, record), settings, point))

    @desk.post("/samples/<sample_id>/reports")
    def retain(sample_id):
        data = body()
        result = inspect(library.sample(sample_id), data)
        sample_record, archive = library.retain(sample_id, data.get("revision"), result)
        return jsonify(sample=sample_record, report=archive), 201

    @desk.get("/samples/<sample_id>/reports/<report_id>")
    def report(sample_id, report_id):
        return jsonify(library.report(sample_id, report_id))

    @desk.get("/samples/<sample_id>/reports/<report_id>/beans.csv")
    def csv(sample_id, report_id):
        archive = library.report(sample_id, report_id)
        return Response(output.table(archive), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=beans-{report_id[:8]}.csv"})

    @desk.get("/samples/<sample_id>/reports/<report_id>/overlay.png")
    def marked(sample_id, report_id):
        archive = library.report(sample_id, report_id)
        pixels = output.overlay(library.source(archive), archive)
        return send_file(BytesIO(pixels), mimetype="image/png", as_attachment=True,
                         download_name=f"tray-{report_id[:8]}-marked.png", max_age=0)

    # ------------------------------------------------------------------
    # Tracer bean chain-of-custody reviews
    # ------------------------------------------------------------------

    @app.get("/traces")
    def trace_desk():
        return render_template("traces.html")

    @desk.get("/traces")
    def trace_list():
        return jsonify(library.list_traces())

    @desk.post("/traces")
    def trace_create():
        data = trace_model.trace_document(request.get_json(silent=True))
        origin_id = model.text(data.get("origin_sample_id"))
        received_id = model.text(data.get("received_sample_id"))
        library.sample(origin_id)
        library.sample(received_id)
        if origin_id == received_id:
            raise Invalid("The origin and received photos must be different samples.")
        record_payload = {
            "title": trace_model.text(data.get("title"), "Tracer review"),
            "origin_sample_id": origin_id, "received_sample_id": received_id,
            "tolerance": trace_model.tolerance(data.get("tolerance")),
            "tray_center": data.get("tray_center"),
            "tracers": trace_model.tracer_list(data.get("tracers")),
            "tracer_beans": data.get("tracer_beans") or {},
            "expected_codes": data.get("expected_codes") or {},
            "candidates": data.get("candidates") or {},
            "origin_base_marks": data.get("origin_base_marks") or [],
            "received_base_marks": data.get("received_base_marks") or [],
            "return_record": data.get("return_record") or {},
        }
        # Validate every marked point and bean reference before anything is stored.
        review.build(library, record_payload)
        record = library.create_trace(record_payload)
        return jsonify(trace=record, view=review.build(library, _trace_payload(record))), 201

    @desk.get("/traces/<trace_id>")
    def trace_get(trace_id):
        record = library.trace(trace_id)
        view = review.build(library, _trace_payload(record))
        return jsonify(trace=record, view=view)

    @desk.put("/traces/<trace_id>")
    def trace_update(trace_id):
        data = trace_model.trace_document(request.get_json(silent=True))
        record = library.trace(trace_id)
        library.require_revision(record, data.get("revision"))
        payload = {
            "title": trace_model.text(data.get("title"), record["title"]),
            "origin_sample_id": record["origin_sample_id"],
            "received_sample_id": record["received_sample_id"],
            "tolerance": trace_model.tolerance(data.get("tolerance", record["tolerance"])),
            "tray_center": data.get("tray_center"),
            "tracers": trace_model.tracer_list(data.get("tracers", record["tracers"])),
            "tracer_beans": data.get("tracer_beans") or {},
            "expected_codes": data.get("expected_codes") or {},
            "candidates": data.get("candidates") or {},
            "origin_base_marks": data.get("origin_base_marks") or [],
            "received_base_marks": data.get("received_base_marks") or [],
            "return_record": data.get("return_record") or {},
        }
        # Reject invalid markings before touching the stored working record.
        view = review.build(library, payload)
        record = library.save_trace(trace_id, data.get("revision"), payload)
        return jsonify(trace=record, view=view)

    @desk.post("/traces/<trace_id>/snapshots")
    def trace_snapshot_save(trace_id):
        data = trace_model.trace_document(request.get_json(silent=True))
        disposition = data.get("disposition")
        if disposition not in ("sealed", "opened"):
            raise Invalid("Choose a sealed handover or the opened clip inspection.")
        record = library.trace(trace_id)
        library.require_revision(record, data.get("revision"))
        view = review.build(library, _trace_payload(record))
        if disposition == "opened" and not view["return_record"]:
            raise Invalid("Record the same-station return photo, base marks and all "
                          "three bottom-code findings before opening the clips.")
        record, frozen = library.retain_trace(
            trace_id, data.get("revision"), review.snapshot_payload(view), disposition)
        return jsonify(trace=record, snapshot=frozen), 201

    @desk.get("/traces/<trace_id>/snapshots/<snapshot_id>")
    def trace_snapshot_get(trace_id, snapshot_id):
        return jsonify(library.trace_snapshot(trace_id, snapshot_id))

    @desk.post("/traces/suggest")
    def trace_suggest():
        """Same-color candidate suggestions from the real measured bean table."""
        data = trace_model.trace_document(request.get_json(silent=True))
        sample = library.sample(model.text(data.get("sample_id")))
        rgb = data.get("rgb")
        if not isinstance(rgb, list) or len(rgb) != 3:
            raise Invalid("Choose a tracer bean to compare colors against.")
        try:
            rgb = [float(value) for value in rgb]
        except (TypeError, ValueError):
            raise Invalid("The tracer color must be numeric.")
        if any(not (0 <= value <= 255) for value in rgb):
            raise Invalid("RGB values must lie between 0 and 255.")
        limit = data.get("limit", 6)
        threshold = data.get("threshold", 24.0)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 32:
            raise Invalid("Suggestion limit must be a whole number from 1 to 32.")
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) \
                or not 0.1 <= float(threshold) <= 255:
            raise Invalid("Color threshold must be between 0.1 and 255.")
        _, result = review.bean_index(library, sample)
        suggestions = tracing.suggest_candidates(
            result["rows"], rgb, limit=limit, threshold=float(threshold))
        return jsonify(suggestions=suggestions)

    app.register_blueprint(desk)
