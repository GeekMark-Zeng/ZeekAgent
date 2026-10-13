"""Load audited SDK classes without initializing unrelated model-download subsystems."""

import importlib
import importlib.metadata
import importlib.util
import sys
from typing import Any


def modelscope_chat_class() -> Any:
    """The pinned root eagerly imports local embedding pipelines that chat never uses."""
    catalog = importlib.import_module("zeekagent.sdk_catalog" if __package__ else "sdk_catalog")
    identifier = "modelscopechatendpoint"
    required = {
        catalog.SDK_ADAPTERS[identifier][0]: catalog.SDK_PINNED_VERSIONS[identifier],
        **catalog.SDK_PINNED_DEPENDENCIES[identifier],
    }
    if any(importlib.metadata.version(package) != version for package, version in required.items()):
        raise ValueError("The ModelScope chat import requires its audited SDK dependency versions.")
    name = "langchain_modelscope"
    if name not in sys.modules:
        spec = importlib.util.find_spec(name)
        if spec is None or spec.submodule_search_locations is None:
            raise ImportError("The installed ModelScope package is unavailable.")
        # Preserve native package/module identities while loading only the actual chat module.
        package = importlib.util.module_from_spec(spec)
        sys.modules[name] = package
        try:
            model = importlib.import_module(name + ".chat_models").ModelScopeChatEndpoint
        except BaseException:
            sys.modules.pop(name, None)
            raise
        package.__dict__["ModelScopeChatEndpoint"] = model
    return importlib.import_module(name + ".chat_models").ModelScopeChatEndpoint
