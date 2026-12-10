# Method specification

## method_design

- Return a JSON object with steps, hyperparameters, complexity, baseline_map, ablation_map, predictions.
- steps contains at least three objects; each has nonempty name, operation, description,
  inputs and outputs; inputs and outputs are nonempty string lists.
- hyperparameters is a nonempty dictionary of concrete settings.
- complexity states time and space growth in one nonempty string.
- baseline_map keys must copy every item of idea.baselines verbatim; values describe the implementation.
- ablation_map keys must copy every item of idea.ablation_plan verbatim; values describe the variant.
- predictions is a nonempty list of falsifiable statements with an expected direction.
- Implement exactly these baselines and ablations in later experiment code.
- Prefer a method that runs in a local Python process with numpy/scipy/sklearn/matplotlib.