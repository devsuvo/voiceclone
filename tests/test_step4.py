"""Step 4: Bangla normalisation, chunking, SRT, export, long mode, cancel, presets, favourites, batch."""
from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
import soundfile as sf

from app.core import config
from app.core.chunking import chunk_text, join_audio, split_sentences
from app.core.export import AI_TAG, export_audio, read_tags
from app.core.srt import MAX_SPEEDUP, build_aligned_track, parse_srt, parse_txt, plan_alignment
from app.core.text_bn import normalize_bangla, number_to_bangla_words, split_bangla_sentences
from tests.conftest import wait_for_job


# --- Bangla normalisation ---------------------------------------------------
@pytest.mark.parametrize("n, words", [
    (0, "শূন্য"), (7, "সাত"), (25, "পঁচিশ"), (99, "নিরানব্বই"), (100, "একশো"), (2026, "দুই হাজার ছাব্বিশ"),
    (12345, "বারো হাজার তিনশো পঁয়তাল্লিশ"), (100000, "এক লক্ষ"), (10000000, "এক কোটি"),
])
def test_number_words(n, words):
    assert number_to_bangla_words(n) == words


def test_bangla_and_english_digits():
    assert normalize_bangla("আমার বয়স ২৫ বছর।") == "আমার বয়স পঁচিশ বছর।"
    assert normalize_bangla("আমার বয়স 25 বছর।") == "আমার বয়স পঁচিশ বছর।"
    assert normalize_bangla("ছাড় 15%") == "ছাড় পনেরো শতাংশ"
    assert normalize_bangla("দাম ৳1,250.50") == "দাম এক হাজার দুইশো পঞ্চাশ দশমিক পাঁচ শূন্য টাকা"
    assert "শূন্য এক সাত এক দুই" in normalize_bangla("ফোন 01712345678")      # phone: digit by digit
    assert not any(ch.isdigit() for ch in normalize_bangla("১২৩ এবং 456 আর ৭.৫"))


def test_bangla_abbreviations():
    assert normalize_bangla("ডাঃ রহিম") == "ডাক্তার রহিম"
    assert normalize_bangla("মোঃ করিম") == "মোহাম্মদ করিম"
    assert normalize_bangla("ড. ইউনূস") == "ডক্টর ইউনূস"
    assert normalize_bangla("৫ কি.মি. দূরে") == "পাঁচ কিলোমিটার দূরে"


def test_bangla_sentence_split():
    assert split_bangla_sentences("আমি ভালো আছি। তুমি কেমন আছো? দারুণ!") == ["আমি ভালো আছি।", "তুমি কেমন আছো?", "দারুণ!"]
    assert split_bangla_sentences("শুধু একটি বাক্য") == ["শুধু একটি বাক্য"]
    assert split_bangla_sentences("।। ?") == []


@pytest.mark.parametrize("text", [
    "আমি Facebook এ 2 ঘণ্টা থাকি, then I sleep!", "Speaking test-এ fluency আর pronunciation important.",
    "", "   ", "😀 ১০০% ok?", "৳", "1,2,3...", "a" * 3000, "০১৭-১২৩৪-৫৬৭৮",
])
def test_mixed_text_never_crashes(text):
    out = normalize_bangla(text)
    assert isinstance(out, str)
    assert isinstance(chunk_text(out, "bn", 140), list)


# --- chunking + joining -------------------------------------------------------
def test_english_sentence_split_keeps_abbreviations_and_decimals():
    assert split_sentences("Dr. Smith paid 3.50 dollars. Was it good? Yes!") == \
        ["Dr. Smith paid 3.50 dollars.", "Was it good?", "Yes!"]


def test_chunks_are_sentence_aware_and_bounded():
    text = " ".join(f"This is sentence number {i}." for i in range(40))
    chunks = chunk_text(text, "en", 100)
    assert len(chunks) > 5 and all(len(c) <= 100 for c in chunks)
    assert all(c.endswith(".") for c in chunks)                    # never cut inside a sentence
    assert " ".join(chunks) == text                                # nothing lost
    long = chunk_text("word " * 200, "en", 80)                     # one endless sentence still gets split
    assert all(len(c) <= 80 for c in long) and sum(c.count("word") for c in long) == 200
    assert chunk_text("Short.", "en", 100) == ["Short."]
    bn = chunk_text("আমি ভালো আছি। " * 30, "bn", 60)
    assert len(bn) > 3 and all(len(c) <= 60 and c.endswith("।") for c in bn)


def test_join_adds_pause_and_fades():
    sr = 16000
    a, b = np.ones(sr, dtype=np.float32), np.ones(sr, dtype=np.float32)
    out = join_audio([a, b], sr, pause_ms=250, crossfade_ms=30)
    assert len(out) == 2 * sr + sr // 4
    assert np.all(out[sr:sr + sr // 4] == 0)                       # the pause is silent
    assert out[sr - 1] < 0.05 and out[sr + sr // 4] < 0.05          # faded edges, no click
    assert len(join_audio([a, b], sr, pause_ms=0, crossfade_ms=30)) == 2 * sr - int(sr * 0.03)
    assert len(join_audio([a], sr)) == sr


# --- SRT ----------------------------------------------------------------------
SRT = """1
00:00:01,000 --> 00:00:03,000
Hello <i>there</i>.

2
00:00:03,500 --> 00:00:05,000
Second line
continues here.

3
00:00:08,000 --> 00:00:09,500
Third.
"""


def test_parse_srt_and_txt():
    cues = parse_srt(SRT)
    assert [(c.index, c.start_ms, c.end_ms, c.text) for c in cues] == [
        (1, 1000, 3000, "Hello there."), (2, 3500, 5000, "Second line continues here."), (3, 8000, 9500, "Third.")]
    assert [c.text for c in parse_txt("one\n\n two \nthree\n")] == ["one", "two", "three"]
    with pytest.raises(ValueError):
        parse_srt("not a subtitle file")
    with pytest.raises(ValueError):
        parse_txt("\n\n")


def test_alignment_plan_speeds_up_at_most_15_percent():
    plan = plan_alignment([(1000, 3000, 2.0), (3500, 5000, 5.0), (8000, 9500, 30.0)])
    assert plan[0]["tempo"] == 1.0 and plan[0]["flags"] == []            # 2.0 s fits its 2.5 s slot
    assert plan[1]["tempo"] == pytest.approx(5.0 / 4.5, abs=1e-3) and plan[1]["flags"] == ["sped_up"]
    assert plan[2]["tempo"] == 1.0 and plan[2]["flags"] == []            # last clip has no limit
    tight = plan_alignment([(0, 1000, 3.0), (1000, 2000, 1.0)])
    assert tight[0]["tempo"] == MAX_SPEEDUP and tight[0]["flags"] == ["sped_up", "overflow"]


def test_aligned_track_places_clips_at_their_timestamps(tmp_path):
    sr = 16000
    paths = []
    for i, seconds in enumerate([1.0, 1.2]):
        p = tmp_path / f"c{i}.wav"
        sf.write(str(p), np.full(int(sr * seconds), 0.5, dtype=np.float32), sr)
        paths.append(p)
    out = tmp_path / "track.wav"
    plan = build_aligned_track([(1000, 2000, paths[0]), (2000, 4000, paths[1])], out, sr, tmp_path / "work")
    audio, got_sr = sf.read(str(out))
    assert got_sr == sr and abs(len(audio) / sr - 3.2) < 0.05          # 2.0 s start + 1.2 s clip
    assert np.abs(audio[: sr - 200]).max() < 0.01                        # padded silence before the first cue
    assert np.abs(audio[int(sr * 1.5)]) > 0.3
    assert [s["flags"] for s in plan] == [[], []]
    plan = build_aligned_track([(0, 1000, paths[1]), (1000, 2000, paths[0])], out, sr, tmp_path / "work")
    assert plan[0]["flags"] == ["sped_up", "overflow"] and plan[0]["final_sec"] < 1.2


# --- export -------------------------------------------------------------------
def _tone(path, seconds=2.0, sr=24000, amp=0.05):
    t = np.arange(int(seconds * sr)) / sr
    audio = np.concatenate([np.zeros(sr // 2), amp * np.sin(2 * np.pi * 220 * t), np.zeros(sr // 2)]).astype(np.float32)
    sf.write(str(path), audio, sr, subtype="PCM_16")
    return path


@pytest.mark.parametrize("fmt, ext", [("wav", ".wav"), ("mp3", ".mp3"), ("ogg", ".ogg")])
def test_export_formats_and_tag(tmp_path, fmt, ext):
    src = _tone(tmp_path / "in.wav")
    out = export_audio(src, fmt, sample_rate=44100, normalize=True, trim=True, title="hello", out_dir=tmp_path / "out")
    assert out.suffix == ext and out.stat().st_size > 1000
    assert AI_TAG in " ".join(read_tags(out).values())
    assert export_audio(src, fmt, sample_rate=44100, out_dir=tmp_path / "out") == out      # cached


def test_export_trim_and_loudness(tmp_path):
    src = _tone(tmp_path / "in.wav")                       # 3.0 s with 0.5 s silence at each end, quiet
    raw = export_audio(src, "wav", normalize=False, trim=False, out_dir=tmp_path / "o")
    cut = export_audio(src, "wav", normalize=True, trim=True, out_dir=tmp_path / "o")
    a, sr = sf.read(str(raw))
    b, sr2 = sf.read(str(cut))
    assert sr == sr2 == 24000
    assert abs(len(a) / sr - 3.0) < 0.05 and 1.9 < len(b) / sr2 < 2.3          # silence removed
    assert np.sqrt(np.mean(b ** 2)) > 2 * np.sqrt(np.mean(a[sr // 2:-sr // 2] ** 2))   # louder after -16 LUFS
    with pytest.raises(ValueError):
        export_audio(src, "flac")
    with pytest.raises(ValueError):
        export_audio(src, "wav", sample_rate=12345)


# --- API: long mode, cancel, export, presets, favourites, consent log, batch ---
LONG = " ".join(f"This is sentence number {i} of the long text." for i in range(30))


def test_long_mode_chunks_progress_and_same_seed(client, voice):
    from app.engines import get_engine

    engine = get_engine("fake")
    assert len(LONG) > config.MAX_TEXT_CHARS
    r = client.post("/api/generate", json={"voice_id": voice["id"], "text": LONG})
    assert r.status_code == 400 and "Long text mode" in r.json()["detail"]
    engine.calls.clear()
    r = client.post("/api/generate", json={"voice_id": voice["id"], "text": LONG, "long_mode": True})
    assert r.status_code == 202 and r.json()["chunks_total"] > 5
    job = wait_for_job(client, r.json()["job_id"])
    assert job["status"] == "done" and job["chunks_done"] == job["chunks_total"] == r.json()["chunks_total"]
    seeds = {c["settings"].get("seed") for c in engine.calls}
    assert len(engine.calls) == job["chunks_total"] and len(seeds) == 1 and None not in seeds   # one seed for all chunks
    assert " ".join(c["text"] for c in engine.calls) == LONG
    assert client.get(f"/api/generations/{job['job_id']}").json()["settings"]["seed"] == seeds.pop()
    too_long = "x" * (config.LONG_TEXT_MAX_CHARS + 1)
    assert client.post("/api/generate", json={"voice_id": voice["id"], "text": too_long, "long_mode": True}).status_code == 400


def test_cancel_running_and_queued(client, voice):
    from app.engines import get_engine

    engine = get_engine("fake")
    engine.delay = 0.25
    try:
        first = client.post("/api/generate", json={"voice_id": voice["id"], "text": LONG, "long_mode": True}).json()
        second = client.post("/api/generate", json={"voice_id": voice["id"], "text": "waiting clip"}).json()
        r = client.post(f"/api/jobs/{second['job_id']}/cancel")                 # still waiting -> cancelled at once
        assert r.json()["result"] == "cancelled"
        assert client.get(f"/api/jobs/{second['job_id']}").json()["status"] == "cancelled"
        import time

        for _ in range(100):
            if client.get(f"/api/jobs/{first['job_id']}").json()["chunks_done"] >= 1:
                break
            time.sleep(0.05)
        assert client.post(f"/api/jobs/{first['job_id']}/cancel").json()["result"] == "cancelling"
        job = wait_for_job(client, first["job_id"])
        assert job["status"] == "cancelled" and 1 <= job["chunks_done"] < job["chunks_total"]   # really stopped early
        gen = client.get(f"/api/generations/{first['job_id']}").json()
        assert not (config.DATA_DIR / gen["output_path"]).exists()
        assert client.post(f"/api/jobs/{first['job_id']}/cancel").status_code == 409
    finally:
        engine.delay = 0.0


def test_export_endpoint_reports_size(client, voice):
    job = wait_for_job(client, client.post("/api/generate", json={"voice_id": voice["id"], "text": "Export me please."}).json()["job_id"])
    opts = client.get("/api/export/options").json()
    assert [f["value"] for f in opts["formats"]] == ["wav", "mp3", "ogg"] and opts["defaults"]["normalize"] is True
    r = client.post(f"/api/generations/{job['job_id']}/export", json={"format": "mp3", "sample_rate": 44100})
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["file"].endswith(".mp3") and info["size_bytes"] > 500
    f = client.get(info["download_url"])
    assert f.status_code == 200 and len(f.content) == info["size_bytes"] and f.headers["content-type"] == "audio/mpeg"
    assert client.post(f"/api/generations/{job['job_id']}/export", json={"format": "flac"}).status_code == 400
    assert client.get("/api/exports/..%2Fvoiceclone.db").status_code == 404
    out = config.DATA_DIR / client.get(f"/api/generations/{job['job_id']}").json()["output_path"]
    assert AI_TAG in " ".join(read_tags(out).values())                  # every output carries the AI tag


def test_presets_favourites_and_default_preset(client, voice, wav_bytes):
    bad = client.post("/api/presets", json={"name": "Bad", "engine": "fake", "settings": {"temperature": 9}})
    assert bad.status_code == 400 and "temperature must be between" in bad.json()["detail"]
    p = client.post("/api/presets", json={"name": "Calm", "engine": "fake", "settings": {"temperature": 0.4, "exaggeration": 0.3}})
    assert p.status_code == 201
    pid = p.json()["id"]
    assert pid in [x["id"] for x in client.get("/api/presets", params={"engine": "fake"}).json()["items"]]
    assert client.put(f"/api/presets/{pid}", json={"name": "Calmer", "engine": "fake", "settings": {"temperature": 0.3}}).json()["name"] == "Calmer"

    assert client.patch(f"/api/voices/{voice['id']}", data={"default_preset_id": "999999"}).status_code == 400
    v = client.patch(f"/api/voices/{voice['id']}", data={"default_preset_id": str(pid), "favorite": "true"}).json()
    assert v["default_preset_id"] == pid and v["favorite"] is True
    client.post("/api/voices", files={"file": ("n.wav", wav_bytes, "audio/wav")}, data={"name": "Newest", "consent_confirmed": "true"})
    assert client.get("/api/voices").json()["items"][0]["id"] == voice["id"]          # favourites come first
    assert client.delete(f"/api/presets/{pid}").status_code == 200
    assert client.get(f"/api/voices/{voice['id']}").json()["default_preset_id"] is None
    assert client.patch(f"/api/voices/{voice['id']}", data={"favorite": "false"}).json()["favorite"] is False


def test_consent_log(client, wav_bytes):
    v = client.post("/api/voices", files={"file": ("me.wav", wav_bytes, "audio/wav")},
                    data={"name": "Logged", "consent_confirmed": "true", "consent_note": "my own voice", "confirmed_by": "Suvo"}).json()
    assert [(e["action"], e["confirmed_by"], e["note"]) for e in v["consent_log"]] == [("created", "Suvo", "my own voice")]
    client.patch(f"/api/voices/{v['id']}", files={"file": ("new.wav", wav_bytes, "audio/wav")},
                 data={"consent_confirmed": "true", "confirmed_by": "Suvo", "consent_note": "re-recorded"})
    log = client.get(f"/api/voices/{v['id']}/consent-log").json()["items"]
    assert [e["action"] for e in log] == ["clip_replaced", "created"] and log[0]["at"].endswith("Z")
    listed = next(x for x in client.get("/api/voices").json()["items"] if x["id"] == v["id"])
    assert len(listed["consent_log"]) == 2


def _wait_batch(client, batch_id, timeout=30):
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        b = client.get(f"/api/batches/{batch_id}").json()
        if b["status"] in ("done", "failed", "cancelled"):
            return b
        time.sleep(0.1)
    raise AssertionError(f"batch did not finish: {b}")


def test_batch_txt_zip(client, voice):
    r = client.post("/api/batches", files={"file": ("lines.txt", "First line.\n\nSecond line.\nThird line.\n".encode(), "text/plain")},
                    data={"voice_id": str(voice["id"]), "settings": json.dumps({"temperature": 0.6})})
    assert r.status_code == 202, r.text
    b = _wait_batch(client, r.json()["id"])
    assert b["status"] == "done" and b["total"] == 3 and b["counts"]["done"] == 3 and b["track_url"] is None
    assert len({g["settings"]["seed"] for g in b["items"]}) == 1                      # same seed for the whole batch
    z = zipfile.ZipFile(io.BytesIO(client.get(b["zip_url"]).content))
    assert sorted(n for n in z.namelist() if n.startswith("clips/")) == ["clips/001.wav", "clips/002.wav", "clips/003.wav"]
    assert b["zip_size_bytes"] > 0 and "report.json" in z.namelist()
    # batch clips stay out of the normal history
    assert all(g["batch_id"] is None for g in client.get("/api/generations", params={"page_size": 100}).json()["items"])
    assert client.delete(f"/api/batches/{b['id']}").status_code == 200
    assert client.get(f"/api/batches/{b['id']}").status_code == 404


def test_batch_srt_aligned_track_and_flags(client, voice):
    srt = ("1\n00:00:00,500 --> 00:00:01,500\nOne.\n\n"
           "2\n00:00:01,000 --> 00:00:01,200\nThis second subtitle is far too long for the tiny slot it was given here.\n\n"
           "3\n00:00:01,300 --> 00:00:03,000\nThree.\n\n4\n00:00:06,000 --> 00:00:07,000\nFour.\n\n5\n00:00:09,000 --> 00:00:10,000\nFive.\n")
    r = client.post("/api/batches", files={"file": ("subs.srt", srt.encode(), "application/x-subrip")}, data={"voice_id": str(voice["id"])})
    assert r.status_code == 202, r.text
    b = _wait_batch(client, r.json()["id"])
    assert b["status"] == "done" and b["kind"] == "srt" and b["total"] == 5
    assert [i["start_ms"] for i in b["items"]] == [500, 1000, 1300, 6000, 9000]
    flags = {row["index"]: row["flags"] for row in b["report"]}
    assert flags[2] == ["sped_up", "overflow"] and flags[4] == [] and b["flagged"] >= 1
    assert next(row for row in b["report"] if row["index"] == 2)["tempo"] == MAX_SPEEDUP
    audio, sr = sf.read(io.BytesIO(client.get(b["track_url"]).content))
    assert len(audio) / sr >= 9.3                                                      # padded out to the last cue
    assert np.abs(audio[: int(sr * 0.45)]).max() < 0.01 and np.abs(audio[int(sr * 0.55):int(sr * 0.75)]).max() > 0.05
    names = zipfile.ZipFile(io.BytesIO(client.get(b["zip_url"]).content)).namelist()
    assert "subs_full_track.wav" in names and len([n for n in names if n.startswith("clips/")]) == 5


def test_batch_rejects_bad_input(client, voice):
    post = lambda name, body, **data: client.post("/api/batches", files={"file": (name, body, "text/plain")},   # noqa: E731
                                                   data={"voice_id": str(voice["id"]), **data})
    assert "Unsupported file type" in post("a.docx", b"x").json()["detail"]
    assert "empty" in post("a.txt", b"\n\n").json()["detail"]
    assert "valid .srt" in post("a.srt", b"hello").json()["detail"]
    assert "Invalid settings" in post("a.txt", b"hi", settings='{"temperature": 99}').json()["detail"]
    assert client.post("/api/batches", files={"file": ("a.txt", b"hi", "text/plain")}, data={"voice_id": "999999"}).status_code == 404


def test_health_and_engines_report_step4_fields(client):
    h = client.get("/api/health").json()
    assert h["switching"] is False and h["long_text_max_chars"] == config.LONG_TEXT_MAX_CHARS
    e = client.get("/api/engines").json()
    assert e["sentence_pause_ms"] == 250 and all("chunk_chars" in i for i in e["items"] if i.get("available"))


# --- Bangla engine (no model is loaded in these tests) -------------------------
def test_banglabox_engine_speaks_bangla_only():
    from app.engines.banglabox_engine import BanglaBoxEngine

    engine = BanglaBoxEngine()
    assert engine.name == "banglabox"
    assert engine.supported_languages() == {"bn": "Bangla"}
    assert engine.watermarked is True
    assert not engine.is_loaded


def test_banglabox_removes_stage_tags_and_expands_numbers():
    from app.engines.banglabox_engine import BanglaBoxEngine, strip_stage_tags

    assert strip_stage_tags("[confident] তাই তুলনা করুন। [inhales deeply] [softly] আর একটা দিন।") == "তাই তুলনা করুন। আর একটা দিন।"
    spoken = BanglaBoxEngine().normalize_text("[gently] আজ ১৫ মিনিট করুন।", "bn")
    assert "[" not in spoken and "পনেরো" in spoken


def test_startup_engine_remembers_the_last_engine(monkeypatch, tmp_path):
    from app.services import engine_manager as em

    monkeypatch.setattr(em, "LAST_ENGINE_FILE", tmp_path / "last_engine.txt")
    monkeypatch.delenv("VOICE_CLONE_ENGINE", raising=False)
    assert em.startup_engine() == em.config.DEFAULT_ENGINE
    monkeypatch.setattr(em, "list_engines", lambda: ["fake", "other"])
    em._remember("other")
    assert em.startup_engine() == "other"
    (tmp_path / "last_engine.txt").write_text("gone-engine", encoding="utf-8")
    assert em.startup_engine() == em.config.DEFAULT_ENGINE


def test_relaxed_repetition_stop_needs_a_long_run():
    import torch

    from app.engines.base import REPEAT_LIMIT, relax_repetition_stop

    class Analyzer:                                   # stands in for Chatterbox's analyzer
        eos_idx = 3

        def step(self, logits, next_token=None):
            assert next_token is None                 # the 2-token rule must never see tokens
            return logits

    relax_repetition_stop(Analyzer)
    relax_repetition_stop(Analyzer)                   # safe to call twice
    a = Analyzer()
    for _ in range(REPEAT_LIMIT - 1):
        out = a.step(torch.zeros(1, 5), next_token=torch.tensor([[7]]))
        assert out.max() == 0                         # two or more equal tokens: speech goes on
    a.step(torch.zeros(1, 5), next_token=torch.tensor([[8]]))
    for _ in range(REPEAT_LIMIT):
        out = a.step(torch.zeros(1, 5), next_token=torch.tensor([[9]]))
    assert out.argmax() == 3 and out[0, 3] > 0        # a stuck token: forced end


def test_reference_clip_is_analysed_once(tmp_path):
    from app.engines.banglabox_engine import BanglaBoxEngine

    class Model:
        conds = None

    engine, model = BanglaBoxEngine(), Model()
    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"a")
    assert engine.reference_once(model, ref) == str(ref)      # first use: analyse
    model.conds = object()
    engine.reference_used()
    assert engine.reference_once(model, ref) is None           # same clip: reuse
    other = tmp_path / "other.wav"
    other.write_bytes(b"b")
    assert engine.reference_once(model, other) == str(other)   # another clip: analyse again
    assert engine.reference_once(model, ref) == str(ref)       # a failed run never marks a clip as used


def test_cancel_stops_in_the_middle_of_a_part():
    import pytest
    import torch

    from app.engines import base

    class Analyzer:
        eos_idx = 3

        def step(self, logits, next_token=None):
            return logits

    base.relax_repetition_stop(Analyzer)
    base.set_cancel_check(lambda: True)
    try:
        with pytest.raises(base.Cancelled):
            Analyzer().step(torch.zeros(1, 5), next_token=torch.tensor([[1]]))
    finally:
        base.set_cancel_check(None)
