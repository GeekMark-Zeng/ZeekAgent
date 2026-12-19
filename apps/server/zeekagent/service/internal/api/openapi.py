"""Annotate the native FastAPI schema with headers guaranteed by transport middleware."""

from typing import Any

from fastapi import FastAPI


class CoreServiceAPI(FastAPI):
    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is not None:
            return self.openapi_schema
        schema = super().openapi()
        for item in schema["paths"].values():
            for method, operation in item.items():
                if method not in {"get", "post", "put", "patch", "delete", "head", "options"}:
                    continue
                for response in operation["responses"].values():
                    response.setdefault("headers", {}).setdefault(
                        "X-Request-ID",
                        {
                            "description": "Service-generated identity of this HTTP request.",
                            "schema": {"type": "string", "minLength": 1},
                        },
                    )
        return schema
