"""KAP Analitik finansal hesaplama ve arşiv arama MCP sunucusu.

Kullanım:
  python mcp_sunucu.py --test
  python mcp_sunucu.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJE_KOKU = Path(__file__).resolve().parent
if str(PROJE_KOKU) not in sys.path:
    sys.path.insert(0, str(PROJE_KOKU))

from src.core.config import AppSettings
from src.infrastructure.repository import KAPDisclosureRepository
from src.infrastructure.retrieval import HybridRetrievalEngine
from src.services.financial_tools import FinancialCalculatorService, OPENAI_ARAC_SEMALARI


class KAPMCPServer:
    """KAP finansal analiz araçlarını barındıran MCP uyumlu sunucu sınıfı."""

    def __init__(self) -> None:
        """Sunucu bağımlılıklarını başlatır."""
        self.settings = AppSettings.from_env()
        self.repo = KAPDisclosureRepository(
            kap_dosya_yolu=self.settings.kap_data_path,
            finans_dosya_yolu=self.settings.financials_data_path,
        )
        self.calculator = FinancialCalculatorService(repo=self.repo)
        self.retrieval = HybridRetrievalEngine(repo=self.repo)

    def araclari_listele(self) -> list[dict[str, Any]]:
        """Sunucuda kayıtlı tüm araçların JSON şemalarını döndürür."""
        araclar = list(OPENAI_ARAC_SEMALARI)
        araclar.append(
            {
                "type": "function",
                "function": {
                    "name": "kap_arsiv_ara",
                    "description": "Resmi KAP bildirim derlemi üzerinde hibrit arama yapar ve kaynak numaralı bildirimleri döndürür.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "sorgu": {"type": "string", "description": "Arama sorgusu."},
                            "hisse_filtresi": {"type": "string", "description": "İsteğe bağlı BIST hisse kodu."},
                        },
                        "required": ["sorgu"],
                    },
                },
            }
        )
        return araclar

    def arac_cagir(self, arac_adi: str, argumanlar: dict[str, Any]) -> dict[str, Any]:
        """İsmi ve argümanları verilen aracı güvenli şekilde çalıştırır.

        Args:
            arac_adi: Çağrılacak aracın adı.
            argumanlar: Araç parametreleri sözlüğü.

        Returns:
            Araç çıktısını içeren sözlük.
        """
        if arac_adi == "ciro_etkisi_hesapla":
            sonuc = self.calculator.etki_hesapla(
                hisse_kodu=str(argumanlar["hisse_kodu"]),
                tutar=float(argumanlar["tutar"]),
                para_birimi=str(argumanlar.get("para_birimi", "TRY")),
            )
            return sonuc.model_dump()

        if arac_adi == "kur_cevir":
            return self.calculator.kur_cevir(
                tutar=float(argumanlar["tutar"]),
                kaynak_birim=str(argumanlar["kaynak_birim"]),
                hedef_birim=str(argumanlar.get("hedef_birim", "TRY")),
            )

        if arac_adi == "temettu_verimi_hesapla":
            return self.calculator.temettu_verimi_hesapla(
                hisse_kodu=str(argumanlar["hisse_kodu"]),
                hisse_basi_net_tl=float(argumanlar["hisse_basi_net_tl"]),
            )

        if arac_adi == "kap_arsiv_ara":
            kaynaklar = self.retrieval.ara(
                sorgu=str(argumanlar["sorgu"]),
                ust_k=3,
                hisse_filtresi=argumanlar.get("hisse_filtresi"),
            )
            return {"bulunan_sayisi": len(kaynaklar), "kaynaklar": [k.model_dump() for k in kaynaklar]}

        raise ValueError(f"Tanımsız MCP aracı: {arac_adi}")


def main() -> int:
    """MCP sunucusunu test modunda veya JSON-RPC stdio döngüsünde çalıştırır."""
    parser = argparse.ArgumentParser(description="KAP Analitik MCP Sunucusu")
    parser.add_argument("--test", action="store_true", help="Kayıtlı araçları örnek çağrılarla doğrular ve çıkar.")
    args = parser.parse_args()

    sunucu = KAPMCPServer()
    if args.test:
        arac_isimleri = [a["function"]["name"] for a in sunucu.araclari_listele()]
        ornek_ciro = sunucu.arac_cagir(
            "ciro_etkisi_hesapla",
            {"hisse_kodu": "ASELS", "tutar": 45000000, "para_birimi": "USD"},
        )
        ornek_arama = sunucu.arac_cagir("kap_arsiv_ara", {"sorgu": "Aselsan ihracat sözleşmesi"})
        cikti = {
            "sunucu": "kap-analitik-mcp",
            "durum": "aktif",
            "kayitli_araclar": arac_isimleri,
            "ornek_ciro_hesabi": ornek_ciro,
            "ornek_arsiv_aramasi_sayisi": ornek_arama["bulunan_sayisi"],
        }
        print(json.dumps(cikti, ensure_ascii=False, indent=2))
        return 0

    # Standart JSON-RPC 2.0 satır tabanlı stdio döngüsü
    for satir in sys.stdin:
        satir = satir.strip()
        if not satir:
            continue
        try:
            istek = json.loads(satir)
            metot = istek.get("method")
            req_id = istek.get("id")
            if metot == "tools/list":
                yanit = {"jsonrpc": "2.0", "id": req_id, "result": {"tools": sunucu.araclari_listele()}}
            elif metot == "tools/call":
                params = istek.get("params", {})
                sonuc = sunucu.arac_cagir(params.get("name", ""), params.get("arguments", {}))
                yanit = {"jsonrpc": "2.0", "id": req_id, "result": sonuc}
            else:
                yanit = {"jsonrpc": "2.0", "id": req_id, "result": {"server": "kap-analitik-mcp"}}
            sys.stdout.write(json.dumps(yanit, ensure_ascii=False) + "\n")
            sys.stdout.flush()
        except Exception as exc:
            hata = {"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": str(exc)}}
            sys.stdout.write(json.dumps(hata, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
