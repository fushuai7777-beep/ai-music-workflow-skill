"""Offline behavior scenarios, deliberately no account access."""
import json
import struct
import wave
from test_music_workflow_skill import BatchCase, LYRICS


class ProjectFixture(BatchCase):
    def receipt(self, batch, ids=None, variants=None, **extra):
        obj = dict(status="submitted", song_ids=ids or ["z-first", "a-second"], evidence="synthetic response", **extra)
        if variants is not None:
            obj.update(variants=variants)
        return self.p.record_submission(self.root, batch["id"], self.json_file("receipt.json", obj))

    def done(self):
        batch = self.batch()
        self.observe(batch, "uncertain")
        return self.receipt(batch, variants={"A": "z-first", "B": "a-second"})

    def add(self, batch, file, song="z-first"):
        return self.p.add_candidate(self.root, batch["id"], song, file, "https://suno.com/song/" + song)

    def mp3(self, frames=38, sid=None):
        path = self.base / "candidate.mp3"
        tag = b""
        if sid:
            text = b"\x03eng\x00" + b"https://suno.com/song/" + sid.encode()
            body = b"COMM" + struct.pack(">I", len(text)) + b"\0\0" + text
            tag = b"ID3\x03\0\0\0\0\0" + bytes([len(body)]) + body
        path.write_bytes(tag + (b"\xff\xfb\x90\x00" + bytes(413)) * frames)
        return path

    def wav(self, seconds=1, sid=None):
        path = self.base / "candidate.wav"
        with wave.open(str(path), "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", ""))
            w.writeframes(bytes(16000 * seconds))
        if sid:
            data = b"https://suno.com/song/" + sid.encode() + b"\0"
            info = b"INFOICMT" + struct.pack("<I", len(data)) + data + bytes(len(data) % 2)
            raw = path.read_bytes() + b"LIST" + struct.pack("<I", len(info)) + info
            path.write_bytes(raw[:4] + struct.pack("<I", len(raw) - 8) + raw[8:])
        return path

    def select(self, *rows, **opts):
        return self.p.record_review(self.root, self.json_file("pick.json", dict(notes="demo", selected_ids=[
            r["id"] for r in rows], **opts)))


class VersionTests(ProjectFixture):
    def test_later_format_is_suggested_not_auto_selected(self):
        b=self.done()
        mp3=self.add(b,self.mp3())
        self.select(mp3,required_formats=["mp3","wav"])
        wav=self.add(b,self.wav())
        status=self.p.project_status(self.root)
        self.assertEqual(status["available_unselected"],{"z-first":{"wav":wav["id"]}})
        self.assertEqual(status["final_selection"],[mp3["id"]])
        self.assertEqual(status["delivery_status"],"missing_formats")

    def test_resolve_only_from_exact_local_receipt(self):
        b = self.observe(self.batch(), "uncertain")
        self.receipt(b,["a-second","z-first"])
        before = (self.root/"project.json").read_bytes()
        data = dict(batch_id=b["id"], clips=[dict(id="z-first",version="A"),dict(id="a-second",version="B")])
        src = self.json_file("older.json",data)
        out = self.cli("resolve-version","--project",self.root,"--batch-id",b["id"],"--label","A","--receipt-file",src)
        self.assertEqual(out.returncode,0,out.stderr)
        self.assertEqual(json.loads(out.stdout)["song_id"],"z-first")
        for changed in (dict(data,batch_id="unrelated"),dict(data,clips=data["clips"][:1]),
                        dict(data,clips=[dict(id="z-first",version="A"),dict(id="wrong",version="B")])):
            with self.assertRaises(self.p.ProjectError):
                self.p.resolve_version(self.root,b["id"],"A",self.json_file("bad.json",changed))
        self.assertEqual((self.root/"project.json").read_bytes(),before)

    def test_label_and_order_survive_id_sort_and_replay(self):
        batch = self.done()
        replay = self.receipt(batch, ["a-second","z-first"])
        self.assertEqual(replay["variants"], {"A": "z-first", "B": "a-second"})
        self.assertEqual(self.p.resolve_version(self.root, batch["id"], "a")["song_id"], "z-first")
        with self.assertRaises(self.p.ProjectError):
            self.receipt(batch, variants={"B": "z-first", "A": "a-second"})

    def test_legacy_labels_are_never_guessed(self):
        b = self.observe(self.batch(), "uncertain")
        self.receipt(b)
        with self.assertRaises(self.p.ProjectError):
            self.p.resolve_version(self.root, b["id"], "A")
        with self.assertRaises(self.p.ProjectError):
            self.receipt(b, variants={"A": "a-second","B": "a-second"})
        self.receipt(b, variants={"A":"z-first","B":"a-second"})
        self.assertEqual(self.p.resolve_version(self.root,b["id"],"A")["song_id"],"z-first")

    def test_different_batch_cannot_claim_same_id(self):
        self.done()
        b = self.observe(self.batch(), "uncertain")
        with self.assertRaisesRegex(self.p.ProjectError, "another batch"):
            self.receipt(b, ["z-first", "new"])
        self.assertEqual(self.manifest()["batches"][-1]["submission_status"],"uncertain")

    def test_context_and_receipt_workspace(self):
        ctx=dict(platform="suno", operation="cover", workspace_id="wk", source_id="source",
                 voice_id="v1", controls=dict(weirdness=0, audio_influence=1))
        b=self.p.prepare_batch(self.root,self.package(),self.auth(),context_file=self.json_file("ctx.json",ctx))
        self.assertEqual(self.p.check_generation(self.root,b["id"])["context"],ctx)
        self.observe(b,"uncertain")
        with self.assertRaises(self.p.ProjectError):
            self.receipt(b, workspace_id="different")
        r=self.receipt(b,workspace_id="wk")
        self.assertTrue(r["workspace_verified"])

    def test_invalid_context_does_not_create_batch(self):
        for extra in ({}, {"source_id":"abc","controls":{"weirdness":True}},
                      {"source_id":"abc","controls":{"audio_influence":101}}, {"source_id":"https://invalid.test/"}):
            ctx=dict(platform="suno",operation="cover",workspace_id="wk",**extra)
            with self.assertRaises(self.p.ProjectError):
                self.p.prepare_batch(self.root,self.package(),self.auth(),context_file=self.json_file("ctx.json",ctx))
        self.assertFalse(self.manifest()["batches"])

    def test_wrong_duration_never_archived(self):
        b=self.done()
        self.select(self.add(b, self.mp3()),self.add(b,self.wav(3)))
        with self.assertRaises(self.p.ProjectError) as err:
            self.p.archive_project(self.root)
        self.assertEqual(err.exception.code,"media_mismatch")
        self.assertFalse(self.manifest()["archives"])

    def test_wrong_id_is_rejected_before_import(self):
        b=self.done()
        for audio in (self.mp3(sid="a-second"),self.wav(sid="a-second")):
            with self.assertRaises(self.p.ProjectError) as err:
                self.add(b,audio)
            self.assertEqual(err.exception.code,"media_mismatch")
        self.assertEqual(self.manifest()["candidates"],[])

    def test_valid_tags_match_and_changed_notes_stale(self):
        b=self.done()
        self.select(self.add(b,self.mp3(sid="z-first")),self.add(b,self.wav(sid="z-first")))
        arc=self.p.archive_project(self.root)
        s=self.p.project_status(self.root)
        self.assertEqual(s["current_archive_id"],arc["id"])
        self.assertEqual(s["media_status"],"matched")
        self.p.record_review(self.root,self.json_file("notes.json",dict(notes="new")))
        s=self.p.project_status(self.root)
        self.assertIsNone(s["current_archive_id"])
        self.assertEqual(s["delivery_status"],"ready_to_archive")
        self.assertTrue(s["archive_outdated"])

    def test_no_id_means_pending_confirmation(self):
        b=self.done()
        self.select(self.add(b,self.wav()))
        self.p.archive_project(self.root)
        self.assertEqual(self.p.project_status(self.root)["media_status"],"needs_review")

    def test_truncated_third_frame_rejected(self):
        f=self.mp3()
        f.write_bytes(f.read_bytes()[:-12])
        with self.assertRaises(self.p.ProjectError):
            self.add(self.done(),f)
