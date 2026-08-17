# Task 3 Report

## Evidence

RED:

`/Users/dakshbhatia/Documents/field-monitor/.venv/bin/pytest tests/ffl/test_loopmessage_whatsapp_contract.py tests/ffl/test_loopmessage_direct_takeover.py -q`

Result: 5 failed, 19 passed. Failures covered the missing attachment/reply provider signature, sender/capability enforcement, invalid-input zero-call behavior, and missing-channel sandbox rule.

GREEN:

`/Users/dakshbhatia/Documents/field-monitor/.venv/bin/pytest tests/ffl/test_loopmessage_whatsapp_contract.py tests/ffl/test_loopmessage_direct_takeover.py -q`

Result: 23 passed, 1 warning in 0.64s.

Regression:

`/Users/dakshbhatia/Documents/field-monitor/.venv/bin/pytest tests/ffl/test_loopmessage_whatsapp_contract.py tests/ffl/test_loopmessage_direct_takeover.py tests/ffl/test_communications_commands.py tests/ffl/test_communications_outbox.py -q`

Result: 42 passed, 1 warning in 1.54s.

Full:

`/Users/dakshbhatia/Documents/field-monitor/.venv/bin/pytest -q`

Result: 723 passed, 1 warning in 58.79s.

`git diff --check`

Result: clean.

## Files

- `ffl/communications/ports.py`: provider-neutral operation signatures and typed lookup results.
- `ffl/communications/loopmessage.py`: configured-sender/channel policy, typed webhook projection, bounded outbound operations.
- `ffl/communications/fake.py`: safe deterministic recording for message, voice, reaction, presence, and lookup operations.
- `tests/ffl/test_loopmessage_whatsapp_contract.py`: policy, zero-call, sender/channel, group, reaction, and lifecycle tests.

## Self-review

- Outbound requests always use the configured sender and typed contracts force WhatsApp.
- Invalid configuration and typed input validation occur before injected client calls.
- Groups and wrong/non-WhatsApp senders/channels are rejected before normalized domain fields are produced.
- Reaction and delivery projections retain no intent or work-completion authority.
- No workflow, agent/UI, migration, deployment, or traffic-enable files were touched.

## Concerns

- Provider lookup methods are evidence-only and do not activate consent, endpoint verification, or workflow state.
- The full suite emits the pre-existing Starlette/httpx deprecation warning.

## Fix round 1

RED:

Added regressions first; the pre-fix run was expected to fail because status lookup was ungated, lifecycle senders were not enforced, and normalized `raw` retained the full payload.

GREEN:

`/Users/dakshbhatia/Documents/field-monitor/.venv/bin/pytest tests/ffl/test_loopmessage_whatsapp_contract.py tests/ffl/test_loopmessage_direct_takeover.py -q`

Result: 37 passed, 1 warning in 0.65s.

`/Users/dakshbhatia/Documents/field-monitor/.venv/bin/pytest tests/ffl/test_loopmessage_whatsapp_contract.py tests/ffl/test_loopmessage_direct_takeover.py tests/ffl/test_communications_commands.py tests/ffl/test_communications_outbox.py tests/ffl/test_communications.py -q`

Result: 80 passed, 1 warning in 4.93s.

`/Users/dakshbhatia/Documents/field-monitor/.venv/bin/pytest -q`

Result: 737 passed, 1 warning in 38.73s.

`git diff --check`

Result: clean.

Fixes: status lookup now requires transport proof; every webhook event requires the configured sender; normalized raw evidence retains only bounded `api_version` and validated integer `error_code`; and fake operations validate capability, content, and configured sender before recording.

## Fix round 2

RED:

Added `test_attachment_download_requires_transport_proof_before_http`; before this fix, production attachment download performed HTTP without capability gating.

GREEN:

`/Users/dakshbhatia/Documents/field-monitor/.venv/bin/pytest tests/ffl/test_loopmessage_whatsapp_contract.py tests/ffl/test_loopmessage_direct_takeover.py -q`

Result: 38 passed, 1 warning in 0.93s.

`/Users/dakshbhatia/Documents/field-monitor/.venv/bin/pytest tests/ffl/test_loopmessage_whatsapp_contract.py tests/ffl/test_loopmessage_direct_takeover.py tests/ffl/test_communications_commands.py tests/ffl/test_communications_outbox.py tests/ffl/test_communications.py -q`

Result: 81 passed, 1 warning in 5.49s.

`/Users/dakshbhatia/Documents/field-monitor/.venv/bin/pytest -q`

Result: 738 passed, 1 warning in 40.67s.

`git diff --check`

Result: clean.

Production and fake inbound attachment paths now require validated transport capability before any external or attachment operation.
