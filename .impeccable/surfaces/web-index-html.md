---
version: 1
slug: "web-index-html"
primary_target: "web/index.html"
related_targets: ["web/recruiter.html"]
---

# Surface brief: FirstRound web (landing, recruiter console, candidate room)

Scope: landing `/` (Persuade), recruiter console `/recruiter` (Operate), candidate interview `/interview/<id>` (Operate). One world across all three.
Audience/job: recruiters approve plans and defend hiring decisions from evidence; candidates get through a 10-minute AI interview calmly; evaluators judge the engineering.
Constraints: light UI; user-pinned palette (plum / lavender / warm ivory, refined for contrast); existing FastAPI + vanilla JS + LiveKit + TalkingHead; no invented customers, metrics or testimonials; demo video button hidden until a video exists.

## Direction contract
THESIS: An interview that shows its work, like an examiner's annotated manuscript: every judgement carries a footnote back to what the candidate actually said. Refuses the SaaS card-grid with a hero metric and gradient blobs.
OWN-WORLD: Warm ivory paper (#FAF7F2) and white sheets; deep plum ink (#492B52) for structure, navigation and primary actions; lavender used as a highlighter laid over quoted evidence (multiply) and as chart fill, never as text; hairline plum-tinted rules; footnote superscripts as the evidence link; Schibsted Grotesk for interface and headlines, Literata for spoken words (quotes, transcript, questions), JetBrains Mono only for real code.
STORY: Visitor sees a real interview moment annotated in the margin, understands questions come from their code and scores come with quotes, opens the recruiter console.
FIRST VIEWPORT: Left: headline and one paragraph, primary "Open recruiter console", secondary "Watch the demo" only when a video exists. Right (larger): one annotated transcript sheet — interviewer portrait, the GitHub-grounded question set in Literata, the candidate's answer with a lavender highlight and footnote 1, margin note "follow-up 1 of 2: asked for a number", footnote resolving to a scorecard line.
FORM: grounded candidate 3 of 7 (annotated examination manuscript); seed:726edd67417c42ef.
SIGNATURE: clicking a footnote/quote anywhere jumps to and briefly highlights that transcript moment; evidence states drawn three ways: verified (solid underline + highlight), AI inference (dashed hairline), needs review (amber open outline).
