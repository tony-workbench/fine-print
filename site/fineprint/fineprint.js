/* Fine Print page: two-pane reader (original left, clause cards right), page register, corrections, compare,
   batch review, question export, reminders (.ics), optional Subscription Finder link, and purge. */
(function () {
  "use strict";
  const { el, put, badge, api, raw, drafts, evidenceList, missingList, envelopeFooter, showError, session } = window.DK;
  DK.header("fineprint");
  DK.footer();
  const out = document.getElementById("out");
  const form = document.getElementById("own");
  drafts.bind("fineprint", form);

  const LABELS = { to_check: "To check", to_confirm: "To confirm", to_verify: "To verify", partial: "Some pages unread",
    no_flags: "No clause flagged", negated: "Does not apply here", ok: "Done", needs_input: "Needs your input" };
  const TONES = { to_check: "info", to_confirm: "warn", to_verify: "warn", partial: "warn", no_flags: "info", negated: "off", ok: "ok", needs_input: "warn" };
  function sbadge(status) { return el("span", { class: "badge " + (TONES[status] || "info"), role: "status" }, LABELS[status] || status); }

  let state = { result: null, doc: null, selected: null };

  function download(name, text, type) {
    const a = el("a", { href: URL.createObjectURL(new Blob([text], { type })), download: name });
    document.body.append(a); a.click(); a.remove();
  }
  function b64(file) {
    return new Promise((ok, bad) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1]); r.onerror = bad; r.readAsDataURL(file); });
  }
  function busy(msg) { out.replaceChildren(el("p", { class: "muted", role: "status" }, msg)); }

  /* ---------------- review ---------------- */
  async function review(payload) {
    busy("Reading the pages…");
    try {
      const r = await api("POST", "/clauses/review", payload, "review_clauses");
      await show(r);
    } catch (e) { showError(out, e); }
  }

  async function show(r, changes) {
    const d = await api("POST", "/fineprint/document", { document_ref: r.data.document_ref, version: r.data.document_version }, "read_document");
    state = { result: r, doc: d, selected: null };
    const params = new URLSearchParams(location.search);
    params.set("doc", r.data.document_ref);
    history.replaceState(null, "", "?" + params.toString());
    render(changes);
  }

  function render(changes) {
    const r = state.result, d = r.data;
    // an attachment already named under "Still needed" is not said a second time
    const loose = d.missing_attachments.filter((m) => !(r.missing || []).some((x) => (x.reason || "").includes(m.note.replace(/\.$/, ""))));
    const top = el("section", { class: "panel", "aria-labelledby": "res-h" },
      el("h2", { id: "res-h" }, d.document_title),
      d.cards.length ? el("p", { class: "answer" }, d.cards.length + (d.cards.length === 1 ? " thing" : " things") + " to check") : null,
      el("p", {}, sbadge(r.status), " ", d.cards.length ? [...new Set(d.cards.map((c) => c.type_label))].join(" · ") : d.summary),
      d.fictional ? el("p", { class: "muted small" }, "Fictional sample document.") : null,
      r.stale ? el("div", { class: "notice warn" }, "This result is out of date: " + (r.stale_reason || "")) : null,
      changes ? changesBox(changes) : null,
      registerBox(d), missingList(r.missing),
      loose.length ? el("div", { class: "notice warn" }, loose.map((m) => el("p", {}, m.note + " Add it as a file and run the review again."))) : null,
      d.conflicts.length ? el("div", { class: "notice warn" }, el("strong", {}, "Passages that change or contradict each other (both shown on the cards):"),
        el("ul", {}, d.conflicts.map((c) => el("li", {}, c.detail + " Pages " + c.pages.join(" and ") + ".")))) : null);
    const cards = el("div", { class: "cards-pane", role: "group", "aria-label": "Clause cards" },
      d.cards.length ? d.cards.map((c) => cardView(c, false)) : el("p", {}, "No clause of the eight kinds was flagged in the pages read. That does not mean the document has none on unread pages."),
      d.negated.length ? el("details", {}, el("summary", {}, d.negated.length + " passage(s) that say a clause does not apply"),
        d.negated.map((c) => cardView(c, true))) : null);
    const reader = el("div", { class: "grid wide-left reader" },
      el("div", {}, el("h3", {}, "Original"), el("div", { class: "doc", id: "doc", tabindex: "0", "aria-label": "Original document text" })),
      el("div", {}, el("h3", {}, "Clause cards"), cards));
    const tools = toolsPanel();
    out.replaceChildren(top, el("section", { class: "panel" }, reader), tools,
      el("section", { class: "panel" }, el("details", {}, el("summary", {}, "Evidence (" + r.evidence.length + ")"), evidenceList(r.evidence)),
        el("p", { class: "muted small" }, "Quotes checked against the original: " + (d.verification.accepted_as_is + d.verification.relocated) +
          " as proposed or relocated; proposals dropped because the quote was not in the text: " + d.verification.dropped_not_verbatim +
          ". Pages sent to the model: " + (d.processing.pages_sent_to_model.join(", ") || "none") + "; reused: " + (d.processing.pages_reused_from_cache.join(", ") || "none") + "."),
        el("p", { class: "muted small" }, "Billing: " + d.billing.note), el("p", { class: "muted small" }, d.disclaimer), envelopeFooter(r)));
    renderDoc();
  }

  function changesBox(c) {
    return el("div", { class: "notice info" }, el("strong", {}, "What changed after your correction"),
      el("p", { class: "small" }, "The previous result is now marked out of date (" + c.old_status + " → " + c.new_status + ")."),
      el("ul", { class: "changes small" }, (c.changes || []).slice(0, 12).map((x) => el("li", {}, x.field + ": " + JSON.stringify(x.before) + " → " + JSON.stringify(x.after)))));
  }

  function registerBox(d) {
    return el("details", {}, el("summary", {}, "Pages: " + d.page_register.length +
      (d.unread_pages.length ? ", not read: " + d.unread_pages.join(", ") : ", all read")),
      el("table", { class: "register" }, el("thead", {}, el("tr", {}, ["Page", "Kind", "Read", "Note"].map((h) => el("th", { scope: "col" }, h)))),
        el("tbody", {}, d.page_register.map((p) => el("tr", {}, el("td", {}, String(p.page)), el("td", {}, p.kind),
          el("td", {}, p.read ? "read" : "not read"), el("td", {}, (p.simulated ? "simulated recognition. " : "") + (p.note || "")))))),
      d.unread_pages.length ? addPageForm(d) : null);
  }

  function addPageForm(d) {
    const sel = el("select", { id: "addpage-n", "aria-label": "Page number" }, d.unread_pages.map((n) => el("option", { value: n }, "Page " + n)));
    const file = el("input", { type: "file", id: "addpage-f", accept: ".png,.txt", "aria-label": "Page file" });
    const go = el("button", { type: "button", onclick: async () => {
      if (!file.files[0]) return alert("Choose a page file first.");
      const f = file.files[0], n = Number(sel.value), data = await b64(f);
      const page = f.name.toLowerCase().endsWith(".png") ? { page: n, kind: "scan", png_base64: data } : { page: n, kind: "text", text: atob(data) };
      addPages({ document_ref: d.document_ref, pages: [page] });
    } }, "Upload page and run again");
    const demo = d.unread_pages.includes(6) && /Harborline/.test(d.document_title)
      ? el("button", { type: "button", class: "secondary", onclick: () => addPages({ document_ref: d.document_ref, sample: "page4-demo-page6" }) }, "Use the sample scan of page 6")
      : null;
    return el("div", { class: "row" }, el("p", { class: "small" }, "Upload the unread page, then the review runs again. Pages already read are reused."),
      sel, " ", file, el("div", { class: "btnrow" }, go, demo,
        demo ? el("a", { href: "/fineprint/samples/page6.png", download: "page6.png" }, "Download the page 6 image") : null));
  }

  async function addPages(payload) {
    busy("Adding the page and reading again…");
    try {
      await api("POST", "/fineprint/documents", payload, "register_document");
      const r = await api("POST", "/clauses/review", { document_ref: payload.document_ref }, "review_clauses");
      await show(r);
    } catch (e) { showError(out, e); }
  }

  function cardView(c, negated) {
    const r = state.result;
    const where = "Page " + c.page + (c.page_end !== c.page ? "–" + c.page_end : "") + (c.section ? ", section " + c.section : "") +
      (c.locator ? ", line " + c.locator.line : "") + (c.attachment ? " (" + c.attachment + ")" : "");
    const btn = el("button", { type: "button", class: "card clause", "data-card": c.card_id,
      "aria-pressed": state.selected === c.card_id ? "true" : "false", onclick: () => select(c) },
      el("div", { class: "head" }, el("strong", {}, c.type_label), negated ? sbadge("negated") : sbadge(c.status), el("span", { class: "where" }, where)),
      el("div", {}, c.summary),
      el("div", { class: "orig" }, "“" + c.quote + "”"),
      el("dl", { class: "kv small" }, el("dt", {}, "Triggered when"), el("dd", {}, c.trigger), el("dt", {}, "What happens"), el("dd", {}, c.consequence)),
      c.ask_next.length ? [el("strong", { class: "small" }, "Ask next / to confirm"), el("ul", { class: "asks small" }, c.ask_next.map((q) => el("li", {}, q)))] : null,
      (c.reasons || []).length ? el("p", { class: "small muted" }, c.reasons.join(" ")) : null,
      (c.exceptions || []).length ? el("p", { class: "small" }, "Exception: " + c.exceptions.map((x) => "“" + x.text + "” (page " + x.page + ")").join("; ")) : null);
    const extra = negated ? null : cardActions(c);
    return el("div", {}, btn, extra);
  }

  function cardActions(c) {
    const r = state.result;
    const rp = c.reminder_plan;
    if (!rp) return null;
    const box = el("div", { class: "row small", style: "margin:-6px 0 12px 12px" });
    const anchor = ((c.checks.days_ahead || {}).anchor) || "renewal";
    if (rp.status === "needs_date" || rp.status === "needs_confirmation" || rp.status === "invalid_date") {
      const inp = el("input", { type: "date", "aria-label": "Date of the " + anchor });
      put(box, el("label", {}, "Date of the " + anchor + ": ", inp), " ",
        el("button", { type: "button", class: "secondary", onclick: () => correct({ ["anchor_dates." + c.card_id]: inp.value }) }, "Use this date"),
        rp.candidate_dates ? el("p", {}, "Dates found in the document: " + rp.candidate_dates.join(", ") + ". Confirm one before a reminder is made.") : null,
        el("p", { class: "muted" }, rp.why));
    } else if (rp.status === "ready_to_confirm") {
      const ok = el("input", { type: "checkbox", id: "conf-" + c.card_id });
      box.append(el("p", {}, "Send the notice by " + rp.due_date + " (" + anchor + " " + rp.anchor_date + "). Reminder on " + rp.remind_on + "."),
        el("label", { for: "conf-" + c.card_id }, ok, " I confirm this date"), " ",
        el("button", { type: "button", onclick: () => remind(c, rp, ok.checked) }, session.signedIn ? "Create reminder" : "Download .ics"));
    }
    return box;
  }

  async function remind(c, rp, confirmed) {
    if (!confirmed) return alert("Confirm the date first.");
    try {
      const res = await api("POST", "/fineprint/reminders", { result_id: state.result.result_id, card_id: c.card_id, anchor_date: rp.anchor_date, confirm: true }, "set_contract_reminder");
      download(res.data.ics_filename, res.data.ics, "text/calendar");
      alert(res.data.reminder.status === "scheduled" ? "Reminder created. An .ics file was also downloaded." : res.data.reminder.note);
      if (/Northfield/.test(state.result.data.document_title)) linkOffer(res);
    } catch (e) { showError(out, e); }
  }

  function select(c) {
    state.selected = c.card_id;
    document.querySelectorAll(".clause").forEach((b) => { const on = b.dataset.card === c.card_id; b.classList.toggle("selected", on); b.setAttribute("aria-pressed", on ? "true" : "false"); });
    renderDoc();
    const m = document.querySelector("#doc mark.hit");
    if (m) { m.scrollIntoView({ block: "center", behavior: "smooth" }); }
  }

  function renderDoc() {
    const box = document.getElementById("doc");
    if (!box || !state.doc) return;
    const r = state.result, d = state.doc, text = d.text;
    let marks = [];
    const c = (r.data.cards.concat(r.data.negated)).find((x) => x.card_id === state.selected);
    if (c) for (const i of c.evidence) { const e = r.evidence[i]; if (e && e.text_range) marks.push({ a: e.text_range[0], b: e.text_range[1], hit: i === c.evidence[0] }); }
    else for (const k of r.data.cards) { const e = r.evidence[k.evidence[0]]; if (e && e.text_range) marks.push({ a: e.text_range[0], b: e.text_range[1], hit: false }); }
    marks.sort((x, y) => x.a - y.a);
    const nodes = [];
    for (const p of d.pages) {
      nodes.push(el("span", { class: "page-break", id: "page-" + p.page }, "Page " + p.page + (p.read ? "" : " · not read (" + p.kind + ")") + (p.simulated && p.read ? " · simulated recognition" : "")));
      if (!p.read || !p.range) continue;
      let pos = p.range[0];
      const end = p.range[1];
      for (const m of marks) {
        const a = Math.max(m.a, pos), b = Math.min(m.b, end);
        if (b <= a) continue;
        if (a > pos) nodes.push(text.slice(pos, a));
        nodes.push(el("mark", { class: m.hit ? "hit" : null }, text.slice(a, b)));
        pos = b;
      }
      if (pos < end) nodes.push(text.slice(pos, end));
    }
    box.replaceChildren(...nodes);
  }

  /* ---------------- corrections ---------------- */
  async function correct(corrections) {
    if (Object.values(corrections).some((v) => v === "" || v === null)) return alert("Enter a value first.");
    busy("Applying your correction; only the rules run again…");
    try {
      const c = await raw("POST", "/results/" + state.result.result_id + "/correct", { corrections });
      await show(c.result, c);
    } catch (e) { showError(out, e); }
  }

  function toolsPanel() {
    const r = state.result, d = r.data;
    const renewal = el("input", { type: "date", id: "renewal", "aria-label": "Renewal date" });
    const scanned = d.page_register.filter((p) => p.kind === "scan" && p.read);
    const pageSel = el("select", { id: "fix-page", "aria-label": "Scanned page" }, scanned.map((p) => el("option", { value: p.page }, "Page " + p.page)));
    const fixText = el("textarea", { id: "fix-text", "aria-label": "Corrected page text" });
    const loadPage = () => {
      const p = state.doc.pages.find((x) => String(x.page) === pageSel.value);
      fixText.value = p && p.range ? state.doc.text.slice(p.range[0], p.range[1]) : "";
    };
    pageSel.addEventListener("change", loadPage);
    setTimeout(loadPage, 0);
    return el("section", { class: "panel", "aria-labelledby": "tools-h" }, el("h2", { id: "tools-h" }, "Correct, export, delete"),
      el("div", { class: "grid two" },
        el("div", {}, el("h3", {}, "Correct a recognized value"),
          el("label", { for: "renewal" }, "Renewal date (if you know it)"), renewal,
          el("div", { class: "btnrow" }, el("button", { type: "button", class: "secondary", onclick: () => correct({ renewal_date: renewal.value }) }, "Apply date")),
          scanned.length ? [el("label", { for: "fix-page" }, "Fix the text read from a scanned page (simulated recognition)"), pageSel, fixText,
            el("div", { class: "btnrow" }, el("button", { type: "button", class: "secondary", onclick: () => correct({ ["page_text_corrections." + pageSel.value]: fixText.value }) }, "Apply page text"))] : null,
          el("p", { class: "muted small" }, "A correction makes a new result and marks this one out of date. Pages already read are not sent to the model again.")),
        el("div", {}, el("h3", {}, "Questions before signing"),
          el("div", { class: "btnrow" },
            el("button", { type: "button", onclick: () => exportQ("markdown") }, "Export questions (Markdown)"),
            el("button", { type: "button", class: "secondary", onclick: () => exportQ("json") }, "Export questions (JSON)")),
          el("h3", {}, "Delete this document"),
          el("p", { class: "small" }, "Deletes the original, every page image and text layer, every result, quote and cached snippet derived from it."),
          el("button", { type: "button", class: "danger", onclick: purge }, "Delete document and all derived data"))));
  }

  async function exportQ(fmt) {
    try {
      const e = await api("POST", "/fineprint/questions/export", { result_id: state.result.result_id, format: fmt }, "export_questions");
      if (fmt === "markdown") download(e.filename, e.markdown, "text/markdown");
      else download(e.filename.replace(/\.md$/, ".json"), JSON.stringify(e.json, null, 2), "application/json");
    } catch (err) { showError(out, err); }
  }

  async function purge() {
    const d = state.result.data;
    if (!window.confirm("Delete \"" + d.document_title + "\" and everything derived from it? This cannot be undone.")) return;
    try {
      const p = await api("POST", "/fineprint/purge", { document_ref: d.document_ref, confirm: "purge" }, "purge_document");
      state = { result: null, doc: null, selected: null };
      history.replaceState(null, "", location.pathname);
      purgeReport(p, d.document_title);
    } catch (e) { showError(out, e); }
  }

  const DELETED_LABELS = { blobs: "stored files", results: "results", records: "records", linked_records: "subscription links",
    notice_proof_files: "notice-proof files", reminders: "reminders", todos: "to-dos", search_index: "search entries", handoffs: "hand-offs",
    dossiers: "purchase folders", idempotency: "saved responses", events: "events" };

  // Says what was deleted and what (if anything) remains, and offers to delete kept links too (P4.12).
  function purgeReport(p, title) {
    const deleted = Object.entries(p.deleted).filter(([, v]) => v > 0).map(([k, v]) => v + " " + (DELETED_LABELS[k] || k));
    const left = Object.entries(p.remaining_traces).filter(([, v]) => v > 0).map(([k, v]) => v + " " + (DELETED_LABELS[k] || k));
    const box = el("div", { class: "notice " + (p.complete ? "ok" : "warn"), role: "status" },
      el("strong", {}, p.complete ? "Deleted \u201c" + (title || "the document") + "\u201d and everything taken from it." : "Deleted the document; some linked items remain."),
      el("p", {}, "Deleted: " + (deleted.join(", ") || "nothing else") + "."),
      el("p", {}, left.length ? "Still in this workspace: " + left.join(", ") + "." : "Nothing taken from this contract remains in this workspace."));
    if (p.kept_linked_records.length) {
      box.append(el("ul", { class: "small" }, p.kept_linked_records.map((k) => el("li", {}, k.kind.replace("_", " ") + " " + k.record_id +
        ": fields copied from the contract (" + k.contract_fields.join(", ") + "), " + k.notice_proof_files.length + " notice-proof file(s). " + k.why))),
        el("button", { type: "button", class: "danger", onclick: async () => {
          if (!window.confirm("Delete the kept links and notice-proof files too? This cannot be undone.")) return;
          try { purgeReport(await api("POST", "/fineprint/purge", { document_ref: p.document_ref, confirm: "purge" }, "purge_document"), title); }
          catch (e) { showError(out, e); }
        } }, "Delete linked records too"));
    }
    (p.kept_not_from_contract || []).forEach((k) => box.append(el("p", { class: "small" }, "Kept: " + k.kind.replace("_", " ") + " " + k.record_id + ". " + k.why)));
    box.append(el("p", { class: "small" }, p.note));
    out.replaceChildren(box);
  }

  /* ---------------- Case B: optional link to a Subscription Finder record ---------------- */
  function linkOffer(rem) {
    if (!session.signedIn || document.getElementById("link-box")) return;
    const consent = el("input", { type: "checkbox", id: "link-consent" });
    const box = el("section", { class: "panel", id: "link-box", "aria-labelledby": "link-h" }, el("h2", { id: "link-h" }, "Optional: link a Subscription Finder record"),
      el("p", { class: "small" }, "Nothing is shared by default. This build keeps a local stand-in of the Subscription Finder record; no other service is called. " +
        "Only the document reference, its version, the notice method and the notice days are carried, never the contract text."),
      el("label", { for: "link-consent" }, consent, " I agree to keep this subscription record here and propose a link"),
      el("div", { class: "btnrow" }, el("button", { type: "button", onclick: async () => {
        if (!consent.checked) return alert("Tick the box to agree first.");
        try {
          const imp = await api("POST", "/fineprint/subscriptions/import", { consent: true, record: { service_name: "Northfield Fitness membership (fictional)", billing_cycle: "monthly", amount: "USD 49" } }, "import_subscription_record");
          const prop = await api("POST", "/fineprint/subscriptions/link", { result_id: state.result.result_id, subscription_record_id: imp.subscription_record_id }, "link_subscription");
          const decide = async (accept) => {
            const dec = await api("POST", "/fineprint/subscriptions/confirm", { handoff_id: prop.handoff_id, accept, subscription_record_id: imp.subscription_record_id }, "confirm_subscription_link");
            box.append(el("div", { class: "notice " + (accept ? "ok" : "info") }, accept ? "Linked. The contract version " + dec.link.contract_version_kept + " is kept with the record; you can add proof of your notice." : "Not linked."));
            if (accept) box.append(proofForm(dec.link_id));
          };
          box.append(el("div", { class: "card" }, el("p", {}, prop.question), el("ul", { class: "small" }, Object.entries(prop.fields).map(([k, v]) => el("li", {}, k + ": " + v))),
            el("div", { class: "btnrow" }, el("button", { type: "button", onclick: () => decide(true) }, "Link"), el("button", { type: "button", class: "secondary", onclick: () => decide(false) }, "Do not link"))));
        } catch (e) { showError(box, e); }
      } }, "Propose link")));
    out.append(box);
  }

  function proofForm(linkId) {
    const t = el("textarea", { id: "proof", "aria-label": "Notice you sent" });
    return el("div", {}, el("label", { for: "proof" }, "Proof of the notice you sent (text of the letter or the confirmation)"), t,
      el("button", { type: "button", onclick: async () => {
        try { await api("POST", "/fineprint/notice-proof", { link_id: linkId, text: t.value, method: "letter" }, "add_notice_proof"); alert("Notice proof kept with the link."); }
        catch (e) { alert(e.message); }
      } }, "Keep proof"));
  }

  /* ---------------- compare and batch ---------------- */
  async function compareSample() {
    busy("Comparing the two versions…");
    try {
      const r = await api("POST", "/fineprint/compare", { sample_a: "service-plan-v1", sample_b: "service-plan-v2" }, "compare_versions");
      const ev = (i) => (i >= 0 && r.evidence[i]) ? r.evidence[i] : null;
      const side = (s) => s ? el("div", {}, el("div", { class: "small muted" }, "Page " + s.page + (s.section ? ", section " + s.section : "")), el("div", { class: "q" }, "“" + s.quote + "”")) : el("span", { class: "muted" }, "(none)");
      out.replaceChildren(el("section", { class: "panel" }, el("h2", {}, "Two versions: " + r.data.a.title + " → " + r.data.b.title),
        el("p", {}, sbadge(r.status), " ", r.data.headline),
        el("table", { class: "cmp" }, el("thead", {}, el("tr", {}, ["Change", "Version A", "Version B"].map((h) => el("th", { scope: "col" }, h)))),
          el("tbody", {}, r.data.clauses.map((row) => el("tr", {}, el("td", {}, el("strong", {}, row.change), el("div", { class: "small" }, row.detail)), el("td", {}, side(row.a)), el("td", {}, side(row.b)))))),
        el("details", {}, el("summary", {}, "Paragraph changes (" + r.data.text_changes.length + ")"),
          el("ul", { class: "small" }, r.data.text_changes.map((t) => el("li", {}, t.change + ": " + t.a.map((x) => "A p." + x.page + " “" + x.text + "”").join(" ") + " " + t.b.map((x) => "B p." + x.page + " “" + x.text + "”").join(" "))))),
        el("p", { class: "notice info" }, r.data.next_step), envelopeFooter(r)));
    } catch (e) { showError(out, e); }
  }

  async function batchSample() { return batchReview({ samples: ["page4-demo", "gym", "service-plan-v1", "long"] }); }

  // P2.7: the user's own documents. Each file or pasted text is registered, then reviewed together by document_refs.
  async function batchOwn(ev) {
    ev.preventDefault();
    const bf = document.getElementById("batch-own");
    const files = Array.from(bf.elements.files.files);
    const texts = bf.elements.texts.value.split(/^\s*={3,}\s*next\s+document\s*={3,}\s*$/gim).map((t) => t.trim()).filter(Boolean);
    if (!files.length && !texts.length) return alert("Choose files or paste texts, with a line === next document === between them.");
    if (files.length + texts.length > 20) return alert("At most 20 documents at once.");
    busy("Adding " + (files.length + texts.length) + " documents…");
    try {
      const refs = [];
      for (const f of files) {
        const d = await api("POST", "/fineprint/documents", { file_base64: await b64(f), filename: f.name, title: f.name }, "register_document");
        refs.push(d.document_ref);
      }
      for (let i = 0; i < texts.length; i++) {
        const d = await api("POST", "/fineprint/documents", { text: texts[i].replace(/^\s*-{3,}\s*page\s*break\s*-{3,}\s*$/gim, "\f"), title: "Pasted document " + (i + 1) }, "register_document");
        refs.push(d.document_ref);
      }
      await batchReview({ document_refs: refs });
    } catch (e) { showError(out, e); }
  }

  async function batchReview(payload) {
    busy("Reviewing several documents…");
    try {
      const r = await api("POST", "/fineprint/batch", payload, "batch_review");
      out.replaceChildren(el("section", { class: "panel" }, el("h2", {}, "Batch review"), el("p", {}, sbadge(r.status), " ", r.data.summary),
        el("table", { class: "cmp" }, el("thead", {}, el("tr", {}, ["Document", "Status", "Pages", "Clauses", "Not read / missing", ""].map((h) => el("th", { scope: "col" }, h)))),
          el("tbody", {}, r.data.documents.map((x) => el("tr", {}, el("td", {}, x.title), el("td", {}, sbadge(x.status)), el("td", {}, String(x.pages)),
            el("td", {}, x.cards.map((c) => el("div", { class: "small" }, c.type_label + " (p." + c.page + ")"))),
            el("td", {}, (x.unread_pages.length ? "pages " + x.unread_pages.join(", ") + " " : "") + x.missing_attachments.join(", ")),
            el("td", {}, el("button", { type: "button", class: "secondary", onclick: () => review({ document_ref: x.document_ref }) }, "Open")))))),
        el("div", { class: "btnrow" }, el("button", { type: "button", onclick: () => download("batch-review.json", JSON.stringify(r, null, 2), "application/json") }, "Export batch (JSON)")),
        missingList(r.missing), envelopeFooter(r)));
    } catch (e) { showError(out, e); }
  }

  /* ---------------- inputs ---------------- */
  document.querySelectorAll("[data-sample]").forEach((b) => b.addEventListener("click", () => review({ sample: b.dataset.sample })));
  document.getElementById("cmp-sample").addEventListener("click", compareSample);
  document.getElementById("batch-sample").addEventListener("click", batchSample);
  document.getElementById("batch-own").addEventListener("submit", batchOwn);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = form.elements.file.files[0];
    const payload = {};
    if (form.elements.pages.value.trim()) payload.page_range = form.elements.pages.value.trim();
    if (f) { payload.file_base64 = await b64(f); payload.filename = f.name; payload.title = f.name; }
    else if (form.elements.text.value.trim()) payload.text = form.elements.text.value.replace(/^\s*-{3,}\s*page\s*break\s*-{3,}\s*$/gim, "\f");
    else return alert("Paste text, choose a file or pick a sample.");
    review(payload);
  });

  /* ---------------- first screen: measured numbers from the evidence files ---------------- */
  async function evalBox() {
    const box = document.getElementById("evalbox");
    const NAMES = { "planted-clean-v1": "Synthetic set (development)", "comparison-v1": "Prompt only vs with rule checks", "injections-v1": "Injected cases",
      "real-v1": "20 real agreements (one annotator's labels)", "heldout-v1": "Held-out synthetic set (not used to tune)", "long-document-v1": "One 48-page document" };
    try {
      const s = await api("POST", "/fineprint/evaluation", {}, "view_evaluation");
      const rows = Object.entries(s.batches).map(([k, b]) => {
        if (b.state !== "measured") return el("tr", {}, el("td", {}, NAMES[k] || k), el("td", {}, badge("paused", "Pending evaluation")), el("td", {}, ""));
        const allMet = Object.values(b.met).every((v) => v !== false);
        return el("tr", {}, el("td", {}, NAMES[k] || k), el("td", {}, badge(allMet ? "ok" : "blocked", allMet ? "Targets met" : "Target not met")),
          el("td", { class: "small" }, b.lines.map((x) => x.label + ": " + x.numerator + " of " + x.denominator).join("; ")));
      });
      box.replaceChildren(el("table", { class: "register" }, el("tbody", {}, rows)),
        el("p", { class: "small muted" }, s.note + " Source: evidence/fineprint/*.json, produced by eval/fineprint/run.py; details in docs/fineprint/test-report.md."));
    } catch (e) { box.replaceChildren(el("p", {}, badge("paused", "Pending evaluation"), " The evaluation numbers could not be loaded.")); }
  }
  evalBox();

  const q = new URLSearchParams(location.search);
  if (q.get("result")) {
    // P2.5: open a saved result (from the home page, a to-do or a shared link)
    busy("Opening the saved result…");
    api("GET", "/results/" + encodeURIComponent(q.get("result"))).then((r) => {
      if (r && r.data && r.data.document_ref && Array.isArray(r.data.cards)) return show(r);
      if (r && r.data && Array.isArray(r.data.documents)) {
        out.replaceChildren(el("section", { class: "panel" }, el("h2", {}, "Saved batch review"), el("p", {}, sbadge(r.status), " ", r.data.summary),
          el("ul", {}, r.data.documents.map((x) => el("li", {}, el("button", { type: "button", class: "secondary", onclick: () => review({ document_ref: x.document_ref }) }, x.title), " ", sbadge(x.status)))),
          envelopeFooter(r)));
        return;
      }
      out.replaceChildren(el("section", { class: "panel" }, el("h2", {}, "Saved result"), el("p", {}, sbadge(r.status), " ", (r.data && (r.data.summary || r.data.headline)) || ""), envelopeFooter(r)));
    }).catch((e) => showError(out, e));
  } else if (q.get("from") === "home") {
    try {
      const h = JSON.parse(sessionStorage.getItem("dk.handoff") || "null");
      if (h && (h.text || (h.recognized && h.recognized.text))) { form.elements.text.value = h.text || h.recognized.text; form.dispatchEvent(new Event("input")); }
    } catch (e) { /* keep the page usable */ }
  } else if (q.get("doc")) {
    review({ document_ref: q.get("doc") });
  } else if (["page4-demo", "gym", "long"].includes(q.get("sample"))) {
    review({ sample: q.get("sample") });
  }
})();
