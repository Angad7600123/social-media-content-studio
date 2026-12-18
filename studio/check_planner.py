"""Check the local creative-plan validation without contacting a model."""
import json
import os
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as directory:
    os.environ["STUDIO_ROOT"] = directory
    from studio import app

    media = "test-media"
    frame = Path(directory) / "frame.jpg"
    frame.write_bytes(b"synthetic")
    app.media_analysis = lambda _: {"id": media, "duration": 4, "frames": [{"time": 1, "path": str(frame)}]}

    class Response:
        status = 200
        def read(self):
            return json.dumps({"message": {"content": json.dumps({
                "title": "Test", "rationale": "Test", "clips": [
                    {"media_id": media, "start": 0, "end": 2}]
            })}}).encode()

    class LocalConnection:
        def __init__(self, host, port, timeout):
            assert (host, port) == ("127.0.0.1", 11434)
        def request(self, method, path, payload, headers):
            assert method == "POST" and path in ("/api/chat", "/api/generate")
            self.path = path
        def getresponse(self):
            if self.path == "/api/generate":
                class FrameResponse:
                    status = 200
                    def read(self):
                        return b'{"response":"A blue frame."}'
                return FrameResponse()
            return Response()
        def close(self):
            pass

    app.http.client.HTTPConnection = LocalConnection
    plan = app.creative_plan(app.PlanningRequest(goal="Test", media_ids=[media], reference_ids=["reference"]))
    assert plan["plan"]["clips"][0]["media_id"] == media
    stored = app.get_creative_plan(plan["id"])
    assert stored["goal"] == "Test"
    assert stored["context"]["reference_ids"] == ["reference"]
    tasks = app.BackgroundTasks()
    app.revise_creative_plan(plan["id"], app.PlanRevision(request_id="revision", notes="Shorter"), tasks)
    assert tasks.tasks[0].args[1].reference_ids == ["reference"]
    assert tasks.tasks[0].args[1].media_ids == [media]
    captured = {}
    def fake_codex(messages, images, output_schema=None, task=None):
        if task == "storyboard":
            return json.dumps({"title":"Test storyboard", "summary":"Test", "shots":[{"description":"Test", "duration_seconds":5, "narration":"", "visual_prompt":"A test shot"}]})
        captured["images"] = images
        captured["message"] = messages[0]["content"]
        return json.dumps({"title": "Codex test", "rationale": "Test", "clips": [{"media_id": media, "start": 0, "end": 2}]})
    app.codex_plan = fake_codex
    codex_result = app.creative_plan(app.PlanningRequest(goal="Test Codex", media_ids=[media], reference_ids=["reference"], controller="codex"))
    assert len(captured["images"]) == 2 and "Attached image 2" in captured["message"]
    assert app.get_creative_plan(codex_result["id"])["context"]["controller"] == "codex"
    codex_tasks = app.BackgroundTasks()
    app.revise_creative_plan(codex_result["id"], app.PlanRevision(request_id="codex-revision", notes="Shorter"), codex_tasks)
    assert codex_tasks.tasks[0].args[1].controller == "codex"
    class InvalidResponse(Response):
        def read(self):
            return json.dumps({"message": {"content": json.dumps({
                "title": "Bad", "rationale": "Bad", "clips": [
                    {"media_id": "unknown", "start": 0, "end": 999}]
            })}}).encode()
    original_response = LocalConnection.getresponse
    LocalConnection.getresponse = lambda self: InvalidResponse() if self.path == "/api/chat" else original_response(self)
    try:
        app.creative_plan(app.PlanningRequest(goal="Test", media_ids=[media]))
        raise AssertionError("Invalid range should have been rejected")
    except app.HTTPException as exc:
        assert exc.status_code == 422
    calls = {"count": 0}
    def retry_response(self):
        if self.path == "/api/generate":
            return original_response(self)
        calls["count"] += 1
        return InvalidResponse() if calls["count"] == 1 else Response()
    LocalConnection.getresponse = retry_response
    assert app.creative_plan(app.PlanningRequest(goal="Retry", media_ids=[media]))["plan"]["clips"]
    assert calls["count"] == 2
    from fastapi.testclient import TestClient
    client = TestClient(app.app)
    series_body = {"request_id": "series-test", "title": "Test world", "world_bible": "Test rules", "initial_state": {"location": "start"}}
    series_id = client.post("/story/series", json=series_body).json()["id"]
    assert client.post("/story/series", json=series_body).json()["id"] == series_id
    episode_body = {"request_id": "episode-test", "series_id": series_id, "brief": "Test", "proposed_ending": "Exit", "proposed_state": {"location": "exit"}}
    episode_id = client.post("/story/episodes", json=episode_body).json()["id"]
    episode_body["request_id"] = "parallel-draft"
    stale_id = client.post("/story/episodes", json=episode_body).json()["id"]
    assert client.get("/story/series/" + series_id).json()["state"]["location"] == "start"
    storyboard = client.post("/story/episodes/" + episode_id + "/storyboard", json={"request_id": "storyboard-test", "instructions": "Use the brief"})
    assert storyboard.status_code == 200
    assert client.get("/story/storyboards/" + storyboard.json()["id"]).json()["storyboard"]["shots"][0]["visual_prompt"] == "A test shot"
    assert client.post("/story/episodes/" + episode_id + "/approve").status_code == 200
    assert client.post("/story/episodes/" + episode_id + "/approve").json()["existing"] is True
    assert client.post("/story/episodes/" + stale_id + "/approve").status_code == 409
    series = client.get("/story/series/" + series_id).json()
    assert series["version"] == 1 and series["state"]["location"] == "exit"
    dossier_body = {"request_id": "business-test", "title": "Test explainer", "takeaway": "Test",
                    "sources": [{"title": "Source", "location": "https://example.com"}],
                    "claims": [{"text": "A claim", "kind": "factual", "source_numbers": []}]}
    dossier_id = client.post("/business/dossiers", json=dossier_body).json()["id"]
    assert client.get("/business/dossiers/" + dossier_id).json()["unsourced_factual_claim_numbers"] == [1]
    assert client.post("/business/dossiers/" + dossier_id + "/review", json={"decision": "approved", "notes": "Reviewed"}).status_code == 422
    dossier_body["request_id"] = "business-sourced"
    dossier_body["claims"][0]["source_numbers"] = [1]
    dossier_id = client.post("/business/dossiers", json=dossier_body).json()["id"]
    assert client.post("/business/dossiers/" + dossier_id + "/review", json={"decision": "approved", "notes": "Manually checked"}).status_code == 200
    assert client.post("/business/dossiers/" + dossier_id + "/review", json={"decision": "needs_changes", "notes": "Different review"}).status_code == 409
    export = Path(directory) / "final.mp4"
    export.write_bytes(b"first version")
    with app.connect() as db:
        db.execute("INSERT INTO jobs(id,request_id,state,request,output) VALUES (?,?,?,?,?)", ("final-test", "final-test", "completed", "{}", str(export)))
    pub = {"request_id": "publication-test", "job_id": "final-test", "platform": "youtube", "title": "Test", "caption": "Test"}
    draft_id = client.post("/publishing/drafts", json=pub).json()["id"]
    export.write_bytes(b"changed version")
    assert client.post("/publishing/drafts/" + draft_id + "/approve", json={"notes":"Reviewed"}).status_code == 409
    pub["request_id"] = "publication-current"
    draft_id = client.post("/publishing/drafts", json=pub).json()["id"]
    assert client.post("/publishing/drafts/" + draft_id + "/approve", json={"notes":"Reviewed"}).json()["published"] is False
    import studio.generation as generation
    calls = []
    def fake_provider(args, timeout=90):
        calls.append(args)
        if args[1] == "cost":
            return {"credits": 3}
        if args[1] == "create":
            return ["provider-job-123"]
        return {"status": "completed"}
    generation.invoke = fake_provider
    linked_shot = client.post("/generation/from-storyboard", json={"request_id":"linked-shot", "storyboard_id":storyboard.json()["id"], "shot_number":1, "model":"example_model"})
    assert linked_shot.status_code == 200
    linked_content = client.get("/generation/shots/" + linked_shot.json()["id"]).json()["content"]
    assert linked_content["prompt"] == "A test shot" and linked_content["episode_id"] == episode_id
    assert generation.ShotInput(request_id="multiline", model="test", prompt="first\n\nsecond", duration=5).prompt == "first second"
    shot = {"request_id": "shot-test", "model": "model_example", "prompt": "A test animation", "duration": 5}
    shot_id = client.post("/generation/shots", json=shot).json()["id"]
    assert client.post("/generation/shots/" + shot_id + "/submit", json={"quote_id": "wrong"}).status_code == 409
    quote_id = client.post("/generation/shots/" + shot_id + "/quote").json()["quote_id"]
    assert client.post("/generation/shots/" + shot_id + "/submit", json={"quote_id": quote_id}).json()["provider_job_id"] == "provider-job-123"
    assert client.post("/generation/shots/" + shot_id + "/submit", json={"quote_id": quote_id}).json()["existing"] is True
    assert len([c for c in calls if c[1] == "create"]) == 1
    assert client.post("/generation/shots/" + shot_id + "/status").json()["result"]["status"] == "completed"
    shot["request_id"] = "shot-uncertain"
    uncertain_id = client.post("/generation/shots", json=shot).json()["id"]
    quote_id = client.post("/generation/shots/" + uncertain_id + "/quote").json()["quote_id"]
    def failing_provider(args, timeout=90):
        if args[1] == "cost":
            return {"credits": 3}
        raise TimeoutError("unknown")
    generation.invoke = failing_provider
    assert client.post("/generation/shots/" + uncertain_id + "/submit", json={"quote_id": quote_id}).status_code == 502
    assert client.get("/generation/shots/" + uncertain_id).json()["state"] == "reconciliation_required"
    assert client.post("/generation/shots/" + uncertain_id + "/submit", json={"quote_id": quote_id}).status_code == 409
    print("Local creative-plan schema and loopback routing passed.")
