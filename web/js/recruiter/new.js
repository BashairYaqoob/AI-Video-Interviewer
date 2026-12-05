// New interview: upload a resume plus a JD (file, pasted text, or the default inputs/jd.*).
import { api, el, svg, toast } from "/static/js/ui.js";
import { navigate } from "/static/js/recruiter/app.js";

const ACCEPT = ".pdf,.docx,.txt,.md";

function dropzone(name, label, hint, required) {
  const input = el("input", { type: "file", name, accept: ACCEPT, required, "aria-label": label });
  const picked = el("span", { class: "file-picked", hidden: true });
  const zone = el("label", { class: "dropzone" }, svg("file", 26), el("strong", {}, label), el("span", {}, hint), picked, input);
  const showFile = () => {
    const f = input.files[0];
    picked.hidden = !f;
    picked.replaceChildren(svg("check", 16), f ? `${f.name} · ${(f.size / 1024).toFixed(0)} KB` : "");
  };
  input.addEventListener("change", showFile);
  ["dragenter", "dragover"].forEach((t) => zone.addEventListener(t, (e) => { e.preventDefault(); zone.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => zone.addEventListener(t, () => zone.classList.remove("over")));
  zone.addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; showFile(); } });
  return zone;
}

export async function renderNew(view) {
  const submit = el("button", { class: "btn btn-primary", type: "submit" }, "Prepare interview");
  const error = el("div", { class: "alert", hidden: true, role: "alert" });
  const form = el("form", { class: "new-form" },
    el("section", { class: "sheet sheet-pad stack" },
      el("div", { class: "field" }, el("span", {}, "Candidate resume ", el("span", { class: "hint" }, "(PDF, DOCX, TXT or MD, up to 10 MB)")),
        dropzone("resume", "Drop the resume here or choose a file", "FirstRound finds the GitHub link inside it", true)),
      el("div", { class: "field" }, el("span", {}, "Job description"),
        dropzone("jd", "Drop the job description, or paste it below", "Optional", false)),
      el("div", { class: "or-divider" }, "or paste it"),
      el("label", { class: "field" }, el("span", {}, "Job description text ", el("span", { class: "hint" }, "(leave both empty to use the default inputs/jd file)")),
        el("textarea", { name: "jd_text", class: "input", rows: 5 }))),
    el("section", { class: "quiet-panel" },
      el("p", {}, el("b", {}, "What happens next. "),
        "FirstRound parses both documents, reads the candidate's public GitHub (real files and commits), compares it with the job, and drafts 12 questions with at least three about their code. ",
        el("b", {}, "Nothing reaches the candidate until you approve the plan."))),
    error,
    el("div", { class: "btn-group" }, submit, el("a", { class: "btn btn-quiet", href: "/recruiter", "data-link": "" }, "Cancel")));

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    error.hidden = true;
    const data = new FormData(form);
    if (!data.get("resume")?.size) { error.textContent = "Add the candidate's resume first."; error.hidden = false; return; }
    if (!data.get("jd")?.size) data.delete("jd");
    submit.disabled = true;
    submit.replaceChildren(el("span", { class: "spinner", style: { borderTopColor: "#fff" } }), "Uploading…");
    try {
      const { interview_id } = await api("/api/interviews", { method: "POST", body: data });
      toast("Preparing the interview. This takes about a minute.");
      navigate(`/recruiter/interviews/${interview_id}/plan`);
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      submit.disabled = false;
      submit.textContent = "Prepare interview";
    }
  });

  view.replaceChildren(el("div", { class: "stack" },
    el("div", {}, el("div", { class: "crumbs" }, el("a", { href: "/recruiter", "data-link": "" }, "Overview"), " / New interview"),
      el("div", { class: "page-head" }, el("div", {}, el("h1", {}, "New interview"),
        el("p", { class: "sub" }, "Upload the resume and job description. You'll review the questions before anyone is interviewed.")))),
    form));
}
