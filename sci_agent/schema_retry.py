"""Retry structured model calls with the validator error appended to the system prompt."""


def call_with_schema_retry(llm, stage, skill, payload, validate, *, retries=2):
    """Call the model, validate its JSON contract, and retry with explicit feedback."""
    error = None
    for _ in range(retries + 1):
        prompt = skill
        if error is not None:
            prompt = (f"{skill}\n\nYour previous response was rejected: {error}\n"
                      "Return a corrected JSON object that satisfies the contract exactly.")
        answer = llm.complete(stage, prompt, payload)
        try:
            return validate(answer)
        except ValueError as exc:
            error = str(exc)
    raise ValueError(f"{stage} failed its JSON contract after {retries + 1} attempts: {error}")