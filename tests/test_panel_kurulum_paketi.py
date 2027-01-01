import re
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _tracked(*paths):
    result = subprocess.run(['git', 'ls-files', '-z', '--', *paths], cwd=ROOT, capture_output=True, check=True)
    return [name for name in result.stdout.decode('utf-8').split('\0') if name]


def test_writer_manifest_validates_update_and_undo_in_isolated_package(tmp_path):
    script = (ROOT / 'panel/sunucu/yazici_kur.sh').read_text(encoding='utf-8')
    names = re.search(r'for f in (.*?); do\s*\n\s*install .*?\$KAYNAK/\$f', script).group(1).split()
    package = tmp_path / 'panel'
    package.mkdir()
    for name in names:
        shutil.copyfile(ROOT / 'panel' / name, package / name)
    code = '''import sys
sys.path.insert(0, sys.argv[1])
from panel import dogrula
from panel import paylasim_kurallari as pk
base = dict(id='a'*32, oge='sample-item', dil='tr', ad='youtube', bicim='short', kimlik='AbCdEfGhIjK', olusturma='2026-01-01T00:00:00Z', son='2026-01-01T01:00:00Z', kim='sahip')
fields = {'baslik': 'Yeni başlık'}
update = dict(base, tur='yayin_guncelle', alanlar=fields, onceki_ozet='b'*64, metin_ozeti=pk.yt_alan_ozeti(fields))
undo = dict(base, tur='yayin_geri_al', hedef='c'*32)
assert dogrula.komut_hatasi(update) == [], dogrula.komut_hatasi(update)
assert dogrula.komut_hatasi(undo) == [], dogrula.komut_hatasi(undo)
'''
    result = subprocess.run([sys.executable, '-I', '-X', 'utf8', '-c', code, str(tmp_path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def _git(path, *args):
    result = subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', *args], cwd=path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_fresh_and_upgraded_sparse_mirrors_run_offline_simulation(tmp_path, monkeypatch):
    from panel import repo
    source = tmp_path / 'source'
    (source / 'tools').mkdir(parents=True)
    (source / 'panel').mkdir()
    (source / 'data').mkdir()
    (source / 'sosyal').mkdir()
    (source / 'sosyal/ayarlar.json').write_text('{"hesaplar": {}}', encoding='utf-8')
    (source / 'data/icerik.json').write_text('[]', encoding='utf-8')
    fields = 'hreflang html_lang haber_klasor feed ay sosyal paylasim gta_sayfalar gta_hedef gta_ust ay_kisa ad cogul ui oyun_klasor rehber_klasor etiket_klasor mobil'.split()
    language = {key: {} for key in fields}
    language.update(sayfa={'haber': 'news'}, eski=['a', 'b', 'c', 'd'], klasor='')
    (source / 'data/diller.json').write_text(json.dumps({'tr': language}), encoding='utf-8')
    for name in _tracked('tools'):
        if name.endswith('.py'):
            file = ROOT / name
            shutil.copyfile(file, source / 'tools' / file.name)
    for name in ('__init__.py', 'icerik_kurallari.py', 'paylasim_kurallari.py'):
        shutil.copyfile(ROOT / 'panel' / name, source / 'panel' / name)
    _git(source, 'init', '-q', '-b', 'main')
    _git(source, 'add', '.')
    _git(source, 'commit', '-q', '-m', 'synthetic source')
    mirror = tmp_path / 'fresh'
    d = repo.Depo(mirror, url=source.as_uri())
    assert d.guncelle(), d.durum.hata
    old_patterns = [p for p in repo.SEYREK if not p.startswith('/panel/')]
    upgraded = tmp_path / 'upgraded'
    with monkeypatch.context() as m:
        m.setattr(repo, 'SEYREK', old_patterns)
        old = repo.Depo(upgraded, url=source.as_uri())
        assert old.guncelle(), old.durum.hata
    assert old.guncelle(), old.durum.hata
    wrapper = "import socket,runpy,sys; socket.socket.connect=lambda *a,**k: (_ for _ in ()).throw(RuntimeError('network disabled')); sys.argv=[sys.argv[1], '--kuru', '--saat-benzet', '24']; runpy.run_path(sys.argv[0],run_name='__main__')"
    for checkout in (mirror, upgraded):
        env = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'TEMP', 'TMP') if k in os.environ}
        result = subprocess.run([sys.executable, '-I', '-X', 'utf8', '-c', wrapper, str(checkout / 'tools/sosyal_yayinla.py')], cwd=checkout, env=env, capture_output=True, text=True, encoding='utf-8', timeout=120)
        assert result.returncode in (0, 1) and 'ÖZET:' in result.stdout, result.stderr + result.stdout[-1000:]


def test_video_uret_yerel_modulleriyle_birlikte_kurulur():
    """Panel, senaryo denetimi için video_uret'i yükler: onun içe aktardığı her tools/ modülü de her kurulum yolunda olmalı."""
    import ast
    from panel.sunucu import release_kontrol as release
    gerekli, sira = [], ['video_uret']
    while sira:
        ad = sira.pop()
        if ad in gerekli:
            continue
        gerekli.append(ad)
        # yalnız yüklenirken çalışan içe aktarmalar; işlev içindekiler (sosyal_kuyruk) panelde çağrılmaz
        for d in ast.parse((ROOT / 'tools' / f'{ad}.py').read_text(encoding='utf-8')).body:
            if isinstance(d, ast.Import):
                sira += [n.name for n in d.names if (ROOT / 'tools' / f'{n.name}.py').exists()]
    assert 'video_hf' in gerekli
    yukleyici = re.search(r'for ad in \(([^)]*"video_uret")\)', (ROOT / 'panel/icerik_kurallari.py').read_text(encoding='utf-8'))[1]
    for ad in gerekli:
        yol = f'tools/{ad}.py'
        assert yol in release.ARCHIVE_PATHS and yol in release.RUNTIME, yol
        assert yol in (ROOT / 'panel/sunucu/Dockerfile').read_text(encoding='utf-8'), yol
        assert f'!{yol}' in (ROOT / 'panel/sunucu/.dockerignore').read_text(encoding='utf-8'), yol
        assert f'{ad}.py' in (ROOT / 'panel/sunucu/yazici_kur.sh').read_text(encoding='utf-8'), yol
        assert f'"{ad}"' in yukleyici, f'panel yükleyicisi {ad} yüklemiyor'


def test_documented_archive_contains_installer_inputs_without_untracked_secrets(tmp_path):
    import tarfile
    from panel.sunucu import release_kontrol as release
    project = tmp_path / 'project'
    project.mkdir()
    names = ['panel/sunucu/Dockerfile', 'panel/sunucu/docker-compose.yml', 'panel/sunucu/.dockerignore', 'panel/sunucu/yazici_kur.sh', 'tools/video_uret.py', 'tools/video_hf.py', 'tools/video_gemini.py', 'video/src/olcu/duzen.json', 'video/src/olcu/genislik.json']
    for name in names:
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('fixture', encoding='utf-8')
    for name in (*release.RUNTIME, *release.REGRESSION):
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text('fixture', encoding='utf-8')
    shutil.copyfile(ROOT / 'panel/sunucu/release_kontrol.py', project / 'panel/sunucu/release_kontrol.py')
    _git(project, 'init', '-q', '-b', 'main')
    _git(project, 'add', '.')
    _git(project, 'commit', '-q', '-m', 'synthetic archive source')
    # Changes after this commit must not leak into the checked-ref archive.
    (project / names[0]).write_text('uncommitted change', encoding='utf-8')
    (project / 'panel/.env').write_text('synthetic secret', encoding='utf-8')
    doc = (ROOT / 'panel/sunucu/KURULUM.md').read_text(encoding='utf-8')
    command = re.search(r'`([^`]*git archive [^`]*panel\.tgz[^`]*)`', doc).group(1)
    if sys.platform == 'win32':
        shell = ['powershell', '-NoProfile', '-Command', command]
    else:
        shell = ['sh', '-c', f'Surum=$("{sys.executable}" panel/sunucu/release_kontrol.py --ref HEAD) && PaketYollari=$("{sys.executable}" panel/sunucu/release_kontrol.py --archive-paths) && git archive --format=tar.gz --output=panel.tgz "$Surum" -- $PaketYollari']
    result = subprocess.run(shell, cwd=project, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    with tarfile.open(project / 'panel.tgz') as archive:
        contents = set(archive.getnames())
        archive.extractall(tmp_path / 'extracted', filter='data')
    assert set(names) <= contents
    assert 'panel/.env' not in contents
    assert not any(name.startswith('tests/') for name in contents)
    assert all((tmp_path / 'extracted' / name).read_text(encoding='utf-8') == 'fixture' for name in names)


def test_worktree_simulation_imports_sources_in_fresh_package(tmp_path):
    required = {'panel/tekrar.py', 'panel/templates/tekrar_taslak.html',
                'panel/static/tekrar.js', 'tools/klip_agac.py',
                'tests/test_panel_kurulum_paketi.py'}
    tracked = set(_tracked('panel', 'tools', 'tests/test_panel_kurulum_paketi.py'))
    assert required <= tracked, f'Missing release sources: {required - tracked}'
    source = tmp_path / 'source'
    source.mkdir()
    # Source code/assets only: never copy runtime records, settings or credentials.
    for name in tracked:
        if name.startswith('panel/') or name in required or name in ('tools/video_uret.py', 'tools/video_hf.py', 'tools/video_gemini.py'):
            target = source / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
    _git(source, 'init', '-q', '-b', 'main')
    _git(source, 'add', '.')
    _git(source, 'commit', '-q', '-m', 'synthetic release sources')
    fresh = tmp_path / 'fresh'
    _git(tmp_path, 'clone', '--quiet', '--no-local', str(source), str(fresh))
    import importlib.util
    # -I excludes user site-packages; expose installed dependencies explicitly,
    # while keeping the working repository out of the subprocess import path.
    dependencies = sorted({str(Path(importlib.util.find_spec(name).origin).parent.parent)
                           for name in ('jinja2', 'starlette')})
    code = "import socket,sys; socket.socket.connect=lambda *a,**k: (_ for _ in ()).throw(RuntimeError('network disabled')); sys.path[:0]=[sys.argv[1], *sys.argv[2:]]; import panel.app; from panel import tekrar; assert (tekrar.__file__ is not None)"
    result = subprocess.run([sys.executable, '-I', '-X', 'utf8', '-c', code, str(fresh), *dependencies], cwd=fresh, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert (fresh / 'panel/templates/tekrar_taslak.html').is_file()
    assert (fresh / 'panel/static/tekrar.js').is_file()


def test_actual_writer_sparse_manifest_reads_publication_snapshots_without_write_grants(tmp_path):
    from panel import dogrula, yazici
    script = (ROOT / 'panel/sunucu/yazici_kur.sh').read_text(encoding='utf-8')
    expression = re.search(r"python3 -c \"(from panel import dogrula; print\(.*?\))\"", script).group(1)
    result = subprocess.run([sys.executable, '-c', expression], cwd=ROOT, capture_output=True, text=True, check=True)
    patterns = result.stdout.splitlines()
    # Use the installer's literal supplemental patterns as well.
    import shlex
    patterns += shlex.split(re.search(r'DOSYALAR\+=\((.*?)\)', script).group(1))
    assert '/' + dogrula.SONUC in patterns and '/' + dogrula.DEFTER in patterns
    assert dogrula.SONUC not in dogrula.DOSYALAR
    assert dogrula.DEFTER not in dogrula.DOSYALAR
    source = tmp_path / 'source'
    source.mkdir()
    records = {dogrula.AYAR: {}, dogrula.KOMUT: {'komutlar': []},
               dogrula.SONUC: {'sonuclar': {'a'*32: {'durum': 'tamam'}}},
               dogrula.DEFTER: {'synthetic': {'durum': 'tamam', 'panel_komut': 'a'*32}}}
    for name, value in records.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')
    (source / 'excluded.txt').write_text('excluded', encoding='utf-8')
    _git(source, 'init', '-q', '-b', 'main')
    _git(source, 'add', '.')
    _git(source, 'commit', '-q', '-m', 'synthetic writer snapshots')
    fresh = tmp_path / 'writer'
    _git(tmp_path, 'clone', '--quiet', '--no-checkout', str(source), str(fresh))
    _git(fresh, 'sparse-checkout', 'set', '--no-cone', *patterns)
    _git(fresh, 'checkout', '--quiet', 'main')
    writer = yazici.Yazici(fresh, tmp_path / 'queue', gonder=False)
    for name, expected in records.items():
        assert json.loads(writer._dosya_metni(name)) == expected
    assert not (fresh / 'excluded.txt').exists()


def test_first_compose_start_requires_writer_group_and_gid():
    doc = (ROOT / 'panel/sunucu/KURULUM.md').read_text(encoding='utf-8')
    first = doc.index('docker compose up')
    assert doc.index('`hazirla`') < first
    assert doc.index('PANEL_KUYRUK_GID') < first


def test_release_preflight_rejects_current_head_without_reading_worktree():
    from panel.sunucu import release_kontrol as release
    import pytest
    # Before integration HEAD must fail, even if worktree/index contain the files.
    # After the release is committed this remains a useful completeness check.
    tree = subprocess.run(['git', 'ls-tree', '-r', '--name-only', 'HEAD'], cwd=ROOT,
                          capture_output=True, text=True, check=True).stdout.splitlines()
    missing = set((*release.RUNTIME, *release.REGRESSION)) - set(tree)
    if missing:
        with pytest.raises(ValueError, match='Release incomplete') as failure:
            release.inspect_release(ROOT, 'HEAD')
        assert all(name in str(failure.value) for name in missing)
    else:
        assert release.inspect_release(ROOT, 'HEAD')


def test_release_preflight_complete_ref_empty_placeholder_and_ref_pinning(tmp_path):
    from panel.sunucu import release_kontrol as release
    import pytest
    project = tmp_path / 'release'
    project.mkdir()
    for name in (*release.RUNTIME, *release.REGRESSION):
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('synthetic nonempty source', encoding='utf-8')
    _git(project, 'init', '-q', '-b', 'main')
    _git(project, 'add', '.')
    _git(project, 'commit', '-q', '-m', 'complete synthetic release')
    checked = release.inspect_release(project, 'HEAD')
    assert len(checked) == 40
    # A zero-byte committed placeholder is invalid even when the worktree is fixed.
    placeholder = project / release.REGRESSION[0]
    placeholder.write_bytes(b'')
    _git(project, 'add', '--', release.REGRESSION[0])
    _git(project, 'commit', '-q', '-m', 'invalid empty placeholder')
    placeholder.write_text('uncommitted repair', encoding='utf-8')
    with pytest.raises(ValueError, match='empty/nonregular'):
        release.inspect_release(project, 'HEAD')
    assert release.inspect_release(project, checked) == checked
    with pytest.raises(ValueError, match='locally'):
        release.inspect_release(project, '--all')


def test_release_manifest_covers_panel_sources_and_server_archive():
    from panel.sunucu import release_kontrol as release
    candidates = subprocess.run(['git', 'ls-files', '-co', '--exclude-standard', '-z', '--', 'panel'],
                                cwd=ROOT, capture_output=True, check=True)
    panel_sources = set(candidates.stdout.decode('utf-8').strip('\0').split('\0')) - {'panel/sunucu/KURULUM.md'}
    assert len(release.RUNTIME) == len(set(release.RUNTIME))
    assert panel_sources <= set(release.RUNTIME)
    for name in set(release.RUNTIME) - release.WORKFLOW_ONLY:
        assert any(name == base or name.startswith(base + '/') for base in release.ARCHIVE_PATHS), name
    assert not any(name == base or name.startswith(base + '/')
                   for name in release.WORKFLOW_ONLY for base in release.ARCHIVE_PATHS)


def test_release_manifest_covers_local_imports_of_the_news_pipeline():
    """Haber hattı yeni bir yerel modül kullanırsa o da listede olmalı (haber_hatti -> haber_sunucu)."""
    import ast
    from panel.sunucu import release_kontrol as release
    missing = set()
    for name in release.RUNTIME:
        if not (name.startswith('tools/haber_') and name.endswith('.py')):
            continue
        for node in ast.walk(ast.parse((ROOT / name).read_text(encoding='utf-8'))):
            modules = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ''] if isinstance(node, ast.ImportFrom) else []
            for module in modules:
                path = f"tools/{module.removeprefix('tools.').split('.')[0]}.py"
                if (ROOT / path).exists() and path not in release.RUNTIME:
                    missing.add(f'{name} -> {path}')
    assert not missing


def test_release_ref_rejects_runtime_and_each_cut_regression_omission(tmp_path):
    from panel.sunucu import release_kontrol as release
    import pytest
    project = tmp_path / 'omissions'
    project.mkdir()
    required = (*release.RUNTIME, *release.REGRESSION)
    for name in required:
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('synthetic source', encoding='utf-8')
    (project / 'panel/__init__.py').write_bytes(b'')
    _git(project, 'init', '-q', '-b', 'main')
    _git(project, 'add', '.')
    _git(project, 'commit', '-q', '-m', 'complete synthetic contract')
    assert release.inspect_release(project, 'HEAD')
    omitted = ('panel/sunucu/docker-compose.kart-arsivi.yml', 'panel/app.py', 'panel/templates/_tekrar_gorsel.html', 'panel/sunucu/IG_GORSEL.md',
               'tools/gorsel_cek.py', 'tools/oyun_gorsel_cek.py',
               'tests/test_panel_ig_gorsel.py', 'tests/test_panel_sparse_settings.py',
               '.github/workflows/sosyal.yml', 'tools/sosyal_yayinla.py',
               'tools/panel_komut.py', 'tools/yayin_klip.py',
               'tools/komixi_audio_cache.py', 'tools/komixi_yukleme_temizlik.py',
               'tests/test_komixi_audio_cache.py', 'tests/test_komixi_yukleme_temizlik.py',
               'tests/test_komixi_rotation.py',
               *(f'tests/test_kesit_{name}.py' for name in
               ('bekleme', 'guvenli_devir', 'oncelik_baglanti', 'poll_terminal', 'ses')))
    for name in omitted:
        path = project / name
        path.unlink()
        _git(project, 'add', '--', name)
        _git(project, 'commit', '-q', '-m', 'synthetic omission')
        # A local repair cannot conceal an incomplete committed release tree.
        path.write_text('uncommitted repair', encoding='utf-8')
        with pytest.raises(ValueError) as failure:
            release.inspect_release(project, 'HEAD')
        assert name in str(failure.value)
        _git(project, 'add', '--', name)
        _git(project, 'commit', '-q', '-m', 'restore synthetic contract')
        assert release.inspect_release(project, 'HEAD')


def test_evidence_ignore_patterns_are_root_only(tmp_path):
    source = (ROOT / '.gitignore').read_text(encoding='utf-8')
    for name in ('.test-artifacts', '.test-ses-final-guard', '.test-ses-sol-direct'):
        assert '/' + name + '/' in source.splitlines()
    (tmp_path / '.gitignore').write_text(source, encoding='utf-8')
    _git(tmp_path, 'init', '-q')
    for prefix in ('', 'nested/'):
        for name in ('.test-artifacts', '.test-ses-final-guard', '.test-ses-sol-direct'):
            relative = prefix + name + '/evidence.txt'
            result = subprocess.run(['git', 'check-ignore', '--no-index', relative], cwd=tmp_path, capture_output=True)
            assert result.returncode == (0 if not prefix else 1)


def test_optional_card_archive_is_explicit_narrow_read_only_mount():
    import yaml
    service = yaml.safe_load((ROOT / 'panel/sunucu/docker-compose.kart-arsivi.yml').read_text(encoding='utf-8'))['services']['icerik-paneli']
    assert set(service) == {'environment', 'volumes'}
    assert service['environment'] == {'PANEL_KART_ARSIVI': '/kart-arsivi'}
    assert service['volumes'] == [{
        'type': 'bind',
        'source': '${PANEL_KART_ARSIVI_KAYNAK:?Set an absolute dedicated local Git archive directory}',
        'target': '/kart-arsivi', 'read_only': True, 'bind': {'create_host_path': False},
    }]
    base = yaml.safe_load((ROOT / 'panel/sunucu/docker-compose.yml').read_text(encoding='utf-8'))
    assert 'PANEL_KART_ARSIVI' not in base['services']['icerik-paneli']['environment']


def test_exact_worktree_sources_pass_release_gate_and_roundtrip_archive(tmp_path):
    import tarfile
    from panel.sunucu import release_kontrol as release
    project = tmp_path / 'exact-release'
    project.mkdir()
    required = (*release.RUNTIME, *release.REGRESSION)
    captured = {name: (ROOT / name).read_bytes() for name in required}
    for name in required:
        target = project / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(captured[name])
    _git(project, 'init', '-q', '-b', 'main')
    _git(project, 'config', 'core.autocrlf', 'false')
    _git(project, 'add', '.')
    _git(project, 'commit', '-q', '-m', 'offline exact working bytes only')
    checked = release.inspect_release(project, 'HEAD')
    archive_path = tmp_path / 'exact.tar'
    _git(project, 'archive', '--format=tar', '--output=' + str(archive_path), checked, '--', *release.ARCHIVE_PATHS)
    with tarfile.open(archive_path) as archive:
        for name in set(release.RUNTIME) - release.WORKFLOW_ONLY:
            assert archive.extractfile(name).read() == captured[name], name
        assert not any(name.startswith('tests/') for name in archive.getnames())
    # This synthetic release proves byte completeness, not production history or deployment.


def test_archive_prerequisite_distinguishes_local_bare_history_from_depth_one(tmp_path):
    source = tmp_path / 'history-source'
    card = source / 'kart/example-tr-ig.jpg'
    card.parent.mkdir(parents=True)
    card.write_bytes(b'synthetic historical card')
    _git(source, 'init', '-q', '-b', 'main')
    _git(source, 'add', '.')
    _git(source, 'commit', '-q', '-m', 'historical card')
    card.write_bytes(b'synthetic current card')
    _git(source, 'add', '.')
    _git(source, 'commit', '-q', '-m', 'current card')
    bare = tmp_path / 'archive.git'
    shallow = tmp_path / 'shallow'
    _git(tmp_path, 'clone', '-q', '--bare', '--no-local', str(source), str(bare))
    _git(tmp_path, 'clone', '-q', '--depth=1', source.as_uri(), str(shallow))
    env = {**os.environ, 'GIT_NO_LAZY_FETCH': '1', 'GIT_TERMINAL_PROMPT': '0'}
    def read(repo, *args):
        return subprocess.run(['git', '-c', 'protocol.allow=never', '-C', str(repo), *args],
                              env=env, capture_output=True, timeout=30)
    assert read(bare, 'rev-parse', '--is-shallow-repository').stdout.strip() == b'false'
    assert read(bare, 'fsck', '--full').returncode == 0
    original = read(bare, 'show', 'HEAD~1:kart/example-tr-ig.jpg')
    assert original.returncode == 0 and original.stdout == b'synthetic historical card'
    assert read(shallow, 'rev-parse', '--is-shallow-repository').stdout.strip() == b'true'
    assert read(shallow, 'show', 'HEAD~1:kart/example-tr-ig.jpg').returncode != 0


def test_followup_evidence_ignore_is_exact_and_root_only(tmp_path):
    source = (ROOT / '.gitignore').read_text(encoding='utf-8')
    assert '/.scratch/ig-follow-1797678445238/' in source.splitlines()
    (tmp_path / '.gitignore').write_text(source, encoding='utf-8')
    _git(tmp_path, 'init', '-q')
    expected = {
        '.scratch/ig-follow-1797678445238/evidence.txt': 0,
        '.scratch/ig-follow-1797678445239/evidence.txt': 1,
        'nested/.scratch/ig-follow-1797678445238/evidence.txt': 1,
    }
    for name, code in expected.items():
        result = subprocess.run(['git', 'check-ignore', '--no-index', name], cwd=tmp_path, capture_output=True)
        assert result.returncode == code, name


def test_publication_jpeg_pin_matches_python_312_panel_and_reports_decoders():
    import yaml
    workflow = yaml.safe_load((ROOT / '.github/workflows/sosyal.yml').read_text(encoding='utf-8'))
    requirements = (ROOT / 'panel/requirements.txt').read_text(encoding='utf-8')
    pin = re.search(r'^Pillow==([^\s]+)$', requirements, re.MULTILINE).group(1)
    steps = [step for job in workflow['jobs'].values() for step in job.get('steps', [])]
    python_steps = [step for step in steps if step.get('uses', '').startswith('actions/setup-python@')]
    assert python_steps and all(str(step['with']['python-version']) == '3.12' for step in python_steps)
    installs = [step['run'] for step in steps if 'pip install' in step.get('run', '') and 'pillow==' in step['run'].lower()]
    assert installs and all('pillow==' + pin in command.lower() for command in installs)
    assert any("features.version_codec('jpg')" in step.get('run', '')
               and "features.version_feature('libjpeg_turbo')" in step['run'] for step in steps)


def test_komixi_new_runtime_and_regressions_are_fixed_release_requirements():
    from panel.sunucu import release_kontrol as release
    modules={'tools/komixi_audio_cache.py','tools/komixi_yukleme_temizlik.py','tools/drive_mp4_archive.py','tools/drive_service.py','tools/drive_direct.py','tools/drive_runtime.py'}
    tests={'tests/test_komixi_audio_cache.py','tests/test_komixi_yukleme_temizlik.py',
           'tests/test_komixi_rotation.py','tests/test_mp4_archive_gate.py','tests/test_mp4_service.py','tests/test_drive_service.py'}
    assert modules <= release.WORKFLOW_ONLY
    assert modules <= set(release.RUNTIME)
    assert tests <= set(release.REGRESSION)
    assert not (modules | tests) & set(release.ARCHIVE_PATHS)
    assert all((ROOT / path).is_file() for path in modules | tests)

