"""Distinguish work descriptions and conditional authority from execution configuration."""

import pytest

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.hyper_receiver_preferences import receiver_directives


@pytest.mark.parametrize(
    "text", ["change the model weights in the spreadsheet.", "set the model column to numeric."]
)
def test_changing_a_documented_model_does_not_choose_an_execution_model(text):
    assert receiver_directives("For Ledger: " + text) == []


@pytest.mark.parametrize("qualifier", ["only for the export command.", "except for private files."])
def test_a_qualified_grant_cannot_authorize_an_unrestricted_work_item(qualifier):
    with pytest.raises(ServiceError) as failure:
        receiver_directives("For Ledger: grant full access " + qualifier)
    assert failure.value.details["reason"] == "receiver_settings_unclear"
