
"""Deterministic Epic TR fixtures; no remote calls, no production writes."""
import datetime as dt
import json
import pathlib
import tempfile
import unittest
from unittest.mock import patch
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import indirim_cek as fetch

UTC = dt.timezone.utc
NOW = dt.datetime(2026,12,27,16,9,tzinfo=UTC)
BAS = "2026-12-27T16:00:00Z"
BIT = "2026-12-28T16:00:00Z"
OLD = {"baslik":"UNBEATABLE","slug":"unbeatable-e0ea49","durum":"simdi","baslangic":"2026-12-26T16:00:00Z","bitis":BAS}
TEASER = {"baslik":"Mystery Game 12 - Holiday Sale 2026","slug":"","durum":"yakinda","baslangic":BAS,"bitis":BIT}
NEW = {"baslik":"Monument Valley 3","slug":"monument-valley-3-e8f642","durum":"simdi","baslangic":BAS,"bitis":BIT}
EDITOR = {"tur":"ucretsiz","otomasyon":{"resmi_veri":{"api_url":fetch.EPIC,"ulke":"TR","ucretsiz":True,
           "indirim_yuzdesi":100,"oyun":NEW["baslik"],"magaza_url":"https://store.epicgames.com/en-US/p/"+NEW["slug"],
           "baslangic":BAS,"bitis":BIT,"alinma_zamani":"2026-12-27T16:01:00Z"}}}

class FetchTests(unittest.TestCase):
    def test_exact_interval_and_teaser(self):
        self.assertFalse(fetch.aktif_epic(OLD,NOW))
        self.assertFalse(fetch.aktif_epic(TEASER,NOW))
        self.assertTrue(fetch.aktif_epic(NEW,NOW))
        self.assertFalse(fetch.aktif_epic(NEW,fetch.zaman_al(BIT)))
        self.assertFalse(fetch.aktif_epic({**TEASER,"slug":"mystery-game","durum":"simdi"},NOW))
        self.assertFalse(fetch.aktif_epic({**TEASER,"slug":"mystery-game-12","durum":"simdi","baslik":"Mystery Game #12"},NOW))
    def test_api_failure_empty_teaser_preserves_old(self):
        for value in ([],[TEASER]):
            with patch.object(fetch,"epic_ucretsiz",return_value=value),patch.object(fetch,"editor_epic",return_value=([],"")):
                self.assertEqual(fetch.epic_yenile({"epic":[OLD,TEASER]},NOW),(None,None,None))
        with patch.object(fetch,"epic_ucretsiz",side_effect=OSError("fixture")),patch.object(fetch,"editor_epic",return_value=([],"")):
            self.assertEqual(fetch.epic_yenile({"epic":[OLD,TEASER]},NOW),(None,None,None))
    def test_valid_api_prioritised(self):
        with patch.object(fetch,"epic_ucretsiz",return_value=[NEW]),patch.object(fetch,"editor_epic") as editor:
            self.assertEqual(fetch.epic_yenile({},NOW),([NEW],fetch.iso(NOW),"api"))
            editor.assert_not_called()
    def test_editor_region_source_time_and_slug(self):
        with tempfile.TemporaryDirectory() as temp:
            path=pathlib.Path(temp)/"icerik.json"
            def get(data,now=NOW):
                path.write_text(json.dumps(data),encoding="utf-8")
                return fetch.editor_epic(now,path)
            rows,fresh=get([EDITOR])
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]["slug"],NEW["slug"])
            self.assertEqual(fresh,"2026-12-27T16:01:00Z")
            for key,value in (("ulke","US"),("api_url","https://example.invalid"),("ucretsiz",False),
                              ("indirim_yuzdesi",99),("magaza_url","https://store.epicgames.com.evil.invalid/p/game"),
                              ("magaza_url","https://store.epicgames.com/free-games"),("oyun","Mystery Game 12"),
                              ("alinma_zamani","2026-12-27T15:59:59Z"),("alinma_zamani","2026-12-27T16:10:00Z")):
                raw=json.loads(json.dumps(EDITOR));raw["otomasyon"]["resmi_veri"][key]=value
                with self.subTest(key=key,value=value): self.assertEqual(get([raw]),([],""))
            self.assertEqual(get([EDITOR],fetch.zaman_al(BIT)),([],""))
            path.write_text(json.dumps([EDITOR]),encoding="utf-8")
            self.assertEqual(len(fetch.editor_epic(fetch.zaman_al(BIT),path,gecmis_saat=48)[0]),1)
            self.assertEqual(fetch.editor_epic(fetch.zaman_al("2026-12-31T16:00:00Z"),path,gecmis_saat=48),([],""))
    def test_editor_fallback_uses_actual_evidence_time(self):
        with patch.object(fetch,"epic_ucretsiz",side_effect=OSError("fixture")),patch.object(fetch,"editor_epic",return_value=([NEW],"2026-12-27T16:01:00Z")):
            self.assertEqual(fetch.epic_yenile({"epic":[OLD,TEASER]},NOW),([NEW],"2026-12-27T16:01:00Z","editor"))
    def test_retry_checks_editor_before_direct_api(self):
        with patch.object(fetch,"editor_epic",return_value=([NEW],"2026-12-27T16:01:00Z")),patch.object(fetch,"epic_ucretsiz") as api:
            self.assertEqual(fetch.epic_yenile({},NOW,editor_once=True),([NEW],"2026-12-27T16:01:00Z","editor"))
            api.assert_not_called()
    def test_freshness_split_and_idempotent(self):
        old={"guncel":"2026-12-27T11:00:00Z","epic":[OLD,TEASER],"epic_guncel":"2026-12-27T10:00:00Z"}
        with patch.object(fetch,"yaz") as write:
            self.assertTrue(fetch.ucretsiz_yaz(old,None,[{"storeID":"1"}],fetch.iso(NOW)))
            new=write.call_args.args[1]
            self.assertEqual(new["epic"],old["epic"])
            self.assertEqual(new["epic_guncel"],old["epic_guncel"])
            self.assertEqual(new["cheapshark_guncel"],fetch.iso(NOW))
            self.assertFalse(fetch.ucretsiz_yaz(new,None,[{"storeID":"1"}],fetch.iso(NOW)))
            self.assertTrue(fetch.ucretsiz_yaz(new,[NEW],None,fetch.iso(NOW)))
            newer=write.call_args.args[1]
            self.assertEqual(newer["cheapshark_guncel"],new["cheapshark_guncel"])
            self.assertEqual(newer["cheapshark"],new["cheapshark"])

class RenderTests(unittest.TestCase):
    def setUp(self):
        import site_derle as site
        self.site=site
        self.stores={"magazalar":[{"id":"25","ad":"Epic Games Store","ikon":""},{"id":"1","ad":"Steam","ikon":""}],
                     "guncel":"2026-12-27T11:00:00Z","firsatlar":[]}
        self.epiccs={"dealID":"old-epic","gameID":"9","title":"UNBEATABLE","storeID":"25","salePrice":0,"normalPrice":28,"savings":100}
        self.steam={**self.epiccs,"dealID":"same-title-steam","storeID":"1"}
        self.paid={**self.epiccs,"dealID":"paid-epic","storeID":"25","salePrice":2}
        self.permanent={**self.epiccs,"dealID":"unrelated-epic-free","gameID":"8","title":"Always Free"}
    def rows(self,rows,now,*,cs_fresh="",cs_rows=None,editor=()):
        payload={"epic":rows,"cheapshark":cs_rows if cs_rows is not None else [self.epiccs,self.steam,self.permanent],
                 "guncel":"2026-12-27T11:00:00Z","cheapshark_guncel":cs_fresh}
        with patch.object(self.site,"_json",side_effect=lambda ad,_: payload if ad=="ucretsiz.json" else self.stores if ad=="indirimler.json" else {}),patch.object(self.site,"editor_epic",return_value=(list(editor),"")):
            return self.site.ucretsiz_yukle(self.stores,now)
    def test_server_before_at_boundary_and_after(self):
        before=fetch.zaman_al("2026-12-27T15:59:59Z")
        at=fetch.zaman_al(BAS)
        self.assertEqual([x["durum"] for x in self.rows([OLD,TEASER],before)["epic"]],["simdi","yakinda"])
        neutral=self.rows([OLD,TEASER],at)
        self.assertEqual(neutral["epic"],[])
        self.assertEqual([x["dealID"] for x in neutral["cheapshark"]],["same-title-steam","unrelated-epic-free"])
        self.assertEqual(neutral["guncel"],"") # combined legacy timestamp is not source freshness
        verified=self.rows([NEW],NOW)
        self.assertEqual([x["slug"] for x in verified["epic"]],[NEW["slug"]])
        self.assertEqual(self.rows([NEW],fetch.zaman_al(BIT))["epic"],[])
    def test_site_overlay_never_writes_legacy_social_input(self):
        shared={"epic":[OLD,TEASER],"cheapshark":[self.epiccs,self.steam],"guncel":"2026-12-27T11:00:00Z"}
        overlay={"epic":[NEW],"epic_guncel":"2026-12-27T16:08:00Z"}
        with patch.object(fetch,"yaz") as write:
            self.assertTrue(fetch.site_epic_yaz({},[NEW],overlay["epic_guncel"]))
            self.assertEqual(write.call_args.args[0].name,"epic-site.json")
            self.assertFalse(fetch.site_epic_yaz(overlay,[NEW],overlay["epic_guncel"]))
            self.assertFalse(fetch.site_epic_yaz(overlay,None,None))
        with patch.object(self.site,"_json",side_effect=lambda ad,_: shared if ad=="ucretsiz.json" else overlay),patch.object(self.site,"editor_epic",return_value=([],"")):
            self.assertEqual(self.site.ucretsiz_yukle(self.stores,NOW)["epic"][0]["slug"],NEW["slug"])
            self.assertEqual(self.site.ucretsiz_yukle(self.stores,fetch.zaman_al(BIT))["epic"],[])

    def test_every_locale_has_neutral_official_cta_and_verified_card(self):
        site=self.site
        self.assertEqual(set(site.DILLER),{"tr","en","es","fr","de","nl","zh"})
        for d in site.DILLER:
            with self.subTest(d=d):
                no=site.epic_bos(d,False)
                self.assertIn('data-epic-bos>',no)
                self.assertIn("https://store.epicgames.com/free-games",no)
                yes=site.epic_oge(d,{**NEW,"resim":"","normal":0,"para":"TRY"})
                self.assertIn('data-durum="simdi"',yes)
                self.assertIn("https://store.epicgames.com/p/"+NEW["slug"],yes)
                self.assertIn("Epic Games Store · TR",yes)
                self.assertIn('data-epic-bos hidden>',site.epic_bos(d,True))
    def test_other_stores_and_paid_epic_preserved_before_dedup(self):
        payload={**self.stores,"firsatlar":[self.epiccs,self.steam,self.permanent,self.paid]}
        with (patch.object(self.site,"_json",side_effect=lambda ad,_: payload if ad=="indirimler.json" else {"epic":[OLD]} if ad=="ucretsiz.json" else {}),
              patch.object(self.site,"editor_epic",return_value=([],"")),patch.object(self.site,"EPIC_SIMDI",NOW)):
            out=self.site.indirim_yukle()["firsatlar"]
        self.assertEqual([x["dealID"] for x in out],["same-title-steam","unrelated-epic-free","paid-epic"])
        late=fetch.zaman_al("2026-12-30T16:00:00Z")
        # Snapshot remained stale past 48 h; exact old deal must not reappear after title window expires.
        late_stale=self.rows([],late,editor=[OLD])
        self.assertEqual([x["dealID"] for x in late_stale["cheapshark"]],["same-title-steam","unrelated-epic-free"])
        self.assertEqual(late_stale["epic_eski_deal"],["old-epic"])
        self.assertNotIn("unbeatable",late_stale["epic_adlari"])
        # A genuinely newer source with a different deal ID is not an indefinite title blacklist.
        new={**self.epiccs,"dealID":"new-epic"}
        self.assertEqual([x["dealID"] for x in self.rows([OLD],late,cs_fresh="2026-12-30T15:00:00Z",cs_rows=[new,self.permanent])["cheapshark"]],
                         ["new-epic","unrelated-epic-free"])
        # Raw daily snapshot stays identical for social consumers; site-only render strips the Epic zero row.
        with patch.object(fetch,"getir",return_value=[self.epiccs,self.steam]):
            out=fetch.firsatlar(["25","1"])
        self.assertEqual([x["dealID"] for x in out],["old-epic"])


if __name__=="__main__": unittest.main()
