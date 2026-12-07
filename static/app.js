const state = {
  selectedTheme: "classic-gold",
  selectedFileName: "upload.csv",
  lastIssuedCert: null,
};

const $ = (id) => document.getElementById(id);

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function showAlert(msg, kind = "info") {
  const el = $("studio-alert");
  el.className = `alert mt-12 alert-${kind}`;
  el.textContent = msg;
  el.classList.remove("hidden");
}

function hideAlert() {
  $("studio-alert").classList.add("hidden");
}

function switchTab(tabName) {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });
  if (tabName === "registry") {
    loadRegistry();
    loadBatches();
  }
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, options);
  const contentType = res.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok && !(url.startsWith("/api/verify/") && res.status === 404)) {
    const errMsg = typeof data === "object" && data.error ? data.error : `Request failed (${res.status})`;
    throw new Error(errMsg);
  }
  return { status: res.status, data };
}

async function loadStatsAndEvents() {
  try {
    const [{ data: health }, { data: evData }] = await Promise.all([
      apiFetch("/api/health"),
      apiFetch("/api/events"),
    ]);
    const s = health.stats;
    $("stat-events").textContent = s.events;
    $("stat-batches").textContent = s.batches;
    $("stat-valid").textContent = s.valid_certificates;
    $("stat-revoked").textContent = s.revoked_certificates;

    const select = $("existing-event-select");
    select.innerHTML = "";
    if (!evData.events.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "No events created yet";
      select.appendChild(opt);
    } else {
      for (const ev of evData.events) {
        const opt = document.createElement("option");
        opt.value = ev.id;
        opt.textContent = `${ev.title} (${ev.issue_date}) — ${ev.certificate_count} certs`;
        select.appendChild(opt);
      }
    }
  } catch (err) {
    console.error(err);
  }
}

function getBulkPayloadFields() {
  const mode = document.querySelector('input[name="eventMode"]:checked').value;
  const csvText = $("csv-raw-preview").value.trim();
  if (!csvText) {
    throw new Error("Please upload a CSV file or click 'Load Sample CSV' first.");
  }
  const payload = {
    csv_text: csvText,
    filename: state.selectedFileName || "upload.csv",
  };
  if (mode === "existing") {
    const evId = $("existing-event-select").value;
    if (!evId) {
      throw new Error("No existing event selected. Switch to 'Create New Event'.");
    }
    payload.event_id = evId;
  } else {
    const title = $("event-title").value.trim();
    const org = $("organizer-name").value.trim();
    const issueDate = $("issue-date").value;
    if (!title || !org || !issueDate) {
      throw new Error("Please fill Event Name, Organizer, and Issue Date.");
    }
    payload.event_title = title;
    payload.organizer_name = org;
    payload.issue_date = issueDate;
    payload.theme = state.selectedTheme;
  }
  return payload;
}

async function previewCsv() {
  hideAlert();
  try {
    const mode = document.querySelector('input[name="eventMode"]:checked').value;
    const csvText = $("csv-raw-preview").value.trim();
    if (!csvText) {
      throw new Error("Please provide CSV content first.");
    }
    const body = { csv_text: csvText, filename: state.selectedFileName };
    if (mode === "existing" && $("existing-event-select").value) {
      body.event_id = $("existing-event-select").value;
    }

    const { data } = await apiFetch("/api/certificates/preview-csv", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });

    $("preview-summary").innerHTML = `
      <span class="badge badge-neutral">Total: ${data.total_rows}</span>
      <span class="badge badge-success">Valid: ${data.valid_count}</span>
      <span class="badge badge-warning">Skipped: ${data.skipped_count}</span>
      <span class="badge badge-danger">Errors: ${data.error_count}</span>
    `;

    const tbody = $("preview-tbody");
    tbody.innerHTML = "";
    const combined = [
      ...data.valid_rows.map((r) => ({ ...r, status: "valid", notes: r.department || "Ready to issue" })),
      ...data.issues.map((i) => ({
        row_number: i.row_number,
        status: i.kind,
        name: i.name || "—",
        email: i.email || "—",
        role: "—",
        notes: i.reason,
      })),
    ].sort((a, b) => a.row_number - b.row_number);

    for (const row of combined) {
      const badgeClass =
        row.status === "valid"
          ? "badge-success"
          : row.status === "skipped"
          ? "badge-warning"
          : "badge-danger";
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>#${row.row_number}</td>
        <td><span class="badge ${badgeClass}">${row.status.toUpperCase()}</span></td>
        <td>${escapeHtml(row.name)}</td>
        <td>${escapeHtml(row.email)}</td>
        <td>${escapeHtml(row.role)}</td>
        <td class="muted">${escapeHtml(row.notes)}</td>
      `;
      tbody.appendChild(tr);
    }

    $("preview-card").classList.remove("hidden");
  } catch (err) {
    showAlert(err.message, "danger");
  }
}

async function generateBulk() {
  hideAlert();
  const btn = $("btn-generate-bulk");
  btn.disabled = true;
  btn.textContent = "Generating PDFs...";
  try {
    const payload = getBulkPayloadFields();
    const { data } = await apiFetch("/api/certificates/bulk", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    const b = data.batch;
    $("batch-zip-link").href = data.zip_url;
    $("batch-result-summary").innerHTML = `
      <span class="badge badge-success">Generated: ${b.created_count} PDFs</span>
      <span class="badge badge-warning">Skipped: ${b.skipped_count}</span>
      <span class="badge badge-danger">Errors: ${b.error_count}</span>
      <span class="muted small"> Event: <strong>${escapeHtml(data.event.title)}</strong></span>
    `;

    const tbody = $("batch-result-tbody");
    tbody.innerHTML = "";
    for (const cert of data.created) {
      state.lastIssuedCert = cert;
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><code>${escapeHtml(cert.certificate_id)}</code></td>
        <td>
          <strong>${escapeHtml(cert.recipient_name)}</strong><br/>
          <span class="muted small">${escapeHtml(cert.recipient_email)}</span>
        </td>
        <td>${escapeHtml(cert.role)}</td>
        <td>
          <button type="button" class="btn btn-ghost btn-sm" data-qr-id="${escapeHtml(cert.certificate_id)}" data-qr-name="${escapeHtml(cert.recipient_name)}" data-verify-url="${escapeHtml(cert.verify_url)}">Show QR</button>
        </td>
        <td>
          <div class="btn-row">
            <a class="btn btn-secondary btn-sm" href="${escapeHtml(cert.pdf_url)}" target="_blank">PDF</a>
            <button type="button" class="btn btn-primary btn-sm" data-verify-direct="${escapeHtml(cert.verify_url)}">Verify</button>
          </div>
        </td>
      `;
      tbody.appendChild(tr);
    }

    $("batch-result-card").classList.remove("hidden");
    showAlert(`Batch #${b.id} completed: ${b.created_count} certificates generated with QR PDFs.`, "success");
    await loadStatsAndEvents();
  } catch (err) {
    showAlert(err.message, "danger");
  } finally {
    btn.disabled = false;
    btn.textContent = "Generate Certificates + QR PDFs";
  }
}

async function loadRegistry() {
  const q = $("registry-search").value.trim();
  const status = $("registry-status-filter").value;
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (status) params.set("status", status);

  const { data } = await apiFetch(`/api/certificates?${params.toString()}`);
  const tbody = $("registry-tbody");
  tbody.innerHTML = "";
  if (!data.certificates.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="muted">No certificates found.</td></tr>';
    return;
  }

  for (const cert of data.certificates) {
    state.lastIssuedCert = state.lastIssuedCert || cert;
    const isRevoked = cert.status === "REVOKED";
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><code>${escapeHtml(cert.certificate_id)}</code></td>
      <td>
        <strong>${escapeHtml(cert.recipient_name)}</strong><br/>
        <span class="muted small">${escapeHtml(cert.recipient_email)}</span>
      </td>
      <td>${escapeHtml(cert.event_title)}</td>
      <td>${escapeHtml(cert.role)}</td>
      <td>
        <span class="badge ${isRevoked ? "badge-danger" : "badge-success"}">${escapeHtml(cert.status)}</span>
      </td>
      <td>
        <div class="btn-row">
          <a class="btn btn-secondary btn-sm" href="${escapeHtml(cert.pdf_url)}" target="_blank">PDF</a>
          <button type="button" class="btn btn-ghost btn-sm" data-qr-id="${escapeHtml(cert.certificate_id)}" data-qr-name="${escapeHtml(cert.recipient_name)}" data-verify-url="${escapeHtml(cert.verify_url)}">QR</button>
          <button type="button" class="btn btn-primary btn-sm" data-verify-direct="${escapeHtml(cert.verify_url)}">Verify</button>
          <button type="button" class="btn ${isRevoked ? "btn-secondary" : "btn-danger"} btn-sm" data-toggle-status="${escapeHtml(cert.certificate_id)}" data-next-status="${isRevoked ? "VALID" : "REVOKED"}">
            ${isRevoked ? "Restore" : "Revoke"}
          </button>
        </div>
      </td>
    `;
    tbody.appendChild(tr);
  }
}

async function loadBatches() {
  const { data } = await apiFetch("/api/batches");
  const tbody = $("batches-tbody");
  tbody.innerHTML = "";
  if (!data.batches.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="muted">No batches uploaded yet.</td></tr>';
    return;
  }
  for (const b of data.batches) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>#${b.id}</td>
      <td>${escapeHtml(b.event_title)}</td>
      <td><code>${escapeHtml(b.filename)}</code></td>
      <td>
        <span class="badge badge-success">${b.created_count}</span> /
        <span class="badge badge-warning">${b.skipped_count}</span> /
        <span class="badge badge-danger">${b.error_count}</span>
      </td>
      <td class="muted small">${escapeHtml(b.created_at)}</td>
      <td><a class="btn btn-secondary btn-sm" href="/api/batches/${b.id}/download" download>ZIP</a></td>
    `;
    tbody.appendChild(tr);
  }
}

function parseCertInput(rawValue) {
  const trimmed = rawValue.trim();
  if (!trimmed) return { certId: "", sig: "" };
  try {
    if (trimmed.startsWith("http://") || trimmed.startsWith("https://") || trimmed.startsWith("/verify/")) {
      const url = trimmed.startsWith("/")
        ? new URL(trimmed, window.location.origin)
        : new URL(trimmed);
      const parts = url.pathname.split("/").filter(Boolean);
      const certId = parts[parts.length - 1] || "";
      const sig = url.searchParams.get("sig") || "";
      return { certId, sig };
    }
  } catch {
    // Fall through to raw ID parsing
  }
  const [idPart, queryPart] = trimmed.split("?");
  let sig = "";
  if (queryPart) {
    sig = new URLSearchParams(queryPart).get("sig") || "";
  }
  return { certId: idPart.trim(), sig };
}

async function runVerification(rawInput) {
  const { certId, sig } = parseCertInput(rawInput);
  if (!certId) return;

  const qs = sig ? `?sig=${encodeURIComponent(sig)}` : "";
  const { data } = await apiFetch(`/api/verify/${encodeURIComponent(certId)}${qs}`);
  const box = $("verify-result-box");
  box.classList.remove("hidden");

  let bannerClass = "verdict-invalid";
  let titleText = "FAKE / NOT FOUND";
  if (data.status === "VALID") {
    bannerClass = "verdict-valid";
    titleText = "VERIFIED ORIGINAL CERTIFICATE";
  } else if (data.status === "REVOKED") {
    bannerClass = "verdict-revoked";
    titleText = "CERTIFICATE REVOKED";
  } else if (data.status === "TAMPERED") {
    bannerClass = "verdict-invalid";
    titleText = "TAMPERED / FORGED SIGNATURE";
  }

  const c = data.certificate;
  const detailsHtml = c
    ? `
      <div class="detail-grid">
        <div class="detail-item"><div class="detail-label">Recipient</div><div class="detail-val">${escapeHtml(c.recipient_name)}</div></div>
        <div class="detail-item"><div class="detail-label">Certificate ID</div><div class="detail-val"><code>${escapeHtml(c.certificate_id)}</code></div></div>
        <div class="detail-item"><div class="detail-label">Event</div><div class="detail-val">${escapeHtml(c.event_title)}</div></div>
        <div class="detail-item"><div class="detail-label">Organizer</div><div class="detail-val">${escapeHtml(c.organizer_name)}</div></div>
        <div class="detail-item"><div class="detail-label">Role / Award</div><div class="detail-val">${escapeHtml(c.role)}${c.department ? " — " + escapeHtml(c.department) : ""}</div></div>
        <div class="detail-item"><div class="detail-label">Issue Date</div><div class="detail-val">${escapeHtml(c.issue_date)}</div></div>
        <div class="detail-item"><div class="detail-label">HMAC Integrity</div><div class="detail-val">${data.hmac_valid ? "Passed" : "Failed"}</div></div>
        <div class="detail-item"><div class="detail-label">QR Signature</div><div class="detail-val">${data.signature_match === null ? "Not Provided (ID Lookup)" : data.signature_match ? "Verified Match" : "Mismatch"}</div></div>
      </div>
      ${c.revoke_reason ? `<div class="alert alert-danger mt-12">Revocation Reason: ${escapeHtml(c.revoke_reason)}</div>` : ""}
      <div class="btn-row mt-12">
        <a class="btn btn-secondary btn-sm" href="${escapeHtml(c.pdf_url)}" target="_blank">Download Official PDF</a>
      </div>
    `
    : "";

  box.innerHTML = `
    <div class="verdict-banner ${bannerClass}">
      <div>
        <div class="verdict-title">${titleText}</div>
        <div>${escapeHtml(data.message)}</div>
      </div>
      <span class="badge ${data.verified ? "badge-success" : "badge-danger"}">${escapeHtml(data.status)}</span>
    </div>
    ${detailsHtml}
  `;

  $("api-test-id").value = certId + (sig ? `?sig=${sig}` : "");
}

function openQrModal(certId, recipientName, verifyUrl) {
  $("qr-modal-title").textContent = `${certId} — ${recipientName}`;
  $("qr-modal-body").innerHTML = `
    <img src="/api/certificates/${encodeURIComponent(certId)}/qr" alt="QR code for ${escapeHtml(certId)}" />
    <p class="muted small mt-12" style="word-break: break-all;">${escapeHtml(verifyUrl)}</p>
    <div class="btn-row" style="justify-content: center;">
      <button type="button" class="btn btn-primary btn-sm" id="modal-open-verify">Open Public Verifier</button>
    </div>
  `;
  $("modal-open-verify").addEventListener("click", () => {
    $("qr-modal").classList.add("hidden");
    switchTab("verify");
    $("verify-input").value = verifyUrl;
    runVerification(verifyUrl);
  });
  $("qr-modal").classList.remove("hidden");
}

function initEvents() {
  // Default issue date = today
  $("issue-date").value = new Date().toISOString().slice(0, 10);

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  $("brand-home").addEventListener("click", () => switchTab("studio"));

  document.querySelectorAll('input[name="eventMode"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      const isNew = radio.value === "new" && radio.checked;
      $("new-event-fields").classList.toggle("hidden", !isNew);
      $("existing-event-fields").classList.toggle("hidden", isNew);
    });
  });

  $("theme-grid").addEventListener("click", (e) => {
    const chip = e.target.closest(".theme-chip");
    if (!chip) return;
    document.querySelectorAll(".theme-chip").forEach((c) => c.classList.remove("active"));
    chip.classList.add("active");
    state.selectedTheme = chip.dataset.theme;
  });

  // File dropzone
  const dz = $("csv-dropzone");
  const fileInput = $("csv-file-input");
  dz.addEventListener("click", () => fileInput.click());
  dz.addEventListener("dragover", (e) => {
    e.preventDefault();
    dz.classList.add("dragover");
  });
  dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
  dz.addEventListener("drop", async (e) => {
    e.preventDefault();
    dz.classList.remove("dragover");
    const file = e.dataTransfer.files[0];
    if (file) await handleCsvFile(file);
  });
  fileInput.addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (file) await handleCsvFile(file);
  });

  async function handleCsvFile(file) {
    state.selectedFileName = file.name;
    $("selected-file-pill").textContent = `${file.name} (${Math.max(1, Math.round(file.size / 1024))} KB)`;
    $("selected-file-pill").classList.remove("hidden");
    $("csv-raw-preview").value = await file.text();
  }

  $("btn-load-sample").addEventListener("click", async () => {
    const res = await fetch("/api/sample-csv");
    const text = await res.text();
    state.selectedFileName = "sample_students.csv";
    $("selected-file-pill").textContent = "sample_students.csv (Loaded)";
    $("selected-file-pill").classList.remove("hidden");
    $("csv-raw-preview").value = text;
    await previewCsv();
  });

  $("btn-preview-csv").addEventListener("click", previewCsv);
  $("btn-generate-bulk").addEventListener("click", generateBulk);

  $("btn-refresh-registry").addEventListener("click", () => {
    loadRegistry();
    loadBatches();
  });
  $("registry-search").addEventListener("input", () => loadRegistry());
  $("registry-status-filter").addEventListener("change", () => loadRegistry());

  // Delegated actions in tables
  document.body.addEventListener("click", async (e) => {
    const qrBtn = e.target.closest("[data-qr-id]");
    if (qrBtn) {
      openQrModal(qrBtn.dataset.qrId, qrBtn.dataset.qrName, qrBtn.dataset.verifyUrl);
      return;
    }

    const verifyBtn = e.target.closest("[data-verify-direct]");
    if (verifyBtn) {
      const targetUrl = verifyBtn.dataset.verifyDirect;
      switchTab("verify");
      $("verify-input").value = targetUrl;
      await runVerification(targetUrl);
      return;
    }

    const toggleBtn = e.target.closest("[data-toggle-status]");
    if (toggleBtn) {
      const certId = toggleBtn.dataset.toggleStatus;
      const nextStatus = toggleBtn.dataset.nextStatus;
      const reason =
        nextStatus === "REVOKED"
          ? window.prompt("Optional revocation reason:", "Issued in error / superseded") ?? ""
          : "";
      await apiFetch(`/api/certificates/${encodeURIComponent(certId)}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: nextStatus, reason }),
      });
      await Promise.all([loadRegistry(), loadStatsAndEvents()]);
    }
  });

  $("qr-modal-close").addEventListener("click", () => $("qr-modal").classList.add("hidden"));
  $("qr-modal").addEventListener("click", (e) => {
    if (e.target === $("qr-modal")) $("qr-modal").classList.add("hidden");
  });

  $("verify-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await runVerification($("verify-input").value);
  });

  $("btn-demo-fake").addEventListener("click", async () => {
    const fakeId = "CERT-2026-FAKE9999";
    $("verify-input").value = fakeId;
    await runVerification(fakeId);
  });

  $("btn-demo-tamper").addEventListener("click", async () => {
    const baseId = state.lastIssuedCert?.certificate_id || "CERT-2026-00000000";
    const tampered = `${baseId}?sig=DEADBEEF0000`;
    $("verify-input").value = tampered;
    await runVerification(tampered);
  });

  // Optional browser BarcodeDetector for QR image upload
  $("qr-image-scan").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const note = $("qr-scan-note");
    if (!("BarcodeDetector" in window)) {
      note.textContent = "Your browser does not support native BarcodeDetector. Please paste the Certificate ID or QR URL directly.";
      return;
    }
    try {
      const detector = new BarcodeDetector({ formats: ["qr_code"] });
      const bitmap = await createImageBitmap(file);
      const codes = await detector.detect(bitmap);
      if (!codes.length) {
        note.textContent = "No QR code detected in the selected image.";
        return;
      }
      const value = codes[0].rawValue;
      note.textContent = `Detected QR payload: ${value}`;
      $("verify-input").value = value;
      await runVerification(value);
    } catch (err) {
      note.textContent = `QR scan failed: ${err.message}`;
    }
  });

  $("btn-run-api-test").addEventListener("click", async () => {
    const raw = $("api-test-id").value.trim();
    if (!raw) return;
    const { certId, sig } = parseCertInput(raw);
    const qs = sig ? `?sig=${encodeURIComponent(sig)}` : "";
    const endpoint = `/api/verify/${encodeURIComponent(certId)}${qs}`;
    const res = await fetch(endpoint);
    const json = await res.json();
    $("api-response-output").textContent =
      `// GET ${endpoint}\n// HTTP ${res.status}\n` + JSON.stringify(json, null, 2);
  });
}

async function boot() {
  initEvents();
  await loadStatsAndEvents();

  // Handle direct QR scan routes like /verify/CERT-2026-XXXX?sig=...
  const path = window.location.pathname;
  if (path === "/verify" || path.startsWith("/verify/")) {
    switchTab("verify");
    if (path.startsWith("/verify/")) {
      const fullTarget = window.location.pathname + window.location.search;
      $("verify-input").value = fullTarget;
      await runVerification(fullTarget);
    }
  }
}

boot();
