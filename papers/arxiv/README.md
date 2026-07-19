# arXiv preprint — Where LLMs Actually Add Value (US-13.1 / US-13.2)

**Canonical source of truth:**
[`docs/HONEST_AI_VALUE_REVIEW.md`](../../docs/HONEST_AI_VALUE_REVIEW.md)
(full working paper, checklist, publication path, roadmap story IDs).

This directory is the **shortened arXiv preprint** of that document.
Single-column, self-contained preprint style (no external `.sty`), `natbib`
numeric citations. All references verified against arXiv abstract pages on
2026-07-18. When facts change, update the markdown first, then sync substance
here so US-13.2 does not drift.

## Build

```bash
pdflatex main.tex && bibtex main && pdflatex main.tex && pdflatex main.tex
# or: latexmk -pdf main.tex
```

Requires TeX Live with `lmodern`, `microtype`, `natbib`, `xcolor`,
`booktabs`, `titlesec`, `hyperref` (Debian/Ubuntu:
`texlive-latex-recommended texlive-latex-extra texlive-bibtex-extra lmodern
texlive-fonts-recommended`). Compiles cleanly on TeX Live 2023+; arXiv
defaults to TeX Live 2025.

## Submission checklist (do not submit before these are green)

1. **v2 evidence lands** — fold in the 2026-08-08 guardrail-review outcome,
   the US-11.3 power analysis, and the US-11.4 committee ablation before (or
   as the first revision after) announcement. See roadmap US-13.2 gate.
2. **Read the PDF end-to-end** — author name/affiliation/email, numbers vs
   `fixtures/dev/*.json`, and every citation.
3. Strip comments from `main.tex` (arXiv publishes the source).
4. Upload `main.tex` + `references.bib` + `main.bbl` (arXiv runs its own
   TeX; including the generated `.bbl` avoids BibTeX surprises).
5. Primary category **q-fin.TR**, cross-list **cs.CE** (endorsement may be
   required the first time you submit to q-fin.TR).
6. License: **CC BY 4.0** recommended (allows the public mirror and future
   journal versions); arXiv's default non-exclusive license also works.
7. After the announcement, add the arXiv ID to
   `docs/HONEST_AI_VALUE_REVIEW.md`, the README, and `roadmap.ts` (US-13.2).

## Build note (VPS)

This host may not have TeX Live installed (`pdflatex` absent). Rebuild the PDF
on a machine with TeX before arXiv upload; source changes in `main.tex` do not
require a committed PDF (PDFs are gitignored).
