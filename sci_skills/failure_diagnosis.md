# Failure diagnosis and evolution

For diagnosis, return a JSON object with four nonempty text fields `cause`, `improvement`, `prediction`, and `confound`. Ground the suspected cause in the observed table and failure strata. Separate correlation from mechanism. Propose a concrete change to the method and a falsifiable expectation expressed in the original metric. Name a competing explanation or limitation.

For experiment evolution, return the complete revised program in `code`. Implement the proposed method change and its relevant ablation while holding evaluation cases, seeds, comparator settings, budget, primary metric, and benchmark identifier fixed. Keep the results schema and compute each value anew.
