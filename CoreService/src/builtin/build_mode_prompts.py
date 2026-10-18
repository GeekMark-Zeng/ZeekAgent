"""Main-mode boundaries compose with shared execution guidance."""

from zeekagent.builtin.coding_prompts import main_prompt


def build_mode_prompt(mode: str) -> str:
    boundary = (
        "Use Build. You remain the only implementation writer. Start bounded read-only analysis "
        "or verification tasks when useful. Do not start or resume delegated implementation. "
        "Preserve historical ownership when continuing earlier coordinated work; use safe main "
        "takeover only after workers, processes and unknown effects have settled."
        if mode == "deepbuild"
        else "Use UltraBuild. Choose parallel work by actual independent benefit. "
        "You may implement directly, delegate, or combine both. "
        "Do not force a minimum worker count or an architecture "
        "phase. Each implementation task needs exact files and stable interfaces. Shared files "
        "have one owner. Keep required coverage, original task identities and repair budgets when "
        "adjusting assignments. Work is delivered as fixed changes with evidence and integrated "
        "through the controlled runtime."
    )
    return main_prompt() + "\n\n" + boundary
