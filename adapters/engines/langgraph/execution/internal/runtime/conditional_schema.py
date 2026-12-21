"""Project finite object conditions without changing the authoritative local validator."""

from typing import Any


def _conditional(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    if {"if", "then", "else", "allOf"} & value.keys():
        return True
    # Property and definition names are data, e.g. BehaviorScenario.then.
    for keyword in ("properties", "$defs", "definitions", "patternProperties"):
        if any(_conditional(child) for child in value.get(keyword, {}).values()):
            return True
    for keyword in ("oneOf", "anyOf", "prefixItems"):
        if any(_conditional(child) for child in value.get(keyword, [])):
            return True
    return _conditional(value.get("items")) or _conditional(value.get("additionalProperties"))


def _partition(
    definition: dict[str, Any], predicate: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    if not isinstance(definition, dict) or not isinstance(predicate, dict):
        return None
    if "$ref" in definition or "const" in definition:
        return None
    if definition.get("type") == "boolean" and predicate.keys() == {"const"}:
        flag = predicate["const"]
        if type(flag) is bool and "enum" not in definition:
            return {**definition, "const": flag}, {**definition, "const": not flag}
    if definition.get("type") == "string" and predicate.keys() == {"enum"}:
        choices = definition.get("enum")
        selected = predicate["enum"]
        if isinstance(choices, list) and isinstance(selected, list):
            yes = [v for v in choices if v in selected]
            no = [v for v in choices if v not in selected]
            if yes and no:
                return {**definition, "enum": yes}, {**definition, "enum": no}
    return None


def _object_union(schema: dict[str, Any]) -> dict[str, Any] | None:
    """Carry required parent fields into each branch when narrowing nullable discriminators."""
    if schema.get("type") != "object" or "anyOf" not in schema:
        return schema
    base = {k: v for k, v in schema.items() if k not in {"title", "description", "anyOf"}}
    branches = []
    for branch in schema["anyOf"]:
        if not isinstance(branch, dict) or branch.keys() - {"properties", "required"}:
            return None
        fields = dict(schema.get("properties", {}))
        for name, restriction in branch.get("properties", {}).items():
            if not isinstance(restriction, dict) or restriction.keys() - {"type", "minLength"}:
                return None
            field = fields.get(name, {})
            options = [
                item
                for item in field.get("anyOf", [])
                if item.get("type") == restriction.get("type")
            ]
            if len(options) != 1:
                return None
            selected = {k: v for k, v in field.items() if k not in {"anyOf", "default"}}
            selected.update(options[0])
            if "minLength" in restriction:
                selected["minLength"] = max(selected.get("minLength", 0), restriction["minLength"])
            fields[name] = selected
        required = [*base.get("required", []), *branch.get("required", [])]
        branches.append({**base, "properties": fields, "required": list(dict.fromkeys(required))})
    annotations = {k: schema[k] for k in ("title", "description") if k in schema}
    return {**annotations, "anyOf": branches}


def object_variants(schema: dict[str, Any]) -> dict[str, Any] | None:
    """Compile a required finite predicate and minimum evidence list into disjoint alternatives.

    Anthropic cannot transform a property-only conditional. Merely declaring its type
    closes the object to every field. For richer combinations keep the exact local
    JSON validation path instead of dropping the conditional from the request.
    """
    definitions = {}
    for key, definition in schema.get("$defs", {}).items():
        if not isinstance(definition, dict) or (projected := _object_union(definition)) is None:
            return None
        definitions[key] = projected
    if definitions:
        schema = {**schema, "$defs": definitions}
    if not _conditional(schema):
        return schema
    clauses = schema.get("allOf")
    if schema.get("type") != "object" or not isinstance(clauses, list) or len(clauses) != 1:
        return None
    rule = clauses[0]
    if not isinstance(rule, dict) or rule.keys() != {"if", "then"}:
        return None
    condition, consequence = rule["if"], rule["then"]
    if not isinstance(condition, dict) or not isinstance(consequence, dict):
        return None
    if (condition.keys() | consequence.keys()) - {"properties", "required"}:
        return None
    props = schema.get("properties", {})
    required = schema.get("required", [])
    predicates = condition.get("properties", {})
    restrictions = consequence.get("properties", {})
    mandatory = consequence.get("required", [])
    if (
        not predicates
        or not predicates.keys() <= set(required)
        or not set(condition.get("required", [])) <= set(required)
        or not (predicates.keys() | restrictions.keys() | set(mandatory)) <= props.keys()
        or predicates.keys() & restrictions.keys()
    ):
        return None
    base = {k: v for k, v in schema.items() if k not in {"allOf", "$defs", "title", "description"}}
    if _conditional(base) or any(_conditional(child) for child in definitions.values()):
        return None

    # Share potentially large field descriptions and nested schemas across alternatives.
    fields: dict[str, Any] = {}
    for i, (name, definition) in enumerate(props.items()):
        if not isinstance(definition, dict):
            return None
        if name in predicates or "$ref" in definition:
            fields[name] = definition
            continue
        key = f"BranchField{i}"
        if key in definitions:
            return None
        definitions[key] = definition
        fields[name] = {"$ref": f"#/$defs/{key}"}

    variants = []
    for name, predicate in predicates.items():
        part = _partition(props[name], predicate)
        if part is None:
            return None
        yes, no = part
        # Each variant fails just the next predicate. The last satisfies all predicates.
        variants.append({**base, "properties": {**fields, name: no}})
        fields[name] = yes
    for name, restriction in restrictions.items():
        definition = props[name]
        if definition.get("type") != "array" or restriction != {"minItems": 1}:
            return None
        fields[name] = {**definition, "minItems": max(1, definition.get("minItems", 0))}
    variants.append(
        {
            **base,
            "properties": fields,
            "required": list(dict.fromkeys([*required, *mandatory])),
        }
    )
    annotations = {k: schema[k] for k in ("title", "description") if k in schema}
    return {**annotations, "$defs": definitions, "anyOf": variants}
