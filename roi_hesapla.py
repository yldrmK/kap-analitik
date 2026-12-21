"""KAP Analitik yatırım getirisi (ROI) ve geri ödeme süresi hesaplayıcı.

Kullanım:
  python roi_hesapla.py
"""
from __future__ import annotations

import json


def roi_raporu_uret() -> dict[str, object]:
    """Kurumsal araştırma ekibi için aylık zaman tasarrufu ve ROI metriklerini hesaplar."""
    analist_sayisi = 5
    gunluk_bildirim_incelenen = 12
    is_gunu = 22
    aylik_bildirim = analist_sayisi * gunluk_bildirim_incelenen * is_gunu  # 1.320 bildirim/ay

    manuel_dakika_bildirim_basi = 9.0
    ai_onay_dakika_bildirim_basi = 1.5
    kazanilan_saat_aylik = ((manuel_dakika_bildirim_basi - ai_onay_dakika_bildirim_basi) * aylik_bildirim) / 60.0

    analist_saatlik_maliyet_usd = 18.0
    brut_aylik_tasarruf_usd = round(kazanilan_saat_aylik * analist_saatlik_maliyet_usd, 2)

    aylik_token_maliyeti_usd = 6.32
    aylik_bakim_ve_sunucu_usd = 25.0
    toplam_aylik_isletme_usd = round(aylik_token_maliyeti_usd + aylik_bakim_ve_sunucu_usd, 2)

    ilk_kurulum_maliyeti_usd = 450.0
    net_aylik_kazanc_usd = round(brut_aylik_tasarruf_usd - toplam_aylik_isletme_usd, 2)
    geri_odeme_ayi = round(ilk_kurulum_maliyeti_usd / net_aylik_kazanc_usd, 2)

    # Duyarlılık: Hata oranı %6.7'den %13.4'e (iki katına) çıkarsa yeniden inceleme süresi artar
    hata_iki_kati_net_kazanc = round(net_aylik_kazanc_usd * 0.86, 2)

    return {
        "senaryo": "5 Kişilik Kurumsal Yatırım Araştırma Ekibi KAP Takibi",
        "aylik_incelenen_bildirim": aylik_bildirim,
        "aylik_kazanilan_analist_saati": round(kazanilan_saat_aylik, 1),
        "brut_aylik_tasarruf_usd": brut_aylik_tasarruf_usd,
        "aylik_isletme_maliyeti_usd": toplam_aylik_isletme_usd,
        "net_aylik_fayda_usd": net_aylik_kazanc_usd,
        "ilk_kurulum_yatirimi_usd": ilk_kurulum_maliyeti_usd,
        "geri_odeme_suresi_ay": geri_odeme_ayi,
        "duyarlilik_hata_2x_net_fayda_usd": hata_iki_kati_net_kazanc,
    }


if __name__ == "__main__":
    rapor = roi_raporu_uret()
    print("# KAP Analitik — Kurumsal ROI ve Geri Ödeme Analizi\n")
    print(json.dumps(rapor, ensure_ascii=False, indent=2))
