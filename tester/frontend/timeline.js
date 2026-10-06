/* Run-scoped activity and screenshots. Existing /api/tests polling supplies updates. */
const TestTimeline = (() => {
    const panel = document.getElementById("timeline-panel");
    const list = document.getElementById("timeline-list");
    const preview = document.getElementById("timeline-preview");
    const followButton = document.getElementById("timeline-follow");
    let run = null;
    let selectedId = null;
    let following = true;
    let previewKey = "";
    const rows = new Map();
    const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
    const duration = seconds => {
        const value = Math.max(0, Math.floor(seconds || 0));
        return `${Math.floor(value / 60)}:${String(value % 60).padStart(2, "0")}`;
    };
    const outcomeLabels = {bug: "Bug found", improvement: "Improvement suggested", no_issue: "No issue observed", inconclusive: "Inconclusive", not_tested: "Not tested"};

    function stepStatus(step) {
        return step.status === "running" && !["running", "queued"].includes(run.status) ? "failed" : step.status;
    }

    function stepTitle(step) {
        return step.action ? describeAction(step.action) : step.title;
    }

    function updateClock() {
        if (!run) return;
        const end = run.finished_at || (["running", "queued"].includes(run.status) ? Date.now() / 1000 : run.started_at);
        document.getElementById("timeline-elapsed").textContent = run.started_at
            ? `${duration(end - run.started_at)} elapsed` : "Waiting to start";
    }

    function showSelection() {
        const steps = run?.timeline || [];
        if (following && steps.length) selectedId = steps[steps.length - 1].id;
        followButton.textContent = following ? "Following latest" : "Follow latest";
        followButton.setAttribute("aria-pressed", String(following));
        for (const [id, row] of rows) {
            row.button.setAttribute("aria-pressed", String(id === selectedId));
        }
        const step = steps.find(item => item.id === selectedId);
        if (!step) return;
        const status = stepStatus(step);
        const key = JSON.stringify([step, status]);
        if (key === previewKey) return;
        previewKey = key;
        // Evidence must stay on this run's authenticated artifact endpoint.
        const image = typeof step.screenshot_url === "string" && new RegExp(`^/artifacts/${run.run_id}/step_[0-9]+\\.png$`).test(step.screenshot_url)
            ? step.screenshot_url : null;
        preview.innerHTML = `
            <p class="progress-eyebrow">STEP ${esc(step.id)} · ${esc(formatRisk(step.risk_area))}</p>
            <h3>${esc(stepTitle(step))}</h3>
            <p class="timeline-purpose">${esc(step.purpose)}</p>
            ${step.detail ? `<p class="timeline-detail">${esc(step.detail)}</p>` : ""}
            ${step.error ? `<p class="timeline-error">${esc(step.error)}</p>` : ""}
            <p class="timeline-meta">${esc(outcomeLabels[step.outcome] || (status === "completed" ? "Step completed" : status === "failed" ? "Step interrupted" : "In progress"))}${step.duration_seconds != null ? ` · ${duration(step.duration_seconds)}` : ""}</p>
            ${step.url ? `<p class="timeline-url">${esc(step.url)}</p>` : ""}
            ${image ? `<a href="${esc(image)}" target="_blank" rel="noopener" class="timeline-image-link"><img src="${esc(image)}" alt="Page captured after step ${esc(step.id)}. Open full screenshot."></a>` : '<p class="timeline-placeholder">No screenshot for this step yet.</p>'}`;
        const img = preview.querySelector("img");
        if (img) img.addEventListener("error", () => {
            img.parentElement.replaceWith(Object.assign(document.createElement("p"), {className: "timeline-placeholder", textContent: "Screenshot is unavailable. The recorded step details are still shown."}));
        }, {once: true});
    }

    function render(nextRun) {
        if (run && run.run_id !== nextRun.run_id) reset();
        run = nextRun;
        panel.classList.remove("hidden");
        const steps = run.timeline || [];
        const last = steps[steps.length - 1];
        const statusText = ["completed", "failed"].includes(run.status)
            ? (run.status === "completed" ? "Run complete. Select a step to review its evidence." : "Run stopped. Recorded steps remain available for review.")
            : (last ? `${formatRisk(last.risk_area)} · ${stepTitle(last)}` : (run.message || "Waiting for the browser..."));
        const status = document.getElementById("timeline-status");
        if (status.textContent !== statusText) status.textContent = statusText;
        for (const step of steps) {
            let row = rows.get(step.id);
            if (!row) {
                const li = document.createElement("li");
                const button = document.createElement("button");
                button.type = "button";
                button.className = "timeline-step";
                button.addEventListener("click", () => { selectedId = step.id; following = false; showSelection(); });
                li.append(button);
                list.append(li);
                row = {button, key: ""};
                rows.set(step.id, row);
            }
            const state = stepStatus(step);
            const key = JSON.stringify([step, state]);
            if (key !== row.key) {
                row.key = key;
                row.button.dataset.status = state;
                row.button.innerHTML = `<span class="timeline-marker" aria-hidden="true">${state === "running" ? "…" : state === "failed" ? "!" : "✓"}</span><span class="timeline-step-copy"><strong>${esc(stepTitle(step))}</strong><span>${esc(formatRisk(step.risk_area))} · ${esc(outcomeLabels[step.outcome] || (state === "running" ? "In progress" : state === "failed" ? "Interrupted" : "Executed"))}</span></span><span class="timeline-step-time">${step.duration_seconds != null ? duration(step.duration_seconds) : ""}</span>`;
            }
        }
        if (!steps.length) {
            preview.textContent = !run.timeline ? "This older run has no step-by-step activity. Start a new test to capture it."
                : run.status === "failed" ? "The run stopped before any steps were recorded." : "Waiting for the first step...";
        }
        showSelection();
        if (following) list.scrollTop = list.scrollHeight;
        updateClock();
    }

    function reset() {
        run = null; selectedId = null; following = true; previewKey = "";
        rows.clear(); list.replaceChildren();
        panel.classList.add("hidden");
        preview.textContent = "Steps and screenshots will appear as the test runs.";
    }

    followButton.addEventListener("click", () => {
        following = true; showSelection(); list.scrollTop = list.scrollHeight;
    });
    setInterval(updateClock, 1000);
    return {render, reset};
})();
