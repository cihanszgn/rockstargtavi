from panel import komixi_c


def test_restart_does_not_exhaust_real_failure_budget(tmp_path):
    m = komixi_c.Merkez(tmp_path, '')
    i = m.is_ekle('temiz_uret', {'oge': 'kl1'})
    for _ in range(5):
        assert m.is_al(True)
        m.yeniden_baglandi([])
        assert m.is_bul(i['id'])['durum'] == 'bekliyor'
    assert m.is_bul(i['id']).get('hata_sayisi', 0) == 0
    for n in range(3):
        al = m.is_al(True)
        assert m.is_hata(i['id'], 'Gerçek işlem hatası', False, jeton=al['jeton'])
        assert m.is_bul(i['id'])['hata_sayisi'] == n + 1
    assert m.is_bul(i['id'])['durum'] == 'hata'
    assert '3 kez hata verdi' in m.is_bul(i['id'])['hata']


def test_real_error_cannot_be_reclaimed_by_old_worker(tmp_path):
    m = komixi_c.Merkez(tmp_path, '')
    i = m.is_ekle('temiz_uret', {'oge': 'kl1'})
    al = m.is_al(True)
    m.is_hata(i['id'], 'Gerçek hata', False, jeton=al['jeton'])
    m.yeniden_baglandi([f"{i['id']}.{al['jeton']}"])
    assert m.is_bul(i['id'])['durum'] == 'bekliyor'
