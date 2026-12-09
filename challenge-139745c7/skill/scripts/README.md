# scripts/

`rfs.py` — deterministic research-file inventory, indexing, search and evidence
verification. Python 3.8+, standard library only.

```bash
python3 rfs.py inventory --roots DIR [DIR ...] --out inventory.json
python3 rfs.py extract   --roots DIR [DIR ...] --out index.json
python3 rfs.py search    --index index.json --query "..." [--filter k=v ...] [--top N] --out candidates.json
python3 rfs.py verify    --result result.json [--index index.json]
python3 rfs.py run       --case /input/case.json --work /app/work --output /app/output
```

Optional: install `pypdf` (or `PyPDF2` / `pdfminer.six`) to enable PDF text
extraction. Without it, PDFs are reported as `text_unavailable` rather than
guessed. DOCX/PPTX/XLSX need no extra dependency.

Exit codes: `0` ok, `2` usage error. A run with unreadable files still exits `0`
and lists them under `failures`; the exit code never hides a failure.
