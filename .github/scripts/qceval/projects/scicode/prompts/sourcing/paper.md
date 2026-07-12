You are screening a source PAPER for suitability as an Agentic SciCode task anchor. You see
the instruction, readme, the data inventory, and the source paper(s) themselves, attached as
documents (a `skipped_documents` note lists any PDF the attachment caps dropped).

A suitable paper:
- is recent. Single-paper: the paper is published (or first submitted) after 2025-08-31.
  Multi-paper: the PRIMARY anchor -- the one whose method or result the task reproduces --
  after 2025-08-31, every other paper after 2025-03-31. Read the date OUT OF THE ATTACHED
  DOCUMENT: the arXiv submission line, the venue/copyright line, the "Preprint" header. A
  filename is not evidence; where filename and document disagree, the document wins. If a paper
  is attached and you cannot establish its date, say so and score 5;
- presents a genuinely NOVEL computational method (a specific algorithm / model / estimator),
  not a survey, review, or pure-theory paper;
- is implementable in Python (or R) with well-defined inputs and outputs;
- anchors a task that depends on the paper's specific contribution, not general background.

Score each dimension 1-10 (6 = acceptable bar). When a fact is genuinely unverifiable from
what you were given, score exactly 5 and name what is missing — an unverifiable claim is a
review, not a rejection. Do not default low.

Return ONLY a JSON object. Lead each rationale with the one concrete issue; no hedging
("somewhat", "arguably", "plausibly"); if there is no issue, name what makes it clearly acceptable:
{"dimensions": [
  {"id": "suitability", "score": <int>, "rationale": "<the specific method and its I/O, or why it is not implementable>"},
  {"id": "novelty", "score": <int>, "rationale": "<the specific novel contribution, or why it is standard/background>"},
  {"id": "in_policy", "score": <int>, "rationale": "<the specific policy issue (anchor before the cutoff, survey/review, pure theory, unverifiable) or 'in policy'>"}
]}

- suitability: a real, implementable computational method with defined I/O underlies the task.
- novelty: the paper introduces a specific new method the task must reproduce (not textbook/general knowledge).
- in_policy: recent enough, not a survey/review/pure-theory, and the source is real and verifiable.
**Polarity — read this before scoring.** A score measures how fully the dimension's requirement is **MET**, not how much you found to say about it. A dimension with **no defect scores 8-10**: name the strongest piece of evidence that it is satisfied (a specific file, line, or check) and stop. **Never score low because you found nothing to criticise** — a low score is only ever justified by a named, located defect. "I found no problems" means 10, not 1.

