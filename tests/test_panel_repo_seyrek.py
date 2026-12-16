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
