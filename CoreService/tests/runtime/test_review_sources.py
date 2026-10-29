"""Only complete model observations support unchanged-source review reuse."""

from zeekagent.modules.agent.internal.runtime.review_sources import observed_sources


def observation(*, diagnostics=(), kind="observed"):
    return {
        "kind": kind,
        "message_sources": [{"id": "page", "version": 2, "digest": "sha256:page"}],
        "diagnostics": list(diagnostics),
    }


def test_a_preview_is_not_a_complete_source_observation():
    assert (
        observed_sources(
            [
                observation(
                    diagnostics=[{"code": "tool_output_preview", "details": {"message_id": "page"}}]
                )
            ]
        )
        == set()
    )


def test_an_untruncated_later_observation_can_restore_the_same_source_identity():
    assert observed_sources(
        [
            observation(
                diagnostics=[{"code": "tool_output_preview", "details": {"message_id": "page"}}]
            ),
            observation(),
        ]
    ) == {("page", 2, "sha256:page")}


def test_summary_provenance_and_prepared_context_do_not_prove_full_source_visibility():
    values = [observation(kind="prepared")]
    values.extend(
        observation(diagnostics=[{"code": code}])
        for code in (
            "context_compressed",
            "context_summary_reused",
            "context_manual_summary_applied",
        )
    )
    assert observed_sources(values) == set()
