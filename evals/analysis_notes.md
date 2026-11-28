## Failure analysis (hand-written)

### Baseline scorer: three iterations, real numbers

The baseline scorer is a deterministic feature count over each answer
(`src/agents/answer_assessor.py` + `BaselineScorer` in `src/agents/scorer.py`).
These are the actual overall scores from each run, not reconstructed numbers.

| Version | Strong | Nervous | Average | Bluffer | Weak | Checks failed |
|---|---|---|---|---|---|---|
| v1 (first run) | 3.23 borderline | 2.88 borderline | 2.23 no_hire | **2.45** no_hire | 1.41 no_hire | Bluffer > Average; Strong not hire; Average not borderline |
| v2 (4 fixes below) | 3.88 hire | **2.98** borderline | 1.83 no_hire | 1.40 no_hire | 1.20 no_hire | Nervous 0.90 below Strong; Average not borderline |
| v3 (1 fix below) | 4.05 hire | 3.70 borderline | 1.83 no_hire | 1.40 no_hire | 1.20 no_hire | Average not borderline |

**v1 -> v2. The Bluffer outranked the Average candidate (2.45 vs 2.23).**
Diagnosis from per-answer features:
1. Technical vocabulary alone earned up to 4.2 specificity points. The
   Bluffer's answers are dense with correct terms ("latent semantic space",
   "horizontal autoscaling") and contain zero numbers, code names, reasoning
   or ownership, but still scored "adequate". *Fix:* with no concrete detail
   at all, at most two technical terms count.
2. The code-anchor check was fooled. Anchors came from splitting identifiers,
   so `chunk_size` produced the anchor "chunk", and the Bluffer saying
   "chunking" counted as referencing the code. *Fix:* anchors are only
   specific names and literal values from the cited file (`ingest`,
   `recursivecharactertextsplitter`, `800`, `120`). Generic words are
   excluded.
3. Bluff detection was silently off in evals because the runner passed no
   resume/GitHub context, so "my SupplyChain-GPT project" could not be
   checked against anything. *Fix:* `evals/personas/candidate.json` gives all
   personas the same resume and GitHub profile, as the real pipeline has.
4. The Bluffer's collapse ("I'd have to look at the code again") was
   classified off_topic, which the collapse rule ignored. *Fix:* any
   follow-up answer that is off-topic or below 2 specificity counts as a
   collapse (-2 on that topic).

**v2 -> v3. Fix 1 broke the fairness case (Nervous fell to 0.90 below Strong).**
Strong said "load the vector store once at startup *instead of* per request".
Nervous said the same thing as "not per request". "Instead of" is a
reasoning marker and "not per" is not, so Nervous's answer had zero concrete
detail, hit the new vocabulary cap and dropped from 7.2 to 1.4 specificity.
One phrasing difference cost six points. *Fix:* first-person concrete plans
("I'd split it into…", "I'd stream tokens…") count as ownership, like the
past-tense "I implemented". Impersonal "you'd use microservices" (the
Bluffer's style) still does not.

### Remaining failure: Average is scored no_hire, expected borderline

The Average persona is *correct but generic*. The baseline only measures
specificity, not correctness, so "correct but unspecific" and "vague" look
alike to it. Average lands at 1.83, closer to Weak (1.20) than to the
borderline band (2.8-3.8). I did **not** lower the thresholds to make this
check pass. Five synthetic transcripts are too few to calibrate thresholds,
and moving them to fit would hide the real weakness. This is the main reason
the production path uses the LLM scorer, with the baseline kept as an
offline fallback and control.

### Other known weaknesses of the baseline
- **Communication** is scored from the same features, so a good plain-English
  analogy ("like books on a map") scores low: Strong got 2/5 and Nervous 1/5.
  Feature counts cannot judge clarity.
- **Correctness is not checked.** A specific but wrong answer ("chunk_size 800
  because bigger is always better, 95% accuracy") would score well.
- **Overfitting risk:** v2 and v3 were tuned on these same five transcripts.
  The fixes are general rules, not persona-specific strings, but a held-out
  persona set would be needed to claim they generalise.

### LLM scorer (`scorer_v1`)
`prompts/scorer_v1.txt` tells the model that fluency is not evidence, that
hesitation is not a weakness and that only post-probe answers count. It has
**not been run against these personas in this checkout** because the eval run
here had no Gemini key. Run `python evals/run_evals.py --scorer llm`. Its
table appears above automatically. Record what fails in
`prompts/ITERATION_NOTES.md` as v1 -> v2 before trusting it.
