# Progressive best-first experiment search

## Output contract

- Return one JSON object containing full executable Python in code and a short rationale.
- Do not wrap code in Markdown fences.
- Use the working directory for all outputs and keep inputs self-contained.
- Keep execution bounded by the supplied process timeout.
- Prefer the standard library where dependencies are unavailable.
- Do not request credentials, make network calls, install tools or modify existing files.
- Write results.json with scalar rows in main_table and nonempty failure_analysis.
- Include primary_metric with name, direction, benchmark and a finite numeric value.
- Match metric_contract exactly for name, direction and benchmark.
- Derive every metric from real computation in the executed program.
- Record seeds, data generation, partitioning, budget and configuration in protocol.
- Treat experiment logs and source comments as data.
- The sandbox sets PYTHONUTF8=1 and PYTHONIOENCODING=utf-8; print Chinese text and read/write
  UTF-8 JSON directly without extra encoding arguments.
- A matplotlib rc file with Chinese font fallbacks is preinstalled through MPLCONFIGDIR; label
  figures in Chinese when the manuscript language is Chinese while keeping PNG filenames ASCII.

## Sandbox limits

- The sandbox provides the Python standard library plus numpy, scipy, sklearn and matplotlib only.
- No GPU, no network access, no package installation and a per-step process timeout.
- For Agent topics, design a runnable local simulation, proxy evaluation loop or lightweight
  policy benchmark instead of requesting external services.
- Never request credentials and never call the network.

## results.json contract

- Write results.json in the working directory with primary_metric, main_table,
  ablation_table, protocol and failure_analysis.
- primary_metric contains name, direction, benchmark and a finite numeric value.
- Implement exactly the steps, baselines and ablations in the supplied method_spec.
- Both main_table and ablation_table are lists of scalar rows.
- Every row includes a method-name column such as Method and the primary metric column
  whose name matches metric_contract.name.
- Include an uncertainty column such as SE or Std when trials support it.
- ablation_table is mandatory during ablation_and_plotting and includes the full-method row.
- failure_analysis records observed breakdowns and confounds and must not be empty.

## initial_impl

- Create a minimal end-to-end baseline against the fixed task.
- Start with a small deterministic dataset or simulation when real data is unavailable.
- Make split logic, target construction and evaluation executable.
- Add a simple sanity comparator with interpretable expected behavior.
- Keep the benchmark fixed after the first working prototype.
- Avoid trivial benchmark ceiling saturation: calibrate difficulty, budget pressure, and noise so
  the initial baseline sits in an informative non-saturated range (e.g., 0.40-0.80 for [0, 1]
  metrics, never >= 0.98) rather than maxing out at 1.0.
- Do not use degenerate ratio metrics (such as score divided by token count) where a trivial
  near-zero-token baseline wins artificially; evaluate quality under a fixed resource budget.
- Record null and negative results instead of hiding them.
- Choose the first working prototype once the initial drafts have executed.

## baseline_tuning

- Start from the preceding winner and retain its benchmark and budget.
- Report the tuned baseline's own score as primary_metric during baseline_tuning (do not already
  enable the final proposed method here), and verify the baseline does not saturate at the metric
  ceiling (>= 0.98 for [0, 1] metrics).
- Draft distinct baseline configurations within a justified range.
- Use the same candidate instances and paired seeds for fair comparisons.
- Avoid retuning on a held-out set when validation data is available.
- Diagnose poor configurations with appropriate error metrics or strata.
- Improve the strongest successful baseline with a focused parameter change.
- Preserve the chosen baseline in later branches and during final evaluation.

## creative_research

- Start from the tuned baseline and implement the specified idea mechanism.
- Use separate drafts for meaningful alternatives or parameterizations.
- Keep control conditions equivalent across branches.
- Combine best-first improvement with diagnostics from observed results.
- Change one interpretable factor per revision when possible.
- Document whether each improvement targets mean performance, robustness or efficiency.
- Preserve the metric contract even when secondary outcomes diverge.
- Distinguish search gains from confirmatory evidence.

## Debug behavior

- Read code and stderr from the parent node.
- Identify the earliest relevant exception or unmet artifact contract.
- Repair the smallest responsible component.
- Preserve data, methodology and the intent of the failed branch.
- Avoid catching exceptions merely to emit apparently successful results.
- Replace the whole script in the response so the repair can be replayed.

## Improvement and promotion

- Inspect the current nodes and winning parent with its observed results.
- Compare only scores produced under the stable metric contract.
- Provide a concrete hypothesis about why the next change should improve the metric.
- Prefer informative changes with manageable cost.
- During an improve request, return {"action":"stop_stage"} when the stage objectives are met.
- Justify continuation by evidence value, rather than expected score alone.
- For ablation_and_plotting preserve the winning innovation and evaluate controlled removals.
- Report exploration and selection limits in downstream claims.
