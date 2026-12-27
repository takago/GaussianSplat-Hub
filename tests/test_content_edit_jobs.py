"""Additional CPU Mock regression with the existing job-dispatch test double."""
from fastapi.testclient import TestClient
from server.config import Config
from server.main import create_app
from test_server import AUTH, KEY, spz_data
from test_jobs import FakeRemote, new_service, submit, job
from test_content_edit import edit, manifest, upload


def test_mock_duplicate_publication_fails_and_result_kind_follows_move(tmp_path,monkeypatch):
    app=create_app(Config(tmp_path,KEY,enable_mock=True));c=TestClient(app)
    sid=new_service(c).json()['id']
    remote=FakeRemote('mock',{'content':spz_data(n=25)})
    monkeypatch.setattr('server.jobs.GeneratorClient',lambda *a:remote)
    first=submit(c,sid);assert first.status_code==202
    id=first.json()['id'];app.state.dispatch_once();assert job(c,id)['status']=='completed'
    m=c.get('/v1/objects/'+id,headers=AUTH).json()['manifest']
    # Move an existing generated item; the old job remains valid and now points to Scene.
    n=manifest(edit(c,m,target_kind='scene'))
    assert job(c,id)['result']['kind']=='scene'
    assert n['id']==id and c.get('/v1/objects/'+id,headers=AUTH).status_code==404
    # The intended object name is now occupied by a manual upload.
    assert upload(c,'[MOCK] Test content').status_code==201
    second=submit(c,sid);assert second.status_code==202
    second_id=second.json()['id']
    for _ in range(4):
        app.state.dispatch_once()
        if job(c,second_id)['status']=='failed':break
    failed=job(c,second_id)
    assert failed['status']=='failed' and failed['error']=='duplicate_content_name'
    assert c.get('/v1/objects',headers=AUTH).json()['total']==1
    assert c.get('/v1/scenes',headers=AUTH).json()['total']==1
