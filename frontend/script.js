const CHAT_API_URL = "/api/chat/";

const viewTitles = {
    overview: ["OVERVIEW", "Operations overview"],
    reconciliation: ["RECONCILIATION", "Run reconciliation"],
    results: ["RESULTS", "Reconciliation results"],
    history: ["BATCH HISTORY", "Batch history"],
    cases: ["CASE MANAGEMENT", "Cases & exceptions"],
    assistant: ["ASSISTANT", "Reconciliation assistant"]
};

let sessionId = null;
let latestBatch = null;
let latestResults = [];
let cases = [];
let selectedCase = null;

const chatMessages = document.getElementById("chatMessages");
const chatForm = document.getElementById("chatForm");
const messageInput = document.getElementById("messageInput");
const sendButton = document.getElementById("sendButton");
const resultsBody = document.getElementById("batchResultsBody");
const casesBody = document.getElementById("casesBody");
const batchHistoryBody = document.getElementById("batchHistoryBody");

function showView(viewName) {
    const view = document.getElementById(`view-${viewName}`);
    if (!view) return;

    document.querySelectorAll(".view-panel").forEach(panel => {
        const isActive = panel === view;
        panel.hidden = !isActive;
        panel.classList.toggle("active", isActive);
    });

    document.querySelectorAll(".sidebar-tab").forEach(tab => {
        const isActive = tab.dataset.view === viewName;
        tab.classList.toggle("active", isActive);
        tab.setAttribute("aria-current", isActive ? "page" : "false");
    });

    const [section, title] = viewTitles[viewName];
    document.getElementById("currentSection").textContent = section;
    document.getElementById("pageTitle").textContent = title;

    if (viewName === "history") loadBatchHistory();
    if (viewName === "cases") loadCases();
}

document.querySelectorAll(".sidebar-tab").forEach(tab => {
    tab.addEventListener("click", () => showView(tab.dataset.view));
});

document.querySelectorAll("[data-open-view]").forEach(button => {
    button.addEventListener("click", () => showView(button.dataset.openView));
});

function addMessage(message, type, actionLink = null) {
    const welcome = chatMessages.querySelector(".welcome-message");
    if (welcome) welcome.remove();

    const messageElement = document.createElement("div");
    messageElement.className = `message ${type}`;
    messageElement.textContent = message;
    if (actionLink && actionLink.url) {
        const url = new URL(actionLink.url, window.location.origin);
        if (url.origin === window.location.origin) {
            const link = document.createElement("a");
            link.href = url.href;
            link.textContent = actionLink.label || "Open case";
            messageElement.append(document.createElement("br"), link);
        }
    }
    chatMessages.appendChild(messageElement);
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

async function sendMessage(message) {
    if (!message.trim()) return;

    showView("assistant");
    addMessage(message, "user-message");
    messageInput.value = "";
    sendButton.disabled = true;
    sendButton.textContent = "Sending...";

    const loadingElement = document.createElement("div");
    loadingElement.className = "message assistant-message";
    loadingElement.textContent = "Processing your request...";
    chatMessages.appendChild(loadingElement);

    try {
        const response = await fetch(CHAT_API_URL, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message, session_id: sessionId })
        });
        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.detail || data.message || "Request failed.");
        }

        sessionId = data.session_id || sessionId;
        const reply = data.response || data.reply || data.message || data;
        loadingElement.remove();
        addMessage(
            typeof reply === "string" ? reply : JSON.stringify(reply, null, 2),
            "assistant-message",
            data.case_link
        );
    } catch (error) {
        loadingElement.remove();
        addMessage(`Unable to process the request: ${error.message}`, "assistant-message");
        console.error(error);
    } finally {
        sendButton.disabled = false;
        sendButton.textContent = "Send";
        messageInput.focus();
    }
}

chatForm.addEventListener("submit", event => {
    event.preventDefault();
    sendMessage(messageInput.value);
});

messageInput.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        chatForm.requestSubmit();
    }
});

document.querySelectorAll(".suggestion").forEach(button => {
    button.addEventListener("click", () => sendMessage(button.dataset.message));
});

document.getElementById("newChatButton").addEventListener("click", () => {
    sessionId = null;
    chatMessages.replaceChildren();
    const welcome = document.createElement("div");
    welcome.className = "welcome-message";
    const title = document.createElement("h1");
    title.textContent = "How can I help?";
    const description = document.createElement("p");
    description.textContent = "Start a new reconciliation conversation.";
    welcome.append(title, description);
    chatMessages.appendChild(welcome);
    showView("assistant");
});

function resultCategory(item) {
    if (String(item.status).toUpperCase() === "FAILED") return "failed";

    const decision = (item.result || {}).decision || {};
    const outcome = String(
        decision.outcome || decision.decision || decision.status || ""
    ).toUpperCase();

    if (outcome === "MATCHED") return "matched";
    if (outcome === "MANUAL_REVIEW") return "manual_review";
    return "exception";
}

function resultLabel(category) {
    return {
        matched: "MATCHED",
        exception: "EXCEPTION",
        manual_review: "MANUAL REVIEW",
        failed: "TECHNICAL ERROR"
    }[category];
}

function resultNextStep(item) {
    if (String(item.status).toUpperCase() === "FAILED") {
        return "Correct the input data or local files, then retry this transaction.";
    }

    const result = item.result || {};
    const decision = result.decision || {};
    const sopDecision = result.sop_decision || {};
    return decision.next_action
        || sopDecision.action_reason
        || (result.human_review_required
            ? "An operations reviewer must verify the source evidence and record a decision."
            : "Review the reconciliation evidence.");
}

function latestResultPerTransaction(results) {
    const latestByTransaction = new Map();
    results.forEach((item, index) => {
        const transactionId = String(item.transaction_id || "")
            .trim()
            .toUpperCase();
        const key = transactionId || `missing-transaction-${index}`;
        latestByTransaction.set(key, item);
    });
    return [...latestByTransaction.values()];
}

function renderBatchResults() {
    const searchTerm = document.getElementById("resultSearch").value.trim().toLowerCase();
    const statusFilter = document.getElementById("resultStatusFilter").value;
    const filteredResults = latestResults.filter(item => {
        const category = resultCategory(item);
        const searchText = `${item.transaction_id || ""} ${item.loan_id || ""}`.toLowerCase();
        return (statusFilter === "all" || category === statusFilter)
            && searchText.includes(searchTerm);
    });

    resultsBody.replaceChildren();
    document.getElementById("resultsCount").textContent =
        `Showing ${filteredResults.length} of ${latestResults.length} transactions`;

    if (filteredResults.length === 0) {
        const row = document.createElement("tr");
        const cell = document.createElement("td");
        cell.colSpan = 5;
        cell.className = "empty-results";
        cell.textContent = latestResults.length
            ? "No transactions match these filters."
            : "No results are available for this batch yet.";
        row.appendChild(cell);
        resultsBody.appendChild(row);
        return;
    }

    filteredResults.forEach(item => {
        const result = item.result || {};
        const category = resultCategory(item);
        const row = document.createElement("tr");
        const values = [
            item.transaction_id || "--",
            item.loan_id || "--",
            resultLabel(category),
            resultNextStep(item),
            category !== "matched" && result.human_review_required
                ? "Required"
                : "No"
        ];

        values.forEach((value, index) => {
            const cell = document.createElement("td");
            if (index === 2) {
                const badge = document.createElement("span");
                badge.className = `status-badge status-${category}`;
                badge.textContent = value;
                cell.appendChild(badge);
            } else {
                cell.textContent = value;
            }
            row.appendChild(cell);
        });
        resultsBody.appendChild(row);
    });
}

function displayBatch(batch, updateOverview) {
    latestResults = latestResultPerTransaction(
        Array.isArray(batch.results) ? batch.results : []
    );
    document.getElementById("resultsDescription").textContent =
        `Results for batch ${batch.batch_id || "unknown"}.`;
    renderBatchResults();

    if (!updateOverview) return;

    latestBatch = batch;
    const countCategory = category => latestResults.filter(
        item => resultCategory(item) === category
    ).length;
    const hasResults = latestResults.length > 0;
    const exceptionCount = hasResults
        ? countCategory("exception")
        : (batch.exceptions ?? 0);
    const manualReviewCount = hasResults
        ? countCategory("manual_review")
        : (batch.manual_review ?? 0);
    const failedCount = hasResults
        ? countCategory("failed")
        : (batch.failed ?? 0);
    document.getElementById("totalRecords").textContent = batch.total_records ?? 0;
    document.getElementById("processedRecords").textContent = batch.processed ?? 0;
    document.getElementById("matchedRecords").textContent =
        hasResults ? countCategory("matched") : (batch.matched ?? 0);
    document.getElementById("exceptionRecords").textContent =
        hasResults ? countCategory("exception") : (batch.exceptions ?? 0);
    document.getElementById("manualReviewRecords").textContent =
        manualReviewCount;
    document.getElementById("failedRecords").textContent =
        failedCount;
    document.getElementById("followUpCount").textContent =
        exceptionCount + manualReviewCount + failedCount;
    document.getElementById("batchId").textContent = batch.batch_id || "--";
    document.getElementById("batchResultStatus").textContent = batch.status || "--";

    const batchDate = batch.completed_at || batch.started_at;
    const parsedDate = batchDate ? new Date(batchDate) : null;
    document.getElementById("lastRunTime").textContent =
        parsedDate && !Number.isNaN(parsedDate.getTime())
            ? parsedDate.toLocaleString()
            : "Not available";
}

async function loadLatestBatch() {
    const status = document.getElementById("batchStatus");
    try {
        const response = await fetch("/api/batch/latest");
        const batch = await response.json();
        if (!response.ok) throw new Error(batch.detail || "Unable to load the latest batch.");

        if (!batch.batch_id) {
            status.textContent = "No batch has been run yet. Start a batch to see results.";
            document.getElementById("resultsCount").textContent = "No batch results available.";
            return;
        }

        displayBatch(batch, true);
        const exceptionCount = latestResults.filter(
            item => resultCategory(item) === "exception"
        ).length;
        const manualReviewCount = latestResults.filter(
            item => resultCategory(item) === "manual_review"
        ).length;
        const failedCount = latestResults.filter(
            item => resultCategory(item) === "failed"
        ).length;
        status.textContent = batch.status === "RUNNING"
            ? "The latest batch is still processing. Results shown may be partial."
            : `Latest batch loaded: ${batch.processed || 0} processed; ${exceptionCount} exceptions, ${manualReviewCount} manual review, ${failedCount} technical errors.`;
    } catch (error) {
        status.textContent = `Unable to load the latest batch: ${error.message}`;
        document.getElementById("resultsCount").textContent = "Unable to load batch results.";
        console.error("Unable to load the latest batch:", error);
    }
}

document.getElementById("resultSearch").addEventListener("input", renderBatchResults);
document.getElementById("resultStatusFilter").addEventListener("change", renderBatchResults);

document.getElementById("singleReconcileForm").addEventListener("submit", event => {
    event.preventDefault();
    const transactionId = document.getElementById("transactionIdInput").value.trim();
    if (transactionId) sendMessage(`Please reconcile transaction ${transactionId}`);
});

const runBatchButton = document.getElementById("runBatchButton");
runBatchButton.addEventListener("click", async () => {
    if (!window.confirm("Start reconciliation for all eligible payment records?")) return;

    const runStatus = document.getElementById("runBatchStatus");
    const overviewStatus = document.getElementById("batchStatus");
    runBatchButton.disabled = true;
    runBatchButton.textContent = "Processing batch...";
    runStatus.textContent = "Batch reconciliation is running. Please wait...";
    overviewStatus.textContent = runStatus.textContent;

    try {
        const response = await fetch("/api/batch/run", { method: "POST" });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Batch execution failed.");

        displayBatch(data, true);
        const caseSync = data.case_sync || {};
        const message = `Batch ${data.status === "COMPLETED" ? "completed" : "finished with errors"}: ${data.processed || 0} processed; ${caseSync.current_exceptions ?? data.exceptions ?? 0} exceptions, ${caseSync.manual_review ?? data.manual_review ?? 0} manual review. ${caseSync.auto_resolved || 0} exceptions safely resolved by the agent; other cases require the displayed next steps.`;
        runStatus.textContent = message;
        overviewStatus.textContent = message;
        document.getElementById("resultsDescription").textContent =
            `Results for batch ${data.batch_id}.`;
    } catch (error) {
        const message = `Batch failed: ${error.message}`;
        runStatus.textContent = message;
        overviewStatus.textContent = message;
        console.error(error);
    } finally {
        runBatchButton.disabled = false;
        runBatchButton.textContent = "Run batch reconciliation";
    }
});

function formatDate(value) {
    if (!value) return "--";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "--" : date.toLocaleString();
}

async function loadBatchHistory() {
    const status = document.getElementById("historyStatus");
    status.textContent = "Loading batch history...";
    batchHistoryBody.replaceChildren();

    try {
        const response = await fetch("/api/batch/history?limit=20");
        const history = await response.json();
        if (!response.ok) throw new Error(history.detail || "Unable to load batch history.");

        if (history.length === 0) {
            status.textContent = "No reconciliation batches have been run.";
            return;
        }
        status.textContent = `Showing the ${history.length} most recent batches.`;

        history.forEach(batch => {
            const row = document.createElement("tr");
            const values = [
                batch.batch_id || "--",
                formatDate(batch.started_at),
                batch.status || "--",
                `${batch.processed ?? 0} / ${batch.total_records ?? 0}`,
                batch.matched ?? 0,
                batch.exceptions ?? 0,
                batch.manual_review ?? 0,
                batch.failed ?? 0
            ];
            values.forEach(value => {
                const cell = document.createElement("td");
                cell.textContent = value;
                row.appendChild(cell);
            });
            const actionCell = document.createElement("td");
            const button = document.createElement("button");
            button.type = "button";
            button.className = "text-action";
            button.dataset.batchId = batch.batch_id;
            button.textContent = "View results";
            actionCell.appendChild(button);
            row.appendChild(actionCell);
            batchHistoryBody.appendChild(row);
        });
    } catch (error) {
        status.textContent = `Unable to load batch history: ${error.message}`;
        console.error(error);
    }
}

document.getElementById("refreshHistoryButton").addEventListener("click", loadBatchHistory);

batchHistoryBody.addEventListener("click", async event => {
    const button = event.target.closest("[data-batch-id]");
    if (!button) return;

    button.disabled = true;
    try {
        const response = await fetch(`/api/batch/${encodeURIComponent(button.dataset.batchId)}`);
        const batch = await response.json();
        if (!response.ok) throw new Error(batch.detail || "Unable to load batch results.");
        displayBatch(batch, false);
        showView("results");
    } catch (error) {
        document.getElementById("historyStatus").textContent =
            `Unable to load selected batch: ${error.message}`;
        console.error(error);
    } finally {
        button.disabled = false;
    }
});

function renderCases() {
    const searchTerm = document.getElementById("caseSearch").value.trim().toLowerCase();
    const statusFilter = document.getElementById("caseStatusFilter").value;
    const scopeFilter = document.getElementById("caseScopeFilter").value;
    const outcomeFilter = document.getElementById("caseOutcomeFilter").value;
    const filteredCases = cases.filter(caseRecord => {
        const text = [
            caseRecord.case_id,
            caseRecord.transaction_id,
            caseRecord.loan_id,
            caseRecord.exception_type,
            caseRecord.description
        ].join(" ").toLowerCase();
        const latestOutcome = caseRecord.latest_batch_outcome || "";
        return (scopeFilter === "all" || caseRecord.is_latest_batch_exception)
            && (outcomeFilter === "all" || latestOutcome === outcomeFilter)
            && (statusFilter === "all" || caseRecord.case_status === statusFilter)
            && text.includes(searchTerm);
    });

    casesBody.replaceChildren();
    if (filteredCases.length === 0) {
        const row = document.createElement("tr");
        const cell = document.createElement("td");
        cell.colSpan = 8;
        cell.className = "empty-results";
        cell.textContent = cases.length
            ? "No cases match these filters."
            : "No cases are available.";
        row.appendChild(cell);
        casesBody.appendChild(row);
        return;
    }

    filteredCases.forEach(caseRecord => {
        const row = document.createElement("tr");
        const values = [
            caseRecord.case_id,
            caseRecord.transaction_id || "--",
            caseRecord.latest_batch_outcome || "HISTORICAL",
            caseRecord.exception_type || caseRecord.category || "--"
        ];
        values.forEach((value, index) => {
            const cell = document.createElement("td");
            if (index === 2) {
                const badge = document.createElement("span");
                const outcomeClass = value.toLowerCase().replaceAll("_", "-");
                badge.className = `status-badge status-${outcomeClass}`;
                badge.textContent = value.replaceAll("_", " ");
                cell.appendChild(badge);
            } else {
                cell.textContent = value;
            }
            row.appendChild(cell);
        });

        const statusCell = document.createElement("td");
        const badge = document.createElement("span");
        badge.className = "status-badge status-case";
        badge.textContent = (caseRecord.case_status || "UNKNOWN").replaceAll("_", " ");
        statusCell.appendChild(badge);
        row.appendChild(statusCell);

        const ownerCell = document.createElement("td");
        ownerCell.textContent = caseRecord.assigned_to
            ? `${caseRecord.assigned_to} (${reviewRoleLabel(caseRecord.assigned_role)})`
            : reviewRoleLabel(caseRecord.assigned_role);
        row.appendChild(ownerCell);

        const nextStepCell = document.createElement("td");
        const guidance = caseRecord.resolution_guidance || {};
        nextStepCell.textContent = guidance.agent_resolved
            ? "Agent resolution verified."
            : (guidance.next_steps || [])[0]
                || caseRecord.recommended_action
                || "Review the case evidence.";
        row.appendChild(nextStepCell);

        const actionCell = document.createElement("td");
        const button = document.createElement("button");
        button.type = "button";
        button.className = "text-action";
        button.dataset.caseId = caseRecord.case_id;
        button.textContent = "Open";
        actionCell.appendChild(button);
        row.appendChild(actionCell);
        casesBody.appendChild(row);
    });
}

async function loadCases() {
    const status = document.getElementById("casesStatus");
    const refreshButton = document.getElementById("refreshCasesButton");
    refreshButton.disabled = true;
    status.textContent = "Syncing unique cases from the latest batch...";
    try {
        const syncResponse = await fetch("/api/cases/sync-latest-batch", {
            method: "POST"
        });
        const sync = await syncResponse.json();
        if (!syncResponse.ok) {
            throw new Error(sync.detail || "Unable to sync cases from the latest batch.");
        }

        const response = await fetch("/api/cases/");
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Unable to load cases.");
        cases = Array.isArray(data) ? data : [];
        renderCases();
        status.textContent = sync.batch_id
            ? `Latest batch: ${sync.current_exceptions} exceptions, ${sync.manual_review} manual review, ${sync.technical_errors} technical errors. ${sync.historical_open} older open cases retained; ${sync.deduplicated} duplicate record(s) consolidated.`
            : "No batch has been run yet. Stored cases remain available under All stored cases.";
        if (selectedCase) {
            selectedCase = cases.find(item => item.case_id === selectedCase.case_id) || null;
            if (selectedCase) renderCaseDetails(selectedCase);
        }
        const requestedCaseId = new URLSearchParams(window.location.search)
            .get("case_id");
        if (requestedCaseId) {
            const requestedCase = cases.find(
                item => item.case_id === requestedCaseId
            );
            if (requestedCase) {
                renderCaseDetails(requestedCase);
            } else {
                status.textContent = `Case ${requestedCaseId} was not found.`;
            }
        }
    } catch (error) {
        status.textContent = `Unable to load cases: ${error.message}`;
        console.error(error);
    } finally {
        refreshButton.disabled = false;
    }
}

function addSummaryField(container, label, value) {
    const item = document.createElement("div");
    item.className = "case-summary-item";
    const heading = document.createElement("span");
    heading.textContent = label;
    const content = document.createElement("strong");
    content.textContent = value || "--";
    item.append(heading, content);
    container.appendChild(item);
}

function caseReasonCodes(caseRecord) {
    const stored = Array.isArray(caseRecord.exception_types)
        ? caseRecord.exception_types
        : String(caseRecord.exception_type || "").split(",");
    const latest = (caseRecord.latest_reconciliation_result || {}).decision || {};
    return [...new Set([
        ...stored,
        ...(latest.reason_codes || [])
    ].map(value => String(value).trim().toUpperCase()).filter(Boolean))];
}

function renderWorkflowList(container, title, values) {
    if (!values || (Array.isArray(values) && values.length === 0)) return;
    const heading = document.createElement("h4");
    heading.textContent = title;
    const list = document.createElement("ul");
    (Array.isArray(values) ? values : [values]).forEach(value => {
        const entry = document.createElement("li");
        entry.textContent = String(value)
            .replaceAll("OPERATIONS_MANAGER", "Operations Manager")
            .replaceAll("OPERATIONS_REVIEWER", "Operations Reviewer")
            .replaceAll("FINANCE_APPROVER", "Finance Approver")
            .replaceAll("LMS_OPERATIONS", "LMS Operations")
            .replaceAll("LOAN_OPERATIONS", "Loan Operations");
        list.appendChild(entry);
    });
    container.append(heading, list);
}

function reviewRoleLabel(role) {
    return {
        OPERATIONS_REVIEWER: "Operations Reviewer",
        FINANCE_APPROVER: "Finance Approver",
        OPERATIONS_MANAGER: "Operations Manager",
        LMS_OPERATIONS: "LMS Operations",
        LOAN_OPERATIONS: "Loan Operations"
    }[role] || role || "Unassigned";
}

function updateOperationsDecisionRouting() {
    const decision = document.getElementById("operationsDecision").value;
    const messages = {
        RECOMMEND_REFUND: (
            "After all five checks, the recommended amount, and currency are submitted, "
            + "this case moves to Finance approval. Finance approval records a decision; "
            + "it does not issue a refund."
        ),
        REQUEST_INFORMATION: "This case will wait for the required information.",
        HOLD: "This case remains with Operations for further review.",
        ESCALATE: "This case will be sent to the Operations Manager."
    };
    document.getElementById("operationsDecisionRouting").textContent =
        messages[decision] || "";
}

function parseEvidenceRefs(value) {
    return value.split(",").map(item => item.trim()).filter(Boolean);
}

function renderCaseDetails(caseRecord) {
    selectedCase = caseRecord;
    const panel = document.getElementById("caseDetails");
    panel.hidden = false;
    document.querySelector(".case-sop-details").open = false;
    document.getElementById("caseDetailTitle").textContent = caseRecord.case_id;

    const summary = document.getElementById("caseSummary");
    summary.replaceChildren();
    addSummaryField(summary, "Transaction", caseRecord.transaction_id);
    addSummaryField(summary, "Loan", caseRecord.loan_id);
    addSummaryField(summary, "Case reason", caseRecord.exception_type || caseRecord.category);
    addSummaryField(
        summary,
        "Latest reconciliation",
        caseRecord.latest_batch_outcome
            || caseRecord.latest_reconciliation_result?.decision?.outcome
    );
    addSummaryField(
        summary,
        "Latest reconciliation batch",
        caseRecord.latest_reconciliation_result?.batch_id
            || caseRecord.source_batch_id
    );
    addSummaryField(summary, "Priority", caseRecord.priority);
    addSummaryField(summary, "Status", caseRecord.case_status);
    addSummaryField(
        summary,
        "Assigned to",
        caseRecord.assigned_to
            ? `${caseRecord.assigned_to} (${reviewRoleLabel(caseRecord.assigned_role)})`
            : reviewRoleLabel(caseRecord.assigned_role)
    );
    addSummaryField(summary, "Description", caseRecord.description);
    addSummaryField(summary, "Recommended action", caseRecord.recommended_action);
    const guidance = caseRecord.resolution_guidance || {};
    const agentStatus = guidance.agent_status || "NOT_AVAILABLE";
    document.getElementById("caseAgentStatus").textContent =
        `Agent investigation: ${agentStatus.replaceAll("_", " ").toLowerCase()}. `
        + (guidance.agent_resolved
            ? "Resolution was independently verified; no further action is required."
            : guidance.human_intervention_required
                ? "Human review is required. The agent has not changed payment or case status."
                : "No automatic case closure has been authorized.");
    const findings = document.getElementById("caseAgentFindings");
    findings.replaceChildren();
    const findingItems = guidance.agent_findings || [];
    if (findingItems.length) {
        const heading = document.createElement("h4");
        heading.textContent = "Agent findings";
        const list = document.createElement("ul");
        findingItems.forEach(finding => {
            const entry = document.createElement("li");
            entry.textContent = finding;
            list.appendChild(entry);
        });
        findings.append(heading, list);
    } else {
        findings.textContent = "No agent investigation findings are available.";
    }

    const actions = document.getElementById("caseAgentActions");
    actions.replaceChildren();
    const performedActions = guidance.automated_actions || [];
    const actionsHeading = document.createElement("h4");
    actionsHeading.textContent = "Agent actions performed";
    actions.appendChild(actionsHeading);
    if (performedActions.length) {
        const list = document.createElement("ul");
        const actionLabels = {
            GENERATE_INVESTIGATION_REPORT: "Generated a local investigation report.",
            GENERATE_CURRENCY_COMPARISON_REPORT: "Generated a local currency comparison report.",
            GENERATE_IDENTIFIER_COMPARISON_REPORT: "Generated a local identifier comparison report.",
            GENERATE_AMOUNT_COMPARISON_REPORT: "Generated a local amount comparison report.",
            CREATE_OR_REUSE_EXCEPTION_CASE: "Created or reused the unique transaction case.",
            PREPARE_INFORMATION_REQUEST: "Prepared an information-request draft; it was not sent.",
            RECORD_AUDIT_EVENT: "Recorded the agent action in the case audit history."
        };
        performedActions.forEach(action => {
            const entry = document.createElement("li");
            const actionName = String(action);
            entry.textContent = actionLabels[actionName]
                || `${actionName.replaceAll("_", " ")} completed.`;
            list.appendChild(entry);
        });
        actions.appendChild(list);
    } else {
        const emptyState = document.createElement("p");
        emptyState.textContent = "No automatic actions were performed for this case.";
        actions.appendChild(emptyState);
    }

    const workflowContainer = document.getElementById("caseReviewWorkflow");
    workflowContainer.replaceChildren();
    const workflow = caseRecord.review_workflow || {};
    const workflowHeading = document.createElement("h4");
    workflowHeading.textContent = "SOP guidance for this case";
    workflowContainer.appendChild(workflowHeading);
    const roleSummary = document.createElement("p");
    const nextRole = Array.isArray(workflow.next_role)
        ? workflow.next_role.map(reviewRoleLabel).join(", ")
        : reviewRoleLabel(workflow.next_role || "OPERATIONS_MANAGER");
    roleSummary.textContent =
        `Current role: ${reviewRoleLabel(workflow.current_role || "OPERATIONS_REVIEWER")} · Next role: ${nextRole}`;
    workflowContainer.appendChild(roleSummary);
    renderWorkflowList(
        workflowContainer,
        "Available Operations actions",
        workflow.operations_actions
    );
    renderWorkflowList(
        workflowContainer,
        "Escalate to Operations Manager when",
        workflow.escalate_when
    );
    renderWorkflowList(
        workflowContainer,
        "Closure requires",
        workflow.closure_criteria
    );

    const nextSteps = document.getElementById("caseNextSteps");
    nextSteps.replaceChildren();
    const steps = [...(guidance.next_steps || [])];
    if (guidance.agent_resolved) {
        steps.push("Agent resolution was independently verified.");
    } else if (!steps.length) {
        steps.push(caseRecord.is_latest_batch_exception
            ? "Review the reconciliation evidence and record an operations decision."
            : "This is a historical case. Verify its prior evidence before deciding whether it can be closed.");
    }
    steps.forEach(step => {
        const entry = document.createElement("li");
        entry.textContent = step;
        nextSteps.appendChild(entry);
    });
    document.getElementById("assignedReviewer").value = caseRecord.assigned_to || "";
    document.getElementById("assignedReviewerRole").value =
        caseRecord.assigned_role || "OPERATIONS_REVIEWER";
    document.getElementById("operationsReviewer").value =
        caseRecord.operations_reviewer || caseRecord.assigned_to || "";
    document.getElementById("financeApprover").value = caseRecord.finance_approver || "";
    document.getElementById("operationsReviewForm").reset();
    document.getElementById("operationsReviewer").value =
        caseRecord.operations_reviewer || caseRecord.assigned_to || "";
    document.getElementById("financeApprovalForm").reset();
    document.getElementById("financeApprover").value = caseRecord.finance_approver || "";
    [
        "operationsPostingCorrectionForm",
        "financePostingCorrectionForm",
        "verifyPostingCorrectionForm",
        "managerReviewForm",
        "verifyCaseResolutionForm",
        "verifyRefundForm"
    ].forEach(formId => document.getElementById(formId).reset());
    document.getElementById("postingCorrectionReviewer").value =
        caseRecord.operations_reviewer || "";
    document.getElementById("postingCorrectionApprover").value =
        caseRecord.finance_approver || "";
    document.getElementById("postingCorrectionVerifier").value = "";
    document.getElementById("operationsManager").value = "";
    document.getElementById("caseAudit").replaceChildren();

    const operationsReviewForm = document.getElementById("operationsReviewForm");
    const financeApprovalForm = document.getElementById("financeApprovalForm");
    const canReview = ["OPEN", "UNDER_REVIEW", "WAITING_FOR_INFORMATION"]
        .includes(caseRecord.case_status);
    const assignCaseForm = document.getElementById("assignCaseForm");
    const canAssign = ["OPEN", "UNDER_REVIEW"].includes(caseRecord.case_status);
    assignCaseForm.hidden = !canAssign;
    assignCaseForm.querySelector("button").disabled = !canAssign;
    operationsReviewForm.hidden = !canReview;
    operationsReviewForm
        .querySelectorAll("input, select, textarea, button")
        .forEach(control => { control.disabled = !canReview; });
    const operationsReview = caseRecord.operations_review || {};
    const canFinanceApprove =
        caseRecord.case_status === "PENDING_FINANCE_APPROVAL"
        && (
            (
                operationsReview.decision === "RECOMMEND_REFUND"
                && operationsReview.all_checks_passed
            )
            || caseRecord.manager_review?.decision === "REFER_TO_FINANCE"
        );
    financeApprovalForm
        .querySelectorAll("input, select, textarea, button")
        .forEach(control => { control.disabled = !canFinanceApprove; });
    financeApprovalForm.hidden = !canFinanceApprove;
    const hasDuplicatePosting = caseReasonCodes(caseRecord).some(code => [
        "DUPLICATE_LMS_POSTINGS_FOUND",
        "DUPLICATE_POSTING"
    ].includes(code));
    const correctionReviewForm = document.getElementById(
        "operationsPostingCorrectionForm"
    );
    const correctionFinanceForm = document.getElementById(
        "financePostingCorrectionForm"
    );
    const correctionVerificationForm = document.getElementById(
        "verifyPostingCorrectionForm"
    );
    const managerReviewForm = document.getElementById("managerReviewForm");
    const generalVerificationForm = document.getElementById(
        "verifyCaseResolutionForm"
    );
    const refundVerificationForm = document.getElementById("verifyRefundForm");
    const canRecommendCorrection = hasDuplicatePosting && canReview;
    const canApproveCorrection = hasDuplicatePosting
        && caseRecord.case_status === "PENDING_FINANCE_APPROVAL"
        && Boolean(caseRecord.posting_correction_review);
    const canVerifyCorrection = hasDuplicatePosting
        && caseRecord.case_status === "PENDING_VERIFICATION";
    const canReviewEscalation = caseRecord.case_status === "ESCALATED";
    const workflowRoles = Array.isArray(workflow.next_role)
        ? workflow.next_role
        : [workflow.next_role].filter(Boolean);
    const financeRequired = workflowRoles.includes("FINANCE_APPROVER");
    const financeApproved =
        caseRecord.finance_approval?.approval_status === "APPROVED_NOT_EXECUTED";
    const refundRecommended =
        operationsReview.decision === "RECOMMEND_REFUND";
    const canVerifyRefund = caseRecord.case_status === "PENDING_VERIFICATION"
        && refundRecommended
        && caseRecord.finance_approval?.decision === "APPROVE";
    const canVerifyGeneral = !hasDuplicatePosting
        && !refundRecommended
        && ["UNDER_REVIEW", "WAITING_FOR_INFORMATION", "PENDING_VERIFICATION"]
            .includes(caseRecord.case_status)
        && (!financeRequired || financeApproved);
    [
        [correctionReviewForm, canRecommendCorrection],
        [correctionFinanceForm, canApproveCorrection],
        [correctionVerificationForm, canVerifyCorrection],
        [managerReviewForm, canReviewEscalation],
        [generalVerificationForm, canVerifyGeneral],
        [refundVerificationForm, canVerifyRefund]
    ].forEach(([form, enabled]) => {
        form.hidden = !enabled;
        form.querySelectorAll("input, select, textarea, button")
            .forEach(control => { control.disabled = !enabled; });
    });
    const refundOption = document.querySelector(
        '#operationsDecision option[value="RECOMMEND_REFUND"]'
    );
    const refundAllowed = caseReasonCodes(caseRecord).includes(
        "PAYMENT_AFTER_LOAN_CLOSURE"
    );
    refundOption.disabled = !refundAllowed;
    document.getElementById("refundChecks").hidden = !refundAllowed;
    document.getElementById("refundAmountFields").hidden = !refundAllowed;
    if (!refundAllowed) {
        document.getElementById("operationsDecision").value = "REQUEST_INFORMATION";
    }
    updateOperationsDecisionRouting();
    const referFinanceOption = document.querySelector(
        '#managerDecision option[value="REFER_TO_FINANCE"]'
    );
    referFinanceOption.disabled = !financeRequired || hasDuplicatePosting
        || caseReasonCodes(caseRecord).includes("PAYMENT_AFTER_LOAN_CLOSURE");

    document.getElementById("caseActionStatus").textContent = canReviewEscalation
        ? "This case is with the Operations Manager. The manager can return it to Operations, request information, or refer a permitted financial case to Finance."
        : canVerifyCorrection
            ? "Finance applied the selected local CSV correction. Independent Operations verification is required before closure."
            : canVerifyRefund
                ? "Finance approved the refund. Record its manual execution and verify settlement plus LMS/accounting evidence to close."
            : canApproveCorrection
                ? "Finance approval is ready for the selected duplicate rows. The approver must be different from the Operations reviewer."
                : canRecommendCorrection
                    ? "Operations can recommend removal of verified duplicate rows. Finance approval is required before the source file changes."
        : canVerifyGeneral
            ? "Record evidence that the source-owner action or no-change decision is complete. A separate reviewer is required to close this case."
        : canFinanceApprove
            ? "Operations submitted the refund recommendation. Finance can approve, reject, or request information below; the approver must be different from the Operations reviewer."
        : caseRecord.case_status === "PENDING_FINANCE_APPROVAL"
            ? "This case is waiting for Finance. The next step is assigned to the Finance Approver."
        : canReview
            ? "Operations review is available. Refund recommendations are limited to post-closure payment cases."
            : `No review action is available while this case is ${caseRecord.case_status}.`;

    const actionTarget = canReviewEscalation
        ? managerReviewForm
        : canVerifyCorrection
            ? correctionVerificationForm
            : canVerifyRefund
                ? refundVerificationForm
            : canApproveCorrection
                ? correctionFinanceForm
                : canRecommendCorrection
                    ? correctionReviewForm
                : canVerifyGeneral
                    ? generalVerificationForm
        : canFinanceApprove
        ? financeApprovalForm
        : canReview
            ? operationsReviewForm
            : document.getElementById("caseActionStatus");
    window.scrollTo(0, 0);
    const mainContent = document.querySelector(".main-content");
    const stickyHeader = document.querySelector(".topbar");
    const targetTop = (
        actionTarget.getBoundingClientRect().top
        - mainContent.getBoundingClientRect().top
        + mainContent.scrollTop
    );
    mainContent.scrollTop = Math.max(
        targetTop - stickyHeader.getBoundingClientRect().height - 16,
        0
    );
    if (hasDuplicatePosting) loadDuplicatePostingCandidates(caseRecord);
}

async function loadDuplicatePostingCandidates(caseRecord) {
    const postingSelect = document.getElementById("duplicatePostingIds");
    const status = document.getElementById("duplicatePostingStatus");
    postingSelect.replaceChildren();
    status.textContent = "Loading current LMS posting rows...";
    try {
        const response = await fetch(
            `/api/cases/${encodeURIComponent(caseRecord.case_id)}/duplicate-posting-candidates`
        );
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Unable to load duplicate posting rows.");
        if (!selectedCase || selectedCase.case_id !== caseRecord.case_id) return;
        data.postings.forEach(posting => {
            const option = document.createElement("option");
            option.value = posting.lms_posting_id;
            option.textContent =
                `${posting.lms_posting_id} · ${posting.amount} ${posting.currency} · ${posting.posting_status} · ${posting.posting_date}`;
            postingSelect.appendChild(option);
        });
        const canCorrect = data.can_correct
            && caseRecord.case_status !== "PENDING_FINANCE_APPROVAL"
            && caseRecord.case_status !== "PENDING_VERIFICATION";
        document.getElementById("operationsPostingCorrectionForm")
            .querySelectorAll("input, select, textarea, button")
            .forEach(control => { control.disabled = !canCorrect; });
        status.textContent = data.message;
    } catch (error) {
        status.textContent = `Unable to load duplicate rows: ${error.message}`;
        document.getElementById("operationsPostingCorrectionForm")
            .querySelectorAll("input, select, textarea, button")
            .forEach(control => { control.disabled = true; });
    }
}

casesBody.addEventListener("click", event => {
    const button = event.target.closest("[data-case-id]");
    if (!button) return;
    const caseRecord = cases.find(item => item.case_id === button.dataset.caseId);
    if (caseRecord) renderCaseDetails(caseRecord);
});

document.getElementById("caseSearch").addEventListener("input", renderCases);
document.getElementById("caseStatusFilter").addEventListener("change", renderCases);
document.getElementById("caseScopeFilter").addEventListener("change", renderCases);
document.getElementById("caseOutcomeFilter").addEventListener("change", renderCases);
document.getElementById("refreshCasesButton").addEventListener("click", loadCases);
document.getElementById("closeCaseDetails").addEventListener("click", () => {
    document.getElementById("caseDetails").hidden = true;
    selectedCase = null;
});

document.getElementById("assignCaseForm").addEventListener("submit", async event => {
    event.preventDefault();
    if (!selectedCase) return;
    const reviewerName = document.getElementById("assignedReviewer").value.trim();
    const button = event.currentTarget.querySelector("button");
    button.disabled = true;
    try {
        const response = await fetch(
            `/api/cases/${encodeURIComponent(selectedCase.case_id)}/assign`,
            {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    reviewer_name: reviewerName,
                    reviewer_role: document.getElementById("assignedReviewerRole")
                        .value
                })
            }
        );
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Unable to assign this case.");
        document.getElementById("casesStatus").textContent =
            `Case assigned to ${reviewerName}.`;
        await loadCases();
        document.getElementById("casesStatus").textContent =
            `Case ${selectedCase ? selectedCase.case_id : "assignment"} assigned to ${reviewerName}.`;
    } catch (error) {
        document.getElementById("casesStatus").textContent = error.message;
    } finally {
        button.disabled = false;
    }
});

document.getElementById("operationsReviewForm").addEventListener("submit", async event => {
    event.preventDefault();
    if (!selectedCase) return;
    const button = event.currentTarget.querySelector("button");
    button.disabled = true;
    const checks = {
        closure_timing_verified: document.getElementById("closureCheck").checked,
        closure_statement_verified: document.getElementById("closureStatementCheck").checked,
        settlement_verified: document.getElementById("settlementCheck").checked,
        suspense_verified: document.getElementById("suspenseCheck").checked,
        previous_refund_checked: document.getElementById("refundCheck").checked,
        refund_destination_verified: document.getElementById("refundDestinationCheck").checked,
        sop_reviewed: document.getElementById("sopCheck").checked
    };
    const decision = document.getElementById("operationsDecision").value;
    const recommendedAmount = document.getElementById("recommendedAmount").value;
    const currency = document.getElementById("recommendedCurrency").value.trim();
    if (decision === "RECOMMEND_REFUND"
        && (!Object.values(checks).every(Boolean) || !recommendedAmount || !currency)) {
        document.getElementById("casesStatus").textContent =
            "A refund recommendation requires all seven checks, an amount, and a currency.";
        button.disabled = false;
        return;
    }

    const body = {
        reviewer_name: document.getElementById("operationsReviewer").value.trim(),
        decision,
        checks,
        comments: document.getElementById("operationsComments").value.trim(),
        recommended_amount: recommendedAmount || null,
        currency: currency || null
    };

    try {
        const response = await fetch(
            `/api/cases/${encodeURIComponent(selectedCase.case_id)}/operations-review`,
            {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body)
            }
        );
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Unable to record operations review.");
        const reviewedCaseId = selectedCase.case_id;
        await loadCases();
        if (
            data.case?.case_status === "PENDING_FINANCE_APPROVAL"
            && data.case?.assigned_role === "FINANCE_APPROVER"
        ) {
            document.getElementById("casesStatus").textContent =
                `Refund recommendation submitted for ${reviewedCaseId}. The case is now pending Finance approval.`;
            document.getElementById("caseActionStatus").textContent =
                "Finance approval is ready below. The Finance approver must be different from the Operations reviewer.";
        } else {
            document.getElementById("casesStatus").textContent =
                `Operations review recorded for ${reviewedCaseId}.`;
        }
    } catch (error) {
        document.getElementById("casesStatus").textContent = error.message;
    } finally {
        button.disabled = false;
    }
});

document.getElementById("operationsDecision").addEventListener(
    "change",
    updateOperationsDecisionRouting
);

document.getElementById("financeApprovalForm").addEventListener("submit", async event => {
    event.preventDefault();
    if (!selectedCase) return;
    const button = event.currentTarget.querySelector("button");
    button.disabled = true;
    const decision = document.getElementById("financeDecision").value;
    const body = {
        approver_name: document.getElementById("financeApprover").value.trim(),
        decision,
        comments: document.getElementById("financeComments").value.trim(),
        approved_amount: document.getElementById("approvedAmount").value || null,
        currency: document.getElementById("approvedCurrency").value.trim() || null
    };

    if (decision === "APPROVE"
        && selectedCase.operations_review?.decision === "RECOMMEND_REFUND"
        && (!body.approved_amount || !body.currency)) {
        document.getElementById("casesStatus").textContent =
            "Finance approval requires an approved amount and currency.";
        button.disabled = false;
        return;
    }

    try {
        const response = await fetch(
            `/api/cases/${encodeURIComponent(selectedCase.case_id)}/finance-approval`,
            {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body)
            }
        );
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Unable to record finance decision.");
        document.getElementById("casesStatus").textContent =
            `${data.message} No financial action was executed.`;
        const approvedCaseId = selectedCase.case_id;
        await loadCases();
        document.getElementById("casesStatus").textContent =
            `${data.message} No financial action was executed for ${approvedCaseId}.`;
    } catch (error) {
        document.getElementById("casesStatus").textContent = error.message;
    } finally {
        button.disabled = false;
    }
});

document.getElementById("operationsPostingCorrectionForm")
    .addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedCase) return;
        const form = event.currentTarget;
        const button = form.querySelector("button");
        const postingIds = [...document.getElementById("duplicatePostingIds")
            .selectedOptions].map(option => option.value);
        const body = {
            reviewer_name: document.getElementById("postingCorrectionReviewer")
                .value.trim(),
            posting_ids: postingIds,
            duplicate_verified: document.getElementById("duplicateVerified")
                .checked,
            comments: document.getElementById("postingCorrectionComments")
                .value.trim(),
            evidence_refs: parseEvidenceRefs(
                document.getElementById("postingCorrectionEvidence").value
            )
        };
        button.disabled = true;
        try {
            const response = await fetch(
                `/api/cases/${encodeURIComponent(selectedCase.case_id)}/operations-posting-correction`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body)
                }
            );
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || "Unable to submit the correction recommendation.");
            const caseId = selectedCase.case_id;
            document.getElementById("casesStatus").textContent = data.message;
            await loadCases();
            document.getElementById("casesStatus").textContent =
                `${data.message} Case ${caseId} is routed to Finance.`;
        } catch (error) {
            document.getElementById("casesStatus").textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });

document.getElementById("financePostingCorrectionForm")
    .addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedCase) return;
        const button = event.currentTarget.querySelector("button");
        const body = {
            approver_name: document.getElementById("postingCorrectionApprover")
                .value.trim(),
            decision: document.getElementById("postingCorrectionDecision").value,
            comments: document.getElementById("financePostingCorrectionComments")
                .value.trim()
        };
        if (body.decision === "APPROVE" && !window.confirm(
            "Finance approval will remove only the selected rows from the local LMS_Postings.csv. Continue?"
        )) return;
        button.disabled = true;
        try {
            const response = await fetch(
                `/api/cases/${encodeURIComponent(selectedCase.case_id)}/finance-posting-correction`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body)
                }
            );
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || "Unable to record the Finance decision.");
            const caseId = selectedCase.case_id;
            await loadCases();
            document.getElementById("casesStatus").textContent =
                `${data.message} Case ${caseId} requires independent verification.`;
        } catch (error) {
            document.getElementById("casesStatus").textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });

document.getElementById("verifyCaseResolutionForm")
    .addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedCase) return;
        const button = event.currentTarget.querySelector("button");
        const body = {
            reviewer_name: document.getElementById("resolutionVerifier")
                .value.trim(),
            source_action_completed: document.getElementById("sourceActionCompleted")
                .checked,
            evidence_refs: parseEvidenceRefs(
                document.getElementById("resolutionEvidence").value
            ),
            comments: document.getElementById("resolutionComments").value.trim()
        };
        button.disabled = true;
        try {
            const response = await fetch(
                `/api/cases/${encodeURIComponent(selectedCase.case_id)}/verify-resolution`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body)
                }
            );
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || "Unable to verify case resolution.");
            const caseId = selectedCase.case_id;
            await loadCases();
            document.getElementById("casesStatus").textContent =
                `${data.message} Case ${caseId} is resolved.`;
        } catch (error) {
            document.getElementById("casesStatus").textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });

document.getElementById("verifyRefundForm")
    .addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedCase) return;
        const button = event.currentTarget.querySelector("button");
        const body = {
            reviewer_name: document.getElementById("refundVerifier").value.trim(),
            refund_reference: document.getElementById("refundReference")
                .value.trim(),
            settlement_verified: document.getElementById("refundSettlementCheck")
                .checked,
            accounting_verified: document.getElementById("refundAccountingCheck")
                .checked,
            evidence_refs: parseEvidenceRefs(
                document.getElementById("refundEvidence").value
            ),
            comments: document.getElementById("refundVerificationComments")
                .value.trim()
        };
        button.disabled = true;
        try {
            const response = await fetch(
                `/api/cases/${encodeURIComponent(selectedCase.case_id)}/verify-refund`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body)
                }
            );
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || "Unable to verify the refund.");
            const caseId = selectedCase.case_id;
            await loadCases();
            document.getElementById("casesStatus").textContent =
                `${data.message} Case ${caseId} is resolved.`;
        } catch (error) {
            document.getElementById("casesStatus").textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });

document.getElementById("verifyPostingCorrectionForm")
    .addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedCase) return;
        const button = event.currentTarget.querySelector("button");
        const body = {
            reviewer_name: document.getElementById("postingCorrectionVerifier")
                .value.trim(),
            comments: document.getElementById("postingCorrectionVerificationComments")
                .value.trim(),
            evidence_refs: parseEvidenceRefs(
                document.getElementById("postingCorrectionVerificationEvidence")
                    .value
            )
        };
        button.disabled = true;
        try {
            const response = await fetch(
                `/api/cases/${encodeURIComponent(selectedCase.case_id)}/verify-posting-correction`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body)
                }
            );
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || "Unable to verify the correction.");
            const caseId = selectedCase.case_id;
            await loadCases();
            document.getElementById("casesStatus").textContent =
                `${data.message} Case ${caseId} is resolved.`;
        } catch (error) {
            document.getElementById("casesStatus").textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });

document.getElementById("managerReviewForm")
    .addEventListener("submit", async event => {
        event.preventDefault();
        if (!selectedCase) return;
        const button = event.currentTarget.querySelector("button");
        const body = {
            manager_name: document.getElementById("operationsManager").value.trim(),
            decision: document.getElementById("managerDecision").value,
            comments: document.getElementById("managerComments").value.trim()
        };
        button.disabled = true;
        try {
            const response = await fetch(
                `/api/cases/${encodeURIComponent(selectedCase.case_id)}/manager-review`,
                {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(body)
                }
            );
            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || "Unable to submit Manager review.");
            const caseId = selectedCase.case_id;
            await loadCases();
            document.getElementById("casesStatus").textContent =
                `${data.message} Case ${caseId} is now ${data.case.case_status.replaceAll("_", " ").toLowerCase()}.`;
        } catch (error) {
            document.getElementById("casesStatus").textContent = error.message;
        } finally {
            button.disabled = false;
        }
    });

async function loadCaseAudit() {
    if (!selectedCase) return;
    const auditContainer = document.getElementById("caseAudit");
    auditContainer.textContent = "Loading audit history...";
    try {
        const response = await fetch(
            `/api/cases/${encodeURIComponent(selectedCase.case_id)}/audit`
        );
        const events = await response.json();
        if (!response.ok) throw new Error(events.detail || "Unable to load audit history.");
        auditContainer.replaceChildren();
        if (!events.length) {
            auditContainer.textContent = "No audit events have been recorded for this case.";
            return;
        }
        events.forEach(event => {
            const entry = document.createElement("div");
            entry.className = "audit-entry";
            const title = document.createElement("strong");
            title.textContent = event.action || "Case updated";
            const detail = document.createElement("span");
            detail.textContent = `${event.performed_by || "System"} · ${formatDate(event.timestamp)}`;
            const note = document.createElement("p");
            note.textContent = typeof event.details === "string"
                ? event.details
                : JSON.stringify(event.details || {});
            entry.append(title, detail, note);
            auditContainer.appendChild(entry);
        });
    } catch (error) {
        auditContainer.textContent = `Unable to load audit history: ${error.message}`;
    }
}

document.getElementById("loadAuditButton").addEventListener("click", loadCaseAudit);

loadLatestBatch();
if (new URLSearchParams(window.location.search).has("case_id")) {
    showView("cases");
}
