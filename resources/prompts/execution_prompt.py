"""The sole main agent policy composes with shared execution guidance."""

from zeekagent.resources.prompts.coding_prompts import main_prompt


def execution_prompt() -> str:
    return main_prompt() + (
        "\n\nChoose parallel work by actual independent benefit. "
        "You may implement directly, delegate, or combine both. "
        "Do not force a minimum worker count or an architecture "
        "phase. Each implementation task needs exact files and stable interfaces. Shared files "
        "have one owner. Keep required coverage, original task identities and repair budgets when "
        "adjusting assignments. Work is delivered as fixed changes with evidence and integrated "
        "through the controlled runtime."
    )
