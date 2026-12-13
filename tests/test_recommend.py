import json
from pathlib import Path
from unittest.mock import patch
from test_producer_library import LibraryCase


class RecommendationTests(LibraryCase):
    def add(self, **opts):
        item = self.draft(**opts)
        self.approve(item)
        return item

    def audio(self):
        item = self.lib.add_entry(self.root, self.json_file("src.json",self.card(kind="audio_reference",title="Archive")),
                                  self.text("audio.md","private"),self.text("sample.wav","test"))
        self.approve(item)
        return next(self.root.rglob("*.wav"))

    def suggest(self, **opts):
        options = dict(goals={"voice":["老生","二黄"],"style":["国风"]})
        options.update(opts)
        return self.lib.recommend_library(self.root,self.json_file("goals.json",options))

    def test_conflict_not_positive_evidence(self):
        item = self.add(title="唱腔",tags=["老生","国风"],permissions={"assistant_read":True,"reuse":True})
        self.add(title="音色",tags=["老生"],avoid_when="国风")
        self.add(title="曲式",tags=["叙事"],avoid_when="老生")
        self.add(title="不推荐",kind="avoid",tags=["老生"])
        self.add(title="背景",tags=["国风"])
        result=self.suggest()
        self.assertEqual(result["items"][0]["id"],item["id"])
        self.assertEqual(result["items"][0]["matches"],{"voice":["老生"],"style":["国风"]})
        self.assertFalse(result["items"][0]["permissions"]["external_generation"])
        self.assertEqual(len(result["items"]),2)
        self.assertEqual(len(result["cautions"]),2)
        self.assertNotIn("note",result["items"][0])
        self.assertEqual(len(self.suggest(required=["voice"],exclude=["国风"])["items"]),0)

    def test_scope_and_revocation_and_no_match(self):
        item=self.add(tags=["老生"])
        self.add(tags=["老生"],permissions={"assistant_read":True})
        self.add(tags=["老生"],permissions={"reuse":True})
        self.draft(tags=["老生"])
        self.assertEqual(len(self.suggest()["items"]),1)
        self.lib.revoke_entry(self.root,item["id"],self.text("revoked","withdraw"))
        self.assertFalse(self.suggest()["items"])
        for fields in (dict(goals={}),dict(goals={"invalid":["abc"]}),dict(limit=True),dict(exclude=[""])):
            with self.assertRaises(self.lib.LibraryError):
                self.suggest(**fields)

    def test_prompt_only_does_not_hash_unrelated_audio(self):
        wave=self.audio()
        self.add(tags=["老生"])
        wave.write_bytes(b"edited")
        with patch.object(self.lib.io,"digest",wraps=self.lib.io.digest) as dig:
            self.assertEqual(self.query(kinds=["prompt"])["total"],1)
            self.assertEqual(len(self.suggest()["items"]),1)
            self.assertNotIn(wave,[Path(call.args[0]) for call in dig.call_args_list])
        with self.assertRaises(self.lib.LibraryError):
            self.lib.library_status(self.root)

    def test_damaged_result_warns_without_discarding_good_result(self):
        wave=self.audio()
        self.add()
        wave.write_bytes(b"changed")
        result=self.query()
        self.assertEqual(result["total"],1)
        self.assertEqual(len(result["warnings"]),1)
        self.assertNotIn("sample.wav", str(result["warnings"]))

    def test_selection_requires_checked_attachment_even_if_metadata_matches(self):
        wave=self.audio()
        row=self.state()["entries"][0]
        wave.write_bytes(b"nope")
        item=dict(entry_id=row["id"],revision=1,sha256=row["revisions"][0]["sha256"],summary="fixture",usage="test")
        selected=dict(items=[item],library_id=self.state()["library_id"],approval="selected")
        with self.assertRaises(self.lib.LibraryError):
            with self.lib.validated_selection(self.root,selected,"local"):
                self.fail("must not use changed audio")

    def test_index_corruption_still_stops_search(self):
        self.add(tags=["老生"])
        state=self.state()
        state["entries"][0]["events"]=[]
        (self.root/"library.json").write_text(json.dumps(state))
        with self.assertRaises(self.lib.LibraryError):
            self.suggest()
