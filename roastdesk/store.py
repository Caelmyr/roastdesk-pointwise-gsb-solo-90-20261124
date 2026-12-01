"""Keep source pixels immutable and archive inspection results by revision."""

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from threading import RLock
from uuid import uuid4

from werkzeug.exceptions import Conflict, NotFound

from .frame import encode


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write(path, payload):
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_bytes(payload)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_record(path, data):
    write(path, json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())


def read_record(path):
    if not path.is_file():
        raise NotFound("This roast sample or saved inspection could not be found.")
    return json.loads(path.read_text())


def identifier(value):
    if not isinstance(value, str) or len(value) != 32 or any(c not in "0123456789abcdef" for c in value):
        raise NotFound("This roast sample or saved inspection could not be found.")
    return value


class Library:
    def __init__(self, root):
        self.samples = Path(root) / "samples"
        self.images = Path(root) / "images"
        self.reports = Path(root) / "reports"
        self.traces = Path(root) / "traces"
        self.trace_snapshots = Path(root) / "trace-snapshots"
        for directory in (self.samples, self.images, self.reports,
                          self.traces, self.trace_snapshots):
            directory.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()

    def sample_path(self, sample_id):
        return self.samples / f"{identifier(sample_id)}.json"

    def sample(self, sample_id):
        return read_record(self.sample_path(sample_id))

    def source(self, record):
        return self.images / f"{record['source']['sha256']}.png"

    def list(self):
        rows = (read_record(path) for path in self.samples.glob("*.json"))
        return sorted(rows, key=lambda row: (row["created"], row["id"]), reverse=True)

    def create(self, title, image, filename, settings, synthetic=False, prepared=None):
        encoded = encode(image)
        fingerprint = sha256(encoded).hexdigest()
        record = {
            "id": uuid4().hex, "title": title, "created": stamp(), "synthetic": synthetic,
            "width": image.width, "height": image.height, "revision": 1, "settings": settings,
            "source": {"name": filename, "sha256": fingerprint}, "reports": [],
        }
        if prepared:
            record["source"]["prepared"] = prepared
        with self.lock:
            pixels = self.source(record)
            if not pixels.exists():
                write(pixels, encoded)
            write_record(self.sample_path(record["id"]), record)
        return record

    @staticmethod
    def require_revision(record, revision):
        if type(revision) is not int or revision != record["revision"]:
            raise Conflict("The tray changed. Reopen it before saving.")

    def revise(self, sample_id, revision, settings):
        with self.lock:
            record = self.sample(sample_id)
            self.require_revision(record, revision)
            record.update(revision=revision + 1, settings=settings)
            write_record(self.sample_path(sample_id), record)
            return record

    def retain(self, sample_id, revision, result):
        with self.lock:
            record = self.sample(sample_id)
            self.require_revision(record, revision)
            report = {
                **result, "id": uuid4().hex, "sample_id": sample_id, "created": stamp(),
                "source_revision": revision, "title": record["title"], "source": record["source"],
                "width": record["width"], "height": record["height"], "synthetic": record["synthetic"],
            }
            write_record(self.reports / f"{report['id']}.json", report)
            record["reports"].insert(0, {"id": report["id"], "created": report["created"],
                                        "count": report["summary"]["count"]})
            record["revision"] += 1
            write_record(self.sample_path(sample_id), record)
            return record, report

    def report(self, sample_id, report_id):
        record = self.sample(sample_id)
        report_id = identifier(report_id)
        if not any(item["id"] == report_id for item in record["reports"]):
            raise NotFound("This saved inspection could not be found.")
        return read_record(self.reports / f"{report_id}.json")

    # ------------------------------------------------------------------
    # Tracer bean chain-of-custody reviews
    # ------------------------------------------------------------------

    def trace_path(self, trace_id):
        return self.traces / f"{identifier(trace_id)}.json"

    def trace(self, trace_id):
        return read_record(self.trace_path(trace_id))

    def list_traces(self):
        rows = (read_record(path) for path in self.traces.glob("*.json"))
        return sorted(rows, key=lambda row: (row["updated"], row["id"]), reverse=True)

    def create_trace(self, payload):
        record = {
            "id": uuid4().hex, "created": stamp(), "updated": stamp(),
            "revision": 1, "status": "working", **payload,
            "snapshots": [], "signed": False,
        }
        with self.lock:
            write_record(self.trace_path(record["id"]), record)
        return record

    def save_trace(self, trace_id, revision, payload):
        with self.lock:
            record = self.trace(trace_id)
            self.require_revision(record, revision)
            if record["status"] != "working":
                raise Conflict("The soft clips were already opened; this trace is locked.")
            record.update(payload, revision=revision + 1, updated=stamp())
            write_record(self.trace_path(trace_id), record)
            return record

    def trace_snapshot(self, trace_id, snapshot_id):
        record = self.trace(trace_id)
        snapshot_id = identifier(snapshot_id)
        if not any(item["id"] == snapshot_id for item in record["snapshots"]):
            raise NotFound("This saved tracer inspection could not be found.")
        return read_record(self.trace_snapshots / f"{snapshot_id}.json")

    def retain_trace(self, trace_id, revision, snapshot, disposition):
        """Freeze an immutable tracer inspection.

        ``sealed`` keeps the transport clips and the original layout for
        as-is handover; the bottom codes stay unconfirmed.  ``opened`` records
        that the clips were released, after which the original transport state
        can no longer be handed over and the working trace becomes read-only.
        """
        if disposition not in ("sealed", "opened"):
            raise Conflict("Choose the sealed or opened handover.")
        with self.lock:
            record = self.trace(trace_id)
            self.require_revision(record, revision)
            if record["status"] != "working":
                raise Conflict("The soft clips were already opened; this trace is locked.")
            frozen = {
                **snapshot, "id": uuid4().hex, "trace_id": trace_id,
                "created": stamp(), "disposition": disposition,
                "source_revision": revision,
            }
            write_record(self.trace_snapshots / f"{frozen['id']}.json", frozen)
            record["snapshots"].insert(0, {
                "id": frozen["id"], "created": frozen["created"],
                "disposition": disposition,
                "legal_poses": len(frozen.get("legal_poses", [])),
                "signed": bool((frozen.get("certification") or {}).get("signed", False)),
            })
            record["revision"] += 1
            record["updated"] = stamp()
            if disposition == "opened":
                record["status"] = "opened"
                record["signed"] = bool(
                    (frozen.get("certification") or {}).get("signed", False))
            write_record(self.trace_path(trace_id), record)
            return record, frozen
