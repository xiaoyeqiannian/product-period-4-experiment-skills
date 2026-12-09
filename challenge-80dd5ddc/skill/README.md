# Research knowledge-base QA resources

Python 3; optional Poppler `pdftotext`/`pdftoppm`. Keep `scripts/qa_collect.py` beside `SKILL.md` in the installed skill. The collector never mutates source material and uses only paths supplied at runtime; no package installation or network access is required.

Invocation, output contract, boundaries and failure recovery are specified in `SKILL.md`. `examples/minimal-case.json` shows a two-question input with an object-style question list. `inventory.csv` and `report.html` are editable; PDF/PNG are inspection previews, not submission resources. Rerunning with unchanged inputs produces byte-identical `result.json`.

The collector supports string and object questions, and list- or object-style `output_contract`. Request `answers` or `question_results` to retain per-question uncertainty and evidence IDs; aggregate `answer` and `evidence` are always available when contracted. Unreadable files, empty input and missing directories remain explicit failures.

Run the synthetic regression suite with `python3 -m unittest discover -s tests -v` from the Skill directory. It covers independent multi-question evidence, missing evidence, binary input, missing directories and deterministic reruns. The tests create temporary materials and contain no official cases or prepared answers.

Maintain the collector, tests and this documentation together. For review, also check explicit versions, unresolved conflicts, duplicate corroboration, no-text-layer documents and every citation against its verbatim source.
