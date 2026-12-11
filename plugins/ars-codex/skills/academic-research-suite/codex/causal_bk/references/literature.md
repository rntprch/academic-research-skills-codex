# Literature task

Start from the user's research question and supplied sources. Search primary
papers and their references/citing work, recording actual queries and access
failures. Source count is not a quality metric. Compare estimands, graph classes,
knowledge semantics, error models, query costs, guarantees and code availability.
Keep missing information as unknown, not as evidence that a method lacks a feature.

Useful starting comparisons when relevant: ECCS (targeted graph verification and
joint edits), Padh et al. (effect bounds across candidate DAGs), RoaDs (imperfect
structural constraints), PRCD-MAP (learned trust). Verify their versions and claims.
Do not announce novelty from a combination of keywords or an unsuccessful search.

Required outputs:

1. `review.md`: synthesis, closest alternatives, specific differences, limitations
   and next discriminating checks. Separate author statements from your inferences.
2. `sources.json`: list of objects with `source_id`, `title`, `url`, `version`,
   `access_level` (`full_text_available`, `abstract_only`, `metadata_only`,
   `unavailable`), `read_scope` (`full_work`, `selected_sections`, `abstract_only`,
   `metadata_only`, `not_read`), `sections_read` (list), `limitations` (list).
   Availability of a PDF does not imply it was read in full. Full-text reading
   requires at least one source-bound evidence row below.
3. `evidence.json`: list with `claim_id`, `source_id`, `claim`, `assessment`
   (`supports`, `partly_supports`, `contradicts`, `unresolved`), `locator`,
   `source_file`, `source_sha256`, `excerpt`. Each source file is a relative path
   inside this task's outputs (usually `source_texts/ID.txt`). Save text actually
   retrieved, identify its extraction method in review.md, and preserve the source
   URL/version. An excerpt must match that saved text exactly. Keep all displayed
   excerpts together to at most 25 words per source. A match verifies provenance,
   not the claim's meaning. Missing source text uses null file/hash and an empty
   excerpt with `unresolved`; never manufacture a source to satisfy a validator.
4. `search_log.json`: list of actual searches with `query`, `tool`, `outcome`.
5. `references.bib`: bibliography with known metadata only.

Copy only the evidence needed for the task; local source files are task inputs,
not material for publishing in the fork. Respect the user's search/time limits.
Do not launch provider APIs or other model workers to evade those limits.
