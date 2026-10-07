"""Deterministic publication gate, independent of the model's confidence label."""

def gate_navigation(result, scenario, traces):
    checks = [trace.navigation for trace in traces if trace.navigation is not None]
    uncertain = next((c for c in checks if c.status in {'flaky', 'inconclusive'}), None)
    failure = next((c for c in checks if c.status == 'reproduced_failure'), None)
    navigation_claim = (scenario.risk_area == 'navigation' or result.finding.issue_category == 'navigation')
    reason = None
    if uncertain:
        reason = uncertain.reason
    elif failure and not navigation_claim:
        reason = 'The navigation prerequisite failed; the downstream product behavior was not verified. ' + failure.reason
    elif navigation_claim and result.finding.found and result.finding.type == 'bug':
        if not failure:
            reason = 'No repeatable navigation failure was established. A successful click or a single unchanged screenshot cannot confirm a navigation defect.'
        else:
            # Two bounded timeouts support repeatability, not high certainty
            # about root cause. Main-document HTTP errors provide stronger proof.
            confidence = 'high' if all(a.outcome == 'http_error' for a in failure.attempts) else 'medium'
            return result.model_copy(update={'finding': result.finding.model_copy(update={
                'confidence': confidence,
                'reasoning': (result.finding.reasoning if 'Verification: ' + failure.reason in result.finding.reasoning
                              else result.finding.reasoning + ' Verification: ' + failure.reason),
            })})
    elif failure:
        reason = 'Repeated navigation failure conflicts with an assessment of success. ' + failure.reason
    if reason:
        return result.model_copy(update={
            'hypothesis_result': 'inconclusive',
            'finding': result.finding.model_copy(update={
                'found': False, 'type': 'none', 'severity': 'none', 'confidence': 'low',
                'reasoning': reason,
            }),
        })
    return result
