const $ = id => document.getElementById(id);
const fields = ["threshold", "minimum_area", "target_low", "target_high"];
const overlayColors = {dark: "#859dff", target: "#8de4ae", light: "#ffb358"};
const state = {sample: null, result: null, report: null, photo: null, selected: null,
    probe: null, picking: false, corner: null, showMarks: true};
let busy = false;

async function request(path, method = "GET", body) {
    const options = {method};
    if (body instanceof FormData) options.body = body;
    else if (body !== undefined) {
        options.headers = {"Content-Type": "application/json"};
        options.body = JSON.stringify(body);
    }
    const response = await fetch("/roast" + path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || response.statusText);
    return data;
}

function samplePath(suffix = "") {
    return "/samples/" + state.sample.id + suffix;
}

function notice(message = "") {
    $("notice").textContent = message;
    $("notice").hidden = !message;
}

function run(action) {
    return async event => {
        event?.preventDefault();
        if (busy) return;
        busy = true;
        notice();
        try {
            await action(event);
        } catch (error) {
            notice(error.message);
        } finally {
            busy = false;
        }
    };
}

function inputs() {
    const base = state.result.settings;
    const values = Object.fromEntries(fields.map(key => [key, $("settings").elements[key].valueAsNumber]));
    return {...base, ...values, exclude: values.threshold === base.threshold ? base.exclude : []};
}

function displaySettings(settings) {
    for (const key of fields) $("settings").elements[key].value = settings[key];
    const [left, top, right, bottom] = settings.box;
    $("cropReadout").textContent = "Crop " + (right - left) + " × " + (bottom - top) + " px from " + left + ", " + top;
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

function draw() {
    const canvas = $("canvas");
    const ctx = canvas.getContext("2d");
    ctx.drawImage(state.photo, 0, 0);
    if (state.showMarks) {
        const [left, top, right, bottom] = state.result.settings.box;
        ctx.strokeStyle = "#fffbe7";
        ctx.lineWidth = 2;
        ctx.setLineDash([7, 5]);
        ctx.strokeRect(left + 1, top + 1, Math.max(0, right - left - 2), Math.max(0, bottom - top - 2));
        ctx.setLineDash([]);
        for (const row of state.result.rows) {
            if (row.excluded && !$("showExcluded").checked) continue;
            const active = row.id === state.selected;
            ctx.strokeStyle = active ? "#fffdf8" : row.excluded ? "#ff8281" : overlayColors[row.band];
            ctx.lineWidth = active ? 4 : 2;
            ctx.beginPath();
            row.outline.forEach(([x, y], index) => index ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
            ctx.closePath();
            ctx.stroke();
            const [x, y] = row.center;
            ctx.font = "600 15px sans-serif";
            ctx.fillStyle = "#39241c";
            ctx.fillRect(x - 4, y - 14, ctx.measureText(row.id).width + 9, 20);
            ctx.fillStyle = ctx.strokeStyle;
            ctx.fillText(row.id, x, y + 1);
        }
    }
    const marker = state.corner || state.probe?.point;
    if (marker) {
        const [x, y] = marker;
        ctx.strokeStyle = "#fff";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x - 8, y);
        ctx.lineTo(x + 8, y);
        ctx.moveTo(x, y - 8);
        ctx.lineTo(x, y + 8);
        ctx.stroke();
    }
}

function tooltip() {
    if (state.picking) return state.corner ? "Choose the opposite corner." : "Choose the first corner of the crop.";
    if (!state.probe) return "Click the tray to inspect a source pixel.";
    const p = state.probe;
    return "(" + p.point.join(", ") + ") · Source RGB " + p.rgb.join(" / ") +
        " · Lightness " + p.lightness + (p.bean ? " · Bean " + p.bean : " · No measured bean");
}

function cell(row, value) {
    const td = row.insertCell();
    td.textContent = value;
    return td;
}

function rowButton(label, action) {
    const button = document.createElement("button");
    button.textContent = label;
    if (action) button.addEventListener("click", run(action));
    return button;
}

function beanTable() {
    const list = $("rows");
    list.replaceChildren();
    const rows = state.result.rows.filter(row => !row.excluded || $("showExcluded").checked);
    if (!rows.length) {
        const empty = cell(list.insertRow(), "No measured beans in the current crop.");
        empty.colSpan = 6;
        return;
    }
    for (const bean of rows) {
        const row = list.insertRow();
        row.dataset.bean = bean.id;
        if (bean.id === state.selected) row.classList.add("active");
        if (bean.excluded) row.classList.add("ignored");
        const label = bean.id + (bean.touches_crop ? " · crop edge" : "");
        cell(row, "").appendChild(rowButton(label, () => selectPoint(bean.seed)));
        cell(row, bean.area);
        const color = cell(row, bean.rgb.join(" / "));
        const swatch = document.createElement("span");
        swatch.className = "swatch";
        swatch.style.background = "rgb(" + bean.rgb.join(", ") + ")";
        color.prepend(swatch);
        cell(row, bean.lightness);
        cell(row, bean.band);
        const use = cell(row, "");
        if (state.report) use.textContent = bean.excluded ? "Excluded" : "Included";
        else {
            const b = rowButton(bean.excluded ? "Include" : "Exclude", () => toggleBean(bean.id));
            b.setAttribute("aria-label", (bean.excluded ? "Include " : "Exclude ") + bean.id);
            use.append(b);
        }
    }
}

function renderSummary(summary) {
    $("sampleCount").textContent = summary.count + " included";
    for (const key of ["mean", "median", "spread"]) $(key).textContent = summary[key]?.toFixed(2) ?? "—";
    for (const name of ["dark", "target", "light"]) {
        $(name).textContent = summary.bands[name] + " " + name;
    }
    $("excluded").textContent = summary.excluded + " excluded · " + summary.area.toLocaleString() + " measured px²";
    const max = Math.max(1, ...summary.histogram.map(item => item.count));
    const bars = summary.histogram.map(item => {
        const bar = document.createElement("span");
        bar.style.height = (item.count * 100 / max) + "%";
        bar.title = item.edge + "–" + (item.edge + 15) + ": " + item.count;
        return bar;
    });
    $("histogram").replaceChildren(...bars);
}

function firstOption(title, id = "") {
    const option = document.createElement("option");
    option.value = id;
    option.textContent = title;
    return option;
}

function render() {
    draw();
    $("viewerStatus").textContent = tooltip();
    beanTable();
    renderSummary(state.result.summary);
    displaySettings(state.result.settings);
    const archived = !!state.report;
    $("inputs").disabled = archived;
    $("crop").disabled = archived;
    $("saveReport").hidden = archived;
    $("live").hidden = !archived;
    $("downloads").hidden = !archived;
    $("reportList").replaceChildren(firstOption("Live tray"), ...state.sample.reports.map(item =>
        firstOption(new Date(item.created).toLocaleString() + " · " + item.count + " beans", item.id)));
    $("reportList").value = state.report?.id || "";
    const route = "/roast" + samplePath();
    $("sourceLink").href = route + "/source.png?download=1" + (archived ? "&report=" + state.report.id : "");
    if (archived) {
        const base = route + "/reports/" + state.report.id;
        $("reportCsv").href = base + "/beans.csv";
        $("reportImage").href = base + "/overlay.png";
    }
}

async function selectPoint(point) {
    state.probe = await request(samplePath("/point"), "POST", {
        point, report: state.report?.id, settings: state.result.settings,
    });
    state.selected = state.probe.bean;
    $("viewerStatus").textContent = tooltip();
    draw();
    beanTable();
}

function clearSelection() {
    state.probe = null;
    state.selected = null;
    state.picking = false;
    state.corner = null;
    $("crop").textContent = "Set crop";
}

async function refresh(settings) {
    state.result = await request(samplePath("/inspect"), "POST", {settings});
    render();
}

function toggleBean(id) {
    const settings = state.result.settings;
    const exclude = new Set(settings.exclude);
    if (exclude.has(id)) exclude.delete(id);
    else exclude.add(id);
    return refresh({...settings, exclude: [...exclude]});
}

async function openSample(id, samples) {
    const available = samples || await request("/samples");
    const sample = available.find(entry => entry.id === id) || available[0];
    if (!sample) return;
    const route = "/samples/" + sample.id;
    const photo = new Image();
    photo.src = "/roast" + route + "/source.png";
    const [result] = await Promise.all([request(route + "/inspect", "POST", {}), photo.decode()]);
    state.sample = sample;
    state.result = result;
    state.report = null;
    state.photo = photo;
    clearSelection();
    $("canvas").width = sample.width;
    $("canvas").height = sample.height;
    $("sampleList").replaceChildren(...available.map(entry => firstOption(entry.title, entry.id)));
    $("sampleList").value = sample.id;
    const provenance = sample.synthetic ? "Synthetic · " : sample.source.prepared ? "Prepared · " : "";
    $("photoInfo").textContent = provenance + sample.width + " × " + sample.height + " px";
    $("desk").hidden = false;
    $("empty").hidden = true;
    localStorage.setItem("roastdesk-sample", sample.id);
    render();
    await loadBlindOrders();
}

async function openReport(id) {
    if (!id) {
        await openSample(state.sample.id);
        return;
    }
    state.report = await request(samplePath("/reports/" + id));
    state.result = state.report;
    clearSelection();
    render();
    await loadBlindOrders();
}

$("demo").onclick = run(async () => {
    const sample = await request("/demo", "POST", {});
    await openSample(sample.id);
});
$("add").onclick = () => $("importDialog").showModal();
$("cancelImport").onclick = () => $("importDialog").close();
$("importForm").onsubmit = run(async () => {
    const sample = await request("/samples", "POST", new FormData($("importForm")));
    $("importDialog").close();
    $("importForm").reset();
    await openSample(sample.id);
});
$("sampleList").onchange = run(event => openSample(event.target.value));
$("reportList").onchange = run(event => openReport(event.target.value));
$("live").onclick = run(() => openReport(""));
$("original").onclick = () => {
    state.showMarks = !state.showMarks;
    $("original").textContent = state.showMarks ? "Hide marks" : "Show marks";
    $("original").setAttribute("aria-pressed", String(!state.showMarks));
    draw();
};
$("crop").onclick = () => {
    state.picking = !state.picking;
    state.corner = null;
    $("crop").textContent = state.picking ? "Cancel crop" : "Set crop";
    $("viewerStatus").textContent = tooltip();
    draw();
};
$("showExcluded").onchange = () => {
    draw();
    beanTable();
};
$("canvas").onclick = run(async event => {
    const point = renderedPosition(event);
    if (!point) return;
    if (!state.picking) {
        await selectPoint(point);
    } else if (!state.corner) {
        state.corner = point;
        $("viewerStatus").textContent = tooltip();
        draw();
    } else {
        const [x, y] = state.corner;
        const [u, v] = point;
        const box = [Math.min(x, u), Math.min(y, v), Math.max(x, u) + 1, Math.max(y, v) + 1];
        await refresh({...state.result.settings, box, exclude: []});
        clearSelection();
        render();
    }
});
$("settings").onsubmit = run(async () => {
    if (!$("settings").reportValidity()) return;
    const settings = inputs();
    clearSelection();
    await refresh(settings);
});
$("saveSetup").onclick = run(async () => {
    if (!$("settings").reportValidity()) return;
    const settings = inputs();
    state.sample = await request(samplePath("/settings"), "PUT", {settings, revision: state.sample.revision});
    clearSelection();
    await refresh(state.sample.settings);
    notice("Sampling setup saved.");
});
$("saveReport").onclick = run(async () => {
    const saved = await request(samplePath("/reports"), "POST", {
        settings: state.result.settings, revision: state.sample.revision,
    });
    state.sample = saved.sample;
    state.result = state.report = saved.report;
    clearSelection();
    render();
    notice("Inspection saved.");
    await loadBlindOrders();
});

/* ---------- Blind cut orders ---------- */
const blindState = {orders: [], current: null};

function blindPath(suffix = "") {
    return "/blind-orders/" + blindState.current.id + suffix;
}

function blindOption(title, id = "") {
    const option = document.createElement("option");
    option.value = id;
    option.textContent = title;
    return option;
}

function pct(value) {
    return value === 0 ? "0" : (value * 100) + "%";
}

function surfaceLabel(group) {
    return group === "light" ? "偏浅" : "不偏浅";
}

function renderBlindList() {
    const select = $("blindList");
    select.replaceChildren(blindOption("选择已开盲切单…", ""), ...blindState.orders.map(order =>
        blindOption(new Date(order.created).toLocaleString() + " · " +
            (order.status === "complete" ? "两切面已齐" : "待验"), order.id)));
    select.value = blindState.current?.id || "";
}

function blindRow(tag, text) {
    const div = document.createElement("div");
    div.className = "blind-row";
    const key = document.createElement("span");
    key.className = "blind-key";
    key.textContent = tag;
    const val = document.createElement("strong");
    val.textContent = text;
    div.append(key, val);
    return div;
}

function renderSealedMeta(panel, order) {
    panel.append(blindRow("状态", order.status === "complete" ? "两切面已齐" :
        (order.revealed ? "已拆封，待切面结果" : "已封存，未拆封")));
    panel.append(blindRow("抽法", "分层抽：偏浅、不偏浅各 2 颗，每层 CSPRNG 等概率独立抽 1 颗"));
    panel.append(blindRow("封存号 SHA-256", order.seal));
    const ruleList = document.createElement("ul");
    ruleList.className = "blind-rules";
    for (const rule of order.rules) {
        const li = document.createElement("li");
        li.textContent = rule;
        ruleList.append(li);
    }
    panel.append(ruleList);

    const bagHead = document.createElement("h3");
    bagHead.textContent = "留样柜（原表从上到下）与六种两颗组合机会";
    panel.append(bagHead);
    for (const bag of order.bags) {
        const line = document.createElement("p");
        line.className = "blind-bag";
        line.textContent = `第 ${bag.bag} 袋：${bag.beans.join("、")}（${bag.groups.map(surfaceLabel).join(" + ")}）`;
        panel.append(line);
    }
    const table = document.createElement("table");
    table.className = "blind-table";
    const thead = table.createTHead().insertRow();
    ["两颗组合", "表面", "抽中机会"].forEach(text => {
        const th = document.createElement("th");
        th.scope = "col";
        th.textContent = text;
        thead.append(th);
    });
    const tbody = table.createTBody();
    const beanGroup = Object.fromEntries(order.beans.map(bean => [bean.bean_id, bean.surface]));
    for (const [pair, probability] of Object.entries(order.pair_probabilities)) {
        const ids = pair.split("|");
        const row = tbody.insertRow();
        if (probability === 0) row.classList.add("zero-chance");
        row.insertCell().textContent = ids.join(" + ");
        row.insertCell().textContent = ids.map(id => surfaceLabel(beanGroup[id])).join(" / ");
        row.insertCell().textContent = pct(probability);
    }
    panel.append(table);

    const estim = document.createElement("p");
    estim.className = "blind-estimability";
    if (order.estimable_double_burnt) {
        estim.textContent = "两袋都是一浅一不浅：每袋两颗同时被抽中的联合概率为 1/4，双焦袋数可作无偏估计。";
    } else {
        estim.textContent = `第 ${order.blocked_bags.join("、")} 袋两颗同表面，这套抽法下永远不会成对被抽中（联合概率 0），双焦袋数无法对所有真实情况作无偏估计；本单保证每单一浅一不浅的现场对照与焦芯比例无偏。`;
    }
    panel.append(estim);
}

function renderBlind() {
    const panel = $("blindPanel");
    panel.replaceChildren();
    const order = blindState.current;
    if (!order) return;
    renderBlindList();
    renderSealedMeta(panel, order);

    if (!order.revealed) {
        const box = document.createElement("div");
        box.className = "blind-sealed";
        const note = document.createElement("p");
        note.textContent = "抽中的原位编号已封存在上号内，刷新页面不会换签。现场切豆前再拆封。";
        const button = document.createElement("button");
        button.className = "primary";
        button.textContent = "拆封，显示抽中的两颗原位编号";
        button.onclick = run(async () => {
            blindState.current = await request(blindPath("/reveal"), "POST", {});
            renderBlind();
        });
        box.append(note, button);
        panel.append(box);
        return;
    }

    const drawn = order.envelope.drawn_bean_ids;
    const head = document.createElement("h3");
    head.textContent = "抽中的两颗（封存内签，拆封后可见）";
    panel.append(head);
    const drawnLine = document.createElement("p");
    drawnLine.className = "blind-drawn";
    drawnLine.textContent = drawn.join(" 、 ");
    panel.append(drawnLine);

    const facts = document.createElement("h3");
    facts.textContent = "切面实测（表面颜色不得代填）";
    panel.append(facts);
    const recorded = Object.fromEntries(order.observations.map(item => [item.bean_id, item.burnt_core]));
    for (const beanId of drawn) {
        const row = document.createElement("div");
        row.className = "blind-cut-row";
        const label = document.createElement("span");
        label.textContent = beanId + " 焦芯";
        const yes = document.createElement("button");
        yes.textContent = "有焦芯";
        const no = document.createElement("button");
        no.textContent = "无焦芯";
        if (beanId in recorded) {
            yes.disabled = no.disabled = true;
            (recorded[beanId] ? yes : no).classList.add("picked");
        } else {
            yes.onclick = run(async () => {
                blindState.current = await request(blindPath("/observations"), "POST",
                    {bean_id: beanId, burnt_core: true});
                renderBlind();
            });
            no.onclick = run(async () => {
                blindState.current = await request(blindPath("/observations"), "POST",
                    {bean_id: beanId, burnt_core: false});
                renderBlind();
            });
        }
        row.append(label, yes, no);
        panel.append(row);
    }

    const factsOnly = document.createElement("div");
    factsOnly.className = "blind-facts";
    const factsTitle = document.createElement("h3");
    factsTitle.textContent = "实际切到的事实";
    factsOnly.append(factsTitle);
    if (!order.observations.length) {
        const p = document.createElement("p");
        p.textContent = "暂无切面结果。";
        factsOnly.append(p);
    }
    for (const item of order.observations) {
        const p = document.createElement("p");
        p.textContent = `${item.bean_id}：${item.burnt_core ? "有焦芯" : "无焦芯"}`;
        factsOnly.append(p);
    }
    panel.append(factsOnly);

    const estimateBox = document.createElement("div");
    estimateBox.className = "blind-estimates";
    const estTitle = document.createElement("h3");
    estTitle.textContent = "估计（与实测分开；两个切面未收齐前留待验）";
    estimateBox.append(estTitle);
    if (order.status !== "complete" || !order.estimates) {
        const p = document.createElement("p");
        p.textContent = "待验：收齐两个切面结果后本单重开即出估计，抽法与封存号不变。";
        estimateBox.append(p);
    } else {
        const p = order.estimates.burnt_core_proportion;
        estimateBox.append(blindRow("四颗焦芯比例估计", `${p.value}（见到 ${p.burnt_cores_seen}/${p.cut} 颗焦芯）`));
        const note = document.createElement("p");
        note.className = "blind-note";
        note.textContent = "该估计为两颗切面的样本均值；按签下抽法重复，其平均还原四颗真实焦芯比例。";
        estimateBox.append(note);
        const d = order.estimates.double_burnt_bags;
        if (d.estimable === false) {
            estimateBox.append(blindRow("双焦袋数", "无法估计"));
            const why = document.createElement("p");
            why.className = "blind-note";
            why.textContent = `第 ${d.blocked_bags.join("、")} 袋在这套抽法下没有机会成对被验（联合概率 0）。`;
            estimateBox.append(why);
        } else {
            estimateBox.append(blindRow("双焦袋数估计", String(d.value)));
            const why = document.createElement("p");
            why.className = "blind-note";
            why.textContent = d.note;
            estimateBox.append(why);
        }
    }
    panel.append(estimateBox);
}

async function loadBlindOrders() {
    if (!state.report) {
        $("blindSection").hidden = true;
        blindState.orders = [];
        blindState.current = null;
        return;
    }
    $("blindSection").hidden = false;
    blindState.orders = await request(samplePath("/reports/" + state.report.id + "/blind-orders"));
    const kept = localStorage.getItem("roastdesk-blind-" + state.report.id);
    blindState.current = blindState.orders.find(order => order.id === kept) || blindState.orders[0] || null;
    if (blindState.current) {
        blindState.current = await request("/blind-orders/" + blindState.current.id);
    }
    renderBlind();
}

$("createBlind").onclick = run(async () => {
    const order = await request(samplePath("/reports/" + state.report.id + "/blind-orders"), "POST", {});
    localStorage.setItem("roastdesk-blind-" + state.report.id, order.id);
    await loadBlindOrders();
    notice("盲切单已封存：抽法、六组合机会与抽中编号已封，刷新不换签。");
});
$("blindList").onchange = run(async event => {
    if (!event.target.value) {
        blindState.current = null;
        renderBlind();
        return;
    }
    localStorage.setItem("roastdesk-blind-" + state.report.id, event.target.value);
    blindState.current = await request("/blind-orders/" + event.target.value);
    renderBlind();
});

run(() => openSample(localStorage.getItem("roastdesk-sample")))();
