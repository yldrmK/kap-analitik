"""SOLID Bağımlılıkların Tersine Çevrilmesi (DIP) ilkesi için soyut arayüzler.

Üst seviye iş mantığı servisleri (`src/services/`), somut altyapı sınıflarına değil
yalnızca bu dosyadaki `Protocol` arayüzlerine bağımlıdır.
"""
from __future__ import annotations

from typing import Any, Protocol
from src.domain.models import FinancialImpactMetrics, KAPDisclosureRecord, SourceCitation


class ILLMProvider(Protocol):
    """Dil modeli sağlayıcıları (OpenRouter, Gemini, Groq, Ollama, Sahte) için ortak arayüz."""

    @property
    def model_adi(self) -> str:
        """Aktif kullanılan modelin adını döndürür."""
        ...

    def tipli_bildirim_cikar(
        self,
        metin: str,
        varsayilan_bildirim_no: str = "KULLANICI-METNI",
    ) -> tuple[KAPDisclosureRecord, int, int, int]:
        """Ham KAP metninden doğrulanmış `KAPDisclosureRecord` nesnesi çıkarır.

        Args:
            metin: KAP özel durum açıklaması metni.
            varsayilan_bildirim_no: Metne ait bildirim referans kodu.

        Returns:
            `(KAPDisclosureRecord, girdi_token, cikti_token, yeniden_deneme_sayisi)` demeti.
        """
        ...

    def kaynakli_cevap_uret(
        self,
        soru: str,
        kaynaklar: list[SourceCitation],
        arac_sonuclari: list[dict[str, Any]],
    ) -> tuple[str, int, int]:
        """Getirilen RAG kaynakları ve hesaplama aracı sonuçlarıyla nihai yanıtı üretir.

        Args:
            soru: Kullanıcının sorusu.
            kaynaklar: Hibrit aramadan dönen en alakalı KAP bildirimleri.
            arac_sonuclari: Deterministik finansal araçların hesaplama çıktıları.

        Returns:
            `(cevap_metni, girdi_token, cikti_token)` demeti.
        """
        ...


class IDisclosureRepository(Protocol):
    """KAP bildirimleri ve şirket temel finansal verilerine erişim arayüzü."""

    def tum_bildirimleri_getir(self) -> list[dict[str, Any]]:
        """Derlemdeki tüm KAP bildirimlerini döndürür."""
        ...

    def bildirim_bul(self, bildirim_no: str) -> dict[str, Any] | None:
        """Bildirim numarasına göre tekil kayıt döndürür."""
        ...

    def sirket_finansallari_getir(self, hisse_kodu: str) -> dict[str, Any] | None:
        """Hisse koduna göre şirketin yıllık ciro ve özkaynak bilgilerini döndürür."""
        ...

    def doviz_kuru_getir(self, para_birimi: str) -> float:
        """İlgili para biriminin TL karşılığı kurunu döndürür."""
        ...


class IRetrievalEngine(Protocol):
    """Hibrit (BM25 + Vektör) bilgi getirme motoru arayüzü."""

    def ara(
        self,
        sorgu: str,
        ust_k: int = 3,
        yontem: str = "hibrit",
        hisse_filtresi: str | None = None,
    ) -> list[SourceCitation]:
        """Sorguya en uygun KAP bildirim parçalarını skorlarıyla döndürür."""
        ...

    def indeksi_yenile(self) -> None:
        """Veri deposundaki güncel bildirimlere göre arama indeksini güvenli biçimde yeniler."""
        ...


class IFinancialCalculator(Protocol):
    """Deterministik finansal hesaplama araçları arayüzü."""

    def etki_hesapla(
        self,
        hisse_kodu: str,
        tutar: float,
        para_birimi: str,
    ) -> FinancialImpactMetrics:
        """Sözleşme/yatırım tutarının şirket cirosuna ve özkaynağına oranını hesaplar."""
        ...

    def kur_cevir(self, tutar: float, kaynak_birim: str, hedef_birim: str = "TRY") -> dict[str, Any]:
        """Tutarları güncel referans kurlarla birbirine çevirir."""
        ...

    def temettu_verimi_hesapla(self, hisse_kodu: str, hisse_basi_net_tl: float) -> dict[str, Any]:
        """Hisse başına net temettü tutarından temettü verimi (%) hesaplar."""
        ...
