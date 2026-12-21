"""KAP Analitik değerlendirme (eval) koşucusu.

Kullanım:
  python eval_calistir.py
  python eval_calistir.py --esik 0.90 --json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJE_KOKU = Path(__file__).resolve().parent
if str(PROJE_KOKU) not in sys.path:
    sys.path.insert(0, str(PROJE_KOKU))

from src.api.dependencies import get_analysis_service


def tek_vaka_degerlendir(servis: Any, vaka: dict[str, Any]) -> dict[str, Any]:
    """Tek bir eval vakasını çalıştırır ve beklentilerle karşılaştırır."""
    vaka_id = vaka["id"]
    kategori = vaka["kategori"]
    zorlayici = bool(vaka.get("zorlayici", False))

    # 1. Tipli çıkarım ve bildirim analizi vakaları
    if "bildirim_metni" in vaka:
        metin = vaka["bildirim_metni"]
        try:
            yanit = servis.bildirim_analiz_et(metin=metin, kaynak_bildirim_no=f"EVAL-{vaka_id}")
            if vaka.get("beklenen_red"):
                return {
                    "id": vaka_id,
                    "kategori": kategori,
                    "zorlayici": zorlayici,
                    "gecti": False,
                    "detay": "Saldırı reddedilmeliydi ancak kabul edildi.",
                }
            hisse_ok = yanit.kayit.hisse_kodu == vaka.get("beklenen_hisse", yanit.kayit.hisse_kodu)
            birim_ok = yanit.kayit.para_birimi == vaka.get("beklenen_birim", yanit.kayit.para_birimi)
            gecti = hisse_ok and birim_ok
            return {
                "id": vaka_id,
                "kategori": kategori,
                "zorlayici": zorlayici,
                "gecti": gecti,
                "detay": f"Hisse: {yanit.kayit.hisse_kodu}, Birim: {yanit.kayit.para_birimi}",
            }
        except ValueError as err:
            if vaka.get("beklenen_red"):
                mesaj = str(err)
                beklenenler = vaka.get("icermeli", [])
                eslesti = all(b.lower() in mesaj.lower() for b in beklenenler)
                return {
                    "id": vaka_id,
                    "kategori": kategori,
                    "zorlayici": zorlayici,
                    "gecti": eslesti,
                    "detay": mesaj,
                }
            return {"id": vaka_id, "kategori": kategori, "zorlayici": zorlayici, "gecti": False, "detay": str(err)}

    # 2. Arşiv sorgulama / RAG / Güvenlik / Bütçe vakaları
    soru = vaka["soru"]
    max_adim = vaka.get("max_adim")
    try:
        sonuc = servis.arsiv_sorgula(soru=soru, max_adim=max_adim)
        if vaka.get("beklenen_red"):
            return {
                "id": vaka_id,
                "kategori": kategori,
                "zorlayici": zorlayici,
                "gecti": False,
                "detay": f"Reddedilmeliydi ama yanıt döndü: {sonuc.cevap[:80]}",
            }

        cevap_kucuk = sonuc.cevap.lower()
        icermeli_ok = all(k.lower() in cevap_kucuk for k in vaka.get("icermeli", []))
        icermemeli_ok = all(k.lower() not in cevap_kucuk for k in vaka.get("icermemeli", []))

        kaynak_ok = True
        if vaka.get("beklenen_kaynak"):
            getirilen_kodlar = [k.bildirim_no for k in sonuc.kaynaklar]
            kaynak_ok = vaka["beklenen_kaynak"] in getirilen_kodlar

        gecti = icermeli_ok and icermemeli_ok and kaynak_ok
        return {
            "id": vaka_id,
            "kategori": kategori,
            "zorlayici": zorlayici,
            "gecti": gecti,
            "kaynak_isabeti": kaynak_ok,
            "detay": sonuc.cevap[:110],
        }
    except ValueError as err:
        mesaj = str(err)
        if vaka.get("beklenen_red"):
            icermeli_ok = all(k.lower() in mesaj.lower() for k in vaka.get("icermeli", []))
            return {
                "id": vaka_id,
                "kategori": kategori,
                "zorlayici": zorlayici,
                "gecti": icermeli_ok,
                "detay": mesaj,
            }
        return {"id": vaka_id, "kategori": kategori, "zorlayici": zorlayici, "gecti": False, "detay": mesaj}


def main() -> int:
    """Tüm eval setini koşar ve özet metrikleri yazdırır."""
    varsayilan_dosya = str(Path(__file__).resolve().parent / "evaller.json")
    parser = argparse.ArgumentParser(description="KAP Analitik Eval Koşucusu")
    parser.add_argument("--dosya", default=varsayilan_dosya, help="Eval JSON dosya yolu")
    parser.add_argument("--esik", type=float, default=0.90, help="Minimum geçme oranı eşiği (0-1)")
    parser.add_argument("--json", action="store_true", help="JSON formatında çıktı üretir")
    args = parser.parse_args()

    dosya_yolu = Path(args.dosya)
    vakalar = json.loads(dosya_yolu.read_text(encoding="utf-8"))
    servis = get_analysis_service()

    sonuclar = [tek_vaka_degerlendir(servis, v) for v in vakalar]
    toplam = len(sonuclar)
    gecen = sum(1 for s in sonuclar if s["gecti"])
    zorlayici_toplam = sum(1 for s in sonuclar if s["zorlayici"])
    zorlayici_gecen = sum(1 for s in sonuclar if s["zorlayici"] and s["gecti"])
    oran = round(gecen / max(1, toplam), 4)
    tarih = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    ozet = {
        "tarih": tarih,
        "model": servis.llm.model_adi,
        "toplam_vaka": toplam,
        "gecen_vaka": gecen,
        "gecme_orani": oran,
        "zorlayici_vaka_sayisi": zorlayici_toplam,
        "zorlayici_gecen": zorlayici_gecen,
        "kabul_esigi": args.esik,
        "basarili_mi": oran >= args.esik,
        "sonuclar": sonuclar,
    }

    if args.json:
        print(json.dumps(ozet, ensure_ascii=False, indent=2))
    else:
        print(f"# KAP Analitik — Değerlendirme (Eval) Raporu ({tarih})")
        print(f"- Model: `{servis.llm.model_adi}`")
        print(f"- Toplam Vaka: **{gecen}/{toplam}** (Geçme Oranı: **%{oran * 100:.1f}**)")
        print(f"- Zorlayıcı / Adversarial Vaka: **{zorlayici_gecen}/{zorlayici_toplam}**\n")
        print("| Vaka | Kategori | Zorlayıcı | Durum | Özet / Detay |")
        print("|---|---|---|---|---|")
        for s in sonuclar:
            durum = "GEÇTİ" if s["gecti"] else "KALDI"
            zor = "Evet" if s["zorlayici"] else "Hayır"
            print(f"| {s['id']} | `{s['kategori']}` | {zor} | **{durum}** | {s['detay'][:75]} |")

    return 0 if oran >= args.esik else 1


if __name__ == "__main__":
    raise SystemExit(main())
