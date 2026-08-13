"""
Every API schema inherits from `CamelModel`. The frontend's TypeScript
interfaces (src/types/*.ts) are all camelCase — this generator makes
every schema serialize to camelCase JSON automatically, so a Python
`created_at` field becomes `createdAt` on the wire without hand-writing
an alias per field. FastAPI defaults `response_model_by_alias=True`, so
routes need no extra config to get this.
"""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )
