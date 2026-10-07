let currentFindings = [];
let activeFindingFilter = "all";
let deploymentConfig = null;

document
    .getElementById(
        "finding-filters"
    )
    .addEventListener(
        "click",
        event => {

            const button =
                event.target.closest(
                    ".filter-button"
                );

            if (!button) {
                return;
            }

            activeFindingFilter =
                button.dataset.filter;

            setActiveFilterButton(
                activeFindingFilter
            );

            renderFindings();
        }
    );

const progressPanel =
    document.getElementById(
        "progress-panel"
    );

const progressCount =
    document.getElementById(
        "progress-count"
    );

const progressBar =
    document.getElementById(
        "progress-bar"
    );

const progressList =
    document.getElementById(
        "progress-list"
    );

const progressTitle =
    document.getElementById(
        "progress-title"
    );

const runButton =
    document.getElementById("run-button");

const urlInput =
    document.getElementById("target-url");

const quickMode =
    document.getElementById("quick-mode");

const statusEl =
    document.getElementById("status");

const resultsEl =
    document.getElementById("results");

const findingsEl =
    document.getElementById("findings");

const coverageList =
    document.getElementById("coverage-list");


runButton.addEventListener(
    "click",
    runTest
);


async function runTest(targetOverride) {

    const rulesText = document.getElementById("business-rules").value;
    if (Array.from(rulesText).length > 6000 || parseBusinessRules(rulesText).length > 20) {
        setStatus("Enter at most 20 business rules and 6,000 characters.", true);
        return;
    }

    const url = typeof targetOverride === "string" ? targetOverride : urlInput.value.trim();

    if (!url) {

        setStatus(
            "Please enter an application URL.",
            true
        );

        return;
    }

    if (deploymentConfig?.public_trial && url !== "demo" && !document.getElementById("authorized-target").checked) {
        setStatus("Confirm that you own this application or have permission to test it.", true);
        return;
    }
    if (deploymentConfig?.cloud && url !== "demo") {
        try {
            const host = new URL(url).hostname.toLowerCase();
            if (host === "localhost" || host.endsWith(".localhost") || host === "[::1]" || host.startsWith("127.")) {
                if (deploymentConfig.public_trial) await startLocalTest(url);
                else setStatus("This deployment does not enable local connections. Use the public trial or run the tester locally.", true);
                return;
            }
        } catch {
            setStatus("Enter a complete URL starting with http:// or https://.", true);
            return;
        }
    }

    runButton.disabled = true;
    demoButton.disabled = true;

    resultsEl.classList.add(
        "hidden"
    );

    progressPanel.classList.remove(
        "hidden"
    );

    resetProgress();

    setStatus(
        "Starting AI tester..."
    );


    const payload = {
        url: url,
        business_rules: rulesText,
    };


    if (quickMode.checked) {

        payload.risk_areas = [
            "navigation"
        ];

        payload.max_scenarios = 1;
    }


    try {

        const startResponse =
            await fetch(
                "/api/tests/start",
                {
                    method: "POST",

                    headers: {
                        "Content-Type":
                            "application/json"
                    },

                    body:
                        JSON.stringify(
                            payload
                        )
                }
            );


        const startData =
            await startResponse.json();


        if (!startResponse.ok) {
            if (startResponse.status === 401) showLogin();
            throw new Error(
                startData.detail
                || "Unable to start test."
            );
        }


        sessionStorage.setItem("testerLastRun", startData.run_id);
        const result = await pollTestRun(startData.run_id);


        renderResults(
            result
        );


        setStatus(
            "Testing complete."
        );


    } catch (error) {

        setStatus(
            error.message,
            true
        );


    } finally {

        runButton.disabled = false;
        demoButton.disabled = false;
        await refreshDeployment();
    }
}


function renderResults(data) {

    document.getElementById(
        "scenario-count"
    ).textContent =
        data.summary.scenarios_executed;

    document.getElementById(
        "coverage-count"
    ).textContent =
        `${data.summary.risk_areas_covered} / ${
        data.summary.risks_assessed ?? data.summary.scenarios_executed
    }`;

    document.getElementById(
        "bug-count"
    ).textContent =
        data.summary.bugs;

    document.getElementById(
        "improvement-count"
    ).textContent =
        data.summary.improvements;


    coverageList.innerHTML = "";

    for (const risk of data.coverage) {

        const chip =
            document.createElement("span");

        chip.className =
            "coverage-chip";

        chip.textContent =
            formatRisk(risk);

        coverageList.appendChild(
            chip
        );
    }


    const outcomes = document.getElementById("assessment-outcomes");
    renderRuleCoverage(data.rule_coverage || []);
    outcomes.innerHTML = "";
    for (const outcome of data.outcomes || []) {
        const item = document.createElement("li");
        const label = outcome.status === "completed"
            ? (outcome.hypothesis_result === "confirmed_issue" ? "Issue found" : "No issue observed")
            : (outcome.status === "not_tested" ? "Not tested" : "Inconclusive");
        item.textContent = `${formatRisk(outcome.risk_area)} — ${label}: ${outcome.reason || ""}`;
        for (const check of outcome.navigation_checks || []) {
            item.textContent += `\nNavigation verification: ${check.status}`;
            for (const attempt of check.attempts || []) {
                item.textContent += `\nAttempt ${attempt.number}: ${attempt.outcome} (${attempt.elapsed_ms} ms) — ${attempt.url_after}`;
            }
        }
        if (outcome.expectation_source) item.textContent += `\nExpectation source: ${expectationText(outcome.expectation_source)}`;
        outcomes.appendChild(item);
    }

    currentFindings = data.findings;
    activeFindingFilter = "all";

    updateFindingFilterCounts();
    setActiveFilterButton("all");
    renderFindings();


    const reportLink =
        document.getElementById(
            "report-link"
        );

    reportLink.href =
        data.report.markdown;


    resultsEl.classList.remove(
        "hidden"
    );
}

function renderFindings() {

    findingsEl.innerHTML = "";

    const filteredFindings =
        currentFindings.filter(
            finding => {

                if (
                    activeFindingFilter
                    === "all"
                ) {
                    return true;
                }

                return (
                    finding.type
                    === activeFindingFilter
                );
            }
        );

    for (
        const finding
        of filteredFindings
    ) {
        findingsEl.appendChild(
            createFindingCard(
                finding
            )
        );
    }

    if (
        filteredFindings.length
        === 0
    ) {
        findingsEl.innerHTML = `
            <div class="empty-state">
                No findings in this category.
            </div>
        `;
    }
}

function updateFindingFilterCounts() {

    const bugs =
        currentFindings.filter(
            finding =>
                finding.type === "bug"
        ).length;

    const improvements =
        currentFindings.filter(
            finding =>
                finding.type === "improvement"
        ).length;

    document.getElementById(
        "filter-all-count"
    ).textContent =
        currentFindings.length;

    document.getElementById(
        "filter-bug-count"
    ).textContent =
        bugs;

    document.getElementById(
        "filter-improvement-count"
    ).textContent =
        improvements;
}


function createFindingCard(finding) {

    const card =
        document.createElement("article");

    card.className =
        "finding-card";


    const header =
        document.createElement("div");

    header.className =
        "finding-header";


    header.innerHTML = `
        <div class="finding-topline">
            <span class="finding-id">
                ${escapeHtml(finding.id)}
            </span>

            <span class="badge">
                ${escapeHtml(finding.type)}
            </span>

            <span class="badge ${escapeHtml(
                finding.severity
            )}">
                ${escapeHtml(finding.severity)}
            </span>

            <span class="badge">
                ${escapeHtml(finding.confidence)}
                confidence
            </span>
        </div>

        <h3 class="finding-title">
            ${escapeHtml(
                finding.title || "Untitled finding"
            )}
        </h3>
    `;


    const details =
        document.createElement("div");

    details.className =
        "finding-details";


    details.innerHTML = `
        ${detailBlock("Expectation source", expectationText(finding.expectation_source))}
        ${detailBlock(
            "Expected behavior",
            finding.expected_behavior
        )}

        ${detailBlock(
            "Observed behavior",
            finding.observed_behavior
        )}

        ${detailBlock(
            "Reasoning",
            finding.reasoning
        )}

        ${reproductionBlock(
            finding.reproduction_steps
        )}

        ${evidenceBlock(
            finding.runtime_evidence
        )}

        ${detailBlock(
            "Suggested fix",
            finding.suggested_fix
        )}

        ${
            finding.screenshot_url
            ? `
                <div class="detail-block">
                    <h3>Screenshot</h3>

                    <img
                        class="screenshot"
                        src="${escapeHtml(
                            finding.screenshot_url
                        )}"
                        alt="Finding evidence screenshot"
                    >
                </div>
            `
            : ""
        }
    `;


    header.addEventListener(
        "click",
        () => {
            card.classList.toggle(
                "open"
            );
        }
    );


    card.appendChild(header);
    card.appendChild(details);

    return card;
}


function detailBlock(
    title,
    content
) {

    if (!content) {
        return "";
    }

    return `
        <div class="detail-block">
            <h3>
                ${escapeHtml(title)}
            </h3>

            <p>${escapeHtml(content)}</p>
        </div>
    `;
}


function reproductionBlock(actions) {

    if (
        !actions
        || actions.length === 0
    ) {
        return "";
    }

    const items =
        actions
        .map(
            action => `
                <li>
                    ${escapeHtml(
                        describeAction(action)
                    )}
                </li>
            `
        )
        .join("");

    return `
        <div class="detail-block">
            <h3>
                Reproduction steps
            </h3>

            <ol>
                ${items}
            </ol>
        </div>
    `;
}


function evidenceBlock(evidence) {

    if (
        !evidence
        || evidence.length === 0
    ) {
        return "";
    }

    const items =
        evidence
        .map(
            item => `
                <li>
                    <strong>
                        ${escapeHtml(item.kind)}
                    </strong>:
                    ${escapeHtml(item.message)}
                </li>
            `
        )
        .join("");

    return `
        <div class="detail-block">
            <h3>
                Runtime evidence
            </h3>

            <ul>
                ${items}
            </ul>
        </div>
    `;
}


function describeAction(action) {

    const target =
        action.target?.name;

    if (action.action === "fill") {

        return (
            `Fill "${target}" with ` +
            `"${action.value}"`
        );
    }

    if (action.action === "click") {

        return `Click "${target}"`;
    }

    if (action.action === "press") {

        return (
            `Press "${action.key}" on ` +
            `"${target}"`
        );
    }

    if (action.action === "select") {

        return (
            `Select "${action.value}" in ` +
            `"${target}"`
        );
    }

    if (action.action === "navigate") {

        return (
            `Navigate to ${action.url}`
        );
    }

    if (action.action === "stop") {

        return "Observe final state";
    }

    return action.action;
}


function formatRisk(value) {

    return value
        .replaceAll("_", " ")
        .replace(
            /\b\w/g,
            char => char.toUpperCase()
        );
}


function setStatus(
    message,
    isError = false
) {

    statusEl.textContent =
        message;

    statusEl.classList.toggle(
        "error",
        isError
    );
}


function escapeHtml(value) {

    if (value === null
        || value === undefined) {

        return "";
    }

    return String(value)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#039;");
}

async function pollTestRun(
    runId
) {

    while (true) {

        const response =
            await fetch(
                `/api/tests/${runId}`
            );


        const run =
            await response.json();


        if (!response.ok) {
            if (response.status === 401) showLogin();
            if (response.status === 404) sessionStorage.removeItem("testerLastRun");
            throw new Error(
                run.detail
                || "Unable to read test progress."
            );
        }


        renderProgress(run);


        if (
            run.status
            === "completed"
        ) {

            return run.result;
        }


        if (
            run.status
            === "failed"
        ) {

            throw new Error(
                run.error
                || "AI test failed."
            );
        }


        await sleep(800);
    }
}

function sleep(milliseconds) {

    return new Promise(
        resolve =>
            setTimeout(
                resolve,
                milliseconds
            )
    );
}

function renderProgress(run) {
    TestTimeline.render(run);

    const completed =
        run.completed_scenarios;

    const total =
        run.total_scenarios;


    progressCount.textContent =
        `${completed} / ${total}`;


    const percentage =
        total > 0
        ? (
            completed
            / total
        ) * 100
        : 0;


    progressBar.style.width =
        `${percentage}%`;


    if (
        run.current_risk_area
    ) {

        progressTitle.textContent =
            `Testing ${formatRisk(
                run.current_risk_area
            )}`;

    } else if (
        run.status === "completed"
    ) {

        progressTitle.textContent =
            "Testing complete";

    } else {

        progressTitle.textContent =
            run.message
            || "Exploring application";
    }


    progressList.innerHTML = "";


    for (
        const risk
        of run.risk_areas
    ) {

        const item =
            document.createElement(
                "div"
            );


        const isDone =
            run.completed_risks
                .includes(risk);


        const isActive =
            risk
            === run.current_risk_area
            && !isDone;


        item.className =
            "progress-item";


        if (isDone) {

            item.classList.add(
                "done"
            );

        } else if (isActive) {

            item.classList.add(
                "active"
            );
        }


        let icon = "○";
        const outcome = run.outcomes?.[risk];
        const limited = outcome && outcome.status !== "completed";

        if (isDone) {
            icon = limited ? "—" : "✓";
        } else if (isActive) {
            icon = "→";
        }


        item.innerHTML = `
            <span class="progress-icon">
                ${icon}
            </span>

            <span>
                ${escapeHtml(
                    formatRisk(risk)
                )}${limited ? " (" + escapeHtml(outcome.status.replaceAll("_", " ")) + ")" : ""}
            </span>
        `;


        progressList.appendChild(
            item
        );
    }


    setStatus(
        run.message
        || "Testing..."
    );
}

function resetProgress() {
    TestTimeline.reset();

    progressCount.textContent =
        "0 / 0";

    progressBar.style.width =
        "0%";

    progressList.innerHTML =
        "";

    progressTitle.textContent =
        "Exploring application";
}

function setActiveFilterButton(
    filter
) {

    const buttons =
        document.querySelectorAll(
            ".filter-button"
        );

    for (
        const button
        of buttons
    ) {
        button.classList.toggle(
            "active",
            button.dataset.filter
                === filter
        );
    }
}

const demoButton = document.getElementById("demo-button");
const loginPanel = document.getElementById("login-panel");
demoButton.addEventListener("click", () => runTest("demo"));

function showLogin() {
    loginPanel.classList.remove("hidden");
}

document.getElementById("login-form").addEventListener("submit", async event => {
    event.preventDefault();
    const input = document.getElementById("access-code");
    const message = document.getElementById("login-status");
    try {
        const response = await fetch("/api/login", {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({access_code: input.value}),
        });
        input.value = "";
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "Sign-in failed.");
        loginPanel.classList.add("hidden");
        message.textContent = "";
        setStatus("Signed in. Enter an application URL or test the built-in demo.");
        await restoreRun();
    } catch (error) {
        message.textContent = error.message;
    }
});

async function restoreRun() {
    const pairId = sessionStorage.getItem("testerLocalPair");
    if (pairId && !sessionStorage.getItem("testerLastRun")) {
        await followLocalPair(pairId);
        return;
    }
    const runId = sessionStorage.getItem("testerLastRun");
    if (!runId) return;
    runButton.disabled = true;
    demoButton.disabled = true;
    progressPanel.classList.remove("hidden");
    try {
        renderResults(await pollTestRun(runId));
        setStatus("Testing complete.");
    } catch (error) {
        setStatus(error.message, true);
    } finally {
        runButton.disabled = false;
        demoButton.disabled = false;
    }
}

async function initializeDeployment() {
    try {
        const response = await fetch("/api/config");
        if (!response.ok) throw new Error("Unable to reach the tester backend.");
        const config = await response.json();
        applyDeployment(config);
        if (!config.authenticated) showLogin();
        else await restoreRun();
    } catch (error) {
        setStatus(error.message, true);
    }
}

function applyDeployment(config) {
    deploymentConfig = config;
    document.getElementById("deployment-notice").textContent = config.public_trial
        ? "Free public trial · Test a public website, or connect your computer to test localhost."
        : (config.cloud ? "Cloud deployment · Use the built-in demo or an enabled public website." : "Local tester · Localhost applications are supported.");
    document.getElementById("authorization-panel").classList.toggle("hidden", !config.public_trial);
    document.getElementById("local-help").classList.toggle("hidden", !(config.cloud && config.public_trial));
    document.getElementById("trial-usage").textContent = config.public_trial
        ? `${config.visitor_remaining} of ${config.visitor_daily_limit} tests left for this browser today · ${config.site_remaining} of ${config.site_daily_limit} left across the site · Resets at 00:00 UTC. Started tests, including the demo, count toward the limit.`
        : "";
    if (config.public_trial) loginPanel.classList.add("hidden");
}

async function refreshDeployment() {
    try {
        const response = await fetch("/api/config");
        if (response.ok) applyDeployment(await response.json());
    } catch { /* Keep the last known allowance if the network is temporarily unavailable. */ }
}

let activeLocalPair = null;

async function startLocalTest(url) {
    try {
        const payload = {url, business_rules: document.getElementById("business-rules").value};
        if (quickMode.checked) payload.risk_areas = ["navigation"];
        const response = await fetch("/api/local/pair", {
            method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload),
        });
        const pair = await response.json();
        if (!response.ok) throw new Error(pair.detail || "Unable to create a local connection.");
        document.getElementById("local-code").value = pair.connection_code;
        sessionStorage.removeItem("testerLastRun");
        sessionStorage.setItem("testerLocalPair", pair.pair_id);
        await followLocalPair(pair.pair_id);
    } catch (error) {
        setStatus(error.message, true);
    }
}

async function followLocalPair(pairId) {
    activeLocalPair = pairId;
    runButton.disabled = true;
    demoButton.disabled = true;
    resultsEl.classList.add("hidden");
    resetProgress();
    progressPanel.classList.add("hidden");
    const panel = document.getElementById("local-pair-panel");
    panel.classList.remove("hidden");
    document.getElementById("local-help").scrollIntoView({behavior: "smooth", block: "center"});
    document.getElementById("local-status").textContent = "Waiting for the local connector. Paste the code into its terminal prompt, then confirm the target. No allowance is used until the connector starts a test.";
    setStatus("Waiting for your computer to connect...");
    try {
        while (activeLocalPair === pairId) {
            const response = await fetch(`/api/local/pair/${pairId}`);
            const pair = await response.json();
            if (!response.ok) throw new Error(pair.detail || "Local connection expired.");
            if (pair.run_id) {
                sessionStorage.setItem("testerLastRun", pair.run_id);
                sessionStorage.removeItem("testerLocalPair");
                document.getElementById("local-code").value = "";
                document.getElementById("local-status").textContent = "Connected. Keep the local terminal open. Testing progress appears below.";
                progressPanel.classList.remove("hidden");
                resetProgress();
                renderResults(await pollTestRun(pair.run_id));
                setStatus("Local testing complete.");
                return;
            }
            if (pair.closed) throw new Error(pair.error || "Local connection cancelled. Click Run AI Test for a new code.");
            await sleep(1500);
        }
        setStatus("Local connection cancelled.");
    } catch (error) {
        setStatus(error.message, true);
    } finally {
        activeLocalPair = null;
        sessionStorage.removeItem("testerLocalPair");
        panel.classList.add("hidden");
        document.getElementById("local-code").value = "";
        runButton.disabled = false;
        demoButton.disabled = false;
        await refreshDeployment();
    }
}

document.getElementById("copy-local-code").addEventListener("click", async () => {
    const code = document.getElementById("local-code");
    try {
        await navigator.clipboard.writeText(code.value);
        document.getElementById("local-status").textContent = "Copied. Paste into the local connector terminal, then confirm the application address.";
    } catch {
        code.select();
        document.getElementById("local-status").textContent = "Copy the selected code and paste it into the local connector terminal.";
    }
});
document.getElementById("cancel-local").addEventListener("click", async () => {
    if (!activeLocalPair) return;
    try {
        const response = await fetch(`/api/local/pair/${activeLocalPair}/cancel`, {method: "POST"});
        if (!response.ok) throw new Error("Could not cancel the connection. Stop the local connector with Ctrl+C.");
        activeLocalPair = null;
    } catch (error) {
        document.getElementById("local-status").textContent = error.message;
    }
});
function expectationText(source) {
    if (!source) return "Not recorded (legacy result)";
    const labels = {user_rule: "User-provided business rule", observed_ui: "Observed page constraint",
        runtime_evidence: "Runtime evidence", general_expectation: "General expectation (inferred)",
        unspecified: "Not recorded (legacy result)"};
    return [labels[source.kind] || "Not recorded", ...(source.rules || []).map(rule =>
        `${rule.id} · input line ${rule.line}: ${rule.text}`), source.explanation || ""].filter(Boolean).join("\n");
}

function renderRuleCoverage(rules) {
    document.getElementById("rule-coverage-panel").classList.toggle("hidden", !rules.length);
    const list = document.getElementById("rule-coverage-list");
    list.replaceChildren();
    for (const rule of rules) {
        const card = document.createElement("article");
        card.className = "rule-summary";
        const heading = document.createElement("h3");
        const labels = {assessed: "Assessed (sampled)", inconclusive: "Inconclusive", not_tested: "Not tested"};
        heading.textContent = `${rule.id} — ${labels[rule.status] || rule.status}`;
        const text = document.createElement("p");
        text.textContent = rule.text;
        const source = document.createElement("p");
        source.className = "muted";
        source.textContent = `Source: your text · line ${rule.line}`;
        card.append(heading, text, source);
        const assessments = document.createElement("ul");
        for (const assessment of rule.assessments || []) {
            const item = document.createElement("li");
            const outcome = assessment.status === "not_tested" ? "Not tested" :
                assessment.hypothesis_result === "confirmed_issue" ? "Issue found" :
                assessment.hypothesis_result === "no_issue" ? "No issue observed" : "Inconclusive";
            item.textContent = `Scenario ${assessment.scenario_number}: ${assessment.name} — ${outcome}. ${assessment.reason || ""}`;
            assessments.append(item);
        }
        if (!assessments.children.length) {
            const item = document.createElement("li");
            item.textContent = "Not tested within the selected scope and exploration budget.";
            assessments.append(item);
        }
        card.append(assessments);
        list.append(card);
    }
}

const rulesInput = document.getElementById("business-rules");
try { rulesInput.value = sessionStorage.getItem("testerBusinessRules") || ""; } catch { /* Storage is optional. */ }
function previewRules() {
    const preview = document.getElementById("business-rules-preview");
    preview.replaceChildren();
    parseBusinessRules(rulesInput.value).forEach(rule => {
        const item = document.createElement("li");
        item.textContent = `${rule.id}: ${rule.text}`;
        preview.append(item);
    });
    try { sessionStorage.setItem("testerBusinessRules", rulesInput.value); } catch { /* Storage is optional. */ }
}
rulesInput.addEventListener("input", previewRules);
previewRules();
initializeDeployment();
