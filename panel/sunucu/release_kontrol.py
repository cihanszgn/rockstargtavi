"""Read-only, offline release-ref completeness check; stdout is the checked commit."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

# Server archive inputs. PC/workflow dependencies are checked for the release
# but are not installed into the panel container.
ARCHIVE_PATHS = ('panel', 'tools/video_uret.py', 'tools/video_hf.py', 'tools/video_gemini.py',
                 'video/src/olcu/duzen.json', 'video/src/olcu/genislik.json')
# Fixed local Python dependency closure of the social workflow/publishers.
WORKFLOW_ONLY = frozenset((
    '.github/workflows/sosyal.yml',
    'tools/anahtar_kontrol.py',
    'tools/buyuk_model.py',
    'tools/defter_gonder.py',
    'tools/diller.py',
    'tools/drive_alignment.py',
    'tools/drive_decode_lifecycle.py',
    'tools/drive_direct.py',
    'tools/drive_final_only.py',
    'tools/komixi_prepost_claim.py',
    'tools/komixi_final_only_context.py',
    'tools/komixi_final_only_route.py',
    'tools/drive_lease_store.py',
    'tools/drive_mailbox.py',
    'tools/drive_mount_mapping.py',
    'tools/drive_mp4_archive.py',
    'tools/drive_receipt_contract.py',
    'tools/drive_reserved_recovery.py',
    'tools/drive_runtime.py',
    'tools/drive_service.py',
    'tools/gorsel_cek.py',
    'tools/haber_hatti.py',
    'tools/haber_kaynak_koruma.py',
    'tools/haber_model_saglik.py',
    'tools/haber_oto.py',
    'tools/haber_sunucu.py',
    'tools/json_guvenli.py',
    'tools/klip_agac.py',
    'tools/klip_duzenle.py',
    'tools/klip_juri.py',
    'tools/klip_kamera.py',
    'tools/klip_kilit.py',
    'tools/klip_konusma.py',
    'tools/klip_coverage.py',
    'tools/klip_kurgu.py',
    'tools/klip_oyun.py',
    'tools/klip_ses_olay.py',
    'tools/klip_sosyal.py',
    'tools/klip_stil.py',
    'tools/klip_yayincilar.py',
    'tools/klip_youtube.py',
    'tools/komixi_audio_cache.py',
    'tools/bm_anlik.py',
    'tools/klip_buyuk_hat.py',
    'tools/klip_kanit.py',
    'tools/komixi_render_scratch.py',
    'tools/klip_otomatik.py',
    'tools/klip_canli.py',
    'tools/komixi_local_archive_cleanup.py',
    'tools/komixi_local_origin.py',
    'tools/komixi_local_private_policy.py',
    'tools/komixi_sender_attestation.py',
    'tools/komixi_yukleme_temizlik.py',
    'tools/yt_private_session.py',
    'tools/klip_yayin.py',
    'tools/klip_kanit_oku.py',
    'tools/panel_ajan.py',
    'tools/sosyal_kurulum.py',
    'tools/youtube_kanal.py',
    'tools/oyun_adi.py',
    'tools/oyun_gorsel_cek.py',
    'tools/oyun_tema.py',
    'tools/panel_icerik.py',
    'tools/panel_komut.py',
    'tools/senaryo_dil.py',
    'tools/site_derle.py',
    'tools/site_metin.py',
    'tools/site_oyun.py',
    'tools/sosyal_derle.py',
    'tools/sosyal_etiket.py',
    'tools/sosyal_kuyruk.py',
    'tools/sosyal_yayinla.py',
    'tools/video_site.py',
    'tools/yayin_duzenle.py',
    'tools/yayin_klip.py',
))
# Fixed release contract: never infer required files from the candidate ref.
RUNTIME = (
    'panel/__init__.py',
    'panel/app.py',
    'panel/auth.py',
    'panel/data_loader.py',
    'panel/denetim.py',
    'panel/dogrula.py',
    'panel/duzenleyici.py',
    'panel/font_kurallari.py',
    'panel/icerik_kurallari.py',
    'panel/jsonmetin.py',
    'panel/kesit.py',
    'panel/komixi_c.py',
    'panel/kuyruk.py',
    'panel/paylasim_kurallari.py',
    'panel/repo.py',
    'panel/requirements.txt',
    'panel/settings_tr.py',
    'panel/static/app.css',
    'panel/static/app.js',
    'panel/static/archivo.woff2',
    'panel/static/kapak-yok.svg',
    'panel/static/kesit.js',
    'panel/static/simge.svg',
    'panel/static/tekrar.js',
    'panel/stil_kurallari.py',
    'panel/sunucu/.dockerignore',
    'panel/sunucu/IG_GORSEL.md',
    'panel/sunucu/Dockerfile',
    'panel/sunucu/docker-compose.yml',
    'panel/sunucu/docker-compose.kart-arsivi.yml',
    'panel/sunucu/panel-yazici.service',
    'panel/sunucu/release_kontrol.py',
    'panel/sunucu/sifre_uret.py',
    'panel/sunucu/yazici_kur.sh',
    'panel/tekrar.py',
    'panel/templates/_komixi.html',
    'panel/templates/_ortak.html',
    'panel/templates/_suzgec.html',
    'panel/templates/_tekrar_gorsel.html',
    'panel/templates/ayarlar.html',
    'panel/templates/base.html',
    'panel/templates/ctrl.html',
    'panel/templates/duzenleyici.html',
    'panel/templates/gecmis.html',
    'panel/templates/genel.html',
    'panel/templates/giris.html',
    'panel/templates/hata.html',
    'panel/templates/kaynak_form.html',
    'panel/templates/kaynaklar.html',
    'panel/templates/kesit.html',
    'panel/templates/kesit_taslak.html',
    'panel/templates/komixi.html',
    'panel/templates/komixi_klip.html',
    'panel/templates/komixi_kutuphane.html',
    'panel/templates/komixi_stiller.html',
    'panel/templates/oge.html',
    'panel/templates/onizleme.html',
    'panel/templates/saglik.html',
    'panel/templates/sifre.html',
    'panel/templates/tekrar_taslak.html',
    'panel/templates/yayinda.html',
    'panel/templates/yayinda_duzenle.html',
    'panel/thumbs.py',
    'panel/yayinda.py',
    'panel/yazici.py',
    'panel/yazici_istemci.py',
    'panel/yazma.py',
    'tools/video_gemini.py',
    'tools/video_hf.py',
    'tools/video_uret.py',
    'video/src/olcu/duzen.json',
    'video/src/olcu/genislik.json',
) + tuple(sorted(WORKFLOW_ONLY))
# An empty package marker is valid; empty application/assets/tests are not.
EMPTY_ALLOWED = frozenset({'panel/__init__.py'})

# Release validation inputs; these are not runtime installation dependencies.
REGRESSION = (
    'tests/test_panel_kurulum_paketi.py', 'tests/test_panel_tekrar.py',
    'tests/test_panel_yayin_guvenligi.py', 'tests/test_panel_yt_gizlilik.py',
    'tests/test_tekrar_ui.py',
    'tests/test_kesit_bekleme.py', 'tests/test_kesit_guvenli_devir.py',
    'tests/test_kesit_oncelik_baglanti.py', 'tests/test_kesit_poll_terminal.py',
    'tests/test_kesit_ses.py',
    'tests/test_panel_ig_gorsel.py', 'tests/test_panel_sparse_settings.py',
    'tests/test_komixi_audio_cache.py', 'tests/test_komixi_yukleme_temizlik.py',
    'tests/test_komixi_rotation.py',
    'tests/test_drive_actual_alignment.py',
    'tests/test_drive_actual_dokum.py',
    'tests/test_drive_decode_lifecycle.py',
    'tests/test_drive_direct.py',
    'tests/test_prepost_claim.py',
    'tests/test_final_only_context.py',
    'tests/test_final_only_wire.py',
    'tests/test_drive_direct_factory.py',
    'tests/test_drive_lease_store.py',
    'tests/test_drive_mailbox.py',
    'tests/test_drive_mount_mapping.py',
    'tests/test_drive_multiref.py',
    'tests/test_drive_r2_regressions.py',
    'tests/test_drive_receipt_contract.py',
    'tests/test_drive_runtime.py',
    'tests/test_drive_service.py',
    'tests/test_mp4_archive_gate.py',
    'tests/test_mp4_service.py',
    'tests/test_komixi_local_release.py',
)


def inspect_release(repo: Path, ref: str) -> str:
    env = dict(os.environ, GIT_NO_LAZY_FETCH='1', GIT_TERMINAL_PROMPT='0')

    def git(*args):
        result = subprocess.run(['git', '--no-optional-locks', '-C', str(repo), *args],
                                env=env, capture_output=True, timeout=30)
        if result.returncode:
            raise ValueError('Git ref could not be inspected locally.')
        return result.stdout

    commit = git('rev-parse', '--verify', '--end-of-options', ref + '^{commit}').decode('ascii').strip()
    required = (*RUNTIME, *REGRESSION)
    entries = {}
    for record in git('ls-tree', '-r', '-l', '-z', commit, '--', *required).split(b'\0'):
        if record:
            metadata, path = record.split(b'\t', 1)
            mode, kind, oid, size = metadata.split()
            entries[path.decode('utf-8')] = (mode, kind, size)
    missing = [name for name in required if name not in entries]
    invalid = [name for name, (mode, kind, size) in entries.items()
               if mode not in (b'100644', b'100755') or kind != b'blob' or (size == b'0' and name not in EMPTY_ALLOWED)]
    if missing or invalid:
        raise ValueError('Release incomplete; missing: ' + ', '.join(missing) +
                         '; empty/nonregular: ' + ', '.join(invalid))
    return commit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ref')
    parser.add_argument('--archive-paths', action='store_true')
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    if args.archive_paths:
        print('\n'.join(ARCHIVE_PATHS))
        return 0
    if not args.ref:
        parser.error('--ref is required unless --archive-paths is used')
    try:
        print(inspect_release(args.repo, args.ref))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

