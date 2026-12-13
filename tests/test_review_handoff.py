"""Tests for display vs sung lyrics, local timing evidence and MV export."""
import json
from test_upgrade import ProjectFixture

DISPLAY = "[Verse]\n谁在小憩\n\n[Chorus]\n云很轻\n[Chorus]\n云很轻\n"
SUNG = DISPLAY.replace("小憩","小气")


class SongCase(ProjectFixture):
    def dual(self):
        return self.p.add_lyrics(self.root, self.text("sung.txt", SUNG),
            display_file=self.text("display.txt", DISPLAY),
            pronunciation_file=self.json_file("cue.json", {"items":[dict(line=1,ref="P099",target="qi4")]}))

    def prepared(self):
        lyric=self.dual()
        self.p.approve_lyrics(self.root,lyric["id"],self.text("ok","Two roles approved"))
        package=dict(title="Test song",style="pop",lyrics_id=lyric["id"],instrumental=False)
        b=self.p.prepare_batch(self.root,self.json_file("song.json",package),self.auth(),from_approved=True)
        self.observe(b,"uncertain")
        return self.receipt(b, variants={"A":"z-first","B":"a-second"})

    def release(self, tag=True, seconds=4):
        b=self.prepared()
        first=self.add(b, self.wav(seconds,sid="z-first" if tag else None))
        self.select(first,required_formats=["wav"])
        return self.p.archive_project(self.root)

    def listen(self, **override):
        words=[dict(text=t,start=i,end=i+.8,success=True) for i,t in enumerate(["谁在小气","云很轻","云很轻"])]
        data=dict(song_id="z-first",duration_s=4,words=words,
                  analysis=dict(bpm=90,key="Eb minor",sections=[dict(label="A",start=0,end=2)]))
        data.update(override)
        return self.p.record_listening(self.root,self.json_file("heard.json",data))

    def mv(self, archive, **extra):
        req=dict(song_id="z-first",intent="A cloud drifts quietly.",**extra)
        return self.p.mv_handoff(self.root,archive["id"],self.json_file("mv.json",req))


class DualTests(SongCase):
    def test_both_artifacts_approved_and_persisted(self):
        arc=self.release()
        dst=self.root/arc["path"]
        m=json.loads((dst/"manifest.json").read_text(encoding="utf8"))
        roles=m["versions"]["z-first"]["lyrics"]
        self.assertEqual((dst/roles["display"]).read_text(encoding="utf8"),DISPLAY)
        self.assertEqual((dst/roles["sung"]).read_text(encoding="utf8"),SUNG)
        self.assertEqual((dst/m["versions"]["z-first"]["style_path"]).read_text(encoding="utf8").strip(),"pop")
        self.assertEqual(self.p.project_status(self.root)["pronunciation"][0]["status"],"submitted_pending_listen")

    def test_repeated_stanza_must_be_expanded(self):
        with self.assertRaises(self.p.ProjectError):
            self.p.add_lyrics(self.root,self.text("s.txt",SUNG),display_file=self.text("f.txt","短句"))

    def test_display_tampering_stops_submit(self):
        row=self.dual()
        self.p.approve_lyrics(self.root,row["id"],self.text("ok","Both approved"))
        (self.root/row["display"]["path"]).write_text("new",encoding="utf8")
        with self.assertRaises(self.p.ProjectError):
            self.p.prepare_batch(self.root,self.package(lyrics_id=row["id"],lyrics=SUNG),self.auth())

    def test_switching_display_hash_cannot_reuse_approval(self):
        a=self.dual()
        self.p.approve_lyrics(self.root,a["id"],self.text("ok","Both approved"))
        b=self.dual()
        state=self.manifest()
        state["lyrics"][-2]["display"]=b["display"]
        (self.root/"project.json").write_text(json.dumps(state))
        with self.assertRaises(self.p.ProjectError):
            self.p.prepare_batch(self.root,self.package(lyrics_id=a["id"],lyrics=SUNG),self.auth())

    def test_hidden_hint_is_not_a_display_copy(self):
        batch=self.done()
        self.select(self.add(batch,self.wav(sid="z-first")))
        arc=self.p.archive_project(self.root)
        with self.assertRaises(self.p.ProjectError):
            self.mv(arc)

    def test_lyrics_cli_accepts_separate_files(self):
        result=self.cli("add-lyrics","--project",self.root,"--file",self.text("s.txt",SUNG),
                        "--display-file",self.text("f.txt",DISPLAY))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("display",json.loads(result.stdout))


class ListeningTests(SongCase):
    def test_compare_keeps_unknowns_and_inspects_requested_pauses(self):
        batch=self.prepared()
        item=self.listen(analysis={"bpm":90,"key":"Eb minor","terms":["piano"],"time_signature":"4/4"})
        self.assertTrue((self.root/item["checklist_path"]).is_file())
        goal=self.json_file("targets.json",dict(bpm=95,tolerance=1,key="Eb minor",time_signature="4/4",
                 instruments=["piano","flute"],pause_before=[dict(line=2,min_s=.5)]))
        report=self.p.compare_takes(self.root,batch["id"],goal)
        a,b=report["takes"]
        self.assertEqual((a["label"],b["label"]),("A","B"))
        self.assertEqual(a["checks"]["bpm"],"different")
        self.assertEqual(a["checks"]["key"],"match")
        self.assertEqual(a["checks"]["instruments"],{"piano":"tagged","flute":"not_tagged"})
        self.assertEqual(a["checks"]["pauses"][0]["status"],"short")
        self.assertEqual(b["status"],"not_checked")
        self.assertNotIn("winner",report)

    def test_missing_metadata_and_estimated_gaps_not_trusted(self):
        batch=self.prepared()
        self.listen(analysis={}, words=[dict(text="谁在小气",start=0,end=.2,success=False),
                                      dict(text="云很轻",start=2,end=2.2,success=True)])
        goal=self.json_file("targets.json",dict(bpm=90,instruments=["piano"],pause_before=[dict(line=2,min_s=.5)]))
        a=self.p.compare_takes(self.root,batch["id"],goal)["takes"][0]
        self.assertEqual(a["checks"]["bpm"],"unknown")
        self.assertEqual(a["checks"]["instruments"]["piano"],"unknown")
        self.assertEqual(a["checks"]["pauses"][0]["status"],"unknown")

    def test_malformed_project_evidence_returns_controlled_error(self):
        self.prepared()
        with self.assertRaises(self.p.ProjectError):
            self.listen(audition=[dict(line=77,result="correct",evidence="x")])
        with self.assertRaises(self.p.ProjectError):
            self.listen(analysis={"bpm":float("nan")})
        with self.assertRaises(self.p.ProjectError):
            self.listen(analysis={"terms":["signed https://bad.invalid/test?key=private"]})

    def test_repeated_chorus_and_display_subtitle(self):
        arc=self.release()
        heard=self.listen(returned_lyrics=SUNG, timing_confirmation="Manually checked each line",
            audition=[dict(line=1,result="correct",evidence="Confirmed by user at start")])
        report=json.loads((self.root/heard["path"]).read_text(encoding="utf8"))
        self.assertEqual([r["start"] for r in report["lines"]],[0,1,2])
        self.assertEqual(report["lines"][0]["sung"],"谁在小气")
        self.assertEqual(report["lines"][0]["display"],"谁在小憩")
        self.assertEqual(self.p.project_status(self.root)["pronunciation"][0]["status"],"correct")
        bundle=self.mv(arc)
        path=self.root/bundle["path"]
        srt=(path/"subtitles.srt").read_text(encoding="utf8")
        self.assertIn("小憩",srt)
        self.assertNotIn("小气",srt)
        self.assertEqual(srt.count("云很轻"),2)
        self.assertTrue((path/"master.wav").exists())
        self.assertTrue((path/"listening.json").exists())

    def test_missing_or_estimated_words_are_not_verified(self):
        arc=self.release()
        heard=self.listen(returned_lyrics=SUNG,words=[dict(text="谁在小气",start=.1,end=.7,success=False)])
        report=json.loads((self.root/heard["path"]).read_text(encoding="utf8"))
        self.assertIn("estimated",report["lines"][0]["flags"])
        self.assertIn("unaligned",report["lines"][1]["flags"])
        self.assertEqual(self.p.project_status(self.root)["pronunciation"][0]["status"],"text_confirmed_pending_listen")
        bundle=self.mv(arc)
        self.assertFalse((self.root/bundle["path"]/"subtitles.srt").exists())
        self.assertEqual(bundle["timing"],"needs_review")

    def test_malformed_or_overlapping_times_cannot_approve(self):
        self.prepared()
        for stamp in (-1,True,5):
            with self.assertRaises(self.p.ProjectError):
                self.listen(words=[dict(text="谁",start=stamp,end=2,success=True)])
        with self.assertRaises(self.p.ProjectError):
            self.listen(words=[],timing_confirmation="invalid")
        with self.assertRaises(self.p.ProjectError):
            self.listen(song_id="other")

    def test_rehearsal_cannot_masquerade_as_master(self):
        arc=self.release(tag=False)
        with self.assertRaises(self.p.ProjectError):
            self.mv(arc)

    def test_timing_for_a_different_duration_never_exported(self):
        arc=self.release(seconds=2)
        self.listen(timing_confirmation="Confirmed")
        with self.assertRaises(self.p.ProjectError):
            self.mv(arc)

    def test_changing_notes_does_not_replace_existing_mv(self):
        arc=self.release()
        first=self.mv(arc)
        self.p.record_review(self.root,self.json_file("new.json",dict(notes="Different")))
        with self.assertRaises(self.p.ProjectError):
            self.mv(arc)
        self.assertTrue((self.root/first["path"]/"master.wav").is_file())
