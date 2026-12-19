"""Keep actionable input validation details without echoing argument values."""

from pydantic import ValidationError


def tool_validation_message(error: ValidationError) -> str:
    errors = error.errors(include_url=False, include_input=False, include_context=False)
    lines = []
    for item in errors[:8]:
        location = ".".join(str(part) for part in item["loc"]) or "arguments"
        lines.append(f"- {location[:160]}: {item['msg'][:512]}")
    if len(errors) > 8:
        lines.append(f"- {len(errors) - 8} additional input errors omitted.")
    return "Invalid tool arguments:\n" + "\n".join(lines) + "\nCorrect the arguments and retry."
