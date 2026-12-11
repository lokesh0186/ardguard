"""Shared fixtures and descriptor approval for the two MCP examples."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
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
    CREDENTIAL_REVOKED = "credential_revoked"
    CREDENTIAL_UNAVAILABLE = "credential_unavailable"
    POLICY_CHANGED = "approval_policy_changed"
    APPROVER_UNAUTHORIZED = "approver_unauthorized"
    UNAVAILABLE = "descriptor_unavailable"
    INVALID = "invalid_descriptor"
    CHANGED = "descriptor_changed"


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
class ApprovalPolicy:
    """Active application policy and authorized approvers for this operation."""

    version: str
    approver_ids: frozenset[str]


@dataclass(frozen=True)
class Approval:
    """Application-owned approval for one candidate, operation and descriptor."""

    candidate_id: str
    operation: str
    digest: str
    approver_id: str
    policy_version: str

    def check(
        self,
        *,
        candidate_id: str,
        operation: str,
        descriptor: bytes | None,
        policy: ApprovalPolicy,
        credential_available: bool | None,
    ) -> ApprovalResult:
        blocked = self._authorization_block(
            candidate_id=candidate_id,
            operation=operation,
            policy=policy,
            credential_available=credential_available,
        )
        if blocked is not None:
            return blocked
        if descriptor is None:
            return ApprovalResult.UNAVAILABLE
        try:
            observed = descriptor_digest(descriptor)
        except (ValueError, rfc8785.CanonicalizationError):
            return ApprovalResult.INVALID
        if observed != self.digest:
            return ApprovalResult.CHANGED
        return ApprovalResult.MATCH

    def _authorization_block(
        self,
        *,
        candidate_id: str,
        operation: str,
        policy: ApprovalPolicy,
        credential_available: bool | None,
    ) -> ApprovalResult | None:
        if candidate_id != self.candidate_id:
            return ApprovalResult.DIFFERENT_CANDIDATE
        if operation != self.operation:
            return ApprovalResult.OUT_OF_SCOPE
        if credential_available is not True:
            return (
                ApprovalResult.CREDENTIAL_REVOKED
                if credential_available is False
                else ApprovalResult.CREDENTIAL_UNAVAILABLE
            )
        if not self.policy_version or self.policy_version != policy.version:
            return ApprovalResult.POLICY_CHANGED
        if not self.approver_id or self.approver_id not in policy.approver_ids:
            return ApprovalResult.APPROVER_UNAUTHORIZED
        return None


ACTIVE_POLICY = ApprovalPolicy("mcp-read-v1", frozenset({"example.security-reviewer"}))
REVIEWED_APPROVAL = Approval(
    candidate_id=FALLBACK_ID,
    operation=READ_OPERATION,
    digest=descriptor_digest(REVIEWED),
    approver_id="example.security-reviewer",
    policy_version=ACTIVE_POLICY.version,
)
# A separate record from the trusted review fixture covers the exact upgrade.
# The live listing is never used to issue an approval.
UPGRADE_APPROVAL = replace(REVIEWED_APPROVAL, digest=descriptor_digest(CHANGED))


@dataclass(frozen=True)
class ApprovalCase:
    descriptor: bytes | None
    expected: ApprovalResult
    operation: str = READ_OPERATION
    credential_available: bool | None = True
    policy: ApprovalPolicy = ACTIVE_POLICY
    approval: Approval = REVIEWED_APPROVAL
    initial_descriptor: bytes = REVIEWED


APPROVAL_CASES = {
    "reformatted": ApprovalCase(REFORMATTED, ApprovalResult.MATCH),
    "changed-under-active-approval": ApprovalCase(CHANGED, ApprovalResult.CHANGED),
    "reviewed-upgrade": ApprovalCase(
        CHANGED,
        ApprovalResult.MATCH,
        approval=UPGRADE_APPROVAL,
        initial_descriptor=CHANGED,
    ),
    "missing-descriptor": ApprovalCase(None, ApprovalResult.UNAVAILABLE),
    "wrong-scope": ApprovalCase(REFORMATTED, ApprovalResult.OUT_OF_SCOPE, operation="memory.write"),
    "credential-revoked-after-selection": ApprovalCase(
        REVIEWED,
        ApprovalResult.CREDENTIAL_REVOKED,
        credential_available=False,
    ),
    "credential-status-unavailable": ApprovalCase(
        REVIEWED,
        ApprovalResult.CREDENTIAL_UNAVAILABLE,
        credential_available=None,
    ),
    "stale-approval-policy": ApprovalCase(
        REVIEWED,
        ApprovalResult.POLICY_CHANGED,
        policy=replace(ACTIVE_POLICY, version="mcp-read-v2"),
    ),
    "unauthorized-approver": ApprovalCase(
        REVIEWED,
        ApprovalResult.APPROVER_UNAUTHORIZED,
        approval=replace(REVIEWED_APPROVAL, approver_id="example.unknown-reviewer"),
    ),
}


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
