"""Only explicit delivery instructions can define an optional original range."""

from zeekagent.domain.hyper_optional import optional_ranges, split_optional_ranges


def test_optional_clauses_keep_independent_language_and_workspace_boundaries():
    optional = [
        "1. Optional: write a cover.",
        "For Harbor: if time permits, draw the pier.",
        "\u53ef\u9009\uff1a\u6dfb\u52a0\u5c01\u9762\u3002",
    ]
    required = "\u5fc5\u987b\u6838\u5bf9\u8bb0\u5f55\u3002"
    text = "\n".join(optional) + required
    declared = optional_ranges(text)
    assert [text[a:b] for a, b in declared] == optional
    start = text.index("For Harbor")
    assert [text[a:b] for a, b in split_optional_ranges(text, [(start, len(text))], declared)] == [
        *optional[1:],
        required,
    ]


def test_quotes_examples_questions_and_mixed_obligations_stay_required():
    text = "\n".join(
        [
            "> Optional: example from the reviewer.",
            "~~~text",
            "Optional: sample flag.",
            "~~~",
            "    Optional: code sample.",
            'Write "Optional: skip." into the example.',
            "[Optional] change the receipts?",
            "Nice to have: add a cover, but retain the receipts.",
        ]
    )
    assert not optional_ranges(text)
