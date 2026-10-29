"""Native SpendGuard lifecycle over the selected sidecar with delegated model execution."""

import hashlib
import importlib
from contextlib import asynccontextmanager
from typing import Any


@asynccontextmanager
async def spendguard_model(
    model_class: Any, parameters: dict[str, Any], common: Any, channel: Any, client_type: Any = None
) -> Any:
    native = importlib.import_module("spendguard.integrations.langchain")
    sdk = importlib.import_module("spendguard.client")
    proto = importlib.import_module("spendguard._proto.spendguard.common.v1.common_pb2")
    parse = importlib.import_module("google.protobuf.json_format").ParseDict
    delegate = importlib.import_module(
        "zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_delegate"
        if __package__
        else "sdk_worker_delegate"
    )
    errors = importlib.import_module("langchain_core.exceptions")
    options = parameters["spendguard"]
    unit = parse(options["unit"], proto.UnitRef())
    pricing = parse(options["pricing"], proto.PricingFreeze())
    usage_field = {
        "input_token": "input_tokens",
        "output_token": "output_tokens",
        "total_token": "total_tokens",
    }.get(unit.token_kind)
    if not unit.unit_id or unit.kind != proto.UnitRef.TOKEN or usage_field is None:
        raise ValueError("SpendGuard units must identify input, output, or total tokens.")

    class OwnedClient(client_type or sdk.SpendGuardClient):  # type: ignore[misc]
        async def request_decision(self, **kwargs: Any) -> Any:
            await channel.write({"kind": "authorize_wrapper"})
            if (await channel.read())["kind"] != "wrapper_authorized":
                raise errors.ModelPermissionDeniedError(
                    "The wrapper target is no longer authorized."
                )
            outcome = await super().request_decision(**kwargs)
            if outcome.decision != "CONTINUE":
                await self.safe_confirm_apply_failed(
                    decision_id=outcome.decision_id,
                    effect_hash=outcome.effect_hash,
                    adapter_error="Core targets and parameters cannot be changed by SpendGuard.",
                )
                raise errors.ModelPermissionDeniedError(
                    "SpendGuard did not permit unchanged execution."
                )
            return outcome

    class OwnedGuard(model_class):  # type: ignore[misc]
        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            return self.model_copy(update={"inner": self.inner.bind_tools(tools, **kwargs)})

        @staticmethod
        def _extract_total_tokens(result: Any) -> int:
            usage = result.generations[0].message.usage_metadata if result.generations else None
            amount = usage.get(usage_field) if isinstance(usage, dict) else None
            return (
                amount
                if type(amount) is int and amount >= 0
                else int(options["claim_amount_atomic"])
            )

    client = OwnedClient(
        socket_path=options["socket_path"],
        tenant_id=options["tenant_id"],
        runtime_kind="langchain",
        sdk_version="0.6.1",
    )
    try:
        await client.connect()
        await client.handshake(workload_instance_id=parameters["call_id"])
        claim = proto.BudgetClaim(
            budget_id=options["budget_id"],
            unit=unit,
            amount_atomic=options["claim_amount_atomic"],
            direction=proto.BudgetClaim.DEBIT,
            window_instance_id=options["window_instance_id"],
        )
        model = OwnedGuard(
            **common,
            inner=delegate.delegated_model(channel, "inner"),
            client=client,
            budget_id=options["budget_id"],
            window_instance_id=options["window_instance_id"],
            unit=unit,
            pricing=pricing,
            claim_estimator=lambda values: [claim],
            call_signature_fn=lambda values: hashlib.sha256(
                parameters["call_id"].encode()
            ).hexdigest()[:32],
        )
        async with native.run_context(native.RunContext(run_id=parameters["call_id"])):
            yield model
    finally:
        await client.close()
