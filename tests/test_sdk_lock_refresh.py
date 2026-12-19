"""Candidate SDK locks preserve exact hashes and reject ambiguous requirements."""

import pytest

from tooling.refresh_sdk_locks import requirements_packages


def test_requirement_packages_preserves_sorted_unique_hashes_and_canonical_names():
    first, second = "a" * 64, "b" * 64
    text = (
        "# Resolved dependencies\n"
        f"LangChain_Core==1.6.12 \\\n    --hash=sha256:{second} \\\n"
        f"    --hash=sha256:{first} --hash=sha256:{second}\n"
    )
    assert requirements_packages(text) == [
        {"name": "langchain-core", "version": "1.6.12", "sha256": [first, second]}
    ]


def test_requirement_packages_rejects_a_dependency_without_hashes():
    with pytest.raises(ValueError, match="must have SHA-256 hashes"):
        requirements_packages("langchain-core==1.6.12\n")


def test_requirement_packages_rejects_duplicate_canonical_packages():
    digest = "a" * 64
    text = (
        f"langchain_core==1.6.12 --hash=sha256:{digest}\n"
        f"langchain-core==1.6.12 --hash=sha256:{digest}\n"
    )
    with pytest.raises(ValueError, match="unique, hashed packages"):
        requirements_packages(text)
