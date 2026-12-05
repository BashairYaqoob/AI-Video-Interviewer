// Compare 2-4 scored candidates per competency: grouped bars with direct labels, best quote,
// recommendation and confidence. Deliberately not a single-number leaderboard.
import { api, el, recBadge } from "/static/js/ui.js";

const COLORS = ["#492B52", "#8871C5", "#C28B47", "#43876A"];   // plum, lavender, amber, green: distinct in greyscale order too
const MAX = 4;

export async function renderCompare(view) {
  const params = new URLSearchParams(location.search);
  let role = params.get("role") || "";
  let rows = await api(`/api/compare${role ? `?role=${encodeURIComponent(role)}` : ""}`);
  const roles = [...new Set(rows.map((r) => r.role).filter(Boolean))];
  let picked = rows.slice(0, Math.min(3, rows.length)).map((r) => r.interview_id);

  const head = el("div", {},
    el("div", { class: "page-head" }, el("div", {}, el("h1", {}, "Compare candidates"),
      el("p", { class: "sub" }, "Competency by competency, with the quote behind each score. Pick two to four scored candidates."))));
  if (!rows.length) {
    view.replaceChildren(el("div", { class: "stack" }, head, el("div", { class: "sheet empty" }, el("h3", {}, "Nothing to compare yet"),
      el("p", {}, "Candidates appear here once their interview has been scored."), el("a", { class: "btn btn-sm", href: "/recruiter", "data-link": "" }, "Back to overview"))));
    return;
  }

  const roleSelect = roles.length > 1 ? el("label", { class: "field", style: { maxWidth: "320px" } }, "Role",
    el("select", { class: "input", onchange: (e) => { history.replaceState({}, "", e.target.value ? `?role=${encodeURIComponent(e.target.value)}` : location.pathname); renderCompare(view); } },
      el("option", { value: "" }, "All roles"), roles.map((r) => el("option", { value: r, selected: r === role }, r)))) : null;
  const pickBox = el("fieldset", { class: "pick", style: { border: 0, padding: 0, margin: 0 } }, el("legend", { class: "sr-only" }, "Candidates to compare"));
  const note = el("p", { class: "muted", style: { fontSize: "13.5px" }, role: "status" });
  const chart = el("section", { class: "sheet", "aria-labelledby": "cmp-title" });
  const cards = el("div", { class: "cmp-cards" });

  function drawPicker() {
    pickBox.replaceChildren(pickBox.firstChild, ...rows.map((r) => {
      const input = el("input", { type: "checkbox", value: r.interview_id, checked: picked.includes(r.interview_id) });
      input.addEventListener("change", () => {
        if (input.checked && picked.length >= MAX) { input.checked = false; note.textContent = `Compare up to ${MAX} at a time. Untick one first.`; return; }
        picked = input.checked ? [...picked, r.interview_id] : picked.filter((x) => x !== r.interview_id);
        note.textContent = "";
        draw();
      });
      return el("label", {}, input, r.candidate_name, el("span", { class: "muted", style: { fontWeight: 500 } }, r.overall_score.toFixed(2)));
    }));
  }

  function draw() {
    const chosen = picked.map((pid) => rows.find((r) => r.interview_id === pid)).filter(Boolean);
    if (chosen.length < 2) {
      chart.replaceChildren(el("div", { class: "empty" }, el("p", {}, "Pick at least two candidates to compare.")));
      cards.replaceChildren();
      return;
    }
    const names = [...new Set(chosen.flatMap((c) => c.competencies.map((x) => x.name)))];
    chart.replaceChildren(
      el("div", { class: "sheet-head" }, el("h2", { id: "cmp-title" }, "Scores by competency"),
        el("span", { class: "spacer" }),
        el("div", { class: "legend" }, chosen.map((c, i) => el("span", {}, el("i", { class: "swatch", style: { background: COLORS[i] } }), c.candidate_name)))),
      el("div", { class: "cmp-chart" }, names.map((name) => el("div", { class: "cmp-row" },
        el("div", { class: "cname" }, name),
        el("div", { class: "cmp-bars" }, chosen.map((c, i) => {
          const comp = c.competencies.find((x) => x.name === name);
          return el("div", { class: "cmp-bar" },
            el("div", { class: "track", role: "img", "aria-label": comp ? `${c.candidate_name}: ${comp.score} out of 5` : `${c.candidate_name}: not assessed` },
              comp ? el("div", { class: "fill", style: { width: `${comp.score * 20}%`, background: COLORS[i], opacity: comp.confidence < 0.6 ? 0.55 : 1 } }) : null),
            el("span", { class: "who" }, comp ? el("b", {}, `${comp.score}/5`) : el("span", { class: "na" }, "not assessed"),
              comp ? ` · conf ${comp.confidence.toFixed(2)}` : ""));
        }))))),
      el("p", { class: "muted", style: { fontSize: "13px", padding: "0 var(--s5) var(--s4)" } }, "Paler bars have confidence under 0.6. Read those answers before relying on the score."));
    cards.replaceChildren(...chosen.map((c, i) => el("article", { class: "sheet cmp-card" },
      el("h3", {}, el("i", { class: "swatch", style: { background: COLORS[i] } }), c.candidate_name),
      el("div", { class: "btn-group" }, recBadge(c.recommendation), el("span", { class: "muted", style: { fontSize: "13.5px" } }, `${c.overall_score.toFixed(2)} / 5 · confidence ${c.confidence.toFixed(2)}`)),
      c.best_quote ? el("div", {}, el("div", { class: "eyebrow" }, `Strongest evidence · ${c.best_competency}`), el("p", { class: "said", style: { marginTop: "4px" } }, "“", el("mark", { style: { background: "var(--highlight)", borderBottom: "2px solid var(--plum)" } }, c.best_quote), "”")) : null,
      el("a", { class: "btn btn-sm", href: `/recruiter/interviews/${c.interview_id}/scorecard`, "data-link": "" }, "Open scorecard"))));
  }

  view.replaceChildren(el("div", { class: "stack" }, head,
    rows.some((r) => r.demo) ? el("p", { class: "demo-note" }, el("span", { class: "demo-tag" }, "Eval persona"), "Includes the synthetic eval transcripts, not real candidates.") : null,
    el("section", { class: "sheet sheet-pad stack" }, roleSelect, pickBox, note), chart, cards));
  drawPicker();
  draw();
}
