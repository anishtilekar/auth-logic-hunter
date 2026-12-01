from enum import StrEnum
from typing import Any

from pydantic import BaseModel


class HTTPMethod(StrEnum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"


class TransitionKind(StrEnum):
    CREATE = "create"
    READ = "read"
    UPDATE = "update"
    DELETE = "delete"
    ACTION = "action"


class Endpoint(BaseModel):
    path: str
    method: HTTPMethod
    operation_id: str | None = None
    summary: str | None = None
    path_params: list[str] = []
    resource: str | None = None
    request_example: dict[str, Any] = {}
    """Typed sample request body from the OpenAPI spec (field -> example/typed
    placeholder), for the body fields the endpoint needs. Replay fills in any of
    these a hypothesis step didn't set, so a setup request isn't rejected 400 for
    a missing field it never meant to attack."""

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"


class StateTransition(BaseModel):
    resource: str
    kind: TransitionKind
    endpoint_key: str


class Resource(BaseModel):
    name: str
    id_params: list[str] = []
    endpoint_keys: list[str] = []
    ownership_evidence: list[str] = []
    """file:line snippets from source where an ownership-style check was found
    near this resource's identifier — a heuristic hint for Stage 2, not proof."""
    race_evidence: list[str] = []
    """file:line snippets showing a check-then-act on a state field with no lock
    between — what a single_use invariant looks like in source, and why it can be
    raced. Same status as ownership_evidence: a hint for Stage 2, not proof."""


class ApplicationModel(BaseModel):
    title: str
    base_url: str
    resources: dict[str, Resource]
    endpoints: list[Endpoint]
    transitions: list[StateTransition]
