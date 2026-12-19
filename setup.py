"""Build a single distribution with the same module ownership in editable and wheel installs."""

from pathlib import Path

from setuptools import setup

from tooling.python_layout import package_roots, sources

root = Path(__file__).parent
packages = [name for name, path in sources(root, package_roots(root)) if path.name == "__init__.py"]
setup(packages=packages)
