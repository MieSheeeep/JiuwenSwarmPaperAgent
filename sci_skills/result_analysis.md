# Result analysis

## analysis

- Return a JSON object {"findings": [...], "caveats": [...]}.
- Each finding has nonempty claim, evidence and implication strings.
- evidence must cite numbers that appear in the supplied stats or results; never estimate,
  recompute or invent a number.
- claim states a directional conclusion supported by the evidence.
- implication states what the result means for the research question.
- caveats is a nonempty list of limitations such as proxy data, offline evaluator or no transfer test.
- Do not present exploratory selections as confirmatory findings.