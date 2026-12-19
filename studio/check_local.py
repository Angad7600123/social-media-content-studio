"""Run a small offline smoke check against generated clips."""
import os
import json
from pathlib import Path
import subprocess
import shutil
import tempfile

from fastapi import BackgroundTasks

with tempfile.TemporaryDirectory() as temporary:
    os.environ["STUDIO_ROOT"] = temporary
    os.environ["STUDIO_WHISPER_MODEL"] = str(
        Path(__file__).parent / "data" / "models" / "whisper-tiny")
    from studio import app

    assert app.health()["status"] == "ok"
    clip = Path(temporary) / "inbox" / "sample.mp4"
    speech = Path(__file__).parent / "sample-speech.wav"
    subprocess.run([app.ffmpeg(), "-y", "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=30",
                    "-i", str(speech), "-shortest", "-c:v", "libx264", "-c:a", "aac", str(clip)],
                   check=True, capture_output=True)
    first = app.ingest(app.Ingest(filename="sample.mp4"))
    assert app.ingest(app.Ingest(filename="sample.mp4"))["id"] == first["id"]
    analysis = app.analyze(first["id"])
    assert analysis["duration"] >= 2 and len(analysis["frames"]) == 3
    assert "scenes" in app.scenes(first["id"])
    transcript = app.transcribe(first["id"])
    assert transcript["segments"], transcript
    request = app.EditRequest(request_id="smoke", transition="fade", clips=[
        app.Clip(media_id=first["id"], start=0, end=1),
        app.Clip(media_id=first["id"], start=1, end=2),
    ])
    result = app.create_job(request, BackgroundTasks())
    assert app.create_job(request, BackgroundTasks())["id"] == result["id"]
    app.render(result["id"], request.clips, request.transition)
    job = app.get_job(result["id"])
    assert job["state"] == "needs_review", job
    inspection = subprocess.run([app.ffmpeg(), "-i", job["output"]], capture_output=True)
    assert b"Video:" in inspection.stderr and b"Audio:" in inspection.stderr
    folder = Path(job["output"]).parent
    import opentimelineio
    timeline = opentimelineio.adapters.read_from_file(str(folder / "timeline.otio"))
    assert len(timeline.tracks[0]) == 2
    assert len(timeline.tracks[1]) == 2
    assert (folder / "captions.srt").is_file()
    approval_tasks = BackgroundTasks()
    try:
        app.approve(result["id"], app.Review(notes="stale", preview_sha256="0" * 64), BackgroundTasks())
        raise AssertionError("Stale preview must not be approved")
    except app.HTTPException as exc:
        assert exc.status_code == 409
    assert app.approve(result["id"], app.Review(notes="test", preview_sha256=job["preview_sha256"]), approval_tasks)["state"] == "exporting"
    app.export_approved_preview(result["id"])
    final = app.get_job(result["id"])
    assert final["state"] == "completed", final
    import hashlib
    with open(final['output'], 'rb') as exported:
        assert hashlib.file_digest(exported, 'sha256').hexdigest() == job['preview_sha256']
    inspect_final = subprocess.run([app.ffmpeg(), "-i", final["output"]], capture_output=True)
    assert b"1080x1920" in inspect_final.stderr and b"Audio:" in inspect_final.stderr
    revision = request.model_copy(update={"request_id": "smoke-revision"})
    revised = app.revise(result["id"], revision, BackgroundTasks())
    assert revised["previous_job_id"] == result["id"]
    with app.connect() as db:
        db.execute("INSERT INTO recovery_queue VALUES (?,?)", (revised["id"], "editing"))
        db.execute("UPDATE jobs SET state='recovering' WHERE id=?", (revised["id"],))
    app.recover_jobs()
    assert app.get_job(revised["id"])["state"] == "needs_review"
    production = app.ProductionRequest(request_id="automatic", files=["sample.mp4"])
    automatic = app.production(production, BackgroundTasks())
    app.produce(automatic["id"], production)
    auto_job = app.get_job(automatic["id"])
    assert auto_job["state"] == "needs_review", auto_job
    assert (Path(auto_job["output"]).parent / "captions.srt").read_text(encoding="utf-8").strip()
    board = {"title":"Test", "summary":"Test", "shots":[
        {"description":"One", "duration_seconds":1, "narration":"Hello", "visual_prompt":"One"},
        {"description":"Two", "duration_seconds":1, "narration":"Again", "visual_prompt":"Two"}]}
    with app.connect() as db:
        db.execute("INSERT INTO storyboards VALUES (?,?,?,?,?)", ("test-board", "test-board", "test-episode", "{}", json.dumps(board)))
    assembly = app.StoryAssemblyRequest(request_id="test-assembly", storyboard_id="test-board",
                                        media_ids=[first["id"], first["id"]], transition="fade")
    tasks = BackgroundTasks()
    assembled = app.assemble_story(assembly, tasks)
    assert app.assemble_story(assembly, BackgroundTasks())["id"] == assembled["id"]
    assert app.get_story_assembly(assembled["id"])["storyboard"]["shots"][1]["narration"] == "Again"
    tasks.tasks[0].func(*tasks.tasks[0].args, **tasks.tasks[0].kwargs)
    assert app.get_job(assembled["id"])["state"] == "needs_review"
    details = json.loads((app.PROJECTS / assembled["id"] / "edit-plan.json").read_text())
    assert len(details["clips"]) == 2 and details["transition"] == "fade"
    assert "Again" in (app.PROJECTS / assembled["id"] / "planned-narration.srt").read_text(encoding="utf-8")
    shutil.copy2(speech, Path(temporary) / "inbox" / "voice.wav")
    voice = app.ingest(app.Ingest(filename="voice.wav"))
    voice_board = {"title":"Voice", "summary":"Test", "shots":[
        {"description":"One", "duration_seconds":analysis["duration"], "narration":"Test", "visual_prompt":"One"}]}
    with app.connect() as db:
        db.execute("INSERT INTO storyboards VALUES (?,?,?,?,?)", ("voice-board", "voice-board", "test-episode", "{}", json.dumps(voice_board)))
    voice_request = app.StoryAssemblyRequest(request_id="voice-test", storyboard_id="voice-board",
                                             media_ids=[first["id"]], narration_media_id=voice["id"])
    voice_tasks = BackgroundTasks()
    voice_job = app.assemble_story(voice_request, voice_tasks)
    voice_tasks.tasks[0].func(*voice_tasks.tasks[0].args, **voice_tasks.tasks[0].kwargs)
    assert app.get_job(voice_job["id"])["state"] == "needs_review"
    assert app.get_story_assembly(voice_job["id"])["manifest"]["narration_media_id"] == voice["id"]
    voice_final_tasks = BackgroundTasks()
    app.approve(voice_job["id"], app.Review(notes="voice test", preview_sha256=app.get_job(voice_job["id"])["preview_sha256"]), voice_final_tasks)
    voice_final_tasks.tasks[0].func(*voice_final_tasks.tasks[0].args, **voice_final_tasks.tasks[0].kwargs)
    assert app.get_job(voice_job["id"])["state"] == "completed"
    try:
        app.assemble_story(assembly.model_copy(update={"request_id":"short-list", "media_ids":[first["id"]]}), BackgroundTasks())
        raise AssertionError("Missing shot must be rejected")
    except app.HTTPException as exc:
        assert exc.status_code == 422
    board["shots"][0]["duration_seconds"] = analysis["duration"] + 1
    with app.connect() as db:
        db.execute("UPDATE storyboards SET output=? WHERE id=?", (json.dumps(board), "test-board"))
    try:
        app.assemble_story(assembly.model_copy(update={"request_id":"short-clip"}), BackgroundTasks())
        raise AssertionError("Short clip must be rejected")
    except app.HTTPException as exc:
        assert exc.status_code == 422
    print("Offline intake, analysis, transcription, timeline, render, approval, revision and recovery checks passed.")
