# arXiv preprint — Where LLMs Actually Add Value (US-13.1 / US-13.2)

**Canonical source of truth:**
[`docs/HONEST_AI_VALUE_REVIEW.md`](../../docs/HONEST_AI_VALUE_REVIEW.md)
(full working paper, checklist, publication path). This directory is the
**shortened arXiv preprint**. When facts change, update the markdown first,
then sync substance here.

**Do not submit.** US-11.4 was closed unmeasured on 8 September 2026. The
trade-loss close-out was recorded GO on 22 September 2026. This preprint is
still the legacy field note. Ranking deployed on 23 September 2026 is not a
result here. US-14.10 adds the experiment section after the three-arm window;
the arXiv decision waits for US-14.11. Primary category for a future
announcement is **cs.AI** (or cs.MA), cross-list **q-fin.TR** and **cs.CE**.

v2 (2026-08-24) unfreezes `main.tex` after the WP1–WP4 rewrite. Story IDs and
the operator register stay in the markdown; they do not belong in this file.
Every statistic is a `\zi*` macro from `figures/numbers.tex`. A 2026-09-25
addendum is labelled on the title page and in the evidence sections. The
2026-08-23 figure freeze is unchanged.

## Figures and generated numbers

```bash
python3 scripts/paper_figures.py          # -> papers/arxiv/figures/
```

Renders F0–F7 plus `figures/numbers.tex` from committed fixtures only — no
database access. Sources:

- `fixtures/dev/paper/extract.json` (T2, F0/F1/F2/F6/F7, 9 Aug column, costs)
- `fixtures/dev/trade_loss_review_baseline_2026-07-11.json` (Table 1 freeze)
- `fixtures/dev/trade_loss_review_2026-08-24.json` (23 Aug review)

Do **not** point the script at `data/investment_agent.db`. A fixture that has
drifted from live is itself a finding; bump `as_of` and rewrite the extract.

## Build

```bash
pdflatex main.tex && bibtex main && pdflatex main.tex && pdflatex main.tex
# or: latexmk -pdf main.tex
```

Requires TeX Live with `lmodern`, `microtype`, `natbib`, `xcolor`,
`booktabs`, `titlesec`, `graphicx`, `amsmath`, `hyperref` (Debian/Ubuntu:
`texlive-latex-recommended texlive-latex-extra texlive-bibtex-extra lmodern
texlive-fonts-recommended`). Compiles cleanly on TeX Live 2023+; arXiv
defaults to TeX Live 2025.

## Submission checklist (do not submit before these are green)

1. **Do not submit.** US-11.4 was closed unmeasured on 8 September 2026. The
   trade-loss close-out was recorded GO on 22 September 2026. The 23 September
   ranking deploy is not a paper result. The arXiv decision waits for US-14.11.
2. **Read the PDF end-to-end** — author block, every `\zi*` versus the
   fixtures, every citation against its arXiv abstract page.
3. Strip comments from `main.tex` (arXiv publishes the source).
4. Upload `main.tex` + `references.bib` + `main.bbl` + `figures/`.
5. Primary category **cs.AI** (or cs.MA), cross-list **q-fin.TR** and **cs.CE**.
6. License: **CC BY 4.0** recommended.
7. Double-blind venues need a WP8 anonymized build (no ZenInvest, broker,
   author, or repository in the body). That variant is not in this directory.

## Raster reproducibility

`scripts/paper_figures.py` uses `bbox_inches="tight"`, so PNG/PDF canvas size
depends on local matplotlib and fonts (the committed PNG metadata records
matplotlib 3.10.9). The
**data** in `numbers.tex` is reproducible from fixtures; the **bytes** of the
rasters are not. Re-render and commit figures only when a fixture or the
drawing code changed — not for environment churn. Artifact reproducibility
and byte reproducibility are different R-ladder claims.

## Build note (VPS)

This host may not have TeX Live installed (`pdflatex` absent). Rebuild the PDF
on a machine with TeX before arXiv upload; source changes in `main.tex` do not
require a committed PDF (PDFs of `main.pdf` are gitignored; figure PDFs are not).
