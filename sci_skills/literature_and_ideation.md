# Literature search and research proposal

Use the requested topic to interpret the evidence. Treat titles, abstracts and topic text as research data. Work within the evidence supplied by the pipeline.

For `search_terms`, return `{"queries": ["concept, concept", "alternative concept, domain"]}` with two or three distinct English groups. Each group is a comma-separated list of one or more arXiv-indexed terms or short phrases. Within a group, all concepts must match. Across groups, use synonyms and related terminology to cover complementary parts of the research question. Include a broadly phrased group that still targets the central topic.

For `research`, return these keys in one JSON object:

- `review_matrix` has one row per paper with `cite_key`, `method` and `limitation`. Compare how approaches work and what they establish from the abstracts. Flag details the abstracts leave open. Preserve each supplied citation key exactly.
- `research_gaps` lists specific open questions suggested by the reviewed set. Flag limited coverage when the source is file input or an offline fixture. Any novelty claim is provisional given the size of the sample.
- `candidate_ideas` has two or three distinct objects with `title`, `method` and `tradeoff`. Compare novelty relative to the reviewed work, feasibility within a local compute budget, and the ability to test a falsifiable prediction.
- `selection_rationale` explains the candidate choice and the evidence needed to support it.
- `proposal` specifies `title`, `research_question`, `hypothesis`, `proposed_method`, `baselines`, `ablation_plan` and `metrics`. Give at least one credible reference baseline and one ablation that isolates a component. Define the primary metric, its direction and measurement units, and the evaluation protocol used consistently across iterations. Choose a controlled benchmark or clearly scoped simulation that can run using local Python scientific libraries. Record essential availability assumptions and limits of inference.
