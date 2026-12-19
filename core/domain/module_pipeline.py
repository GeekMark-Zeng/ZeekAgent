"""Bounded collaboration contracts for versioned, independently checked deliveries."""

from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import InitErrorDetails

from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import VerificationCheck

PlanId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
PlanText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)]
PlanNote = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4096)]
ReferenceList = Annotated[list[PlanId], Field(max_length=64)]


def _unique(values: list[str], label: str) -> list[str]:
    if len(set(values)) != len(values):
        raise ValueError(f"{label} must be unique.")
    return values


def _exact_file(path: str) -> str:
    if path == ".":
        raise ValueError(
            "The project-root shorthand '.' is not an exact file. Select overall modules with "
            "module_ids and use input_paths=[] when no extra files are needed; otherwise list "
            "each extra relative file explicitly. This is not run_shell.input_paths."
        )
    try:
        validate_snapshot_path(path)
    except ValueError as error:
        raise ValueError(
            "Use an exact workspace-relative file such as 'src/game.js', with '/' separators. "
            "Absolute paths, empty or dot segments, parent traversal and .git are forbidden."
        ) from error
    if len(path) > 4096 or any(character in path for character in "*?[]\r\n"):
        raise ValueError(
            "Declare exact relative files up to 4096 characters, not directory patterns."
        )
    if any(part.endswith((" ", ".")) for part in path.split("/")):
        raise ValueError("File paths must not contain platform-dependent aliases.")
    return path


ModuleFile = Annotated[str, AfterValidator(_exact_file)]


def _unique_paths(paths: list[str]) -> list[str]:
    if len({path.casefold() for path in paths}) != len(paths):
        raise ValueError("File paths must be unique without case aliases.")
    return paths


def _names(values: set[str]) -> str:
    ordered = sorted(values)
    return ", ".join(ordered[:4]) + (f" (+{len(ordered) - 4} more)" if len(ordered) > 4 else "")


class ModulePlan(StrictModel):
    """A delivery unit; owner_key binds to a persistent task separately from this ID."""

    id: PlanId = Field(description="Stable delivery-unit ID referenced by scopes and depends_on.")
    owner_key: PlanId = Field(
        description="Stable original file owner; use 'main' for the main agent. Bind a developer "
        "with the same start_agent_task.owner_key. Revisions and repairs cannot reassign its files."
    )
    objective: PlanText
    files: Annotated[list[ModuleFile], Field(min_length=1, max_length=256)] = Field(
        description="Exact workspace-relative files owned by this module, including any tests it "
        "creates. Use '/' separators; no '.', directories, globs, absolute paths or .git. "
        "Different "
        "owners cannot overlap. Declaring files does not grant filesystem permission."
    )
    acceptance_criteria: Annotated[list[PlanText], Field(min_length=1, max_length=64)]
    depends_on: ReferenceList = Field(
        default_factory=list,
        description="Module IDs whose actual accepted output is needed before this module starts. "
        "Must be acyclic. Runtime calls or a shared stable interface alone are not "
        "serial dependencies.",
    )
    dependency_notes: PlanNote = Field(
        default="",
        description="Required when depends_on is nonempty: explain the prerequisite output "
        "and release condition.",
    )
    interface_contract: PlanNote = Field(
        default="",
        description="Concrete shared inputs, outputs and call/data contracts needed "
        "for independent work.",
    )
    parallel_notes: PlanText = Field(
        description="Explain which work can proceed in parallel and what must wait; "
        "avoid speculative module splitting."
    )

    _validate_files = field_validator("files")(_unique_paths)

    @field_validator("depends_on")
    @classmethod
    def unique_dependencies(cls, values: list[str]) -> list[str]:
        return _unique(values, "Module dependencies")

    @model_validator(mode="after")
    def explain_dependencies(self) -> Self:
        if self.depends_on and not self.dependency_notes:
            raise ValueError("dependency_notes must explain the accepted prerequisite inputs.")
        return self


class ModuleRelationship(StrictModel):
    """Runtime interactions are separate from implementation ordering and may cycle."""

    id: PlanId
    source: PlanId
    target: PlanId
    kind: Literal["call", "data", "shared_state"]
    contract: PlanText

    @model_validator(mode="after")
    def distinct_modules(self) -> Self:
        if self.source == self.target:
            raise ValueError("A module relationship must connect distinct modules.")
        return self


class ModuleVerificationScope(StrictModel):
    """One check of a fixed module combination, never proof of its own input closure."""

    id: PlanId
    level: Literal["module", "group", "overall"]
    module_ids: Annotated[list[PlanId], Field(min_length=1, max_length=64)] = Field(
        description="Checked module IDs: exactly one for module, at least two for group, all "
        "modules for required overall checks. Their files and required accepted inputs "
        "are included automatically."
    )
    requirement_ids: ReferenceList = Field(
        default_factory=list,
        description="Explicit keys from plan.requirements verified by this check. "
        "Every requirement must appear on at least one enabled, required check; "
        "instructions alone do not establish coverage.",
    )
    relationship_ids: ReferenceList = Field(
        default_factory=list,
        description="Explicit plan.relationships IDs tested together. Every relationship needs an "
        "enabled, required group or overall check containing both endpoint modules.",
    )
    input_paths: Annotated[list[ModuleFile], Field(max_length=1024)] = Field(
        default_factory=list,
        description="Additional exact workspace-relative files needed by this check. module_ids "
        "already includes module files; omit or use [] if no extra files are needed. Unlike "
        "run_shell.input_paths, '.' is forbidden, as are directories and globs. "
        "Use '/' separators. "
        "Other modules' files require accepted deliveries and may add serial prerequisites; "
        "unowned test/config files must be available in the permitted frozen view. "
        "Never grants access.",
        examples=[[], ["tests/game.test.js", "package.json"]],
    )
    check: VerificationCheck

    _validate_input_paths = field_validator("input_paths")(_unique_paths)

    @field_validator("module_ids", "requirement_ids", "relationship_ids")
    @classmethod
    def unique_references(cls, values: list[str]) -> list[str]:
        return _unique(values, "Scope references")

    @model_validator(mode="after")
    def valid_scope_size(self) -> Self:
        if self.level == "module" and len(self.module_ids) != 1:
            raise ValueError("A module scope must identify exactly one delivery unit.")
        if self.level == "group" and len(self.module_ids) < 2:
            raise ValueError("A group scope must identify at least two delivery units.")
        return self


class ModulePipelinePlan(StrictModel):
    """An approved plan proposes ownership; it never grants filesystem permissions."""

    design_summary: PlanText
    requirements: Annotated[dict[PlanId, PlanText], Field(min_length=1, max_length=64)] = Field(
        description="Stable requirement IDs mapped to observable acceptance criteria. Link every "
        "ID explicitly through scopes.requirement_ids on enabled, required checks."
    )
    modules: Annotated[list[ModulePlan], Field(min_length=1, max_length=64)]
    relationships: Annotated[list[ModuleRelationship], Field(max_length=128)] = Field(
        default_factory=list,
        description="Runtime call/data/shared-state contracts, separate from development ordering. "
        "Link each ID through scopes.relationship_ids on a required group or overall check.",
    )
    scopes: Annotated[list[ModuleVerificationScope], Field(max_length=128)] = Field(
        default_factory=list,
        description="Declare only the checks needed for the actual change. Coverage may be "
        "admitted incrementally; missing module, requirement and relationship coverage stays "
        "pending and blocks final acceptance. Enabled, required checks can cover multiple "
        "modules; no fixed combination of local, group and overall checks is mandatory. "
        "Relationship coverage requires a group or overall check with both endpoints.",
    )
    non_goals: Annotated[list[PlanText], Field(max_length=64)] = Field(default_factory=list)

    @model_validator(mode="after")
    def coherent_plan(self) -> Self:
        _unique([module.id for module in self.modules], "Module IDs")
        _unique([relationship.id for relationship in self.relationships], "Relationship IDs")
        _unique([scope.id for scope in self.scopes], "Scope IDs")
        _unique([scope.check.name for scope in self.scopes], "Check names")
        self._validate_dependency_graph()
        self._validate_ownership()
        self._validate_scope_coverage()
        return self

    def _validate_dependency_graph(self) -> None:
        modules = {module.id: module for module in self.modules}
        remaining = {module.id: set(module.depends_on) for module in self.modules}
        for dependencies in remaining.values():
            if dependencies - modules.keys():
                raise ValueError("An implementation dependency references an unknown module.")
        while remaining:
            ready = {key for key, dependencies in remaining.items() if not dependencies}
            if not ready:
                raise ValueError("Implementation dependencies must not contain a cycle.")
            remaining = {
                key: dependencies - ready
                for key, dependencies in remaining.items()
                if key not in ready
            }

    def _validate_ownership(self) -> None:
        claimed: dict[str, str] = {}
        for module in self.modules:
            for path in module.files:
                key = path.casefold()
                owner = claimed.get(key)
                if owner is not None and owner != module.owner_key:
                    raise ValueError("File ownership cannot overlap between different owners.")
                claimed[key] = module.owner_key
        for path in claimed:
            parts = path.split("/")
            if any("/".join(parts[:index]) in claimed for index in range(1, len(parts))):
                raise ValueError("File proposals cannot overlap a file with a directory.")

    def _validate_scope_coverage(self) -> None:
        module_ids = {module.id for module in self.modules}
        relationships = {relationship.id: relationship for relationship in self.relationships}
        errors: list[InitErrorDetails] = []

        def reject(location: tuple[str | int, ...], message: str) -> None:
            errors.append(
                {
                    "type": "value_error",
                    "loc": location,
                    "input": None,
                    "ctx": {"error": ValueError(message)},
                }
            )

        for index, relationship in enumerate(self.relationships):
            missing = {relationship.source, relationship.target} - module_ids
            if missing:
                reject(
                    ("relationships", index),
                    "Relationship references unknown modules: " + _names(missing),
                )
        for index, scope in enumerate(self.scopes):
            for field, declared in (
                ("module_ids", module_ids),
                ("requirement_ids", set(self.requirements)),
                ("relationship_ids", set(relationships)),
            ):
                missing = set(getattr(scope, field)) - declared
                if missing:
                    reject(
                        ("scopes", index, field), "Scope references unknown IDs: " + _names(missing)
                    )
            for relationship_id in scope.relationship_ids:
                linked = relationships.get(relationship_id)
                if linked and {linked.source, linked.target} - set(scope.module_ids):
                    reject(
                        ("scopes", index, "module_ids"),
                        f"Relationship {relationship_id} must include both endpoints "
                        "in module_ids.",
                    )

        if errors:
            raise ValidationError.from_exception_data(type(self).__name__, errors)

    def pending_coverage(self) -> dict[str, list[str]]:
        """Coverage may be admitted later, but cannot disappear at final acceptance."""
        required = [scope for scope in self.scopes if scope.check.required and scope.check.enabled]
        return {
            "requirements": sorted(
                set(self.requirements)
                - {key for scope in required for key in scope.requirement_ids}
            ),
            "relationships": sorted(
                {edge.id for edge in self.relationships}
                - {
                    key
                    for scope in required
                    if scope.level in {"group", "overall"}
                    for key in scope.relationship_ids
                }
            ),
            "modules": sorted(
                {module.id for module in self.modules}
                - {key for scope in required for key in scope.module_ids}
            ),
        }
