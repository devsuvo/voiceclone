"""Voice packs: export a voice on one computer, import it on another."""
import json
import zipfile

from sqlmodel import Session, select

from app import db
from app.db import ConsentLog, Voice
from app.services import voicepacks


def test_export_then_import_into_a_fresh_install(client, voice, tmp_path):
    with Session(db.engine) as s:
        pack = voicepacks.export_voice(s, s.get(Voice, voice["id"]), tmp_path)
    assert pack.name == "Test Voice.voicepack.zip"
    with zipfile.ZipFile(pack) as z:
        meta = json.loads(z.read("voice.json"))
    assert meta["name"] == "Test Voice" and meta["consent_confirmed"] is True

    # same name already here -> skipped, nothing duplicated
    folder = tmp_path / "inbox"
    folder.mkdir()
    (folder / pack.name).write_bytes(pack.read_bytes())
    msgs = voicepacks.import_folder(folder)
    assert "already exists" in msgs[0]
    assert (folder / "imported" / pack.name).exists()

    # rename the voice in the pack (as if on a new computer) -> imported with its consent record
    renamed = tmp_path / "Eva.voicepack.zip"
    with zipfile.ZipFile(pack) as src, zipfile.ZipFile(renamed, "w") as dst:
        meta["name"] = "Eva Pack Test"
        dst.writestr("voice.json", json.dumps(meta))
        dst.writestr("reference.wav", src.read("reference.wav"))
    (folder / renamed.name).write_bytes(renamed.read_bytes())
    msgs = voicepacks.import_folder(folder)
    assert "imported" in msgs[0], msgs
    with Session(db.engine) as s:
        new = s.exec(select(Voice).where(Voice.name == "Eva Pack Test")).one()
        actions = [e.action for e in s.exec(select(ConsentLog).where(ConsentLog.voice_id == new.id)).all()]
    assert "imported" in actions
    r = client.get(f"/api/voices/{new.id}/audio")
    assert r.status_code == 200 and len(r.content) > 1000


def test_pack_without_consent_is_refused(tmp_path):
    bad = tmp_path / "x.voicepack.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("voice.json", json.dumps({"format": 1, "name": "No Consent", "consent_confirmed": False}))
        z.writestr("reference.wav", b"RIFF")
    msgs = voicepacks.import_folder(tmp_path)
    assert "consent" in msgs[0]
    with Session(db.engine) as s:
        assert s.exec(select(Voice).where(Voice.name == "No Consent")).first() is None
