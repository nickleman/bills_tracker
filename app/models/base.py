from typing import Any

from bson import ObjectId
from pydantic import GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import core_schema


class PyObjectId(str):
    """Pydantic-compatible coercion between MongoDB ObjectId and str."""

    @classmethod
    def __get_pydantic_core_schema__(cls, source_type: Any, handler: Any):
        return core_schema.no_info_plain_validator_function(cls._validate)

    @classmethod
    def __get_pydantic_json_schema__(
        cls, schema: core_schema.CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        # A plain validator function has no JSON schema of its own, and without
        # one /openapi.json (and so /docs) fails.
        return {"type": "string", "pattern": "^[0-9a-fA-F]{24}$"}

    @classmethod
    def _validate(cls, v: Any) -> str:
        if isinstance(v, ObjectId):
            return str(v)
        if isinstance(v, str) and ObjectId.is_valid(v):
            return str(ObjectId(v))  # lower case, as stored: ids are compared as text
        raise ValueError(f"Invalid ObjectId: {v!r}")
