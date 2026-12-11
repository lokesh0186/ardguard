# Task eligibility and MCP tool approval

Use ARDGuard to choose an eligible MCP server from ranked candidates, then check
the selected tool's advertised definition in the application before dispatch.
The existing runtime still handles invocation. These are community examples
using the published ARDGuard 0.1.0b4 package. They use synthetic records and run
without an MCP network service, model, credentials, or API keys after installation.

| Evidence or request | Expected behavior |
| --- | --- |
| Rank 1 lacks a required credential and rank 2 has it | ARDGuard selects rank 2. Rank 1 is never connected. |
| The fallback credential observation is missing or contradictory | ARDGuard defers selection. |
| The reviewed descriptor differs only in JSON formatting | The digest matches and the runtime invokes the tool once. |
| The selected credential is revoked before dispatch | A fresh credential result blocks the call even when the descriptor still matches. |
| The call-time credential status cannot be established | The application makes zero tool calls. |
| A tool description changes while its old approval is still valid | The old record covers the reviewed digest. The application makes zero tool calls for the changed descriptor. |
| An authorized approver has issued a record for the exact upgraded descriptor under the active policy | The matching upgrade can be invoked after the credential and scope checks pass. |
| The approval cites a previous policy or its approver is unauthorized | The application makes zero tool calls. |
| The reviewed tool is no longer advertised | The application makes zero tool calls. |
| A `memory.write` request uses a `record.read` approval | The application makes zero tool calls even when the descriptor matches. |

## Run the examples

Use Python 3.12 from the repository root. Each example has a separate environment
because it uses a different MCP SDK major version.

**Microsoft Agent Framework** uses the real client-side MCP tool and an
in-memory MCP server. The caller refreshes the descriptor with cache bypass before
allowing the call.

```bash
python3.12 -m venv .venv/agent-framework
.venv/agent-framework/bin/python -m pip install -r examples/integrations/agent-framework/requirements.txt
.venv/agent-framework/bin/python -m pytest -q examples/integrations/agent-framework/test_reference.py
```

**Semantic Kernel** uses the real Python MCP plugin with fake local sessions and
runs the same approval cases. It also checks missing and conflicting credential
facts and the canonicalization edge cases.

```bash
python3.12 -m venv .venv/semantic-kernel
.venv/semantic-kernel/bin/python -m pip install -r examples/integrations/semantic-kernel/requirements.txt
.venv/semantic-kernel/bin/python -m pytest -q examples/integrations/semantic-kernel/test_reference.py
```

## Approval boundary

The application-owned approval records the candidate ID, requested operation,
descriptor digest, approver identity, and policy version. At dispatch, the
example uses a fresh simulated credential result and checks the approval
against the active policy and its authorized approvers. An approval record
must come from a trusted application-controlled source.

The examples compare the SDK's decoded descriptor using RFC 8785 JCS and
SHA-256 and preserve Unicode strings as provided. The application requires
exactly one matching descriptor on a single complete page. An absent or
ambiguous match blocks the call. A rollout can provision an approval for the
exact replacement descriptor through the trusted review process before
deployment. The example loads that record from a fixed fixture.

This check compares advertised metadata at the time of inspection. In an actual
deployment, authenticate the server, bind the candidate ID to that connection,
enforce authorization for the specific principal and scope, and handle listing
errors and pagination before dispatch. A metadata match cannot attest to the
implementation behind a tool or eliminate changes after a list request.
