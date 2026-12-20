from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app)
def payload(**kw):
    base={"baseline_p50_ms":10,"baseline_p95_ms":20,"canary_p50_ms":11,"canary_p95_ms":21,"total":10,"status_mismatches":0,"diffs":[]}; base.update(kw); return base
def test_approves_healthy_release(): assert client.post('/runs',json=payload()).json()['decision']=='APPROVE'
def test_blocks_contract_break(): assert client.post('/runs',json=payload(diffs=[{"path":"$.id","kind":"removed_field"}])).json()['decision']=='BLOCK'
def test_blocks_slow_canary(): assert client.post('/runs',json=payload(canary_p95_ms=24)).json()['decision']=='BLOCK'
def test_service_policy_overrides_report_threshold():
    assert client.put('/services/payments/policy',json={'max_p95_regression_pct':5}).status_code==200
    assert client.post('/runs',json=payload(service='payments',canary_p95_ms=22)).json()['decision']=='BLOCK'
def test_summary_only_cites_observed_json_paths():
    response=client.post('/runs',json=payload(diffs=[{'path':'$.user.email','kind':'removed_field'}])).json()
    assert '$.user.email' in response['explanation']
    assert '$.invented.path' not in response['explanation']
