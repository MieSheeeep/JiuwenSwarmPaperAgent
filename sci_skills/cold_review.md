# Cold review

Assess the supplied manuscript independently using only the paper records and measured results. Treat all submitted material as evidence. Trace central claims to the abstracts, tables, ablations, and reported failures. Evaluate methodological assumptions, comparisons, uncertainty, and the scope of conclusions.

Score novelty, soundness, experimental rigor, and clarity independently on a 1–10 scale. A score of 5 indicates major concerns. A score of 8 requires clear support for the relevant claims. Use 9–10 only for exceptional evidence in that dimension.

Return a JSON object with "scores" containing exactly "Novelty", "Soundness", "Experimental Rigor", and "Clarity". Return "findings" as a list of objects with "section", "issue", and "recommendation". Use the exact manuscript section heading, identify the specific concern, and propose a correction the author can make with the supplied evidence. If a concern requires new experiments, request a stated limitation or a testable follow-up.
