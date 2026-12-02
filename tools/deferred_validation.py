"""Versioned scalar-harness verification outside the complete timed trace."""
from __future__ import annotations

import hashlib
import math
from typing import Any

Json = dict[str, Any]
CONTRACT = 'ces-scalar-deferred-validation/v1'


def check_envelope(message: Json, row: Json, slot: int, pid: int | None) -> None:
    """Only bounded routing checks are required before making the slot reusable."""
    if (not isinstance(message, dict) or message.get('kind') != 'result'
            or message.get('taskId') != row['taskId'] or message.get('slot') != slot
            or message.get('pid') != pid or not isinstance(message.get('output'), bytes)
            or len(message['output']) != 24 or message.get('outputBytes') != 24):
        raise RuntimeError('deferred result envelope identity or scalar length mismatch')


def materialize(message: Json) -> Json:
    """Hash actual returned output, never substitute the expected answer."""
    result = dict(message)
    result['checksum'] = hashlib.sha256(result['output']).hexdigest()
    result['observation'] = dict(result['observation'])
    if result['observation'].get('outputSha256') is not None:
        raise ValueError('worker unexpectedly hashed output in the timed path')
    result['observation']['outputSha256'] = result['checksum']
    return result


def audit(trace: Json) -> None:
    """Successful capture must bind every result to a later offline verification."""
    if trace.get('contract', {}).get('measurementContract') != CONTRACT:
        raise ValueError('deferred measurement contract required')
    evidence = trace.get('deferredVerification', {})
    if (trace.get('status') != 'SUCCESS' or evidence.get('status') != 'SUCCESS'
            or evidence.get('schema') != CONTRACT or evidence.get('verifiedTasks') != len(trace['tasks'])):
        raise ValueError('incomplete deferred verification')
    begin, end = evidence['started'], evidence['finished']
    if not all(math.isfinite(t) for t in (begin, end)) or not max(r['workerReleased'] for r in trace['tasks']) <= begin <= end:
        raise ValueError('verification overlapped timed capture')
    for row in trace['tasks']:
        raw = bytes.fromhex(row['deferredResult']['outputHex'])
        observation = row['deferredResult']['observation']
        if (row['status'] != 'SUCCESS' or observation.get('outputSha256') is not None
                or dict(observation,outputSha256=row['checksum']) != row['resourceObservation']
                or len(raw) != 24 or hashlib.sha256(raw).hexdigest() != trace['fixture']['expectedChecksum']
                or row['checksum'] != trace['fixture']['expectedChecksum']
                or row['resourceObservation']['inputSha256'] != trace['fixture']['inputSha256']
                or row['resourceObservation']['outputSha256'] != row['checksum']
                or not begin <= row['verificationCompleted'] <= end
                or row['releaseBookkeepingSeconds'] != row['resultValidationSeconds']
                or abs(row['releaseBookkeepingSeconds']-(row['workerReleased']-row['resultReceived'])) > 1e-9):
            raise ValueError('deferred output identity or release accounting changed')
    if any(w.get('stagedInputSha256') != trace['fixture']['inputSha256'] for w in trace['workers']):
        raise ValueError('worker staged input identity changed')
