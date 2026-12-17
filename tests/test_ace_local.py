"""Offline checks for the optional loopback engine. No other services are needed."""
import io
import json
from pathlib import Path
import wave
from unittest.mock import patch

from test_music_workflow_skill import SkillCase, SKILL, LYRICS
from test_music_library_flow import FlowCase


LOCAL = SKILL / "scripts" / "ace_local.py"
WS, FIRST, SECOND = "012345abcdef", "1"*32, "2"*32
ABC = "X:1\nM:4/4\nL:1/4\nQ:1/4=86\nK:Dm\nD E F G|A4|"
CTX = dict(platform="ace_local", workspace_id=WS, operation="compose",
           controls=dict(seed=123, duration=26, bpm=86, timesignature=4, keyscale="D minor"))


def audio():
    data = io.BytesIO()
    with wave.open(data, "wb") as track:
        track.setparams((2, 3, 48000, 0, "NONE", ""))
        track.writeframes(b"\0"*288000)
    return data.getvalue()


class Engine:
    def __init__(self):
        self.calls = []
        self.workspaces = [dict(name="Test song", id=WS)]
        self.songs = {}
        self.ready = "ready"
        self.busy = False
        self.drop = False
        self.metadata = {}
        self.raw = audio()

    def __call__(self, path, data=None, *, destination=None):
        self.calls.append((path, data))
        if path == "identity":
            return dict(service="acemusic", version="0.1.2")
        if path == "info":
            return dict(readiness=self.ready, busy=self.busy, current=None, queued=[], running=[], audio_device="cuda")
        if path == "library":
            if data is not None:
                assert data == dict(action="create_workspace", name="Test song")
                self.workspaces.append(dict(name=data["name"], id=WS))
            return dict(workspaces=self.workspaces)
        if path == "sessions":
            ids = [FIRST, SECOND][:data["batch"]]
            for index, sid in enumerate(ids):
                opts = {k:v for k,v in data.items() if k not in ("workspace", "batch")}
                opts.update(seed=data["seed"] + index, lyrics=data["lyrics"].strip(), caption=data["caption"].strip())
                self.songs[sid] = dict(id=sid, options=opts, song=dict(workspace=data["workspace"], title="Demo"),
                                       status="complete")
            if self.drop:
                raise TimeoutError("lost response")
            return dict(id=ids[0], batch=ids) | self.metadata
        if path.startswith("sessions?"):
            return dict(more=False, sessions=[dict(id=k, status=row["status"], **row["song"])
                             for k,row in self.songs.items()])
        _, sid, *suffix = path.split("/")
        row = self.songs[sid]
        if not suffix:
            return row
        if suffix[0].startswith("events?"):
            assert data is None
            return dict(status="complete", events=[dict(id=sid,event="abc",text=ABC,seq=1),
                       dict(id=sid,event="stage_end",stage="abc",reason="stop",seq=2)])
        assert destination is not None and data is None
        destination.write(self.raw)


class LocalTest(SkillCase):
    def setUp(self):
        super().setUp()
        self.init()
        row = self.p.add_lyrics(self.root, self.text("sung.txt", LYRICS),
                                display_file=self.text("shown.txt", LYRICS))
        self.p.approve_lyrics(self.root,row["id"],self.text("approved.txt","Approved test"))
        self.package = self.json_file("package.json",dict(title="Test song",style="Warm piano",
                                      lyrics_id=row["id"],instrumental=False))
        self.auth = self.json_file("auth.json",dict(approval="One local test",max_generation_clicks=1))

    def prepare(self, ctx=CTX, **flags):
        return self.p.prepare_batch(self.root,self.package,self.auth,from_approved=True,
                                    context_file=self.json_file("context.json",ctx),**flags)["id"]

    def engine(self):
        self.assertTrue(LOCAL.is_file(), "Missing local ACE entry point")
        self.a = self.p._sibling("ace_local")
        self.original_api = self.a.api
        self.fake = Engine()
        mocking = patch.object(self.a,"api",self.fake)
        mocking.start()
        self.addCleanup(mocking.stop)

    def test_help_is_offline(self):
        result=self.cli("--help",script=LOCAL)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("submit",result.stdout)

    def test_context_approval_and_constraints(self):
        for fields in ({"endpoint":"https://example.invalid/"},{"operation":"cover"},
                       {"platform":"ace_cloud"},{"workspace_id":"default"},{"workspace_id":"../other"},
                       {"controls":{"batch":3}},{"controls":{"duration":True}},
                       {"controls":{"seed":-1}},{"controls":{"bpm":float("inf")}},
                       {"controls":{"weirdness":0.3}},{"controls":{"duration":80,"max_duration":45}},
                       {"controls":{"keyscale":"http://test.invalid"}},{"operation":"score"}):
            with self.subTest(fields=fields), self.assertRaises(self.p.ProjectError):
                self.prepare(dict(CTX,**fields))
        batch=self.prepare()
        check=self.p.check_generation(self.root,batch)
        self.assertEqual(check["context"],CTX)
        self.assertEqual(check["scope"],"local_preflight_only")

    def test_workspace_explicit_create_unique_reuse(self):
        self.engine()
        self.fake.workspaces.clear()
        with self.assertRaises(self.p.ProjectError):
            self.a.workspace(self.root)
        self.assertFalse(any(data for _,data in self.fake.calls))
        self.assertEqual(self.a.workspace(self.root,create=True)["workspace_id"],WS)
        self.a.workspace(self.root,create=True)
        self.assertEqual(sum(data is not None for _,data in self.fake.calls),1)
        self.fake.workspaces.append(dict(name="Test song",id="f"*12))
        with self.assertRaises(self.p.ProjectError):
            self.a.workspace(self.root,create=True)
        self.assertEqual(self.a.workspace(self.root,workspace_id=WS)["workspace_id"],WS)

    def test_continue_on_verified_workspace_even_if_another_has_same_title(self):
        self.engine()
        bid=self.prepare()
        self.a.submit(self.root,bid)
        other="b"*12
        self.fake.workspaces.insert(0,dict(name="Test song",id=other))
        self.assertEqual(self.a.workspace(self.root)["workspace_id"],WS)
        with self.assertRaises(self.p.ProjectError):
            self.prepare(dict(CTX,workspace_id=other))
        self.fake.workspaces.pop()
        with self.assertRaises(self.p.ProjectError):
            self.a.workspace(self.root,create=True)
        self.assertFalse(any(data and path=="library" for path,data in self.fake.calls))

    def test_distinguish_missing_from_ambiguous_workspaces(self):
        self.engine()
        with self.assertRaises(self.p.ProjectError) as absent:
            self.a.workspace(name="No such song")
        self.assertEqual(absent.exception.code,"workspace_missing")
        self.fake.workspaces.append(dict(name="Test song",id="f"*12))
        with self.assertRaises(self.p.ProjectError) as conflict:
            self.a.workspace(name="Test song")
        self.assertEqual(conflict.exception.code,"workspace_ambiguous")
        self.assertIn(WS,str(conflict.exception))
        self.assertNotIn("Test song",str(conflict.exception))
        self.assertFalse(any(data for path,data in self.fake.calls))

    def test_local_observation_cannot_be_overridden_via_suno_import(self):
        self.engine()
        bid=self.prepare()
        self.a.submit(self.root,bid)
        row=self.manifest()["batches"][0]
        observed=self.json_file("existing.json",dict(status="submitted",song_ids=[FIRST],evidence="other"))
        with self.assertRaises(self.p.ProjectError):
            self.p.import_existing_batch(self.root,self.root/row["package_path"],self.auth,observed)
        self.assertEqual(self.manifest()["batches"][0],row)

    def test_submit_pair_with_receipt_and_no_repeat(self):
        self.engine()
        bid=self.prepare(dict(CTX,controls=dict(CTX["controls"],batch=2)))
        engine=self.fake
        def checked(path,data=None,**kwargs):
            if path=="sessions":
                self.assertEqual(self.manifest()["batches"][0]["submission_status"],"uncertain")
            return engine(path,data,**kwargs)
        with patch.object(self.a,"api",checked):
            self.a.submit(self.root,bid)
        payload=next(d for path,d in engine.calls if path=="sessions")
        self.assertEqual(payload["lyrics"],LYRICS)
        self.assertEqual(payload["caption"],"Warm piano")
        self.assertTrue(payload["abc"] and payload["music"])
        self.assertFalse(payload["streaming"])
        self.assertNotIn("authorization",payload)
        self.assertNotIn("display",payload)
        state=self.manifest()["batches"][0]
        self.assertTrue(state["workspace_verified"])
        self.assertEqual(state["submission_status"],"submitted")
        self.assertEqual(self.p.resolve_version(self.root,bid,"B")["song_id"],SECOND)
        with self.assertRaises(self.p.ProjectError):
            self.a.submit(self.root,bid)
        self.a.sync(self.root,bid)
        self.assertEqual(sum(path=="sessions" for path,d in engine.calls),1)

    def test_timeout_no_resubmit_and_explicit_verified_recovery(self):
        self.engine()
        bid=self.prepare()
        self.fake.drop=True
        with self.assertRaises((TimeoutError,self.p.ProjectError)):
            self.a.submit(self.root,bid)
        self.assertEqual(self.p.project_status(self.root)["next_action"],"reconcile_ace_local")
        for call in [lambda:self.a.submit(self.root,bid), lambda:self.prepare(),
                     lambda:self.a.sync(self.root,bid)]:
            with self.assertRaises(self.p.ProjectError):
                call()
        row=self.fake.songs[FIRST]
        row["options"]["lyrics"]="wrong song"
        with self.assertRaises(self.p.ProjectError):
            self.a.sync(self.root,bid,[FIRST])
        row["options"]["lyrics"]=LYRICS.strip()
        self.a.sync(self.root,bid,[FIRST])
        self.assertEqual(self.manifest()["batches"][0]["song_ids"],[FIRST])
        self.assertEqual(sum(path=="sessions" for path,d in self.fake.calls),1)

    def test_mismatched_workspace_or_changed_project_never_posts(self):
        self.engine()
        bid=self.prepare()
        self.fake.ready="warming"
        with self.assertRaises(self.p.ProjectError):
            self.a.submit(self.root,bid)
        self.fake.ready="ready"
        self.fake.busy=True
        with self.assertRaises(self.p.ProjectError):
            self.a.submit(self.root,bid)
        self.fake.busy=False
        self.fake.workspaces[0]["name"]="Different"
        with self.assertRaises(self.p.ProjectError):
            self.a.submit(self.root,bid)
        self.fake.workspaces[0]["name"]="Test song"
        (self.root/self.manifest()["lyrics"][0]["path"]).write_text("Changed",encoding="utf8")
        with self.assertRaises(self.p.ProjectError):
            self.a.submit(self.root,bid)
        self.assertFalse(any(d for _,d in self.fake.calls))
        self.assertEqual(self.manifest()["batches"][0]["submission_status"],"prepared")

    def test_approved_score_is_snapshotted_and_verified(self):
        self.engine()
        f=self.text("input.abc",ABC)
        bid=self.prepare(dict(CTX,operation="score"),score_file=f)
        f.write_text("changed original",encoding="utf8")
        self.a.submit(self.root,bid)
        self.assertEqual(self.fake.songs[FIRST]["options"]["score"],ABC)
        snapshot=self.root/"batches"/bid/"input.abc"
        snapshot.write_text(ABC+"G4|",encoding="utf8")
        self.assertEqual(self.p.project_status(self.root)["next_action"],"repair_files")
        with self.assertRaises(self.p.ProjectError):
            self.a.sync(self.root,bid)

    def test_score_only_never_downloads_audio(self):
        self.engine()
        bid=self.prepare(dict(CTX,operation="score_only"))
        self.a.submit(self.root,bid)
        self.assertFalse(self.fake.songs[FIRST]["options"]["music"])
        with self.assertRaises(self.p.ProjectError):
            self.a.export(self.root,bid,FIRST,["wav"])
        self.a.export(self.root,bid,FIRST,["abc"])
        self.assertFalse(self.manifest()["candidates"])
        self.assertFalse(any(p.endswith(("/wav","/mp3","/score")) for p,d in self.fake.calls))

    def test_score_header_feedback_and_conflicts(self):
        self.engine()
        c=dict(CTX["controls"], bpm=90)
        with self.assertRaisesRegex(self.p.ProjectError, "bpm"):
            self.prepare(dict(CTX, operation="score", controls=c), score_file=self.text("wrong.abc",ABC))
        self.assertFalse(self.fake.calls)
        bid=self.prepare(dict(CTX, operation="score_only", controls=c))
        self.a.submit(self.root,bid)
        out=self.a.export(self.root,bid,FIRST,["abc"])["files"]["abc"]
        report=self.a.show(WS,FIRST,score=True)["score_check"]
        self.assertEqual(report,out["score_check"])
        self.assertEqual(report["header"],dict(keyscale="D minor",timesignature=4,bpm=86))
        self.assertEqual(report["mismatches"],["bpm"])
        self.assertEqual(report["missing"],[])
        self.assertEqual((self.root/out["path"]).read_text(encoding="utf8"),ABC)

    def test_score_unknowns_are_not_guessed(self):
        c=dict(CTX["controls"], keyscale="Eb major", bpm=90, timesignature=6)
        report=self.p._score_check("X:1\nM:6/8\nQ:3/8=60\nK:Eb\nE|",c)
        self.assertEqual(report["header"]["bpm"],90)
        self.assertFalse(report["mismatches"] or report["missing"])
        unknown=self.p._score_check("X:1\nK:Ddor\n% Q:1/4=80\nE|",c)
        self.assertEqual(set(unknown["missing"]),{"bpm","timesignature","keyscale"})
        self.assertFalse(unknown["mismatches"])

    def test_late_score_export_marks_only_the_selected_archive_outdated(self):
        self.engine()
        bid=self.prepare(dict(CTX, controls=dict(CTX["controls"],batch=2)))
        self.a.submit(self.root,bid)
        wav=self.a.export(self.root,bid,FIRST,["wav"])["files"]["wav"]
        decision=self.json_file("take.json",dict(notes="Fixture",selected_ids=[wav["id"]],
                                                 required_formats=["wav"]))
        self.p.record_review(self.root,decision)
        current=self.p.archive_project(self.root)["id"]
        self.a.export(self.root,bid,SECOND,["abc"])
        self.assertEqual(self.p.project_status(self.root)["current_archive_id"],current)
        self.a.export(self.root,bid,FIRST,["abc"])
        self.assertTrue(self.p.project_status(self.root)["archive_outdated"])
        new=self.p.archive_project(self.root)["id"]
        self.assertEqual(self.p.project_status(self.root)["current_archive_id"],new)

    def test_source_checks_archive_and_score_integrity(self):
        self.engine()
        bid=self.prepare(dict(CTX,operation="score"),score_file=self.text("in.abc",ABC))
        self.a.submit(self.root,bid)
        wav=self.base/"sample.wav"
        wav.write_bytes(audio())
        for address in ["https://suno.com/song/"+FIRST, "ace-local://sessions/"+SECOND,
                        "http://127.0.0.1:23765/api/sessions/"+FIRST]:
            with self.assertRaises(self.p.ProjectError):
                self.p.add_candidate(self.root,bid,FIRST,wav,address)
        self.fake.songs[FIRST]["status"]="running"
        with self.assertRaises(self.p.ProjectError):
            self.a.export(self.root,bid,FIRST,["abc","wav"])
        self.fake.songs[FIRST]["status"]="complete"
        out=self.a.export(self.root,bid,FIRST,["abc","wav"])["files"]
        self.assertEqual(out["wav"]["source_page"],"ace-local://sessions/"+FIRST)
        self.assertEqual(self.a.export(self.root,bid,FIRST,["wav"])["files"]["wav"]["id"],out["wav"]["id"])
        self.assertFalse(self.manifest()["final_selection"])
        decision=self.json_file("take.json",dict(notes="Fixture",selected_ids=[out["wav"]["id"]],
                                                required_formats=["wav"]))
        self.p.record_review(self.root,decision)
        dest=self.root/self.p.archive_project(self.root)["path"]
        entry=json.loads((dest/"manifest.json").read_text(encoding="utf8"))["versions"][FIRST]
        for role in ("score_input","score_output"):
            self.assertEqual((dest/entry[role]).read_text(encoding="utf8"),ABC)
        self.assertEqual(self.p.project_status(self.root)["media_status"],"needs_review")
        (self.root/out["abc"]["path"]).write_text("edited",encoding="utf8")
        self.assertEqual(self.p.project_status(self.root)["next_action"],"repair_files")
        with self.assertRaises(self.p.ProjectError):
            self.p.archive_project(self.root)

    def test_existing_suno_batch_cannot_run_as_local(self):
        self.engine()
        row=self.p.prepare_batch(self.root,self.package,self.auth,from_approved=True,
                    context_file=self.json_file("suno.json",dict(platform="suno",operation="custom",workspace_id=WS)))
        with self.assertRaises(self.p.ProjectError):
            self.a.submit(self.root,row["id"])
        self.assertFalse(self.fake.calls)
        self.assertEqual(self.manifest()["batches"][0]["submission_status"],"prepared")

    def test_stale_ids_and_malformed_session_paths_are_rejected(self):
        self.engine()
        bid=self.prepare()
        self.a.submit(self.root,bid)
        self.fake.songs[FIRST]["song"]["workspace"]="other"
        with self.assertRaises(self.p.ProjectError):
            self.a.export(self.root,bid,FIRST,["mp3"])
        for sid in ("../test","a?key=value","",SECOND,"http://example.invalid"):
            with self.assertRaises(self.p.ProjectError):
                self.a.export(self.root,bid,sid,["mp3"])
        self.assertFalse(any(path.endswith("/mp3") for path,d in self.fake.calls))

    def test_delayed_readback_recovers_exact_receipt(self):
        self.engine()
        bid=self.prepare()
        with patch.object(self.a,"_session",side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.a.submit(self.root,bid)
        self.assertEqual(self.manifest()["batches"][0]["ace_receipt"],[FIRST])
        with self.assertRaises(self.p.ProjectError):
            self.a.sync(self.root,bid,[SECOND])
        with self.assertRaises(self.p.ProjectError):
            self.p.record_submission(self.root,bid,self.json_file("deny.json",
                dict(status="not_submitted",song_ids=[],evidence="no")))
        self.a.sync(self.root,bid)
        self.assertEqual(self.manifest()["batches"][0]["submission_status"],"submitted")
        self.assertEqual(sum(path=="sessions" for path,d in self.fake.calls),1)

    def test_transport_fixed_address_no_redirect_and_no_proxy(self):
        self.engine()
        real=self.p._sibling("ace_local")
        with patch.object(real.http.client,"HTTPConnection") as connect:
            conn=connect.return_value
            conn.getresponse.return_value.status=307
            with self.assertRaises(self.p.ProjectError):
                self.original_api("info")
            self.assertEqual(connect.call_args.args,("127.0.0.1",23765))
            self.assertEqual(conn.request.call_count,1)
            self.assertEqual(conn.request.call_args.args[:2],("GET","/api/info"))
            conn.close.assert_called_once()


    def test_only_authorized_show_returns_text_and_score_copy_is_safe(self):
        self.engine()
        bid=self.prepare()
        self.a.submit(self.root,bid)
        self.fake.songs[FIRST]["song"]["title"]="Private first line"
        for result in (self.a.show(WS,FIRST), self.a.songs(WS)["sessions"][0]):
            self.assertFalse(set(result) & {"caption","lyrics","score","title"})
        self.assertEqual(self.a.songs(WS,titles=True)["sessions"][0]["title"],"Private first line")
        summary=self.a.show(WS,FIRST,save_score_in=self.root)
        self.assertFalse(set(summary) & {"score","caption","lyrics","title"})
        ref=summary["score_file"]
        src=self.root/ref["path"]
        self.assertEqual(src.read_text(encoding="utf8"),ABC)
        self.assertEqual(ref["sha256"],self.p._digest(src))
        self.assertEqual(self.a.show(WS,FIRST,save_score_in=self.root),summary)
        src.write_text("preserve",encoding="utf8")
        with self.assertRaises(self.p.ProjectError):
            self.a.show(WS,FIRST,save_score_in=self.root)
        self.assertEqual(src.read_text(encoding="utf8"),"preserve")

    def test_prepared_and_only_score_do_not_look_like_audio(self):
        self.engine()
        from test_review_handoff import DISPLAY, SUNG
        row=self.p.add_lyrics(self.root,self.text("sing.txt",SUNG),
                   display_file=self.text("formal.txt",DISPLAY),
                   pronunciation_file=self.json_file("cue.json", {"items":[dict(line=1,ref="P099",target="qi4")]}))
        self.p.approve_lyrics(self.root,row["id"],self.text("ok2","test"))
        self.package=self.json_file("pack2.json",dict(title="Test song",style="Test",
                                    lyrics_id=row["id"],instrumental=False))
        bid=self.prepare(dict(CTX,operation="score_only"))
        self.assertEqual(self.p.project_status(self.root)["next_action"],"review_ace_local_batch")
        self.a.submit(self.root,bid)
        status=self.p.project_status(self.root)
        self.assertEqual(status["pronunciation"][0]["status"],"score_only_no_audio")
        wav=self.base/"mock.wav"
        wav.write_bytes(audio())
        with self.assertRaises(self.p.ProjectError):
            self.p.add_candidate(self.root,bid,FIRST,wav,"ace-local://sessions/"+FIRST)
        with self.assertRaises(self.p.ProjectError):
            self.p.record_listening(self.root,self.json_file("listen.json",dict(song_id=FIRST,duration_s=2)))
        with self.assertRaises(self.p.ProjectError):
            self.p.compare_takes(self.root,bid,self.json_file("compare.json",{}))

    def test_no_freeform_timeout_override(self):
        self.engine()
        bid=self.prepare()
        self.fake.drop=True
        with self.assertRaises(TimeoutError):
            self.a.submit(self.root,bid)
        note=self.json_file("obs.json",dict(status="not_submitted",song_ids=[],evidence="No response"))
        with self.assertRaises(self.p.ProjectError):
            self.p.record_submission(self.root,bid,note)
        evidence=self.text("proof.txt","Test fixture: operator verified no job and explicitly closed it")
        with self.assertRaises(self.p.ProjectError):
            self.a.resolve_absent(self.root,bid,evidence,confirmed=True)
        self.fake.songs.clear()
        with self.assertRaises(self.p.ProjectError):
            self.a.resolve_absent(self.root,bid,evidence,confirmed=False)
        self.fake.busy=True
        with self.assertRaises(self.p.ProjectError):
            self.a.resolve_absent(self.root,bid,evidence,confirmed=True)
        self.fake.busy=False
        self.a.resolve_absent(self.root,bid,evidence,confirmed=True)
        self.assertEqual(self.manifest()["batches"][0]["submission_status"],"not_submitted")
        self.assertEqual(sum(path=="sessions" for path,_ in self.fake.calls),1)

    def test_late_receipt_prevents_closing_the_claim(self):
        self.engine()
        bid=self.prepare()
        self.fake.drop=True
        with self.assertRaises(TimeoutError):
            self.a.submit(self.root,bid)
        def late_receipt(ws, offset):
            with self.p._edit(self.root) as state:
                state["batches"][0]["ace_receipt"]=[FIRST]
            return dict(more=False,sessions=[])
        with patch.object(self.a,"songs",late_receipt), self.assertRaises(self.p.ProjectError):
            self.a.resolve_absent(self.root,bid,self.text("proof.txt","Synthetic evidence"),confirmed=True)
        self.assertEqual(self.manifest()["batches"][0]["submission_status"],"uncertain")
        self.assertEqual(self.a.sync(self.root,bid)["variants"],{"A":FIRST})
        self.assertEqual(sum(path=="sessions" for path,_ in self.fake.calls),1)

    def test_pending_song_on_later_page_is_not_missed(self):
        self.engine()
        bid=self.prepare()
        self.fake.drop=True
        with self.assertRaises(TimeoutError):
            self.a.submit(self.root,bid)
        pages=[dict(more=True,sessions=[dict(id=SECOND,seed=333)]),
               dict(more=False,sessions=[dict(id=FIRST,seed=123)])]
        with patch.object(self.a,"songs",side_effect=pages) as listed, self.assertRaises(self.p.ProjectError):
            self.a.resolve_absent(self.root,bid,self.text("proof.txt","Synthetic evidence"),confirmed=True)
        self.assertEqual(listed.call_count,2)
        self.assertEqual(self.p.project_status(self.root)["next_action"],"reconcile_ace_local")

    def test_cancel_unstarted_local_batch_no_network(self):
        self.engine()
        bid=self.prepare()
        note=self.json_file("cancel.json",dict(status="not_submitted",song_ids=[],evidence="User cancelled"))
        self.p.record_submission(self.root,bid,note)
        with self.assertRaises(self.p.ProjectError):
            self.a.submit(self.root,bid)
        self.assertFalse(self.fake.calls)

    def test_read_existing_song_uses_only_native_events(self):
        self.engine()
        bid=self.prepare()
        self.a.submit(self.root,bid)
        self.fake.calls.clear()
        self.assertEqual(self.a.workspace(name="Test song")["workspace_id"],WS)
        self.fake.songs[FIRST]["song"]["rating"]=1
        self.assertEqual(self.a.songs(WS)["sessions"][0]["rating"],1)
        song=self.a.show(WS,FIRST,score=True,include_text=True)
        self.assertEqual(song["score"],ABC)
        self.assertEqual(song["lyrics"],LYRICS.strip())
        with self.assertRaises(self.p.ProjectError):
            self.a.show("f"*12,FIRST)
        self.fake.songs[FIRST]["options"]["abc"]=False
        with self.assertRaises(self.p.ProjectError):
            self.a.show(WS,FIRST,score=True)
        self.assertFalse(any(d for _,d in self.fake.calls))

    def test_damaged_receipt_never_changes_local_binding(self):
        self.engine()
        bid=self.prepare()
        self.a.submit(self.root,bid)
        state=self.manifest()
        state["batches"][0]["ace_receipt"]=[SECOND]
        (self.root/"project.json").write_text(json.dumps(state),encoding="utf8")
        with self.assertRaises(self.p.ProjectError):
            self.a.sync(self.root,bid)

    def test_clock_and_seed_from_receipt_not_result_order(self):
        self.engine()
        bid=self.prepare(dict(CTX,controls=dict(CTX["controls"],batch=2)))
        self.fake.metadata["batch"]=[SECOND,FIRST]
        self.a.submit(self.root,bid)
        self.assertEqual(self.p.resolve_version(self.root,bid,"A")["song_id"],FIRST)
        self.assertEqual(self.p.resolve_version(self.root,bid,"B")["song_id"],SECOND)

    def test_incomplete_native_score_does_not_invoke_transcription(self):
        self.engine()
        bid=self.prepare()
        self.a.submit(self.root,bid)
        def no_score(path,data=None,**kwargs):
            if "events?" in path:
                return dict(events=[])
            return self.fake(path,data,**kwargs)
        with patch.object(self.a,"api",no_score),self.assertRaises(self.p.ProjectError):
            self.a.export(self.root,bid,FIRST,["abc"])
        self.assertFalse(any(path.endswith("/score") for path,_ in self.fake.calls))

    def test_disallow_foreign_service(self):
        self.engine()
        bid=self.prepare()
        with patch.object(self.a,"api",return_value=dict(service="different")) as fake:
            with self.assertRaises(self.p.ProjectError):
                self.a.submit(self.root,bid)
            fake.assert_called_once_with("identity")
        self.assertEqual(self.manifest()["batches"][0]["submission_status"],"prepared")

class LocalScopeTest(FlowCase):
    def test_private_local_reference_keeps_cloud_blocked(self):
        item=self.draft(permissions=dict(assistant_read=True,reuse=True,external_generation=False))
        self.approve(item)
        root=self.song("Song")
        self.p.attach_references(root,self.root,self.selection(item))
        with self.assertRaises(self.p.ProjectError):
            self.p.prepare_batch(root,self.package(),self.auth(),library_root=self.root)
        b=self.p.prepare_batch(root,self.package(),self.auth(),library_root=self.root,
                               context_file=self.json_file("context.json",CTX))
        self.assertEqual(self.p.project_status(root,library_root=self.root)["reference_status"],"valid")
        a=self.p._sibling("ace_local")
        engine=Engine()
        engine.workspaces[0]["name"]="Song"
        with patch.object(a,"api",engine):
            with self.assertRaises(self.p.ProjectError):
                a.submit(root,b["id"])
            a.submit(root,b["id"],self.root)
        payload=next(d for path,d in engine.calls if path=="sessions")
        self.assertNotIn("PRIVATE-SUMMARY",json.dumps(payload))
        self.assertEqual(payload["lyrics"],"")
        self.assertEqual(self.p.project_status(root,library_root=self.root)["reference_status"],"valid")
        with self.assertRaises(self.p.ProjectError):
            self.p.prepare_batch(root,self.package(),self.auth(),library_root=self.root)
