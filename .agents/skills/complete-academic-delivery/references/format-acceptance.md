# Format Acceptance

## Authority order

1. Explicit user decision for the current deliverable.
2. Current original written requirements.
3. Controlling template for properties it visibly defines.
4. Official current venue or school guidance.
5. Inference, which must never be promoted to a hard rule without review.

Record conflicts instead of flattening these sources into one untraceable rule
pack.

## Semantic regions

Treat cover, front matter, body, references, appendices, and review sheet as
separate regions. At minimum preserve Word section boundaries. A style name such
as `Normal` is not a semantic region: the same style may require different font,
spacing, footer, or page-number behavior on the cover and in the body.

For a supplied reference DOCX, learn paragraph rules with section scope and
section-specific page geometry. Do not apply a first-sample body rule globally.

## Acceptance matrix

Do not report perfect compliance until all applicable rows pass:

| Gate | Evidence |
| --- | --- |
| Written requirement coverage | Ledger IDs mapped to implemented or manual checks |
| Deterministic DOCX rules | Final T-TAgent inspection and issue-level audit |
| Template structure fidelity | Section geometry, cover structure/format, and table topology comparison |
| Content preservation | Text hash, character count, and structure/content fingerprint |
| Render validity | Word/WPS PDF export metadata and rendered-page inspection |
| Human acceptance | Explicit acceptance for high-risk template regions or unresolved visual differences |

A structural fidelity `PASS` is not pixel equivalence. Inspect rendered cover,
page breaks, headers/footers, page numbers, figures, tables, references, and the
final review sheet. If the actual Word/WPS render cannot be inspected, use
`已修改，尚未验收`.
