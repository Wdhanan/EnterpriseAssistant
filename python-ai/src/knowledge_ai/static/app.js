const tenantInput = document.querySelector("#tenantId");
const serviceState = document.querySelector("#serviceState");
const serviceStateText = document.querySelector("#serviceStateText");
const uploadForm = document.querySelector("#uploadForm");
const uploadButton = document.querySelector("#uploadButton");
const uploadMessage = document.querySelector("#uploadMessage");
const pdfInput = document.querySelector("#pdfFile");
const dropzone = document.querySelector("#dropzone");
const fileName = document.querySelector("#fileName");
const searchForm = document.querySelector("#searchForm");
const searchButton = document.querySelector("#searchButton");
const answerButton = document.querySelector("#answerButton");
const searchQuery = document.querySelector("#searchQuery");
const resultLimit = document.querySelector("#resultLimit");
const answerLimit = document.querySelector("#answerLimit");
const searchSummary = document.querySelector("#searchSummary");
const summaryBadge = document.querySelector("#summaryBadge");
const resultsContainer = document.querySelector("#results");

function showMessage(element, message, state = "") {
  element.textContent = message;
  element.dataset.state = state;
}

function setStep(step, state, message) {
  const element = document.querySelector(`[data-step="${step}"]`);
  if (!element) {
    return;
  }
  element.dataset.state = state;
  element.querySelector(".step-state").textContent = message;
}

function resetSteps() {
  for (const step of ["upload", "extract", "chunk", "embed"]) {
    setStep(step, "", "Wartet");
  }
}

function getErrorMessage(error) {
  return error instanceof Error ? error.message : "Ein unbekannter Fehler ist aufgetreten.";
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, options);
  const responseText = await response.text();
  let payload = {};

  if (responseText) {
    try {
      payload = JSON.parse(responseText);
    } catch {
      payload = { detail: responseText };
    }
  }

  if (!response.ok) {
    const detail = payload.detail;
    const message = typeof detail === "string"
      ? detail
      : Array.isArray(detail)
        ? detail.map((issue) => issue.msg || "Ungueltige Eingabe").join("; ")
        : `Anfrage fehlgeschlagen (HTTP ${response.status}).`;
    throw new Error(message);
  }
  return payload;
}

function tenantQuery(tenantId) {
  if (!tenantId) {
    throw new Error("Bitte zuerst eine Tenant-ID eingeben.");
  }
  return `tenant_id=${encodeURIComponent(tenantId)}`;
}

async function checkService() {
  try {
    const response = await fetch("/health");
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    serviceState.dataset.state = "online";
    serviceStateText.textContent = "AI-Service verbunden";
  } catch {
    serviceState.dataset.state = "offline";
    serviceStateText.textContent = "AI-Service nicht erreichbar";
  }
}

function formatBytes(bytes) {
  if (bytes < 1024 * 1024) {
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function selectFile(file) {
  if (!file) {
    return;
  }
  fileName.textContent = `${file.name} · ${formatBytes(file.size)}`;
}

function renderResults(searchResponse) {
  resultsContainer.replaceChildren();
  summaryBadge.textContent = "RRF";
  const hits = searchResponse.results;
  searchSummary.querySelector("span").textContent = hits.length
    ? `${hits.length} Treffer · Modell ${searchResponse.model_name}`
    : "Keine Treffer fuer diese Anfrage";

  const fragment = document.createDocumentFragment();
  hits.forEach((hit, index) => {
    const card = document.createElement("article");
    card.className = "result-card";

    const header = document.createElement("div");
    header.className = "result-header";
    const title = document.createElement("h3");
    title.className = "result-title";
    title.textContent = hit.original_filename;
    const resultNumber = document.createElement("span");
    resultNumber.className = "result-index";
    resultNumber.textContent = `TREFFER ${String(index + 1).padStart(2, "0")}`;
    header.append(title, resultNumber);

    const snippet = document.createElement("p");
    snippet.className = "result-text";
    snippet.textContent = hit.text;

    const footer = document.createElement("div");
    footer.className = "result-footer";
    const source = document.createElement("span");
    source.className = "result-tag source";
    const pageLabel = hit.source_pages.length === 1 ? "Seite" : "Seiten";
    source.textContent = `${pageLabel} ${hit.source_pages.join(", ")}`;
    footer.append(source);
    footer.append(createTag(`Chunk ${hit.chunk_index}`));
    footer.append(createTag(`Hybrid ${hit.score.toFixed(4)}`));
    if (hit.vector_rank !== null) {
      footer.append(createTag(`Vektor #${hit.vector_rank}`));
    }
    if (hit.lexical_rank !== null) {
      footer.append(createTag(`Volltext #${hit.lexical_rank}`));
    }

    card.append(header, snippet, footer);
    fragment.append(card);
  });
  resultsContainer.append(fragment);
}

function renderAnswer(answerResponse) {
  resultsContainer.replaceChildren();
  summaryBadge.textContent = "RAG";
  searchSummary.querySelector("span").textContent =
    `Antwort · Modell ${answerResponse.model_name}`;

  const fragment = document.createDocumentFragment();
  const answerCard = document.createElement("article");
  answerCard.className = "answer-card";
  const answerHeading = document.createElement("h3");
  answerHeading.textContent = "Antwort";
  const answerText = document.createElement("p");
  answerText.className = "answer-text";
  answerText.textContent = answerResponse.answer;
  answerCard.append(answerHeading, answerText);

  if (answerResponse.sources.length) {
    const sourcesHeading = document.createElement("h3");
    sourcesHeading.className = "sources-heading";
    sourcesHeading.textContent = "An das Modell uebergebene Quellen";
    answerCard.append(sourcesHeading);

    for (const source of answerResponse.sources) {
      const sourceCard = document.createElement("article");
      sourceCard.className = "answer-source";
      const sourceHeader = document.createElement("div");
      sourceHeader.className = "result-header";
      const sourceTitle = document.createElement("h4");
      sourceTitle.className = "result-title";
      sourceTitle.textContent = source.original_filename;
      const citation = document.createElement("span");
      citation.className = "result-index";
      citation.textContent = `[${source.citation_id}]`;
      sourceHeader.append(sourceTitle, citation);

      const sourceDetails = document.createElement("p");
      sourceDetails.className = "answer-source-details";
      const pageLabel = source.source_pages.length === 1 ? "Seite" : "Seiten";
      sourceDetails.textContent =
        `${pageLabel} ${source.source_pages.join(", ")} · Chunk ${source.chunk_index}`;

      const sourceText = document.createElement("p");
      sourceText.className = "answer-source-text";
      sourceText.textContent = source.text;
      sourceCard.append(sourceHeader, sourceDetails, sourceText);
      answerCard.append(sourceCard);
    }
  }

  fragment.append(answerCard);
  resultsContainer.append(fragment);
}

function createTag(label) {
  const tag = document.createElement("span");
  tag.className = "result-tag";
  tag.textContent = label;
  return tag;
}

pdfInput.addEventListener("change", () => selectFile(pdfInput.files[0]));

for (const eventName of ["dragenter", "dragover"]) {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropzone.dataset.dragging = "true";
  });
}

for (const eventName of ["dragleave", "drop"]) {
  dropzone.addEventListener(eventName, (event) => {
    event.preventDefault();
    delete dropzone.dataset.dragging;
  });
}

dropzone.addEventListener("drop", (event) => {
  const file = event.dataTransfer.files[0];
  if (file) {
    const transfer = new DataTransfer();
    transfer.items.add(file);
    pdfInput.files = transfer.files;
    selectFile(file);
  }
});

uploadForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  resetSteps();
  showMessage(uploadMessage, "");

  const file = pdfInput.files[0];
  if (!file) {
    showMessage(uploadMessage, "Bitte zuerst ein PDF auswaehlen.", "error");
    return;
  }

  let activeStep = "upload";
  uploadButton.disabled = true;
  try {
    const tenantId = tenantInput.value.trim();
    if (!tenantId) {
      throw new Error("Bitte zuerst eine Tenant-ID eingeben.");
    }

    setStep("upload", "running", "Laedt hoch ...");
    const formData = new FormData();
    formData.append("tenant_id", tenantId);
    formData.append("file", file);
    const document = await requestJson("/api/v1/documents", {
      method: "POST",
      body: formData,
    });
    setStep("upload", "done", "Abgeschlossen");

    const documentId = encodeURIComponent(document.id);
    const tenant = tenantQuery(tenantId);
    const stages = [
      {
        key: "extract",
        label: "Extrahiere PDF-Text ...",
        url: `/api/v1/documents/${documentId}/extract?${tenant}`,
      },
      {
        key: "chunk",
        label: "Erzeuge Text-Chunks ...",
        url: `/api/v1/documents/${documentId}/chunk?${tenant}`,
      },
      {
        key: "embed",
        label: "Erzeuge lokale Embeddings ...",
        url: `/api/v1/documents/${documentId}/embed?${tenant}`,
      },
    ];

    let embeddingSummary = null;
    for (const stage of stages) {
      activeStep = stage.key;
      setStep(stage.key, "running", stage.label);
      const result = await requestJson(stage.url, { method: "POST" });
      setStep(stage.key, "done", "Abgeschlossen");
      if (stage.key === "embed") {
        embeddingSummary = result;
      }
    }

    showMessage(
      uploadMessage,
      `${document.original_filename} ist indexiert: ${embeddingSummary.embedded_chunk_count} Chunks, ${embeddingSummary.dimension} Dimensionen.`,
      "success",
    );
  } catch (error) {
    setStep(activeStep, "error", "Fehlgeschlagen");
    showMessage(uploadMessage, getErrorMessage(error), "error");
  } finally {
    uploadButton.disabled = false;
  }
});

searchForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  resultsContainer.replaceChildren();
  searchButton.disabled = true;
  searchSummary.querySelector("span").textContent = "Suche laeuft ...";

  try {
    const response = await requestJson("/api/v1/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tenant_id: tenantInput.value.trim(),
        query: searchQuery.value.trim(),
        limit: Number(resultLimit.value),
      }),
    });
    renderResults(response);
  } catch (error) {
    searchSummary.querySelector("span").textContent = "Suche fehlgeschlagen";
    const message = document.createElement("p");
    message.className = "message";
    message.dataset.state = "error";
    message.textContent = getErrorMessage(error);
    resultsContainer.append(message);
  } finally {
    searchButton.disabled = false;
  }
});

answerButton.addEventListener("click", async () => {
  resultsContainer.replaceChildren();
  searchButton.disabled = true;
  answerButton.disabled = true;
  searchSummary.querySelector("span").textContent = "Antwort wird erstellt ...";

  try {
    const response = await requestJson("/api/v1/answers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tenant_id: tenantInput.value.trim(),
        question: searchQuery.value.trim(),
        limit: Number(answerLimit.value),
      }),
    });
    renderAnswer(response);
  } catch (error) {
    searchSummary.querySelector("span").textContent = "Antwort fehlgeschlagen";
    const message = document.createElement("p");
    message.className = "message";
    message.dataset.state = "error";
    message.textContent = getErrorMessage(error);
    resultsContainer.append(message);
  } finally {
    searchButton.disabled = false;
    answerButton.disabled = false;
  }
});

checkService();
