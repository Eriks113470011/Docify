# Synthetic matcher engineering fixtures

The manifest is `../training-demo.json`. It reuses the existing orders/devices smoke sources for train and staff for development, preserving their original source-family IDs. Those fixtures must not be relabeled as independent final-test sources in another manifest.

Books and weather are separately handwritten synthetic test scenarios with independently written field and complete row expectations. They include unfamiliar labels, irrelevant numeric fields, false-friend names, required values, mixed types, invalid dates, constraints and a duplicate. These are software fixtures containing no real people or proprietary source data. They are not a frozen research benchmark and cannot establish real-world accuracy.

Candidate truth comes from field labels; row expectations are not generated from Docify predictions. Some intentionally difficult fields have no type-inference label, so the type metric's denominator may be zero for those cases. For real experiments, curate independently reviewed type labels too. See `UPGRADE-v1.1.md` for split safeguards and interpretation.
