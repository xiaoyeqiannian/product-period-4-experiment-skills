# Minimal example (illustrative, not an official case)

Given `/input/paper.pdf`, `/input/target-template.pptx`, and a five-slide workorder, ask the agent: “Create the requested five-slide, eight-minute ML-reviewer talk using only sourced claims. Preserve the template and export all previews.”

After the deck exists, save source-verified rows as `/app/work/verified-results.json` and run:

```bash
python3 /skills/weekly-skill/scripts/bind_results.py --deck /app/output/presentation.pptx --results-json /app/work/verified-results.json --figure /app/work/source-figure.png --figure-reference "Figure 1; Fig.1; p.3"
```

Expected output includes the editable deck, rendered PDF/PNG previews, page-level evidence map, speaker notes, and validation/change records.
