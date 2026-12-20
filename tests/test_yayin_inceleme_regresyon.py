"""Independent review reproductions: no network or real account."""
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import test_yayin_duzenle as t
from panel import yayinda
import sosyal_olcum as so
from test_panel_yayinda import yo, yama, ortam, giris, jeton, onizle, V1, yaz  # noqa: F401

kimlik_dosyasi = t.kimlik_dosyasi


class YT(t.SahteYT):
    def __init__(self, privacy="public", **kwargs):
        super().__init__(**kwargs)
        self.privacy = privacy

    def istek(self, method, url, **kwargs):
        code, body = super().istek(method, url, **kwargs)
        if method == "GET" and "/videos?" in url:
            for item in body["items"]:
                item["status"] = {"privacyStatus": self.privacy} if self.privacy else {}
        return code, body


@pytest.mark.parametrize("privacy", ["private", "unlisted", None])
def test_nonpublic_never_written_or_disclosed(kimlik_dosyasi, privacy):
    yt = YT(privacy, snippet={**t.ESKI, "title": "PRIVATE_MARKER"})
    state, result = t.calistir(t.komut(baslik="Approved"), yt, kimlik_dosyasi)
    assert state != "tamam" and yt.put_sayisi == 0
    assert "PRIVATE_MARKER" not in json.dumps(result)
    yt = YT(privacy)
    state, _ = t.calistir(t.komut(baslik="Approved"), yt, kimlik_dosyasi)
    assert state != "tamam" and yt.put_sayisi == 0


def test_readback_private_never_disclosed(kimlik_dosyasi):
    yt = YT()
    def change(sn):
        yt.privacy = "private"
        sn["title"] = "PRIVATE_MARKER"
    yt.yazinca = change
    state, result = t.calistir(t.komut(baslik="Approved"), yt, kimlik_dosyasi)
    assert state == "elle_bak"
    assert "PRIVATE_MARKER" not in json.dumps(result)


def test_public_conflict_does_not_persist_live_text(kimlik_dosyasi):
    yt = YT(snippet={**t.ESKI, "title": "LIVE_MARKER"})
    state, result = t.calistir(t.komut(baslik="Approved"), yt, kimlik_dosyasi)
    assert state == "atlandi"
    assert "LIVE_MARKER" not in json.dumps(result)


def test_fold_all_revisions_and_undo_but_not_uncertain():
    rows = [
        {"kimlik": t.VID, "durum": state, "yazildi": True,
         "zaman": t.SIMDI + timedelta(minutes=n), "sonraki": fields}
        for n, state, fields in [
            (1, "tamam", {"baslik": "New title"}),
            (2, "tamam", {"aciklama": "New description"}),
            (3, "tamam", {"etiketler": ["new tag"]}),
            (4, "tamam", {"aciklama": t.ESKI["description"]}),
            (5, "elle_bak", {"baslik": "Uncertain"})]]
    with patch.object(yayinda, "_hesap", return_value={"guncelleme": (t.SIMDI-timedelta(hours=1)).isoformat()}):
        result = yayinda._guncel_metin(SimpleNamespace(), {
            "kimlik": t.VID, "baslik": t.ESKI["title"], "aciklama": t.ESKI["description"],
            "etiketler": t.ESKI["tags"]}, list(reversed(rows)))
    assert result == {"baslik": "New title", "aciklama": t.ESKI["description"], "etiketler": ["new tag"]}


def test_tag_form_roundtrip():
    tags = ['strategy,simulation', '"quoted"', 'iki kelime', 'İnceleme']
    # The owner's text field is one tag per line; punctuation is literal.
    assert yayinda.etiketleri_coz("\r\n".join(tags)) == tags


def test_unchanged_phone_form_does_not_change_tags(yo):
    from html import unescape
    import re
    c, _, clone = yo
    path = clone / "sosyal" / "kanal-liste.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    row = data["hesaplar"]["ctrl_agame_youtube"]["ogeler"][0]
    row["etiketler"] = ['strategy,simulation', '"quoted"', 'iki kelime', 'İnceleme']
    yaz(path, data)
    page = c.get(f"/yayinda/duzenle?kimlik={V1}").text
    tags = unescape(re.search(r'<textarea[^>]*name="etiketler"[^>]*>(.*?)</textarea>', page, re.S).group(1))
    assert yayinda.etiketleri_coz(tags) == row["etiketler"]
    response, _ = onizle(c, V1, baslik=row["baslik"], aciklama=row["aciklama"], etiketler=tags)
    assert response.status_code == 303
    assert "Metin değişmedi" in c.get(response.headers["location"]).text


def test_youtube_error_cannot_disclose_body(kimlik_dosyasi):
    yt = YT()
    def error(*args, **kwargs):
        raise t.sy.PaylasimHatasi("HTTP 400 PRIVATE_MARKER", kesin=True)
    yt.istek = error
    _, result = t.calistir(t.komut(baslik="New"), yt, kimlik_dosyasi)
    assert "PRIVATE_MARKER" not in json.dumps(result)
    assert "PRIVATE_MARKER" not in so.youtube_hata(Exception("HTTP 400 PRIVATE_MARKER"))


@pytest.mark.parametrize("state", ["tamam", "elle_bak", "isleniyor"])
def test_worker_blocks_superseded_undo(kimlik_dosyasi, state):
    yt = YT()
    results = t.duzenle_ve_sonuc(yt, kimlik_dosyasi, baslik="New")
    results["a"*32]["zaman"] = t.SIMDI.isoformat()
    results["c"*32] = {"oge": t.OGE, "durum": state,
        "zaman": (t.SIMDI+timedelta(seconds=1)).isoformat(),
        "yayin": {"kimlik": t.VID, "yazildi": state == "tamam", "islem": "guncelle"}}
    state, result = t.geri_al(t.geri_al_komutu(), yt, kimlik_dosyasi, results)
    assert state == "atlandi" and yt.put_sayisi == 1
    assert "sonra" in result["ileti"] or "belirsiz" in result["ileti"]


def test_catalog_filters_nonpublic_and_missing_status(monkeypatch):
    monkeypatch.setattr(so.sy, "yt_erisim", lambda *_: "fake")
    class Ag:
        def istek(self, method, url, **kwargs):
            if "/channels?" in url:
                return 200, {"items": [{"id": "UCctrl", "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}
            if "/playlistItems?" in url:
                return 200, {"items": [{"contentDetails": {"videoId": str(n)}} for n in range(4)]}
            return 200, {"items": [{"id": str(n), "snippet": {"channelId": "UCctrl", "title": "PUBLIC" if n == 0 else "PRIVATE_MARKER"},
                "status": {"privacyStatus": p} if p else {}} for n,p in enumerate(["public", "private", "unlisted", None])]}
    rows, state, _ = so.youtube_kanal_listele(Ag(), {}, "tr", so.Gunluk([]), [], "UCctrl")
    assert state == "tamam" and [r["kimlik"] for r in rows] == ["0"]
    assert "PRIVATE_MARKER" not in json.dumps(rows)


def test_catalog_without_credentials_does_not_republish_old_text(tmp_path):
    paths = {k: tmp_path / (k + ".json") for k in (
        "kayit_yolu", "manifest_yolu", "ayar_yolu", "olcum_yolu", "ozet_yolu", "kanal_liste_yolu")}
    paths["kanal_liste_yolu"].write_text(json.dumps({"hesaplar": {"ctrl_agame_youtube": {
        "platform": "youtube", "ogeler": [{"baslik": "PRIVATE_MARKER", "gorunurluk": "private"}]}}}), encoding="utf-8")
    so.calistir(**paths, tum={}, ag=None, simdi=t.SIMDI)
    assert "PRIVATE_MARKER" not in paths["kanal_liste_yolu"].read_text(encoding="utf-8")


def test_job_exception_is_uncertain_without_body_in_file_or_log(tmp_path):
    import panel_komut as pc
    (tmp_path / pc.KOMUT_AD).write_text(json.dumps({"komutlar": [t.komut(baslik="New")]}), encoding="utf-8")
    logs = []
    def fail(_):
        raise RuntimeError("PRIVATE_MARKER")
    pc.komutlari_isle(tmp_path, t.SIMDI, fail, dry_run=False, cikti=logs.append)
    result = pc.sonuclari_oku(tmp_path)
    assert result["a"*32]["durum"] == "elle_bak"
    assert "PRIVATE_MARKER" not in json.dumps(result) + str(logs)


def test_e0_youtube_error_body_not_logged(tmp_path):
    import anahtar_kontrol as ak
    logs = []
    def fail(*args):
        return {"_hata": "HTTP 400 PRIVATE_MARKER"}
    ak.calistir({"YT_TR_CLIENT_ID": "fake", "YT_TR_CLIENT_SECRET": "fake", "YT_TR_REFRESH_TOKEN": "fake"},
                fail, tmp_path / "missing.json", logs.append)
    assert "PRIVATE_MARKER" not in str(logs)


def test_catalog_drops_even_previous_public_when_unverified(tmp_path, monkeypatch):
    paths = {k: tmp_path / (k + ".json") for k in (
        "kayit_yolu", "manifest_yolu", "ayar_yolu", "olcum_yolu", "ozet_yolu", "kanal_liste_yolu")}
    accounts = ["ctrl_agame_youtube", "komixi_youtube"]
    path = paths["kanal_liste_yolu"]
    old = {"kimlik": "old", "gorunurluk": "public", "baslik": "Old"}
    yaz(path, {"hesaplar": {a: {"platform": "youtube", "ogeler": [
        old, {"kimlik": "hidden", "gorunurluk": "private"}]} for a in accounts}})
    so.calistir(**paths, tum={}, ag=None, simdi=t.SIMDI)
    for h in json.loads(path.read_text(encoding="utf-8"))["hesaplar"].values():
        assert h["ogeler"] == [] and h["toplam"] == 0
        assert "doğrulanamadı" in h["hata"]

    yaz(tmp_path / "marka-kimlik.json", {"hesaplar": {"tr": {"youtube_kanal_kimligi": "UCctrl"}}})
    class Ag:
        def istek(self, method, url, **kwargs):
            if "/channels?" in url:
                return 200, {"items": [{"id": "UCctrl", "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}
            if "/playlistItems?" in url:
                if "pageToken" in url:
                    raise so.sy.PaylasimHatasi("offline")
                return 200, {"items": [{"contentDetails": {"videoId": "old"}}], "nextPageToken": "2"}
            return 200, {"items": [{"id": "old", "status": {"privacyStatus": "private"},
                                    "snippet": {"channelId": "UCctrl", "title": "SECRET"}}]}
    monkeypatch.setattr(so.sy, "yt_erisim", lambda *_: "fake")
    so.calistir(**paths, tum={"YT_TR_"+k: "fake" for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")},
                ag=Ag(), simdi=t.SIMDI)
    assert json.loads(path.read_text(encoding="utf-8"))["hesaplar"][accounts[0]]["ogeler"] == []
    assert all("SECRET" not in f.read_text(encoding="utf-8") for f in tmp_path.glob("*.json"))


def test_stats_public_only(monkeypatch):
    monkeypatch.setattr(so.sy, "yt_erisim", lambda *_: "fake")
    class Ag:
        def istek(self, method, url, **kwargs):
            if "/channels?" in url:
                return 200, {"items": [{"id": "UCctrl"}]}
            return 200, {"items": [{"id": str(n), "snippet": {"channelId": "UCctrl"}, "status": {"privacyStatus": p}}
                                   for n, p in enumerate(["public", "private", "unlisted", None])]}
    _, stats = so.youtube_olc(Ag(), {}, "tr", [{"kimlik": str(n)} for n in range(4)], so.Gunluk([]), [], "now", "UCctrl")
    assert list(stats) == ["0"]


def test_execution_order_survives_same_second_and_reversed_input(tmp_path, kimlik_dosyasi):
    import panel_komut as pc
    yt = YT()
    commands = [t.komut(kid="f"*32, baslik="First"),
                t.komut(kid="a"*32, onceki={"baslik": "First"}, baslik="Second")]
    yaz(tmp_path / pc.KOMUT_AD, {"komutlar": commands})
    pc.komutlari_isle(tmp_path, t.SIMDI, lambda k: t.calistir(k, yt, kimlik_dosyasi), dry_run=False)
    results = pc.sonuclari_oku(tmp_path)
    assert [results[k["id"]].get("sira") for k in commands] == [1, 2]
    ledger = {f"{t.OGE}|tr|youtube|short": {"kimlik": t.VID, "platform": "youtube", "durum": "tamam"}}
    for order in (results, dict(reversed(results.items()))):
        with patch.object(yayinda.yazma, "_belge", return_value=ledger), \
             patch.object(yayinda.yazma, "komut_sonuclari", return_value=order), \
             patch.object(yayinda, "_hesap", return_value={"ogeler": [{"kimlik": t.VID}]}):
            rows = yayinda.islemler(None)
            assert [r["id"] for r in rows if r["geri_alinabilir"]] == ["a"*32]
            for items in (rows, rows[::-1]):
                assert yayinda._guncel_metin(None, {"kimlik": t.VID}, items)["baslik"] == "Second"
    assert t.geri_al(t.geri_al_komutu("f"*32), yt, kimlik_dosyasi, results)[0] == "atlandi"
    assert t.geri_al(t.geri_al_komutu(), yt, kimlik_dosyasi, results)[0] == "tamam"


@pytest.mark.parametrize("state", ["elle_bak", "isleniyor", "legacy_tie"])
def test_uncertain_panel_and_worker_agree(kimlik_dosyasi, state):
    yt = YT()
    results = t.duzenle_ve_sonuc(yt, kimlik_dosyasi, baslik="New")
    results["a"*32]["zaman"] = t.SIMDI.isoformat()
    other = {"oge": t.OGE, "dil": "tr", "ad": "youtube", "durum": state,
             "zaman": (t.SIMDI + timedelta(seconds=1)).isoformat()}
    if state == "legacy_tie":
        other = dict(results["a"*32])
    results["c"*32] = other
    with patch.object(yayinda.yazma, "_belge", return_value={}), \
         patch.object(yayinda.yazma, "komut_sonuclari", return_value=results):
        assert not any(i["geri_alinabilir"] for i in yayinda.islemler(None))
    assert t.geri_al(t.geri_al_komutu(), yt, kimlik_dosyasi, results)[0] == "atlandi"


def test_overlay_search(yo):
    c, _, clone = yo
    path = clone / "sosyal" / "kanal-liste.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    # The original fixture repeats the old title in the unchanged, searchable description.
    data["hesaplar"]["ctrl_agame_youtube"]["ogeler"][-1]["aciklama"] = "Description"
    yaz(path, data)
    for query, count in [("Yeni başlık", 1), ("Eski başlık", 0)]:
        page = c.get("/yayinda", params={"q": query})
        assert page.status_code == 200
        assert f'class="sayi">{count}</span>' in page.text


def test_tag_lines_drop_whitespace_and_duplicates():
    assert yayinda.etiketleri_coz("A\r\n   \r\n\r\nA") == ["A"]
    assert yayinda.etiketleri_coz(' #A \n#a\n"X,Y"\n\t') == [" #A ", '"X,Y"']


@pytest.mark.parametrize("month, hour", [(7, 7), (12, 8), (3, 8), (11, 7)])
def test_quota_reservation_before_calls_and_pacific_midnight(tmp_path, month, hour):
    from datetime import datetime, timezone
    root = tmp_path / "sosyal"
    root.mkdir()
    yaz(root / "gonderilenler.json", t.defter())
    yaz(root / "marka-kimlik.json", {"hesaplar": {"tr": {"youtube_kanal_kimligi": t.KANAL}}})
    boundary = datetime(2026, month, 8 if month == 3 else 1, hour, tzinfo=timezone.utc)
    yt = YT()
    def run(n, when):
        k = t.komut(kid=f"{n:032x}", onceki={"baslik": yt.snippet["title"]}, baslik=f"Edit {n}")
        return t.yd.komut_yurut(k, kok=tmp_path, ag=yt, dry_run=False, simdi=when, sir_al=t.Sirlar())
    for n in range(58):
        yt.put_davranis = "kota" if n == 0 else None
        yt.put_sonrasi_okuma_hatasi = n == 1
        before = len(yt.cagrilar)
        if n == 1:
            yt.put_sayisi = 0
        state, data = run(n, boundary - timedelta(seconds=1))
        if n >= 56:
            assert len(yt.cagrilar) == before and state != "tamam" and "kota" in data["ileti"].lower()
        else:
            assert state == ("hata" if n == 0 else "elle_bak" if n == 1 else "tamam")
    assert run(58, boundary)[0] == "tamam"


def test_backup_merge_preserves_sequence_and_reservations():
    import defter_gonder as dg
    main = {"sonuclar": {}, "son_sira": 3, "yayin_kota": {"2026-12-16": {"a": 53}}}
    backup = {"sonuclar": {}, "son_sira": 8, "yayin_kota": {"2026-12-16": {"b": 53}}}
    assert dg.sonuc_birlestir(main, backup)
    assert main["son_sira"] == 8 and sum(main["yayin_kota"]["2026-12-16"].values()) == 106
    assert not dg.sonuc_birlestir(main, backup)


def test_writer_cli_without_repo_on_pythonpath(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    import panel_komut as pc
    yaz(tmp_path / pc.KOMUT_AD, {"komutlar": [t.komut(baslik="New")]})
    # Isolated Python ignores PYTHONUTF8/PYTHONIOENCODING; select UTF-8 explicitly.
    result = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", """
import sys
from pathlib import Path
from datetime import datetime
sys.path.insert(0, sys.argv[1])
import panel_komut as pc
pc.komutlari_isle(Path.cwd(), datetime.fromisoformat(sys.argv[2]), lambda k: ('hata','offline'), dry_run=False)
""", str(Path(pc.__file__).parent), t.SIMDI.isoformat()], cwd=tmp_path, check=True, capture_output=True)
    assert " \u2014 offline" in result.stdout.decode("utf-8")
    assert result.stderr.decode("utf-8") == ""
    assert pc.sonuclari_oku(tmp_path)["a"*32]["sira"] == 1


def test_unverified_notice(yo):
    c, _, clone = yo
    path = clone / "sosyal" / "kanal-liste.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["hesaplar"]["ctrl_agame_youtube"].update(durum="hata", hata="Görünürlük bu tur doğrulanamadı.")
    yaz(path, data)
    page = c.get("/yayinda").text
    assert "doğrulanamadı" in page and "Yeni başlık" not in page and "Elden Ring disk sürümü" not in page


def test_broken_ledger_fails_closed(tmp_path):
    import panel_komut as pc
    yaz(tmp_path / pc.KOMUT_AD, {"komutlar": [t.komut(baslik="New")]})
    path = tmp_path / pc.SONUC_AD
    path.write_text("{", encoding="utf-8")
    calls = []
    pc.komutlari_isle(tmp_path, t.SIMDI, calls.append, dry_run=False)
    assert calls == [] and path.read_text(encoding="utf-8") == "{"


def test_readback_hidden_id_not_added_to_result(kimlik_dosyasi):
    yt = YT()
    yt.yazinca = lambda _: setattr(yt, "privacy", "unlisted")
    state, data = t.calistir(t.komut(baslik="Approved"), yt, kimlik_dosyasi)
    assert state == "elle_bak" and t.VID not in json.dumps(data)


def test_batch_clock_advances_for_each_reservation(monkeypatch):
    sy = t.sy
    start = t.SIMDI.replace(hour=7, minute=59, second=59)
    clock = [start]
    monkeypatch.setattr(sy, "datetime", SimpleNamespace(now=lambda tz: clock[0]))
    monkeypatch.setattr(sy.sk, "adaylar", lambda *a: [])
    class Stop(Exception):
        pass
    def worker(k, *, simdi, dry_run):
        assert simdi == start + timedelta(seconds=1)
        raise Stop
    def queue(path, now, run, **kw):
        clock[0] += timedelta(seconds=1)
        run(t.komut(baslik="New"))
    monkeypatch.setattr(sy.panel_komut, "komutlari_isle", queue)
    monkeypatch.setattr(sy, "yayin_komutu_yurut", worker)
    with pytest.raises(Stop):
        sy.main(["--dry-run"])


def test_stats_revocation_survives_catalog_outage(tmp_path, monkeypatch):
    paths = {k: tmp_path / (k + ".json") for k in (
        "kayit_yolu", "manifest_yolu", "ayar_yolu", "olcum_yolu", "ozet_yolu", "kanal_liste_yolu")}
    yaz(paths["kayit_yolu"], t.defter(zaman=t.SIMDI.isoformat()))
    yaz(paths["kanal_liste_yolu"], {"hesaplar": {"ctrl_agame_youtube": {"ogeler": [
        {"kimlik": t.VID, "gorunurluk": "public"}]}}})
    monkeypatch.setattr(so.sy, "yt_erisim", lambda *_: "fake")
    yaz(tmp_path / "marka-kimlik.json", {"hesaplar": {"tr": {"youtube_kanal_kimligi": "UCctrl"}}})
    class Ag:
        def istek(self, method, url, **kwargs):
            if "/channels?" in url:
                return 200, {"items": [{"id": "UCctrl"}]}
            return 200, {"items": [{"id": t.VID, "status": {"privacyStatus": "unlisted"}}]}
    so.calistir(**paths, tum={"YT_TR_"+k: "fake" for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")},
                ag=Ag(), simdi=t.SIMDI)
    assert t.VID not in paths["kanal_liste_yolu"].read_text(encoding="utf-8")


def test_late_revocation_blocks_stats_artifacts(tmp_path, monkeypatch):
    paths = {k: tmp_path / (k + ".json") for k in (
        "kayit_yolu", "manifest_yolu", "ayar_yolu", "olcum_yolu", "ozet_yolu", "kanal_liste_yolu")}
    yaz(paths["kayit_yolu"], t.defter(zaman=t.SIMDI.isoformat()))
    monkeypatch.setattr(so.sy, "yt_erisim", lambda *_: "fake")
    yaz(tmp_path / "marka-kimlik.json", {"hesaplar": {"tr": {"youtube_kanal_kimligi": "UCctrl"}}})
    class Ag:
        def istek(self, method, url, **kwargs):
            if "/channels?" in url:
                return 200, {"items": [{"id": "UCctrl", "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}
            if "/playlistItems?" in url:
                return 200, {"items": [{"contentDetails": {"videoId": t.VID}}]}
            status = "private" if "contentDetails" in url else "public"
            return 200, {"items": [{"id": t.VID, "snippet": {"channelId": "UCctrl"}, "status": {"privacyStatus": status},
                                    "statistics": {"viewCount": "12"}}]}
    so.calistir(**paths, tum={"YT_TR_"+k: "fake" for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")},
                ag=Ag(), simdi=t.SIMDI)
    for key in ("olcum_yolu", "ozet_yolu", "kanal_liste_yolu"):
        assert t.VID not in paths[key].read_text(encoding="utf-8")


def test_legacy_quota_is_not_reset_on_upgrade(kimlik_dosyasi):
    import panel_komut as pc
    path = kimlik_dosyasi.parent / pc.SONUC_AD
    yaz(path, {"sonuclar": {f"{i:032x}": {"zaman": t.SIMDI.isoformat(), "durum": "tamam",
        "yayin": {"islem": "guncelle", "birim": 53}} for i in range(56)}})
    yt = YT()
    state, _ = t.calistir(t.komut(baslik="New"), yt, kimlik_dosyasi)
    assert state == "atlandi" and not yt.cagrilar


def test_reservation_visible_before_network_and_survives_worker_crash(tmp_path, kimlik_dosyasi):
    import panel_komut as pc
    yaz(tmp_path / pc.KOMUT_AD, {"komutlar": [t.komut(baslik="New")]})
    observed = []
    class Crash:
        def istek(self, *args, **kwargs):
            data = json.loads((tmp_path / pc.SONUC_AD).read_text(encoding="utf-8"))
            observed.append((data["sonuclar"]["a"*32]["sira"], sum(data["yayin_kota"]["2026-12-16"].values())))
            raise RuntimeError("offline")
    pc.komutlari_isle(tmp_path, t.SIMDI, lambda k: t.calistir(k, Crash(), kimlik_dosyasi), dry_run=False)
    data = json.loads((tmp_path / pc.SONUC_AD).read_text(encoding="utf-8"))
    assert observed == [(1, 53)]
    assert data["sonuclar"]["a"*32]["durum"] == "elle_bak"
    assert sum(data["yayin_kota"]["2026-12-16"].values()) == 53
