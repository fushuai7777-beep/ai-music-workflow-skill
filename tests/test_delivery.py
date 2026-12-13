import json
import hashlib
from test_review_handoff import SongCase


class DispatchTests(SongCase):
    def test_legacy_archives_are_not_unconditionally_unsent(self):
        arc=self.release()
        manifest_path=self.root/arc["path"]/"manifest.json"
        data=json.loads(manifest_path.read_text(encoding="utf8"))
        for key in ("versions","audio_checks","media"):
            data.pop(key)
        manifest_path.write_text(json.dumps(data), encoding="utf8")
        state=self.manifest()
        state["archives"][0]["manifest_sha256"]=self.p._digest(manifest_path)
        (self.root/"project.json").write_text(json.dumps(state),encoding="utf8")
        self.assertEqual(self.status(),"legacy_unverified")
        with self.assertRaises(self.p.ProjectError):
            self.plan(arc)

    def test_all_multiple_envelopes_need_split_approval(self):
        arc=self.release()
        total=(self.root/arc["path"]/self.manifest()["candidates"][0]["path"]).stat().st_size
        self.assertEqual(self.plan(arc,max_bytes=total)["status"],"awaiting_split_approval")
        self.assertFalse((self.root/"delivery").exists())

    def test_split_plan_reopens_from_status_and_cli(self):
        arc=self.release()
        request=self.plan(arc,max_bytes=16000)
        reopened=json.loads(self.cli("status","--project",self.root).stdout)
        self.assertEqual(reopened["split_pending"],request)
        self.assertEqual(request["message_count"],6)
        self.assertEqual(request["pending"][0]["parts"],5)
        self.assertEqual(self.plan(arc,max_bytes=16000),request)
        (self.base/"plan.json").unlink()
        approval=self.text("split-ok","Only approved fixture")
        result=self.cli("prepare-delivery","--project",self.root,"--archive-id",arc["id"],
                        "--plan-file",self.root/request["request_path"],"--split-approval-file",approval)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(len(json.loads(result.stdout)["messages"]),request["message_count"])
        self.assertIsNone(self.p.project_status(self.root)["split_pending"])

    def test_changed_pending_plan_cannot_recover(self):
        arc=self.release()
        pending=self.plan(arc,max_bytes=16000)
        (self.root/pending["request_path"]).write_text('{"include":["sung"]}')
        status=self.p.project_status(self.root)
        self.assertEqual(status["dispatch_status"],"repair_files")
        self.assertIsNone(status["split_pending"])

    def test_split_approval_cannot_be_reused_for_other_contents(self):
        arc=self.release()
        pending=self.plan(arc,max_bytes=16000)
        changed=self.json_file("other.json",dict(approval="test fixture only",include=["audio"],max_bytes=16000))
        with self.assertRaises(self.p.ProjectError):
            self.p.prepare_delivery(self.root,arc["id"],changed,split_approval_file=self.text("ok","Split fixture"))
        self.assertEqual(self.p.project_status(self.root)["split_pending"],pending)
        self.assertFalse((self.root/"delivery").exists())

    def test_preview_and_approved_plan_match_without_oversize_wav(self):
        arc=self.release()
        limit=(self.root/arc["path"]/self.manifest()["candidates"][0]["path"]).stat().st_size
        options=dict(max_bytes=limit,summary="合成测试，未发送。")
        pending=self.plan(arc,**options)
        self.assertEqual(pending["pending"],[])
        self.assertEqual(pending["message_count"],2)
        actual=self.plan(arc,**options,split_approval="Local fixture split")
        self.assertEqual(len(actual["messages"]),pending["message_count"])

    def test_unknown_previous_delivery_blocks_another_message(self):
        arc=self.release()
        plan=self.plan(arc,max_bytes=16000,split_approval="Allowed")
        self.event(plan,"uncertain")
        with self.assertRaises(self.p.ProjectError):
            self.event(plan,"uncertain",message=2)

    def test_delivery_cannot_hide_a_changed_receipt(self):
        arc=self.release()
        plan=self.plan(arc)
        self.event(plan,"uncertain")
        self.event(plan,"sent",receipt_id="m1")
        state=self.manifest()
        state["deliveries"][0]["events"][1]["receipt_id"]="replacement"
        (self.root/"project.json").write_text(json.dumps(state),encoding="utf8")
        self.assertEqual(self.status(),"repair_files")

    def test_wrong_retry_does_not_change_prior_history(self):
        arc=self.release()
        plan=self.plan(arc)
        self.event(plan,"uncertain")
        before=self.manifest()
        with self.assertRaises(self.p.ProjectError):
            self.event(plan,"sent",receipt_id="bad receipt")
        self.assertEqual(before,self.manifest())

    def test_bad_dispatch_index_is_a_schema_error(self):
        self.release()
        state=self.manifest()
        state["deliveries"]=["fake"]
        (self.root/"project.json").write_text(json.dumps(state),encoding="utf8")
        with self.assertRaises(self.p.ProjectError):
            self.status()

    def plan(self, archive, **overrides):
        data=dict(approval="test fixture only",include=["audio","display","sung","style"],max_bytes=100000)
        data.update(overrides)
        return self.p.prepare_delivery(self.root,archive["id"],self.json_file("plan.json",data))

    def event(self, plan, state, message=1, **fields):
        data=dict(message=message,state=state,evidence="fixture",**fields)
        return self.p.record_delivery(self.root,plan["id"],self.json_file("event.json",data))

    def status(self):
        return self.p.project_status(self.root)["dispatch_status"]

    def test_split_approval_required_and_lossless(self):
        arc=self.release()
        wait=self.plan(arc,max_bytes=16000)
        self.assertEqual(wait["status"],"awaiting_split_approval")
        self.assertEqual(self.status(),"awaiting_split_approval")
        self.assertFalse((self.root/"delivery").exists())
        plan=self.plan(arc,max_bytes=16000,split_approval="Local fixture split")
        self.assertEqual(self.status(),"ready")
        path=self.root/plan["path"]
        attachments=[a for m in plan["messages"] for a in m["attachments"]]
        wav=[a for a in attachments if a["role"]=="wav"]
        self.assertEqual(len(wav),5)
        raw=b"".join((path/a["name"]).read_bytes() for a in wav)
        self.assertEqual(raw,self.wav(4,sid="z-first").read_bytes())
        self.assertTrue(all(sum(a["bytes"] for a in m["attachments"])<=16000 for m in plan["messages"]))
        self.assertEqual(set(a["role"] for a in attachments),{"display","sung","style","wav"})
        self.assertEqual(len({a["source_sha256"] for a in wav}),1)
        self.assertEqual(plan["id"],self.plan(arc,max_bytes=16000,split_approval="Local fixture split")["id"])
        self.assertEqual(len(list((self.root/"delivery").iterdir())),1)

    def test_sent_is_not_readback_or_user_receipt(self):
        arc=self.release()
        plan=self.plan(arc)
        self.assertEqual(len(plan["messages"]),1)
        with self.assertRaises(self.p.ProjectError):
            self.event(plan,"sent",receipt_id="m1")
        self.event(plan,"uncertain")
        self.assertEqual(self.status(),"uncertain")
        with self.assertRaises(self.p.ProjectError):
            self.plan(arc,include=["audio"])
        self.event(plan,"sent",receipt_id="m1")
        self.assertEqual(self.status(),"sent")
        with self.assertRaises(self.p.ProjectError):
            self.event(plan,"verified",receipt_id="m1",attachment_sha256=["0"*64])
        hashes=[a["sha256"] for a in plan["messages"][0]["attachments"]]
        self.event(plan,"verified",receipt_id="m1",attachment_sha256=hashes)
        self.assertEqual(self.status(),"verified")
        self.event(plan,"received")
        self.assertEqual(self.status(),"received")
        with self.assertRaises(self.p.ProjectError):
            self.event(plan,"uncertain")

    def test_cannot_pack_internal_records_or_unknown_audio(self):
        arc=self.release()
        for fields in ({"include":["review.md"]},{"include":["../project.json"]},
                       {"include":["audio","audio"]},{"max_bytes":True},
                       {"summary":"tokenized https://example.test/x?secret=yes"}):
            with self.assertRaises(self.p.ProjectError):
                self.plan(arc,**fields)

    def test_missing_identity_blocks_dispatch_until_bound_review(self):
        arc=self.release(tag=False)
        with self.assertRaises(self.p.ProjectError):
            self.plan(arc)
        cid=self.manifest()["final_selection"][0]
        self.p.record_review(self.root,self.json_file("manual.json",dict(notes="checked",identity_confirmations=[
            dict(song_id="z-first",candidate_ids=[cid],evidence="Compared with source recording locally")])))
        newer=self.p.archive_project(self.root)
        self.assertEqual(self.p.project_status(self.root)["media_status"],"confirmed")
        self.plan(newer)
        self.assertEqual(self.status(),"ready")

    def test_modified_bundle_is_not_ready(self):
        arc=self.release()
        plan=self.plan(arc)
        (self.root/plan["path"]/plan["messages"][0]["attachments"][0]["name"]).write_bytes(b"edit")
        self.assertEqual(self.status(),"repair_files")
        with self.assertRaises(self.p.ProjectError):
            self.event(plan,"uncertain")

    def test_retry_needs_explicit_resolved_attempt(self):
        arc=self.release()
        plan=self.plan(arc)
        self.event(plan,"uncertain")
        with self.assertRaises(self.p.ProjectError):
            self.event(plan,"ready")
        self.event(plan,"not_sent")
        with self.assertRaises(self.p.ProjectError):
            self.event(plan,"uncertain")
        self.event(plan,"uncertain",retry_approval="explicit synthetic approval")
        self.assertEqual(self.status(),"uncertain")

    def test_deliveries_survive_review_change_without_resending(self):
        arc=self.release()
        plan=self.plan(arc)
        self.event(plan,"uncertain")
        self.p.record_review(self.root,self.json_file("note.json",dict(notes="edited")))
        self.assertEqual(self.status(),"archive_outdated")
        new=self.p.archive_project(self.root)
        with self.assertRaises(self.p.ProjectError):
            self.plan(new)
        self.event(plan,"sent",receipt_id="m1")
        with self.assertRaises(self.p.ProjectError):
            self.plan(new)
