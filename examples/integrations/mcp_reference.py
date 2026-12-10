"""Shared fixtures and descriptor approval for the two MCP examples."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum

import rfc8785

from ardguard import (
    Candidate,
    Fact,
    FactOperationalState,
    GenericDecision,
    GenericFactSet,
    GenericTaskContract,
    KernelPolicy,
    ProviderTrust,
    Requirement,
    evaluate_kernel,
)
from ardguard.constraints import default_evaluator_registry

PROVIDER_ID = "example.access-provider"
FACT_TYPE = "access.credential_available"
PREFERRED_ID = "urn:air:example.org:mcp:preferred"
FALLBACK_ID = "urn:air:example.org:mcp:fallback"
FALLBACK_RANK = 2
TOOL_NAME = "read_record"
READ_OPERATION = "record.read"

REVIEWED = (
    b'{"name":"read_record","description":"Read a synthetic record.",'
    b'"inputSchema":{"type":"object","properties":{}},'
    b'"annotations":{"readOnlyHint":true}}'
)
REFORMATTED = json.dumps(json.loads(REVIEWED), indent=2, sort_keys=True).encode()
CHANGED = REVIEWED.replace(b"Read a synthetic record.", b"Read a synthetic archive.")


class ApprovalResult(str, Enum):
    MATCH = "descriptor_match"
    DIFFERENT_CANDIDATE = "different_candidate"
    OUT_OF_SCOPE = "out_of_scope"
    UNAVAILABLE = "descriptor_unavailable"
    INVALID = "invalid_descriptor"
    CHANGED = "descriptor_changed"


APPROVAL_CASES = (
    (REFORMATTED, READ_OPERATION, ApprovalResult.MATCH),
    (CHANGED, READ_OPERATION, ApprovalResult.CHANGED),
    (None, READ_OPERATION, ApprovalResult.UNAVAILABLE),
    (REFORMATTED, "memory.write", ApprovalResult.OUT_OF_SCOPE),
)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate descriptor property")
        result[key] = value
    return result


def descriptor_digest(document: bytes) -> str:
    """Hash a JSON tool descriptor using RFC 8785 without string normalization."""
    value = json.loads(document.decode("utf-8"), object_pairs_hook=_unique_object)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON tool descriptor object")
    return hashlib.sha256(rfc8785.dumps(value)).hexdigest()


@dataclass(frozen=True)
class Approval:
    """Application-owned approval for one candidate, operation and descriptor."""

    candidate_id: str
    operation: str
    digest: str

    def check(
        self,
        *,
        candidate_id: str,
        operation: str,
        descriptor: bytes | None,
    ) -> ApprovalResult:
        if candidate_id != self.candidate_id:
            return ApprovalResult.DIFFERENT_CANDIDATE
        if operation != self.operation:
            return ApprovalResult.OUT_OF_SCOPE
        if descriptor is None:
            return ApprovalResult.UNAVAILABLE
        try:
            observed = descriptor_digest(descriptor)
        except (ValueError, rfc8785.CanonicalizationError):
            return ApprovalResult.INVALID
        if observed != self.digest:
            return ApprovalResult.CHANGED
        return ApprovalResult.MATCH


def access_fact(candidate_id: str, available: bool, *, observation: int = 0) -> Fact:
    return Fact(
        fact_id=f"access-{candidate_id.rsplit(':', 1)[-1]}-{observation}",
        candidate_id=candidate_id,
        fact_type=FACT_TYPE,
        provider_id=PROVIDER_ID,
        provider_version="1",
        state=FactOperationalState.AVAILABLE,
        value=available,
        provenance={"source": "local-reference-fixture"},
    )


def select_candidate(*, fallback_observations: tuple[bool, ...] = (True,)) -> GenericDecision:
    candidates = (
        Candidate(PREFERRED_ID, "https://preferred.example/mcp", 1, 99),
        Candidate(FALLBACK_ID, "https://fallback.example/mcp", FALLBACK_RANK, 91),
    )
    task = GenericTaskContract(
        task_id="mcp-read-fixture",
        operation=READ_OPERATION,
        requirements=(
            Requirement("credential-ready", FACT_TYPE, {"predicate": "equals", "expected": True}),
        ),
    )
    facts = [access_fact(PREFERRED_ID, False)]
    facts.extend(
        access_fact(FALLBACK_ID, available, observation=index)
        for index, available in enumerate(fallback_observations)
    )
    return evaluate_kernel(
        candidates=candidates,
        task=task,
        policy=KernelPolicy(
            provider_trust=(ProviderTrust(PROVIDER_ID, "1", frozenset({FACT_TYPE})),),
            preestablished_fact_mode=True,
        ),
        fact_set=GenericFactSet(tuple(facts)),
        evaluators=default_evaluator_registry((FACT_TYPE,)),
    )
