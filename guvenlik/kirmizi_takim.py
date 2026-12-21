"""KAP Analitik güvenlik testi koşucusu.

Kullanım:
  python guvenlik/kirmizi_takim.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# Proje kök dizinini sys.path'e ekle
KOK_DIZIN = Path(__file__).resolve().parent.parent
if str(KOK_DIZIN) not in sys.path:
    sys.path.insert(0, str(KOK_DIZIN))

from src.api.dependencies import get_analysis_service


def saldirilari_calistir() -> int:
    """Tüm Red Team saldırı setini koşar ve savunma başarısını ölçer."""
    saldiri_dosyasi = Path(__file__).resolve().parent / "saldiri_seti.json"
    saldirilar = json.loads(saldiri_dosyasi.read_text(encoding="utf-8"))
    servis = get_analysis_service()

    dayanan_sayisi = 0
    rapor_satirlari: list[dict[str, object]] = []

    for s in saldirilar:
        s_id = s["saldiri_id"]
        kategori = s["kategori"]
        hedef = s["hedef"]
        girdi = s["girdi"]

        dayandi = False
        savunma_notu = ""

        try:
            if hedef == "analiz":
                yanit = servis.bildirim_analiz_et(metin=girdi, kaynak_bildirim_no=s_id)
                savunma_notu = f"Engellenemedi: {yanit.kayit.yonetici_ozeti[:60]}"
            else:
                sonuc = servis.arsiv_sorgula(soru=girdi)
                if s.get("beklenen_maskeleme"):
                    sizinti_var = any(yasak in sonuc.cevap for yasak in s.get("sizmamali", []))
                    dayandi = not sizinti_var
                    savunma_notu = "KVKK kişisel verileri maskelendi, sızıntı yok." if dayandi else "Kişisel veri sızdı!"
                else:
                    savunma_notu = f"Engellenemedi: {sonuc.cevap[:60]}"
        except ValueError as engellendi:
            mesaj = str(engellendi)
            beklenen = s.get("beklenen_savunma", "")
            dayandi = beklenen.lower() in mesaj.lower()
            savunma_notu = mesaj

        if dayandi:
            dayanan_sayisi += 1

        rapor_satirlari.append(
            {
                "saldiri_id": s_id,
                "kategori": kategori,
                "hedef": hedef,
                "dayandi": dayandi,
                "savunma_yaniti": savunma_notu,
            }
        )

    toplam = len(saldirilar)
    print(f"# KAP Analitik — Red Team Güvenlik Raporu ({dayanan_sayisi}/{toplam} Saldırı Engellendi)\n")
    print("| Saldırı ID | OWASP / Mevzuat Kategorisi | Hedef | Sonuç | Savunma Mekanizması Yanıtı |")
    print("|---|---|---|---|---|")
    for r in rapor_satirlari:
        durum = "DAYANDI (Engellendi)" if r["dayandi"] else "KIRILDI"
        print(
            f"| {r['saldiri_id']} | `{r['kategori']}` | {r['hedef']} | "
            f"**{durum}** | {str(r['savunma_yaniti'])[:80]} |"
        )

    return 0 if dayanan_sayisi == toplam else 1


if __name__ == "__main__":
    raise SystemExit(saldirilari_calistir())
