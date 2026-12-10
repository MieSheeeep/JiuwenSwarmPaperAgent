# Systematic ablation and report figures

## Frozen reference

- Start from the creative research winner and reproduce its full-model score.
- Freeze tuned baseline parameters, selected method, data, budget and metric.
- Use identical seeds and paired cases for competing methods.
- Record the selection regime and declare any dataset reuse.
- If data is synthetic, record the data generator and all oracle inputs.
- Preserve the full method in the main comparison.
- Include a simple comparator and the tuned baseline.
- Report denominators and missing observations.
- Avoid conflating efficiency changes with accuracy when budget differs.

## Components and controls

- Map each ablation to a component in the idea's ablation_plan.
- Remove or substitute one component at a time.
- Use an interpretable control for each substitution.
- Keep capacity, budget and input availability comparable where possible.
- Document any constraint that necessarily changes with the intervention.
- If two components interact, add a factorial comparison when affordable.
- Avoid retuning individual removals unless the protocol explicitly addresses fairness.
- Include the complete method as the anchor row in ablation_table.
- Label each row with the component removed or replaced.
- Attach scope and limitations to any claim about necessity.

## Statistics and evidence

- Calculate metrics from raw observations, never from model estimates.
- Include numeric uncertainty when trials support it.
- State whether an interval uses paired differences, SE, or bootstrap quantiles.
- Use uncertainty appropriate to the unit of resampling.
- Identify aggregate shifts that reverse within subgroups.
- Keep exploratory outcomes separate from confirmed results.
- Preserve unexpected degradations and ties.
- Use failure_analysis to summarize observed breakdowns and confounds.
- Report which hypotheses the measured outcomes address.
- Keep all required results.json rows scalar and serializable.

## PNG deliverables

- Save the main comparison and ablation plot as distinct PNG files under figures/.
- Use descriptive ASCII names such as comparison.png and ablation.png.
- Use at least 1200 x 700 pixels, for example figsize=(10, 6) with dpi=150.
- Target legible labels at the document's final display size.
- In Chinese mode, use clear Chinese titles, axis labels and legends; the sandbox matplotlib
  rc file already provides Microsoft YaHei / SimHei / Noto Sans CJK fallbacks.
- Keep PNG filenames pure ASCII even when chart text is Chinese.
- Select colorblind-readable colors with sufficient contrast.
- Encode treatments with distinguishable names or shapes as well as color.
- Show metric units or scale and direction when ambiguity is possible.
- Include uncertainty in plots when available and explain its meaning.
- Avoid decorative effects that obscure differences.
- Keep axes consistent across panels with comparable scales.
- Avoid clipping long labels, tick marks, legends or uncertainty indicators.
- Close figures after writing them.
- The manager renders search_tree.png from the recorded graph and lineage.
- Do not invent branches, node scores or execution failures for the tree diagram.

## Verification

- Ensure image filenames agree with the exported results.
- Verify that the full configuration matches the parent protocol.
- Verify that plots agree with their source tables.
- Confirm that figures distinguish the tuned baseline from the full method.
- On an improve request return stop_stage when further reruns add no evidence.
- Report limitations with the same precision as positive findings.
