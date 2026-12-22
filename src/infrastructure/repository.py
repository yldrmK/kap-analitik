"""KAP bildirimleri ve şirket temel finansal verileri için depo (Repository) sınıfı."""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from src.infrastructure.market_data import LiveMarketDataService


class KAPDisclosureRepository:
    """Resmi `kap.org.tr` canlı bildirimlerini, yerel arşivi ve TCMB kurlarını yöneten veri deposu.

    `IDisclosureRepository` protokolünü uygular. Canlı `kap.org.tr` API'sinden çekilen anlık
    BIST bildirimleri her zaman tarih ve saate göre en yeniden en eskiye (`reverse=True`)
    sıralanarak en üstte sunulur.
    """

    def __init__(self, kap_dosya_yolu: Path, finans_dosya_yolu: Path) -> None:
        """Veri deposunu başlatır ve dosyaları belleğe yükler."""
        self._kilit = threading.RLock()
        self.kap_dosya_yolu = kap_dosya_yolu
        self.finans_dosya_yolu = finans_dosya_yolu
        self._bildirimler: list[dict[str, Any]] = self._json_yukle(kap_dosya_yolu, varsayilan=[])
        self._finans_verisi: dict[str, Any] = self._json_yukle(finans_dosya_yolu, varsayilan={})
        self._kur_kaynagi: str = "BIST / TCMB Referans Tablosu"
        self._son_senkronizasyon: str = str(self._finans_verisi.get("guncelleme_tarihi", "2026-10-28"))
        self._saatleri_ata()

    def _saatleri_ata(self) -> None:
        """Saat alanı olmayan yerel arşiv kayıtlarına varsayılan yayın saati ve arşiv etiketi atar."""
        ornek_saatler = [
            "18:42", "17:18", "16:05", "14:50", "13:22", "11:45",
            "10:30", "09:55", "18:15", "16:40", "15:12", "12:08",
        ]
        for idx, kayit in enumerate(self._bildirimler):
            if not kayit.get("saat"):
                kayit["saat"] = ornek_saatler[idx % len(ornek_saatler)]
            if not kayit.get("kaynak_tipi"):
                kayit["kaynak_tipi"] = "canli" if kayit.get("kap_index") else "arsiv"

    @staticmethod
    def _json_yukle(yol: Path, varsayilan: Any) -> Any:
        """Dosyadan güvenli biçimde JSON okur."""
        if not yol.exists():
            return varsayilan
        with yol.open("r", encoding="utf-8") as f:
            return json.load(f)

    def _sirala(self) -> None:
        """Bildirimleri tarih ve saate göre en güncelden en eskiye doğru sıralar."""
        self._bildirimler.sort(
            key=lambda b: (
                str(b.get("tarih", "0000-00-00")),
                str(b.get("saat", "00:00")),
                int(b.get("kap_index", 0) or 0),
            ),
            reverse=True,
        )

    def canli_piyasa_senkronize_et(self) -> dict[str, Any]:
        """TCMB canlı döviz kurlarını ve doğrudan `kap.org.tr` resmi canlı bildirimlerini çeker."""
        kur_yaniti = LiveMarketDataService.canli_kurlari_cek(timeout=4.5)
        canli_bildirimler = LiveMarketDataService.canli_bist_bildirim_haberleri_cek(
            limit=200,
            timeout=8.0,
            gun_sayisi=7,
        )

        with self._kilit:
            if kur_yaniti.get("basarili") and kur_yaniti.get("kurlar"):
                self._finans_verisi["doviz_kurlari"] = kur_yaniti["kurlar"]
                self._kur_kaynagi = str(kur_yaniti["kaynak"])
                self._son_senkronizasyon = str(kur_yaniti["guncelleme_zamani"])

            mevcut_indeks = {str(b.get("bildirim_no")): b for b in self._bildirimler}
            eklenen_sayisi = 0

            for yeni in canli_bildirimler:
                b_no = str(yeni["bildirim_no"])
                if b_no not in mevcut_indeks:
                    self._bildirimler.append(yeni)
                    mevcut_indeks[b_no] = yeni
                    eklenen_sayisi += 1

            # En yeni resmi KAP bildirimleri her zaman listenin en üstünde yer alsın
            self._sirala()

            return {
                "kur_guncellendi": bool(kur_yaniti.get("basarili")),
                "kur_kaynagi": self._kur_kaynagi,
                "son_guncelleme": self._son_senkronizasyon,
                "kurlar": {
                    "USD": self.doviz_kuru_getir("USD"),
                    "EUR": self.doviz_kuru_getir("EUR"),
                    "GBP": self.doviz_kuru_getir("GBP"),
                },
                "eklenen_canli_bildirim": eklenen_sayisi,
                "toplam_bildirim": len(self._bildirimler),
            }

    def bildirim_detayini_zenginlestir(self, bildirim_no: str) -> dict[str, Any] | None:
        """Resmi KAP bildirimi seçildiğinde tam Türkçe metnini `kap.org.tr`'den anlık çeker."""
        hedef = (bildirim_no or "").strip().upper()
        for kayit in self._bildirimler:
            if str(kayit.get("bildirim_no", "")).upper() == hedef:
                kap_idx = kayit.get("kap_index")
                if kap_idx and not kayit.get("detay_cekildi"):
                    detay_metni = LiveMarketDataService.resmi_kap_bildirim_detayi_cek(kap_idx, timeout=5.0)
                    if detay_metni:
                        tam_aciklama = f"{kayit['sirket_adi']} ({kayit['hisse_kodu']}) — {detay_metni}"
                        kayit["metin"] = tam_aciklama
                        tutar, birim = LiveMarketDataService._tutar_ve_birim_ayikla(detay_metni)
                        if tutar > 0:
                            kayit["tutar"] = tutar
                            kayit["para_birimi"] = birim
                    kayit["detay_cekildi"] = True
                return dict(kayit)
        return None

    def disaridan_kurlari_guncelle(
        self,
        kurlar: dict[str, Any],
        kaynak: str = "Uluslararası Döviz Piyasası Canlı Kur",
    ) -> dict[str, Any]:
        """İstemci veya harici servis tarafından doğrulanmış canlı döviz kurlarını kaydeder."""
        mevcut = dict(self._finans_verisi.get("doviz_kurlari", {"TRY": 1.0}))
        for birim in ("USD", "EUR", "GBP"):
            deger = kurlar.get(birim)
            if isinstance(deger, (int, float)) and float(deger) > 1.0:
                mevcut[birim] = round(float(deger), 4)
        mevcut["TRY"] = 1.0
        self._finans_verisi["doviz_kurlari"] = mevcut
        self._kur_kaynagi = str(kaynak)
        self._son_senkronizasyon = datetime.now().strftime("%Y-%m-%d %H:%M")
        return {
            "kur_guncellendi": True,
            "kur_kaynagi": self._kur_kaynagi,
            "son_guncelleme": self._son_senkronizasyon,
            "kurlar": {
                "USD": self.doviz_kuru_getir("USD"),
                "EUR": self.doviz_kuru_getir("EUR"),
                "GBP": self.doviz_kuru_getir("GBP"),
            },
        }

    def tum_bildirimleri_getir(self) -> list[dict[str, Any]]:
        """Derlemdeki tüm KAP bildirimlerini en güncelden en eskiye sıralı döndürür."""
        with self._kilit:
            self._sirala()
            return list(self._bildirimler)

    def bildirim_bul(self, bildirim_no: str) -> dict[str, Any] | None:
        """Bildirim referans numarasına göre tek bir bildirim döndürür."""
        hedef = (bildirim_no or "").strip().upper()
        for kayit in self._bildirimler:
            if str(kayit.get("bildirim_no", "")).upper() == hedef:
                return dict(kayit)
        return None

    def sirket_finansallari_getir(self, hisse_kodu: str) -> dict[str, Any] | None:
        """Hisse koduna göre şirketin yıllık ciro ve özkaynak verilerini döndürür."""
        sirketler = self._finans_verisi.get("sirketler", {})
        kod = (hisse_kodu or "").strip().upper()
        veri = sirketler.get(kod)
        return dict(veri) if isinstance(veri, dict) else None

    def tum_sirketleri_getir(self) -> dict[str, Any]:
        """Kayıtlı tüm şirketlerin finansal özet sözlüğünü döndürür."""
        return dict(self._finans_verisi.get("sirketler", {}))

    def doviz_kuru_getir(self, para_birimi: str) -> float:
        """Para biriminin TL karşılığı referans veya canlı TCMB kurunu döndürür."""
        kurlar = self._finans_verisi.get("doviz_kurlari", {})
        birim = (para_birimi or "TRY").strip().upper()
        if birim in ("TL", "TRY", "₺"):
            return 1.0
        return float(kurlar.get(birim, 1.0))

    @property
    def kur_kaynagi(self) -> str:
        """Aktif döviz kuru kaynağının adını döndürür."""
        return self._kur_kaynagi

    @property
    def son_senkronizasyon(self) -> str:
        """Son kur/veri senkronizasyon zamanını döndürür."""
        return self._son_senkronizasyon
