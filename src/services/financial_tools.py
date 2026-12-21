"""Deterministik finansal hesaplama servisi ve ajan araç (Tool / MCP) tanımları.

Bu modül, dil modellerinin aritmetik işlemlerde hata yapmasını (halüsinasyon)
önlemek amacıyla ciro oranı, döviz çevrimi ve temettü verimi hesaplamalarını
saf Python fonksiyonları olarak sunar. Güvenlik gereği `eval()` kullanılmaz.
"""
from __future__ import annotations

from typing import Any
from src.domain.interfaces import IDisclosureRepository
from src.domain.models import FinancialImpactMetrics


OPENAI_ARAC_SEMALARI: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "ciro_etkisi_hesapla",
            "description": (
                "Bir KAP bildirimindeki sözleşme veya yatırım tutarının TL karşılığını, "
                "şirketin son yıllık cirosuna oranını (%) ve özkaynaklarına oranını (%) hesaplar."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "hisse_kodu": {
                        "type": "string",
                        "description": "BIST hisse senedi kodu (ör. ASELS, THYAO, TUPRS, FROTO).",
                    },
                    "tutar": {
                        "type": "number",
                        "description": "Sözleşme veya yatırımın sayısal tutarı (ör. 45000000).",
                    },
                    "para_birimi": {
                        "type": "string",
                        "enum": ["TRY", "USD", "EUR", "GBP"],
                        "description": "Tutarın para birimi.",
                    },
                },
                "required": ["hisse_kodu", "tutar", "para_birimi"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kur_cevir",
            "description": "Belirtilen döviz tutarını güncel TCMB referans kurlarıyla hedef para birimine çevirir.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tutar": {"type": "number", "description": "Çevrilecek sayısal tutar."},
                    "kaynak_birim": {
                        "type": "string",
                        "enum": ["TRY", "USD", "EUR", "GBP"],
                        "description": "Kaynak para birimi.",
                    },
                    "hedef_birim": {
                        "type": "string",
                        "enum": ["TRY", "USD", "EUR", "GBP"],
                        "description": "Hedef para birimi (varsayılan TRY).",
                    },
                },
                "required": ["tutar", "kaynak_birim"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "temettu_verimi_hesapla",
            "description": "Hisse başına dağıtılacak net nakit kar payı (TL) ile güncel hisse fiyatından temettü verimini (%) hesaplar.",
            "parameters": {
                "type": "object",
                "properties": {
                    "hisse_kodu": {"type": "string", "description": "BIST hisse kodu (ör. TUPRS)."},
                    "hisse_basi_net_tl": {"type": "number", "description": "1 TL nominal değerli pay başına net nakit temettü (TL)."},
                },
                "required": ["hisse_kodu", "hisse_basi_net_tl"],
            },
        },
    },
]


class FinancialCalculatorService:
    """BIST şirketleri için deterministik finansal oran ve kur hesaplayıcı.

    `IFinancialCalculator` protokolünü uygular.
    """

    def __init__(self, repo: IDisclosureRepository) -> None:
        """Hesaplama servisini veri deposu bağımlılığı ile başlatır.

        Args:
            repo: Şirket finansalları ve döviz kurlarını sağlayan veri deposu.
        """
        self.repo = repo

    def etki_hesapla(
        self,
        hisse_kodu: str,
        tutar: float,
        para_birimi: str,
    ) -> FinancialImpactMetrics:
        """İşlem tutarının TL karşılığını, yıllık ciroya ve özkaynağa oranını hesaplar.

        Args:
            hisse_kodu: BIST hisse kodu (ör. `ASELS`).
            tutar: İşlem veya sözleşme tutarı.
            para_birimi: `TRY`, `USD`, `EUR`, `GBP`.

        Returns:
            `FinancialImpactMetrics` nesnesi.
        """
        kod = (hisse_kodu or "BIST").strip().upper()
        kur = self.repo.doviz_kuru_getir(para_birimi)
        tl_tutar = round(max(0.0, float(tutar)) * kur, 2)

        sirket = self.repo.sirket_finansallari_getir(kod)
        if not sirket:
            # Bilinmeyen BIST şirketi için medyan referans değerler
            ciro_tl = 100_000_000_000.0
            ozkaynak_tl = 75_000_000_000.0
        else:
            ciro_tl = float(sirket.get("yillik_ciro_tl", 100_000_000_000.0))
            ozkaynak_tl = float(sirket.get("ozkaynak_tl", 75_000_000_000.0))

        if tl_tutar <= 0.0:
            return FinancialImpactMetrics(
                tl_karsiligi=0.0,
                kullanilan_kur=kur,
                yillik_ciro_tl=ciro_tl,
                ciroya_oran_yuzde=0.0,
                ozkaynaga_oran_yuzde=0.0,
                onem_derecesi="Bilgi Amaçlı",
            )

        ciro_orani = round((tl_tutar / ciro_tl) * 100.0, 2) if ciro_tl > 0 else 0.0
        ozkaynak_orani = round((tl_tutar / ozkaynak_tl) * 100.0, 2) if ozkaynak_tl > 0 else 0.0

        if ciro_orani >= 5.0:
            onem = "Yüksek (>%5)"
        elif ciro_orani >= 1.0:
            onem = "Orta (%1-%5)"
        else:
            onem = "Düşük (<%1)"

        return FinancialImpactMetrics(
            tl_karsiligi=tl_tutar,
            kullanilan_kur=kur,
            yillik_ciro_tl=ciro_tl,
            ciroya_oran_yuzde=ciro_orani,
            ozkaynaga_oran_yuzde=ozkaynak_orani,
            onem_derecesi=onem,  # type: ignore[arg-type]
        )

    def kur_cevir(self, tutar: float, kaynak_birim: str, hedef_birim: str = "TRY") -> dict[str, Any]:
        """Bir para birimindeki tutarı hedef para birimine çevirir.

        Args:
            tutar: Çevrilecek sayısal tutar.
            kaynak_birim: Kaynak döviz kodu.
            hedef_birim: Hedef döviz kodu.

        Returns:
            Çevrim detaylarını içeren sözlük.
        """
        k_birim = (kaynak_birim or "TRY").strip().upper()
        h_birim = (hedef_birim or "TRY").strip().upper()
        kaynak_kur = self.repo.doviz_kuru_getir(k_birim)
        hedef_kur = self.repo.doviz_kuru_getir(h_birim)
        tl_deger = float(tutar) * kaynak_kur
        sonuc = round(tl_deger / (hedef_kur or 1.0), 2)
        return {
            "tutar": float(tutar),
            "kaynak_birim": k_birim,
            "hedef_birim": h_birim,
            "uygulanan_kur": round(kaynak_kur / (hedef_kur or 1.0), 4),
            "sonuc_tutar": sonuc,
            "ozet": f"{tutar:,.0f} {k_birim} = {sonuc:,.2f} {h_birim} (Kur: {kaynak_kur / (hedef_kur or 1.0):.2f})",
        }

    def temettu_verimi_hesapla(self, hisse_kodu: str, hisse_basi_net_tl: float) -> dict[str, Any]:
        """Hisse başına net temettü tutarından temettü verimini hesaplar.

        Args:
            hisse_kodu: BIST hisse kodu.
            hisse_basi_net_tl: Pay başına net nakit kar payı (TL).

        Returns:
            Temettü verimi hesaplama sözlüğü.
        """
        kod = (hisse_kodu or "").strip().upper()
        sirket = self.repo.sirket_finansallari_getir(kod) or {}
        fiyat = float(sirket.get("hisse_fiyati_tl", 100.0))
        verim = round((float(hisse_basi_net_tl) / fiyat) * 100.0, 2) if fiyat > 0 else 0.0
        return {
            "hisse_kodu": kod,
            "hisse_fiyati_tl": fiyat,
            "hisse_basi_net_tl": float(hisse_basi_net_tl),
            "temettu_verimi_yuzde": verim,
            "ozet": (
                f"{kod} pay başına {hisse_basi_net_tl:.2f} TL net temettü ödemesi, "
                f"{fiyat:.2f} TL referans hisse fiyatıyla %{verim:.2f} net temettü verimine karşılık gelmektedir."
            ),
        }
