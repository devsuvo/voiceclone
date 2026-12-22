from __future__ import annotations

from pathlib import Path

from app.core import config
from tests.conftest import make_wav, wait_for_job


# --- system ---------------------------------------------------------------
def test_health_and_engines(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok"
    assert h["version"] == config.APP_VERSION
    assert h["engine"]["name"] == "fake"
    assert h["model_state"] in ("loading", "ready")
    e = client.get("/api/engines").json()
    fake = next(i for i in e["items"] if i["name"] == "fake")
    assert {"code": "en", "name": "English"} in fake["languages"]
    assert {s["key"] for s in fake["settings"]} == {"exaggeration", "cfg_weight", "temperature", "seed"}


def test_open_folder(client, monkeypatch):
    opened = []
    monkeypatch.setattr("app.api.system.open_in_file_manager", lambda p: opened.append(p))
    r = client.post("/api/system/open-folder", json={"target": "outputs"})
    assert r.status_code == 200 and opened == [config.OUTPUTS_DIR]
    assert client.post("/api/system/open-folder", json={"target": "C:/Windows"}).status_code == 422
    assert opened == [config.OUTPUTS_DIR]


# --- voices -----------------------------------------------------------------
def test_upload_ok(client, wav_bytes):
    r = client.post("/api/voices", files={"file": ("sample.wav", wav_bytes, "audio/wav")},
                    data={"name": "My Voice", "language": "en", "description": "demo",
                          "consent_confirmed": "true", "consent_note": "my own voice"})
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["name"] == "My Voice" and v["consent_confirmed"] is True
    assert 5.0 < v["duration_sec"] < 6.5
    assert v["sample_rate"] == 16000                      # resampled to the engine's rate
    assert v["warnings"] == []
    assert v["ref_audio_path"] == f"voices/{v['id']}/reference.wav"
    assert (config.DATA_DIR / v["ref_audio_path"]).exists()
    audio = client.get(f"/api/voices/{v['id']}/audio")
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav"
    assert client.get(f"/api/voices/{v['id']}").json()["name"] == "My Voice"


def test_upload_without_consent_rejected(client, wav_bytes):
    before = client.get("/api/voices").json()["total"]
    for data in ({"name": "No Consent"}, {"name": "No Consent", "consent_confirmed": "false"}):
        r = client.post("/api/voices", files={"file": ("sample.wav", wav_bytes, "audio/wav")}, data=data)
        assert r.status_code == 400
        assert "consent" in r.json()["detail"].lower()
    assert client.get("/api/voices").json()["total"] == before


def test_bad_file_type_rejected(client):
    r = client.post("/api/voices", files={"file": ("notes.txt", b"hello", "text/plain")},
                    data={"name": "Bad", "consent_confirmed": "true"})
    assert r.status_code == 400 and "Unsupported file type" in r.json()["detail"]
    # right extension, but not real audio
    r = client.post("/api/voices", files={"file": ("fake.mp3", b"this is not audio" * 50, "audio/mpeg")},
                    data={"name": "Bad", "consent_confirmed": "true"})
    assert r.status_code == 400 and "Could not read" in r.json()["detail"]


def test_short_and_quiet_warnings(client):
    r = client.post("/api/voices", files={"file": ("short.wav", make_wav(3.0, amplitude=0.002), "audio/wav")},
                    data={"name": "Short Quiet", "consent_confirmed": "true"})
    assert r.status_code == 201, r.text
    text = " ".join(r.json()["warnings"]).lower()
    assert "only" in text and "quiet" in text


def test_list_search_and_patch(client, voice, wav_bytes):
    r = client.patch(f"/api/voices/{voice['id']}", data={"name": "Renamed Zebra", "description": "edited"})
    assert r.status_code == 200 and r.json()["name"] == "Renamed Zebra"
    found = client.get("/api/voices", params={"q": "zebra"}).json()
    assert [v["id"] for v in found["items"]] == [voice["id"]]
    # replacing the clip needs consent again
    files = {"file": ("new.wav", make_wav(8.0), "audio/wav")}
    assert client.patch(f"/api/voices/{voice['id']}", files=files).status_code == 400
    r = client.patch(f"/api/voices/{voice['id']}", files=files, data={"consent_confirmed": "true"})
    assert r.status_code == 200 and 7.0 < r.json()["duration_sec"] < 8.5


def test_delete_voice_moves_to_trash(client, voice):
    vid = voice["id"]
    folder = config.VOICES_DIR / str(vid)
    assert folder.exists()
    r = client.delete(f"/api/voices/{vid}")
    assert r.status_code == 200
    assert not folder.exists()
    trashed = config.DATA_DIR / r.json()["trashed_to"]
    assert trashed.is_dir() and (trashed / "reference.wav").exists()      # moved, not hard-deleted
    assert config.TRASH_DIR in trashed.parents
    assert client.get(f"/api/voices/{vid}").status_code == 404
    assert vid not in [v["id"] for v in client.get("/api/voices").json()["items"]]


# --- generation -------------------------------------------------------------
def test_generate_job_done(client, voice):
    r = client.post("/api/generate", json={"voice_id": voice["id"], "text": "Hello from the test.",
                                           "language": "en", "settings": {"temperature": 0.7, "seed": 42}})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    assert r.json()["status"] == "queued" and r.json()["position"] >= 1
    job = wait_for_job(client, job_id)
    assert job["status"] == "done" and job["error"] is None
    assert job["gen_time_sec"] is not None and job["duration_sec"] > 0
    audio = client.get(job["audio_url"])
    assert audio.status_code == 200 and audio.content[:4] == b"RIFF"
    gen = client.get(f"/api/generations/{job_id}").json()
    assert gen["settings"] == {"temperature": 0.7, "seed": 42}
    assert Path(gen["output_path"]).name.startswith("test-voice_")
    assert gen["output_path"].startswith("outputs/")


def test_generate_validation(client, voice):
    def post(**over):
        body = {"voice_id": voice["id"], "text": "Hi", "language": "en", "settings": {}} | over
        return client.post("/api/generate", json=body)

    assert post(voice_id=999999).status_code == 404
    assert "empty" in post(text="   ").json()["detail"].lower()
    r = post(text="x" * (config.MAX_TEXT_CHARS + 1))
    assert r.status_code == 400 and "too long" in r.json()["detail"]
    r = post(settings={"exaggeration": 3})
    assert r.status_code == 400 and "exaggeration must be between 0.25 and 2.0" in r.json()["detail"]
    assert "cfg_weight must be between" in post(settings={"cfg_weight": -0.1}).json()["detail"]
    assert "temperature must be between" in post(settings={"temperature": 0}).json()["detail"]
    assert "whole number" in post(settings={"seed": 1.5}).json()["detail"]
    assert "Unknown setting" in post(settings={"speed": 1}).json()["detail"]
    assert "No installed engine supports the language" in post(language="bn").json()["detail"]
    assert "does not support language" in post(language="bn", engine="fake").json()["detail"]
    assert "Unknown engine" in post(engine="nope").json()["detail"]
    assert post(text="x" * config.MAX_TEXT_CHARS).status_code == 202


def test_failed_job_reports_error(client, voice):
    job_id = client.post("/api/generate", json={"voice_id": voice["id"], "text": "please FAIL"}).json()["job_id"]
    job = wait_for_job(client, job_id)
    assert job["status"] == "failed" and "fake failure" in job["error"]
    assert client.get(f"/api/generations/{job_id}/audio").status_code == 409


def test_queue_runs_one_at_a_time(client, voice):
    from app.engines import get_engine

    engine = get_engine("fake")
    engine.delay = 0.3
    try:
        ids = [client.post("/api/generate", json={"voice_id": voice["id"], "text": f"clip {i}"}).json()["job_id"]
               for i in range(3)]
        last = client.get(f"/api/jobs/{ids[-1]}").json()
        assert last["status"] == "queued" and last["position"] >= 1
        assert all(wait_for_job(client, i)["status"] == "done" for i in ids)
        assert client.get(f"/api/jobs/{ids[-1]}").json()["position"] is None
    finally:
        engine.delay = 0.0


def test_history_pagination_filter_and_delete(client, voice):
    ids = [client.post("/api/generate", json={"voice_id": voice["id"], "text": f"pineapple number {i}"}).json()["job_id"]
           for i in range(3)]
    for i in ids:
        wait_for_job(client, i)
    page = client.get("/api/generations", params={"voice_id": voice["id"], "page_size": 2}).json()
    assert page["total"] == 3 and page["pages"] == 2 and len(page["items"]) == 2
    assert page["items"][0]["id"] == ids[-1]                         # newest first
    assert page["items"][0]["voice_name"] == voice["name"]
    found = client.get("/api/generations", params={"q": "pineapple number 1"}).json()
    assert [g["id"] for g in found["items"]] == [ids[1]]

    gen = client.get(f"/api/generations/{ids[0]}").json()
    wav = config.DATA_DIR / gen["output_path"]
    assert wav.exists()
    r = client.delete(f"/api/generations/{ids[0]}")
    assert r.status_code == 200 and not wav.exists()
    assert (config.DATA_DIR / r.json()["trashed_to"]).exists()        # moved to trash
    assert client.get(f"/api/generations/{ids[0]}").status_code == 404
    assert client.get("/api/generations", params={"voice_id": voice["id"]}).json()["total"] == 2


def test_long_recording_is_cut_to_30_seconds(client):
    r = client.post("/api/voices", files={"file": ("lecture.wav", make_wav(75.0, sr=8000), "audio/wav")},
                    data={"name": "Long One", "consent_confirmed": "true"})
    assert r.status_code == 201, r.text
    v = r.json()
    assert 29.5 < v["duration_sec"] <= 30.0                       # never the whole recording
    assert any("Only the first 30 s" in w for w in v["warnings"])


def test_voice_with_two_languages(client, wav_bytes):
    r = client.post("/api/voices", files={"file": ("both.wav", wav_bytes, "audio/wav")},
                    data={"name": "Bilingual", "language": "bn, en", "consent_confirmed": "true"})
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["language"] == "bn,en" and v["languages"] == ["bn", "en"]
    # no language given: the first one an installed engine can speak is used (en here; no Bangla engine in tests)
    job = client.post("/api/generate", json={"voice_id": v["id"], "text": "Hello."})
    assert job.status_code == 202, job.text
    assert client.get(f"/api/generations/{job.json()['job_id']}").json()["language"] == "en"
    wait_for_job(client, job.json()["job_id"])
    assert client.patch(f"/api/voices/{v['id']}", data={"language": "en+fr"}).json()["languages"] == ["en", "fr"]
    langs = {l["code"]: l for l in client.get("/api/engines").json()["voice_languages"]}
    assert langs["en"]["can_generate"] is True and langs["bn"] == {"code": "bn", "name": "Bangla", "can_generate": False}
