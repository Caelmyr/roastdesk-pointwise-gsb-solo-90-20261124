const $ = id => document.getElementById(id);

const state = {
    samples: [], trace: null, view: null, photo: null, photoKey: null,
    viewMode: "origin", selectedTracer: null, pickMode: null, busy: false,
};

async function request(path, method = "GET", body) {
    const options = {method};
    if (body !== undefined) {
        options.headers = {"Content-Type": "application/json"};
        options.body = JSON.stringify(body);
    }
    const response = await fetch("/roast" + path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    return data;
}

function notice(message = "") {
    $("notice").textContent = message;
    $("notice").hidden = !message;
}

async function run(action) {
    if (state.busy) return;
    state.busy = true;
    notice();
    try {
        await action();
    } catch (error) {
        notice(error.message);
    } finally {
        state.busy = false;
    }
}

const locked = () => state.trace && state.trace.status !== "working";
const sourceUrl = ref => `/roast/samples/${ref.sample_id}/source.png`;

function currentTable() {
    if (state.viewMode === "origin") return state.view.tables.origin;
    if (state.viewMode === "received") return state.view.tables.received;
    return null;
}

function currentRef() {
    if (state.viewMode === "origin") return state.view.origin_sample;
    if (state.viewMode === "received") return state.view.received_sample;
    return state.view.return_record;
}

function tracePayload() {
    const tracerBeans = {};
    const expectedCodes = {};
    for (const tracer of state.view.tracers) {
        tracerBeans[tracer.id] = tracer.bean || "";
        expectedCodes[tracer.id] = tracer.expected_code || "";
    }
    const candidates = {};
    for (const tracer of state.view.tracers) {
        candidates[tracer.id] = (state.view.candidates[tracer.id] || []).map(entry => ({bean: entry.bean}));
    }
    const rr = state.view.return_record;
    return {
        title: state.trace.title,
        origin_sample_id: state.view.origin_sample.sample_id,
        received_sample_id: state.view.received_sample.sample_id,
        tolerance: state.view.tolerance,
        tray_center: state.view.tray_center_marked ? state.view.tray_center : null,
        tracers: state.view.tracers.map(t => t.id),
        tracer_beans: tracerBeans,
        expected_codes: expectedCodes,
        candidates,
        origin_base_marks: state.view.origin_base_marks,
        received_base_marks: state.view.received_base_marks,
        return_record: rr ? {
            sample_id: rr.sample_id,
            base_marks: rr.base_marks,
            findings: rr.findings.map(f => ({
                tracer: f.tracer, bean: f.bean, cell: f.cell,
                code: f.code, origin_point: f.origin_point,
            })),
        } : {},
    };
}

async function saveView(payload) {
    const data = state.trace
        ? await request(`/traces/${state.trace.id}`, "PUT", {...payload, revision: state.trace.revision})
        : await request("/traces", "POST", payload);
    state.trace = data.trace;
    state.view = data.view;
    render();
}

function renderedPosition(event) {
    const canvas = $("canvas");
    const rect = canvas.getBoundingClientRect();
    const scale = Math.min(rect.width / canvas.width, rect.height / canvas.height);
    const insetX = (rect.width - scale * canvas.width) / 2;
    const insetY = (rect.height - scale * canvas.height) / 2;
    const x = Math.floor((event.clientX - rect.left - insetX) / scale);
    const y = Math.floor((event.clientY - rect.top - insetY) / scale);
    if (x >= 0 && x < canvas.width && y >= 0 && y < canvas.height) return [x, y];
    return null;
}

function beanAt(point) {
    const table = currentTable();
    if (!table) return null;
    let best = null;
    for (const row of table.rows) {
        const [cx, cy] = row.center;
        const distance = Math.hypot(point[0] - cx, point[1] - cy);
        if (distance < 26 && (!best || distance < best.distance)) {
            best = {row, distance};
        }
    }
    return best?.row || null;
}

const tracerColor = index => ["#ff7a59", "#5bb8ff", "#b18cff"][index % 3];

function draw() {
    if (!state.photo) return;
    const canvas = $("canvas");
    const ctx = canvas.getContext("2d");
    ctx.drawImage(state.photo, 0, 0);
    const mode = state.viewMode;
    const table = currentTable();
    if (table) {
        const chosenOrigin = new Set(state.view.tracers.map(t => t.bean));
        const chosenCandidates = new Set(Object.values(state.view.candidates).flat().map(c => c.bean));
        for (const row of table.rows) {
            const [x, y] = row.center;
            const isOrigin = chosenOrigin.has(row.id);
            const isCandidate = chosenCandidates.has(row.id);
            if (!isOrigin && !isCandidate) continue;
            const tracerIndex = state.view.tracers.findIndex(t => t.bean === row.id);
            const color = tracerIndex >= 0 ? tracerColor(tracerIndex) : "#ffe06b";
            ctx.strokeStyle = color;
            ctx.lineWidth = 3;
            ctx.beginPath();
            ctx.arc(x, y, isOrigin ? 17 : 13, 0, Math.PI * 2);
            ctx.stroke();
            if (tracerIndex >= 0) {
                ctx.font = "700 14px sans-serif";
                ctx.fillStyle = color;
                ctx.fillText(state.view.tracers[tracerIndex].id, x + 19, y + 5);
            }
        }
    }
    const marks = mode === "origin" ? state.view.origin_base_marks
        : mode === "received" ? state.view.received_base_marks
        : (state.view.return_record?.base_marks
            || (state.pickMode === "return_base" ? state.returnBasePick?.points : null)
            || []);
    for (const [x, y] of marks) {
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 2;
        ctx.strokeRect(x - 9, y - 9, 18, 18);
        ctx.beginPath();
        ctx.moveTo(x - 12, y); ctx.lineTo(x + 12, y);
        ctx.moveTo(x, y - 12); ctx.lineTo(x, y + 12);
        ctx.stroke();
    }
    if (mode === "origin" && state.view.tray_center) {
        const [cx, cy] = state.view.tray_center;
        ctx.strokeStyle = "#ffe06b";
        ctx.lineWidth = 2;
        ctx.setLineDash([6, 4]);
        ctx.beginPath();
        ctx.arc(cx, cy, 12, 0, Math.PI * 2);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.moveTo(cx - 15, cy); ctx.lineTo(cx + 15, cy);
        ctx.moveTo(cx, cy - 15); ctx.lineTo(cx, cy + 15);
        ctx.stroke();
        ctx.font = "700 12px sans-serif";
        ctx.fillStyle = "#ffe06b";
        ctx.fillText("tray center", cx + 17, cy + 4);
    }
    if (mode === "return" && state.view.return_record) {
        for (const finding of state.view.return_record.findings) {
            const bean = currentReturnBean(finding.bean);
            if (!bean) continue;
            const [x, y] = bean.center;
            const index = state.view.tracers.findIndex(t => t.id === finding.tracer);
            ctx.strokeStyle = tracerColor(index);
            ctx.lineWidth = 3;
            ctx.beginPath();
            ctx.arc(x, y, 20, 0, Math.PI * 2);
            ctx.stroke();
            ctx.font = "700 14px sans-serif";
            ctx.fillStyle = tracerColor(index);
            ctx.fillText(`${finding.tracer} · ${finding.code || "?"}`, x + 23, y + 5);
        }
    }
}

function currentReturnBean(beanId) {
    return state.returnTable?.rows.find(row => row.id === beanId) || null;
}

async function loadReturnTable() {
    const record = state.view.return_record;
    if (!record) {
        state.returnTable = null;
        return;
    }
    state.returnTable = await request(
        `/samples/${record.sample_id}/inspect`, "POST", {});
}

function statusText() {
    if (state.pickMode === "return_base") {
        const count = state.returnBasePick?.points.length || 0;
        return count === 0 ? "Click return base point 1 of 2." : "Click return base point 2 of 2.";
    }
    if (state.pickMode === "tray_center") {
        return "Click the tray's labeled center on the origin photo.";
    }
    if (state.pickMode === "origin_base" || state.pickMode === "received_base") {
        const marks = state.pickMode === "origin_base" ? state.view.origin_base_marks : state.view.received_base_marks;
        return marks.length >= 2 ? "Two base points marked. Pick again to replace." : `Click base point ${marks.length + 1} of 2.`;
    }
    if (state.viewMode === "origin") {
        return state.selectedTracer
            ? `Click a bean to place tracer ${state.selectedTracer}.`
            : "Choose a tracer in the panel, then click its bean.";
    }
    if (state.viewMode === "received") {
        return state.selectedTracer
            ? `Click beans to add same-color candidates for ${state.selectedTracer}. Click a marked candidate again to remove it.`
            : "Choose a tracer in the panel to manage its candidates.";
    }
    return "Same-station return photo after the clips were opened.";
}

function beanTable() {
    const tbody = $("beanRows");
    tbody.replaceChildren();
    if (state.viewMode === "return") {
        const table = state.returnTable;
        if (!table) return;
        const findingByBean = new Map(
            (state.view.return_record?.findings || []).map(f => [f.bean, f]));
        for (const bean of table.rows) {
            const row = tbody.insertRow();
            row.insertCell().textContent = bean.id;
            row.insertCell().textContent = bean.center.join(", ");
            row.insertCell().textContent = bean.rgb.join(" / ");
            row.insertCell().textContent = bean.lightness;
            const finding = findingByBean.get(bean.id);
            row.insertCell().textContent = finding
                ? `found · ${finding.tracer} · code ${finding.code || "?"}`
                : "—";
        }
        return;
    }
    const table = currentTable();
    if (!table) {
        const row = tbody.insertRow();
        const cell = row.insertCell();
        cell.colSpan = 5;
        cell.textContent = "No bean table available.";
        return;
    }
    const chosenOrigin = new Map(state.view.tracers.map(t => [t.bean, t.id]));
    const candidateOwners = new Map();
    for (const tracer of state.view.tracers) {
        for (const entry of state.view.candidates[tracer.id] || []) {
            candidateOwners.set(entry.bean, tracer.id);
        }
    }
    for (const bean of table.rows) {
        const row = tbody.insertRow();
        const pos = row.insertCell();
        const button = document.createElement("button");
        button.textContent = bean.id;
        button.onclick = () => handleBeanClick(bean);
        pos.appendChild(button);
        row.insertCell().textContent = bean.center.join(", ");
        row.insertCell().textContent = bean.rgb.join(" / ");
        row.insertCell().textContent = bean.lightness;
        const mark = row.insertCell();
        if (chosenOrigin.has(bean.id)) mark.textContent = "tracer " + chosenOrigin.get(bean.id);
        else if (candidateOwners.has(bean.id)) mark.textContent = "candidate · " + candidateOwners.get(bean.id);
        else mark.textContent = "—";
    }
}

async function handleBeanClick(bean) {
    if (locked()) return;
    if (state.viewMode === "origin" && state.selectedTracer) {
        const owner = state.view.tracers.find(
            tracer => tracer.id !== state.selectedTracer && tracer.bean === bean.id);
        if (owner) {
            notice(`Bean ${bean.id} is already tracer ${owner.id}; one bean cannot be two tracers.`);
            return;
        }
        const tracer = state.view.tracers.find(t => t.id === state.selectedTracer);
        tracer.bean = bean.id;
        tracer.center = bean.center;
        tracer.rgb = bean.rgb;
        await persist();
    } else if (state.viewMode === "received" && state.selectedTracer) {
        const list = state.view.candidates[state.selectedTracer] ||= [];
        const existing = list.findIndex(entry => entry.bean === bean.id);
        if (existing >= 0) list.splice(existing, 1);
        else list.push({bean: bean.id, center: bean.center, rgb: bean.rgb});
        await persist();
    }
}

async function handleCanvasClick(event) {
    const point = renderedPosition(event);
    if (!point) return;
    if (state.pickMode === "return_base" && state.returnBasePick) {
        state.returnBasePick.points.push(point);
        draw();
        if (state.returnBasePick.points.length < 2) return;
        const [p0, p1] = state.returnBasePick.points;
        const form = $("openForm").elements;
        form.rm0x.value = p0[0]; form.rm0y.value = p0[1];
        form.rm1x.value = p1[0]; form.rm1y.value = p1[1];
        state.pickMode = null;
        state.returnBasePick = null;
        setView("origin");
        await render();
        $("openDialog").showModal();
        return;
    }
    if (locked()) return;
    if (state.pickMode === "tray_center") {
        state.view.tray_center = point;
        state.view.tray_center_marked = true;
        state.pickMode = null;
        document.querySelector("input[name=pick][value=tray_center]").checked = false;
        await persist();
        return;
    }
    if (state.pickMode === "origin_base" || state.pickMode === "received_base") {
        const key = state.pickMode === "origin_base" ? "origin_base_marks" : "received_base_marks";
        const marks = state.view[key];
        if (marks.length >= 2) marks.length = 0;
        marks.push(point);
        document.querySelector(`input[name=pick][value=${state.pickMode}]`).checked = marks.length < 2;
        if (marks.length === 2) state.pickMode = null;
        await persist();
        return;
    }
    const bean = beanAt(point);
    if (bean) await handleBeanClick(bean);
}

async function persist() {
    await run(async () => {
        await saveView(tracePayload());
    });
}

function tracerEditor() {
    const host = $("tracerEditor");
    host.replaceChildren();
    state.view.tracers.forEach((tracer, index) => {
        const block = document.createElement("div");
        block.className = "tracer-block";
        const head = document.createElement("div");
        head.className = "tracer-head";
        const dot = document.createElement("span");
        dot.className = "tracer-dot";
        dot.style.background = tracerColor(index);
        head.append(dot);
        const name = document.createElement("strong");
        name.textContent = tracer.id;
        head.append(name);
        const choose = document.createElement("button");
        choose.type = "button";
        choose.textContent = state.selectedTracer === tracer.id ? "Selected" : "Select";
        choose.disabled = locked();
        choose.onclick = () => {
            state.selectedTracer = tracer.id;
            state.pickMode = null;
            document.querySelectorAll("input[name=pick]").forEach(input => input.checked = false);
            setView("origin");
            render();
        };
        head.append(choose);
        block.append(head);

        const beanLine = document.createElement("small");
        beanLine.className = "bean-line";
        beanLine.textContent = tracer.bean
            ? `origin bean ${tracer.bean} · center ${tracer.center.join(", ")}`
            : "no origin bean marked";
        block.append(beanLine);

        const codeLabel = document.createElement("label");
        codeLabel.className = "code-line";
        codeLabel.append("Expected bottom code");
        const codeInput = document.createElement("input");
        codeInput.value = tracer.expected_code || "";
        codeInput.maxLength = 40;
        codeInput.placeholder = "Code printed on the tray record";
        codeInput.disabled = locked();
        codeInput.onchange = run(async () => {
            tracer.expected_code = codeInput.value.trim();
            await persist();
        });
        codeLabel.append(codeInput);
        block.append(codeLabel);
        host.append(block);
    });
}

function candidateEditor() {
    const host = $("candidateEditor");
    host.replaceChildren();
    if (!state.selectedTracer) {
        host.innerHTML = `<p class="hint">Select a tracer to edit its received candidates.</p>`;
        return;
    }
    const list = state.view.candidates[state.selectedTracer] || [];
    if (!list.length) {
        host.innerHTML = `<p class="hint">No candidates yet for ${state.selectedTracer}.</p>`;
        return;
    }
    for (const entry of list) {
        const line = document.createElement("div");
        line.className = "candidate-line";
        line.append(`${entry.bean} · ${entry.center.join(", ")}`);
        const remove = document.createElement("button");
        remove.type = "button";
        remove.textContent = "Remove";
        remove.disabled = locked();
        remove.onclick = run(async () => {
            state.view.candidates[state.selectedTracer] =
                list.filter(item => item.bean !== entry.bean);
            await persist();
        });
        line.append(remove);
        host.append(line);
    }
}

function poseList() {
    const host = $("poseList");
    host.replaceChildren();
    const poses = state.view.legal_poses;
    if (!poses.length) {
        host.innerHTML = `<p class="hint">No pose explains all three tracers with one orientation and one shared translation inside the tolerance. Two matched beans never count as a legal pose.</p>`;
        return;
    }
    const intro = document.createElement("p");
    intro.className = "hint";
    intro.textContent = `${poses.length} legal pose${poses.length > 1 ? "s" : ""} found. More than one means the sealed handover cannot confirm bottom codes.`;
    host.append(intro);
    for (const pose of poses) {
        const card = document.createElement("div");
        card.className = "pose-card";
        const title = document.createElement("strong");
        title.textContent = `${pose.id} · ${pose.orientation === 0 ? "original orientation" : "half turn (180°)"}`;
        card.append(title);
        const detail = document.createElement("small");
        detail.textContent = `translation (${pose.translation.join(", ")}) px · max residual ${pose.max_residual} / ${pose.tolerance} px`;
        card.append(detail);
        const pairs = document.createElement("ul");
        for (const item of pose.assignment) {
            const li = document.createElement("li");
            li.textContent = `${item.tracer} → received bean ${item.bean}`;
            pairs.append(li);
        }
        card.append(pairs);
        host.append(card);
    }
}

function frameVerdict() {
    const el = $("frameVerdict");
    const frame = state.view.pre_flip_frame_check;
    if (!frame) {
        el.textContent = "Mark both base points on each photo to check the shared camera frame.";
        return;
    }
    const ok = frame.spread <= state.view.tolerance &&
        frame.shifts.every(shift => shift.every(value => Math.abs(value) <= state.view.tolerance));
    el.className = ok ? "footnote ok" : "footnote bad";
    el.textContent = ok
        ? `Machine base in place · drift ${frame.drift.join(", ")} px`
        : `Machine base moved · per-point shifts ${frame.shifts.map(s => s.join("/")).join(" · ")}`;
}

function snapshotList() {
    const host = $("snapshotList");
    host.replaceChildren();
    if (!state.trace.snapshots.length) {
        host.innerHTML = `<p class="hint">No saved inspection yet.</p>`;
        return;
    }
    for (const snapshot of state.trace.snapshots) {
        const line = document.createElement("div");
        line.className = "snapshot-line " + snapshot.disposition;
        const when = new Date(snapshot.created).toLocaleString();
        line.append(`${when} · ${snapshot.disposition} · ${snapshot.legal_poses} legal pose(s)`);
        if (snapshot.signed) {
            const badge = document.createElement("span");
            badge.className = "badge signed";
            badge.textContent = "signed";
            line.append(badge);
        }
        const open = document.createElement("button");
        open.type = "button";
        open.textContent = "Reopen";
        open.onclick = run(async () => {
            const full = await request(`/traces/${state.trace.id}/snapshots/${snapshot.id}`);
            showCertification(full);
        });
        line.append(open);
        host.append(line);
    }
}

function showCertification(snapshot) {
    const host = $("certification");
    host.replaceChildren();
    const head = document.createElement("h3");
    head.className = "sub";
    head.textContent = `Reopened inspection · ${snapshot.disposition}`;
    host.append(head);
    if (snapshot.disposition === "sealed") {
        const p = document.createElement("p");
        p.className = "hint";
        p.textContent = "Sealed handover: transport clips and original layout retained. Bottom codes cannot be confirmed from photo evidence alone.";
        host.append(p);
        return;
    }
    const cert = snapshot.certification || {};
    const verdict = document.createElement("div");
    verdict.className = cert.signed ? "cert ok" : "cert bad";
    verdict.textContent = cert.signed
        ? "SIGNED: all three bottom codes come from one single original legal tray pose and the machine base stayed in place."
        : "NOT SIGNED: " + (cert.failures || []).join(", ");
    host.append(verdict);
    const frame = cert.frame_check;
    if (frame) {
        const p = document.createElement("p");
        p.className = "hint";
        p.textContent = `Base-mark drift ${frame.drift.join(", ")} px · spread ${frame.spread} px`;
        host.append(p);
    }
    const list = document.createElement("ul");
    for (const finding of snapshot.return_record.findings) {
        const li = document.createElement("li");
        li.textContent = `${finding.tracer}: bean ${finding.bean}, kept cell ${finding.cell || "—"}, code "${finding.code || "missing"}" (expected "${finding.expected_code || "unregistered"}")`;
        list.append(li);
    }
    host.append(list);
    if (cert.matching_pose_ids?.length) {
        const p = document.createElement("p");
        p.className = "hint";
        p.textContent = "Covered by legal pose: " + cert.matching_pose_ids.join(", ");
        host.append(p);
    }
}

async function loadPhoto(key, ref) {
    if (state.photoKey === key) return;
    const photo = new Image();
    photo.src = sourceUrl(ref);
    await photo.decode();
    state.photo = photo;
    state.photoKey = key;
    $("canvas").width = ref.width;
    $("canvas").height = ref.height;
    $("sourceLink").href = sourceUrl(ref) + "?download=1";
}

function setView(mode) {
    state.viewMode = mode;
    state.photoKey = null;
    const map = {origin: "viewOrigin", received: "viewReceived", return: "viewReturn"};
    for (const [viewMode, buttonId] of Object.entries(map)) {
        $(buttonId).setAttribute("aria-pressed", String(viewMode === mode));
    }
    $("viewReturn").hidden = !(state.view?.return_record || state.returnBasePick);
}

async function render() {
    if (!state.view) return;
    $("desk").hidden = false;
    $("empty").hidden = true;
    $("traceInfo").textContent = `rev ${state.trace.revision} · tolerance ${state.view.tolerance} px`;
    $("reviewStatus").textContent = state.trace.status;
    $("reviewStatus").className = "badge " + state.trace.status;
    $("lockHint").hidden = !locked();
    $("saveTrace").disabled = locked();
    $("sealBtn").disabled = locked();
    $("openBtn").disabled = locked();
    document.querySelectorAll("input[name=pick]").forEach(input => {
        input.disabled = locked();
        if (locked()) input.checked = false;
    });

    const mode = state.viewMode;
    if (mode === "return") await loadReturnTable();
    const viewRef = mode === "origin" ? state.view.origin_sample
        : mode === "received" ? state.view.received_sample
        : state.view.return_record || state.returnBasePick?.sample;
    await loadPhoto(mode + ":" + viewRef.sample_id, viewRef);
    draw();
    $("viewerStatus").textContent = statusText();
    $("tableTitle").textContent = mode === "origin" ? "Origin photo beans"
        : mode === "received" ? "Received photo beans" : "Return photo";
    $("suggestBtn").hidden = mode !== "received" || !state.selectedTracer || locked();
    beanTable();
    tracerEditor();
    candidateEditor();
    poseList();
    frameVerdict();
    renderMarksSummary();
    snapshotList();
    $("traceList").value = state.trace.id;
}

function renderMarksSummary() {
    const fmt = marks => marks.length === 2
        ? marks.map(point => `(${point.join(", ")})`).join(" ") : "not marked";
    const center = state.view.tray_center;
    $("trayCenterLine").textContent = center
        ? `(${center.join(", ")})${state.view.tray_center_marked ? "" : " · tracer centroid fallback"}`
        : "using tracer centroid";
    $("originMarks").textContent = fmt(state.view.origin_base_marks);
    $("receivedMarks").textContent = fmt(state.view.received_base_marks);
}

async function openTrace(id) {
    const data = await request(`/traces/${id}`);
    state.trace = data.trace;
    state.view = data.view;
    state.selectedTracer = state.view.tracers[0]?.id || null;
    state.pickMode = null;
    state.returnTable = null;
    state.returnBasePick = null;
    setView("origin");
    await render();
}

async function loadTraceList() {
    const [traces, samples] = await Promise.all([
        request("/traces"),
        request("/samples"),
    ]);
    state.samples = samples;
    const select = $("traceList");
    select.replaceChildren();
    if (!traces.length) {
        $("desk").hidden = true;
        $("empty").hidden = false;
        return traces;
    }
    for (const trace of traces) {
        const option = document.createElement("option");
        option.value = trace.id;
        option.textContent = `${trace.title} · ${trace.status} · rev ${trace.revision}`;
        select.append(option);
    }
    return traces;
}

function fillSampleSelects() {
    for (const name of ["origin_sample_id", "received_sample_id"]) {
        const select = $("createForm").elements[name];
        select.replaceChildren(...state.samples.map(sample => {
            const option = document.createElement("option");
            option.value = sample.id;
            option.textContent = sample.title;
            return option;
        }));
    }
    const returnSelect = $("openForm").elements.return_sample_id;
    returnSelect.replaceChildren(...state.samples.map(sample => {
        const option = document.createElement("option");
        option.value = sample.id;
        option.textContent = sample.title;
        return option;
    }));
}

$("newTrace").onclick = () => {
    if (state.samples.length < 2) {
        notice("Import both the origin and received tray photos first.");
        return;
    }
    fillSampleSelects();
    $("createDialog").showModal();
};
$("cancelCreate").onclick = () => $("createDialog").close();
$("createForm").onsubmit = run(async event => {
    event.preventDefault();
    const form = $("createForm").elements;
    const tracers = form.tracers.value.split(",").map(s => s.trim()).filter(Boolean);
    if (new Set(tracers).size !== 3 || tracers.length !== 3) {
        notice("Enter exactly three distinct tracer ids separated by commas.");
        return;
    }
    if (form.origin_sample_id.value === form.received_sample_id.value) {
        notice("Origin and received photos must be different samples.");
        return;
    }
    const payload = {
        title: form.title.value.trim() || "Tracer review",
        origin_sample_id: form.origin_sample_id.value,
        received_sample_id: form.received_sample_id.value,
        tracers,
        tolerance: Number(form.tolerance.value),
        tracer_beans: {}, expected_codes: {}, candidates: {},
        tray_center: null,
        origin_base_marks: [], received_base_marks: [], return_record: {},
    };
    $("createDialog").close();
    await saveView(payload);
    await refreshListAndSelect();
    notice("Tracer review created. Mark the three origin beans.");
});

async function refreshListAndSelect() {
    const traces = await loadTraceList();
    $("traceList").value = state.trace.id;
    return traces;
}

$("traceList").onchange = run(event => openTrace(event.target.value));
$("viewOrigin").onclick = run(async () => { state.pickMode = null; setView("origin"); await render(); });
$("viewReceived").onclick = run(async () => { state.pickMode = null; setView("received"); await render(); });
$("viewReturn").onclick = run(async () => { setView("return"); await render(); });
$("canvas").onclick = run(handleCanvasClick);
$("pickTrayCenter").onchange = () => { state.pickMode = "tray_center"; setView("origin"); render(); };
$("pickOriginBase").onchange = () => { state.pickMode = "origin_base"; setView("origin"); render(); };
$("pickReceivedBase").onchange = () => { state.pickMode = "received_base"; setView("received"); render(); };

$("saveTrace").onclick = run(async () => {
    await persist();
    notice("Review saved.");
});

$("sealBtn").onclick = run(async () => {
    const data = await request(`/traces/${state.trace.id}/snapshots`, "POST", {
        revision: state.trace.revision, disposition: "sealed",
    });
    state.trace = data.trace;
    await openTrace(state.trace.id);
    showCertification(data.snapshot);
    notice("Sealed inspection saved: clips and original layout retained; bottom codes unconfirmed.");
});

function buildFindingFields() {
    const host = $("findingFields");
    host.replaceChildren();
    for (const tracer of state.view.tracers) {
        const fieldset = document.createElement("fieldset");
        fieldset.className = "finding";
        const legend = document.createElement("strong");
        legend.textContent = tracer.id;
        fieldset.append(legend);
        const candidates = state.view.candidates[tracer.id] || [];
        const beanSelect = document.createElement("select");
        beanSelect.name = `bean_${tracer.id}`;
        beanSelect.append(...candidates.map(entry => {
            const option = document.createElement("option");
            option.value = entry.bean;
            option.textContent = `${entry.bean} (center ${entry.center.join(", ")})`;
            return option;
        }));
        fieldset.append(label("Found bean (a saved candidate)", beanSelect));
        const cell = document.createElement("input");
        cell.name = `cell_${tracer.id}`;
        cell.placeholder = "Kept cell number before flipping";
        cell.maxLength = 40;
        fieldset.append(label("Kept cell", cell));
        const code = document.createElement("input");
        code.name = `code_${tracer.id}`;
        code.placeholder = tracer.expected_code ? `Expected ${tracer.expected_code}` : "Bottom code read";
        code.maxLength = 40;
        fieldset.append(label("Bottom code found", code));
        host.append(fieldset);
    }
}

function label(text, control) {
    const wrap = document.createElement("label");
    wrap.append(text, control);
    return wrap;
}

$("openBtn").onclick = () => {
    if (locked()) return;
    if (state.samples.length < 3) {
        notice("Import the same-station return photo before opening the clips.");
        return;
    }
    const missing = state.view.tracers.filter(
        tracer => !(state.view.candidates[tracer.id] || []).length);
    if (missing.length) {
        notice(`Mark at least one received candidate for: ${missing.map(t => t.id).join(", ")}.`);
        return;
    }
    fillSampleSelects();
    buildFindingFields();
    const form = $("openForm").elements;
    form.return_sample_id.value = state.view.return_record?.sample_id || "";
    const marks = state.view.return_record?.base_marks || [[], []];
    form.rm0x.value = marks[0]?.[0] ?? "";
    form.rm0y.value = marks[0]?.[1] ?? "";
    form.rm1x.value = marks[1]?.[0] ?? "";
    form.rm1y.value = marks[1]?.[1] ?? "";
    state.returnBasePick = null;
    $("openDialog").showModal();
};
$("cancelOpen").onclick = () => { state.returnBasePick = null; $("openDialog").close(); };
$("pickReturnBase").onclick = () => {
    const form = $("openForm").elements;
    const sample = state.samples.find(s => s.id === form.return_sample_id.value);
    if (!sample) {
        notice("Choose the return photo first.");
        return;
    }
    state.returnBasePick = {sample, points: []};
    state.pickMode = "return_base";
    $("openDialog").close();
    setView("return");
    render();
};
$("openForm").onsubmit = run(async event => {
    event.preventDefault();
    const form = $("openForm").elements;
    const baseMarks = [
        [Number(form.rm0x.value), Number(form.rm0y.value)],
        [Number(form.rm1x.value), Number(form.rm1y.value)],
    ];
    if (baseMarks.some(mark => mark.some(Number.isNaN))) {
        notice("Both return base marks need numeric coordinates.");
        return;
    }
    const findings = state.view.tracers.map(tracer => {
        const origin = state.view.tracers.find(t => t.id === tracer.id);
        return {
            tracer: tracer.id,
            bean: form[`bean_${tracer.id}`].value,
            cell: form[`cell_${tracer.id}`].value.trim(),
            code: form[`code_${tracer.id}`].value.trim(),
            origin_point: origin.center,
        };
    });
    if (findings.some(finding => !finding.bean)) {
        notice("Each tracer needs a found bean chosen from its saved candidates.");
        return;
    }
    if (findings.some(finding => !finding.code)) {
        notice("All three bottom codes are required before the opened inspection can sign.");
        return;
    }
    if (new Set(findings.map(finding => finding.bean)).size !== findings.length) {
        notice("One bean cannot be the finding for two tracers.");
        return;
    }
    const payload = tracePayload();
    payload.return_record = {
        sample_id: form.return_sample_id.value,
        base_marks: baseMarks,
        findings,
    };
    await saveView(payload);
    const saved = await request(`/traces/${state.trace.id}/snapshots`, "POST", {
        revision: state.trace.revision, disposition: "opened",
    });
    $("openDialog").close();
    state.trace = saved.trace;
    state.view = saved.snapshot;
    await openTrace(state.trace.id);
    showCertification(saved.snapshot);
    notice(saved.snapshot.certification.signed
        ? "Opened inspection saved and signed."
        : "Opened inspection saved; signing failed: " + saved.snapshot.certification.failures.join(", "));
});

$("suggestBtn").onclick = run(async () => {
    const tracer = state.view.tracers.find(t => t.id === state.selectedTracer);
    if (!tracer?.rgb) {
        notice("Mark this tracer on the origin photo first.");
        return;
    }
    const data = await request("/traces/suggest", "POST", {
        sample_id: state.view.received_sample.sample_id,
        rgb: tracer.rgb,
    });
    const existing = new Set((state.view.candidates[state.selectedTracer] || []).map(c => c.bean));
    for (const suggestion of data.suggestions) {
        if (!existing.has(suggestion.bean)) {
            (state.view.candidates[state.selectedTracer] ||= []).push(suggestion);
            existing.add(suggestion.bean);
        }
    }
    await persist();
    notice("Same-color candidates added; confirm them against the photo.");
});

run(async () => {
    const traces = await loadTraceList();
    if (traces.length) await openTrace(traces[0].id);
})();
