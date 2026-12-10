
/**
 * @file popup.js
 * @description Frontend-to-Backend integration and local model switching logic
 *              for the CIS6550 Privacy-Preserving Prompt Protection extension.
 *
 * @modified_by Myunghee Jung
 * @updates
 *  - Connected UI actions (/api/mask, /api/chat) to the local FastAPI backend.
 *  - Implemented dynamic local LLM model selection (Llama 3.2, Qwen 2.5, Mistral)
 *    with automatic re-generation and backend model verification (data.model_used).
 *  - Added latency tracking and error handling for offline/unpulled Ollama models.
 *
 * @optimized_by Jingke Liang
 * @updates
 *  - Added latency display for masking and generation steps.
 *  - Improved API error handling, response validation, and UI state management.
 *  - Separated original prompt PII mappings from generated response PII mappings.
 *  - Ensured all LLM requests use masked prompts regardless of display settings.
 *  - Removed unnecessary local storage operations.
 *  - Enabled instant response with human-readable generated values.
 */

// Backend API
const API = "http://127.0.0.1:8000";

// Application state
let selectedModel = "llama3.2:3b";
// let selectedModel = "qwen2.5:latest";

let originalText = "";
let maskedText = "";

let mappings = {};          // PII detected in original prompt
let generatedMappings = {}; // Newly detected PII in LLM response

let maskedReply = "";       // Masked generated response
let isGenerating = false;

// DOM elements
const elements = {
    prompt: document.getElementById("prompt"),
    analyze: document.getElementById("analyze"),
    generate: document.getElementById("generate"),
    details: document.getElementById("details"),
    detailsPanel: document.getElementById("details-panel"),
    detectedItems: document.getElementById("detected-items"),
    warningCount: document.getElementById("warning-count"),
    warningMessage: document.getElementById("warning-message"),
    maskedText: document.getElementById("masked-text"),

    responseSection: document.getElementById("response-section"),
    responseText: document.getElementById("response-text"),
    latency: document.getElementById("latency"),
    status: document.getElementById("status")
};

// Initial UI state
elements.generate.disabled = true;


// Select local LLM model
document.querySelectorAll(".model-selector button").forEach(button => {
    button.addEventListener("click", async () => {
        if (button.dataset.model === selectedModel || isGenerating) return;

        document.querySelectorAll(".model-selector button")
            .forEach(b => b.classList.remove("active"));

        button.classList.add("active");
        selectedModel = button.dataset.model;

        showStatus(`Selected model: ${button.textContent.trim()}`);

        // Re-generate response using the newly selected model
        if (maskedText) {
            await generateAlternative();
        }
    });
});

// Reusable POST helper with improved error handling
async function post(endpoint, body) {
    let response;

    try {
        response = await fetch(`${API}${endpoint}`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify(body)
        });
    } catch (error) {
        throw new Error(
            "Cannot connect to the backend. Check whether FastAPI is running."
        );
    }

    // Safely parse response
    const rawResponse = await response.text();

    let data;

    try {
        data = rawResponse ? JSON.parse(rawResponse) : {};
    } catch {
        throw new Error(
            `Backend returned an invalid response (HTTP ${response.status}).`
        );
    }

    if (!response.ok) {
        const detail = typeof data.detail === "string"
            ? data.detail
            : JSON.stringify(data.detail || data);

        throw new Error(
            `HTTP ${response.status}: ${detail || "Backend request failed."}`
        );
    }

    return data;
}

// Restore only newly generated PII identified by the backend
function restoreGeneratedValues(text) {
    let result = text;

    for (const [placeholder, original] of Object.entries(generatedMappings)) {
        if (
            typeof placeholder === "string" &&
            typeof original === "string" &&
            placeholder.length > 0
        ) {
            result = result.split(placeholder).join(original);
        }
    }

    return result;
}

// Prompt preview always displays masked text
function updatePromptDisplay() {
    elements.maskedText.textContent = maskedText;
}

// Update generated response according to toggle state
function updateResponseDisplay() {
    if (!maskedReply) {
        elements.responseText.textContent = "";
        return;
    }

    elements.responseText.textContent = restoreGeneratedValues(maskedReply);
        
}

// Step 1: Analyze and mask sensitive PII via /api/mask
elements.analyze.addEventListener("click", async () => {
    const text = elements.prompt.value.trim();

    if (!text) {
        showStatus("Please enter a prompt.");
        return;
    }

    if (isGenerating) return;

    elements.analyze.disabled = true;
    elements.analyze.textContent = "Analyzing...";

    // Disable generation until analysis succeeds
    elements.generate.disabled = true;

    // Clear previous analysis and generated response
    originalText = "";
    maskedText = "";

    mappings = {};
    generatedMappings = {};
    maskedReply = "";

    elements.maskedText.textContent = "";
    elements.responseText.textContent = "";
    elements.responseSection.classList.add("hidden");


    try {
        const data = await post("/api/mask", { text });

        if (typeof data.masked_text !== "string") {
            throw new Error("Backend did not return a valid masked prompt.");
        }

        // Preserve original and masked versions separately
        originalText = text;
        maskedText = data.masked_text;
        mappings = data.mappings || {};

        // Update PII risk summary
        const items = data.detected_items || [];

        // Check that detected original PII values are absent from masked text (using word boundaries)
        const remainingPII = Object.values(mappings).filter(value => {
            if (typeof value !== "string" || !value.trim()) return false;
            const trimmed = value.trim();
            // Skip single-character false-positive checks
            if (trimmed.length <= 1) return false;

            const escaped = trimmed.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
            const boundaryRegex = new RegExp(`\\b${escaped}\\b`);
            return boundaryRegex.test(maskedText);
        });

        if (remainingPII.length > 0) {
            maskedText = "";
            mappings = {};

            throw new Error(
                "Masking validation failed. Detected original PII remains in the masked prompt."
            );
        }

        elements.warningCount.textContent =
            `Warnings: ${items.length}`;

        elements.warningMessage.textContent =
            items.length
                ? `${items.length} potential privacy risks identified in this prompt.`
                : "No potential privacy risks identified.";

        // Always display masked prompt
        updatePromptDisplay();

        // Display detected entities
        elements.detectedItems.replaceChildren();

        items.forEach(item => {
            const p = document.createElement("p");

            p.textContent = typeof item === "string"
                ? item
                : `${item.type}: "${item.value}" → ${item.placeholder}`;

            elements.detectedItems.appendChild(p);
        });

        if (!items.length) {
            elements.detectedItems.textContent =
                "No sensitive information detected.";
        }

        // Enable generation after successful analysis
        elements.generate.disabled = false;

        showStatus(
            `Analysis completed (${data.latency_ms ?? "N/A"} ms).`
        );

    } catch (error) {
        maskedText = "";
        mappings = {};
        generatedMappings = {};
        maskedReply = "";

        elements.generate.disabled = true;

        showStatus(`Analysis failed: ${error.message}`);

    } finally {
        elements.analyze.disabled = false;
        elements.analyze.textContent = "Analyze Prompt";
    }
});

// Toggle masked prompt & detected entity details
elements.details.addEventListener("click", () => {
    elements.detailsPanel.classList.toggle("hidden");

    elements.details.textContent =
        elements.detailsPanel.classList.contains("hidden")
            ? "Show Details"
            : "Hide Details";
});

// Step 2: Generate privacy-preserving alternative via /api/chat
async function generateAlternative() {
    if (!maskedText || isGenerating) return;

    isGenerating = true;

    elements.generate.disabled = true;
    elements.generate.textContent = "Generating...";

    showStatus(`Generating response with ${selectedModel}...`);

    try {
        // Always send masked prompt to the local LLM.
        // Original text and original PII mappings are never included.
        const data = await post("/api/chat", {
            masked_text: maskedText,
            model: selectedModel
        });

        if (typeof data.masked_reply !== "string") {
            throw new Error("Backend did not return a valid generated response.");
        }

        // Verify actual model executed by backend
        const verifiedModel = data.model_used || selectedModel;

        // Store masked generated response in memory
        maskedReply = data.masked_reply;

        // Store only newly generated PII mappings
        // Never use original prompt mappings for restoration
        generatedMappings =
            data.generated_mappings &&
            typeof data.generated_mappings === "object" &&
            !Array.isArray(data.generated_mappings)
                ? data.generated_mappings
                : {};

        // Display according to toggle state
        updateResponseDisplay();

        elements.latency.textContent =
            `Model: ${verifiedModel} | Latency: ${data.latency_ms ?? "N/A"} ms`;

        elements.responseSection.classList.remove("hidden");

        showStatus(`Alternative generated using ${verifiedModel}.`);

    } catch (error) {
        showStatus(`Generation failed: ${error.message}`);

    } finally {
        isGenerating = false;
        elements.generate.disabled = !maskedText;
        elements.generate.textContent = "Generate Alternatives";
    }
}

// Generate alternative button
elements.generate.addEventListener("click", generateAlternative);

// Live execution status
function showStatus(text) {
    elements.status.textContent = text;
}

// Close extension popup cleanly
document.getElementById("close-btn")?.addEventListener("click", () => {
    window.close();
});
