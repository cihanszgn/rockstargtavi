"""neon-astra v4 §8.4 — hata matrisi: `aşama × arıza` hücresi → o hücreyi koşan test.

Arıza satırları adım 4-10'da kendi adımının test dosyasına yazıldı (§9: "each step contains its own race and fault
rows"); bu dosya onları tek tabloda toplar ve süpürmede birlikte koşturur: `py -B tests/hata_matrisi.py`.
Hücre başına beklenen (§8.4): KALICI yok; başarısız koltuk oyu yazılmaz, önceki oylar kalır; deneme sayısı F4'e
uyar; defter gönderim başına bir kez düşer; gönderim sayacı gözlenen gönderime eşittir; dört sayılı hatada TIKANDI.
"""
import pathlib
import subprocess
import sys

ASAMALAR = ("giris", "asama_cagrisi", "manifest_yazimi", "uzak_yayin", "youtube_gonderimi", "gecis")
ARIZALAR = ("disk_dolu", "surec_olumu")
S = "tests/test_v4_s.py::"
HUCRE = {
    ("giris", "disk_dolu"): ["tests/test_v4_a.py::Paylasim::test_kopya_sirasinda_disk_dolarsa_kendi_gecicisini_siler"],
    ("giris", "surec_olumu"): ["tests/test_v4_a.py::Paylasim::test_olen_kopyaci_kimseyi_bekletmez_artigi_sayilir"],
    ("asama_cagrisi", "disk_dolu"): [
        "tests/test_v4_da.py::DAc3YerelHata::test_yerel_hazirlik_hatasi_sayilir_gonderim_ve_butce_harcamaz_dortte_listelenir",
        "tests/test_v4_h.py::KoltukTablosu::test_kopru_hatasi_oy_yazmaz_gecicidir_sonraki_deneme_koltugu_bir_kez_doldurur",
        "tests/test_v4_h.py::SinifTablosu::test_hata_sonrasi_tekrar_bekler_dort_hatada_tikanir"],
    ("asama_cagrisi", "surec_olumu"): [
        "tests/test_v4_f.py::TF4b::test_talep_kosmadan_once_sayilir_gonderimden_sonra_olum_sayili_kalir",
        "tests/test_v4_f.py::TF7::test_gonderim_oncesi_hata_bir_kez_iade_eder_sayaci_bir_kez_dusurur",
        "tests/test_v4_f.py::TF4d::test_cok_asamada_gonderim_tavani_asilmaz"],
    ("manifest_yazimi", "disk_dolu"): [S + "ManifestArizasi::test_disk_dolunca_manifest_degismez_artik_kalmaz_kilit_birakilir"],
    ("manifest_yazimi", "surec_olumu"): [
        "tests/test_v4_xm.py::X2Tamamlama::test_t_x2e_tamamlamadan_hemen_sonra_olum_gecerli_durum_birakir",
        S + "ManifestStresi::test_cok_surecli_yazimda_her_gozlem_gecerli_sayilar_esit"],
    ("uzak_yayin", "disk_dolu"): [S + "ManifestArizasi::test_uzak_disk_dolunca_ad_baglanmaz_yayinda_yazilmaz"],
    ("uzak_yayin", "surec_olumu"): ["tests/test_v4_xm.py::X3Uzak::test_t_x3b_aktarim_ortasinda_cokme_sonra_yeniden_deneme"],
    ("youtube_gonderimi", "disk_dolu"): [S + "GonderimArizasi::test_niyet_yazilamazsa_oturum_acilmaz"],
    ("youtube_gonderimi", "surec_olumu"): [
        "tests/test_v4_xm.py::X5Gonderici::test_t_x5a_esit_uzunlukta_ab_eski_oturuma_sifir_bayt",
        "tests/test_v4_xm.py::X5Gonderici::test_t_x5e_bilinmeyen_oturum_durumu_ne_gonderir_ne_yeni_niyet_yazar"],
    # geçişte "yazım k başarısız" = "yazım k'dan sonra dur": aynı test her yazımda keser
    ("gecis", "disk_dolu"): ["tests/test_v4_l.py::TL10GecisCiti::test_her_yazmadan_sonra_olum_asla_acik_degil_yeniden_kosu_tamamlar"],
    ("gecis", "surec_olumu"): [
        "tests/test_v4_l.py::TL10GecisCiti::test_ilk_yazmadan_sonra_olum_eski_yazici_citlenmis",
        "tests/test_v4_l.py::TL10GecisCiti::test_her_yazmadan_sonra_olum_asla_acik_degil_yeniden_kosu_tamamlar"],
}


def testler() -> list[str]:
    return sorted({t for liste in HUCRE.values() for t in liste})


if __name__ == "__main__":
    kok = pathlib.Path(__file__).resolve().parents[1]
    sys.exit(subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", *testler()], cwd=kok).returncode)
