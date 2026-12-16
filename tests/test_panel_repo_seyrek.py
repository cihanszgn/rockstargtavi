"""Panel's sparse repo mirror must follow SEYREK changes, not only the first clone's list."""
import subprocess

from panel import repo


def _git(cwd, *arg):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *arg], cwd=cwd, check=True,
                   capture_output=True)


def test_existing_mirror_picks_up_paths_added_to_sparse_list(tmp_path, monkeypatch):
    kaynak = tmp_path / "kaynak"
    (kaynak / "data").mkdir(parents=True)
    (kaynak / "video/senaryo").mkdir(parents=True)
    (kaynak / "data/a.json").write_text("{}", encoding="utf-8")
    (kaynak / "video/senaryo/s.json").write_text("{}", encoding="utf-8")
    _git(kaynak, "init", "-q", "-b", "main")
    _git(kaynak, "add", ".")
    _git(kaynak, "commit", "-q", "-m", "ilk")
    ayna = tmp_path / "ayna" / "repo"
    monkeypatch.setattr(repo, "SEYREK", ["/data/*.json"])
    d = repo.Depo(ayna, url=kaynak.as_uri())
    assert d.guncelle(), d.durum.hata
    assert not (ayna / "video/senaryo/s.json").exists()
    monkeypatch.setattr(repo, "SEYREK", ["/data/*.json", "/video/senaryo/*.json"])
    assert d.guncelle(), d.durum.hata
    assert (ayna / "video/senaryo/s.json").exists()
    assert (ayna / "data/a.json").exists()


def test_faz_d_kesit_dosyalari_seyrek_kopyaya_gelir(tmp_path):
    """Faz D paneli bu depo dosyalarını okur: paylaşım kuyruğu/sonucu, efekt ve stil listesi."""
    from panel import dogrula
    gerekli = [dogrula.KOMUT, dogrula.SONUC, "otomasyon/kesit-efektleri.json", "otomasyon/stiller.json"]
    kaynak = tmp_path / "kaynak"
    for yol in gerekli + ["otomasyon/benchmark-sonuc/x.json"]:
        (kaynak / yol).parent.mkdir(parents=True, exist_ok=True)
        (kaynak / yol).write_text("{}", encoding="utf-8")
    _git(kaynak, "init", "-q", "-b", "main")
    _git(kaynak, "add", ".")
    _git(kaynak, "commit", "-q", "-m", "ilk")
    ayna = tmp_path / "ayna" / "repo"
    d = repo.Depo(ayna, url=kaynak.as_uri())
    assert d.guncelle(), d.durum.hata
    assert [y for y in gerekli if not (ayna / y).exists()] == []
    assert not (ayna / "otomasyon/benchmark-sonuc/x.json").exists()
