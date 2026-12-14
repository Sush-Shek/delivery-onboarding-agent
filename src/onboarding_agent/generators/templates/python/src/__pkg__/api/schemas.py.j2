"""Request and response schemas."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class EchoRequest(BaseModel):
    """Input is bounded and stripped before use."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    message: str = Field(min_length=1, max_length=1000)


class EchoResponse(BaseModel):
    """Output schema; nothing leaves the service unvalidated."""

    message: str
    length: int = Field(ge=1)
