# Experiment coding and repair

Return a JSON object with one field, `code`, containing the complete Python 3.11+ program. Use the supplied proposal to implement a domain-relevant controlled benchmark. Use self-contained data generation or locally available evidence. Identify simulated data and proxy tasks. Use standard scientific libraries such as numpy, scipy, scikit-learn and matplotlib where appropriate, with no downloads, shell commands, credential access, or network access.

Evaluate the proposed method and meaningful baselines under matched conditions, with single-factor ablations, deterministic seeds, and observed error or failure strata. Quantify variation with repeated trials or uncertainty intervals when meaningful. Keep preprocessing and tuning separate from evaluation. State what is held fixed and what the benchmark omits.

Write UTF-8 `results.json` in the working directory. Required keys are `main_table` and `ablation_table` (nonempty lists of scalar-valued row objects), `failure_analysis` (nonempty string, list, or object), and `primary_metric` (object with `name`, `direction` set to `min` or `max`, finite numeric `value`, and a stable `benchmark` identifier reflecting the protocol). Save readable high-resolution plots in `figures/*.png` with ASCII alphanumeric filenames beginning with a letter or digit, and optional hyphens, underscores or dots.

For a revision, change the proposed method according to the recorded diagnosis and preserve the benchmark, evaluation cases, budgets, comparators, metric direction and reporting definitions. For a debug request, repair the reported traceback or artifact contract failure while preserving the experiment. Compute metrics and draw figures from actual execution. Report negative findings as measured.
