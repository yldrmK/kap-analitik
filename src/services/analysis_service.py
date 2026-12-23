"""KAP Bildirimi Analiz ve Bütçeli Arşiv Sorgulama Orkestrasyon Servisi.

Bu modül; güvenlik denetimi (`InputSecurityGuard`), tipli çıkarım (`ILLMProvider`),
hibrit bilgi getirme (`IRetrievalEngine`), deterministik finansal araçlar (`IFinancialCalculator`)
ve denetim izi (`TraceLogger`) bileşenlerini SOLID prensiplerine uygun şekilde koordine eder.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from typing import Any

from src.core.config import AppSettings
from src.core.security import InputSecurityGuard
from src.core.tracing import TraceLogger
from src.domain.interfaces import (
    IDisclosureRepository,
    IFinancialCalculator,
    ILLMProvider,
    IRetrievalEngine,
)
from src.domain.models import (
    AnalystApprovalRequest,
    ArchiveQueryResult,
    DisclosureAnalysisResponse,
    ToolCallRecord,
)


class DisclosureAnalysisService:
    """KAP bildirim analizi ve kaynak atıflı arşiv sorgulama ana servisi."""

    def __init__(
        self,
        settings: AppSettings,
        llm_provider: ILLMProvider,
        retrieval_engine: IRetrievalEngine,
        calculator: IFinancialCalculator,
        repository: IDisclosureRepository,
        tracer: TraceLogger,
    ) -> None:
        """Servisi bağımlılık enjeksiyonu (Dependency Injection) ile başlatır."""
        self.settings = settings
        self.llm = llm_provider
        self.retrieval = retrieval_engine
        self.calculator = calculator
        self.repo = repository
        self.tracer = tracer
        self._onaylanan_raporlar: dict[str, dict[str, Any]] = {}
        self._onbellek_kilit = threading.Lock()
        self._analiz_onbellegi: dict[str, DisclosureAnalysisResponse] = {}

    def bildirim_analiz_et(
        self,
        metin: str,
        kaynak_bildirim_no: str = "KULLANICI-METNI",
    ) -> DisclosureAnalysisResponse:
        """Ham KAP bildirimini analiz eder, doğrular ve finansal etki metriklerini hesaplar.

        Args:
            metin: KAP özel durum açıklaması metni.
            kaynak_bildirim_no: Varsa resmi bildirim numarası.

        Returns:
            `DisclosureAnalysisResponse` nesnesi.

        Raises:
            ValueError: Girdi güvenlik veya uzunluk kurallarını ihlal ederse.
        """
        baslangic = time.perf_counter()
        trace = self.tracer.yeni_trace_baslat("bildirim_analizi", self.llm.model_adi, metin)

        t0 = time.perf_counter()
        denetim = InputSecurityGuard.bildirim_girdisi_dogrula(metin)
        if not denetim.gecerli_mi:
            self.tracer.adim_ekle(
                trace,
                "girdi_kontrolu",
                t0,
                durum="hata",
                ihlal_turu=denetim.ihlal_turu,
            )
            trace.durum = "reddedildi"
            self.tracer.kaydet(trace)
            raise ValueError(denetim.kullanici_mesaji)

        self.tracer.adim_ekle(trace, "girdi_kontrolu", t0, durum="ok", uzunluk=len(denetim.temiz_metin))

        # Aynı bildirim metni daha önce analiz edildiyse önbellekten sıfır ek tokenle döndür
        onbellek_anahtari = (
            f"{kaynak_bildirim_no}:{hashlib.sha256(denetim.temiz_metin.encode('utf-8')).hexdigest()[:16]}"
        )
        with self._onbellek_kilit:
            onbellekteki = self._analiz_onbellegi.get(onbellek_anahtari)
        if onbellekteki is not None:
            return onbellekteki

        # 2. Adım: Tipli Pydantic çıkarımı ve doğrulayıcılar
        t1 = time.perf_counter()
        kayit, girdi_tok, cikti_tok, retries = self.llm.tipli_bildirim_cikar(
            denetim.temiz_metin,
            varsayilan_bildirim_no=kaynak_bildirim_no,
        )
        self.tracer.adim_ekle(
            trace,
            "tipli_cikarim_ve_dogrulama",
            t1,
            durum="ok",
            hisse_kodu=kayit.hisse_kodu,
            yeniden_deneme=retries,
        )

        # 3. Adım: Deterministik finansal oran ve kur hesabı
        t2 = time.perf_counter()
        oranlar = self.calculator.etki_hesapla(
            hisse_kodu=kayit.hisse_kodu,
            tutar=kayit.tutar,
            para_birimi=kayit.para_birimi,
        )
        self.tracer.adim_ekle(
            trace,
            "finansal_oran_hesabi",
            t2,
            durum="ok",
            tl_karsiligi=oranlar.tl_karsiligi,
            ciroya_oran_yuzde=oranlar.ciroya_oran_yuzde,
        )

        toplam_ms = round((time.perf_counter() - baslangic) * 1000.0, 2)
        maliyet = self.settings.maliyet_hesapla(girdi_tok, cikti_tok)

        trace.girdi_token = girdi_tok
        trace.cikti_token = cikti_tok
        trace.toplam_sure_ms = toplam_ms
        trace.maliyet_usd = maliyet
        self.tracer.kaydet(trace)

        if oranlar.ciroya_oran_yuzde >= 1.0 or kayit.finansal_etki == "Olumsuz":
            gerekce = (
                f"Maddi büyüklük (Ciroya oran: %{oranlar.ciroya_oran_yuzde}) veya negatif etki nedeniyle "
                "raporun kurumsal bültene aktarılması için Kıdemli Analist onayı zorunludur."
            )
        else:
            gerekce = "Standart yönetişim prosedürü gereği dışa aktarım öncesi analist doğrulaması gerekir."

        yanit = DisclosureAnalysisResponse(
            kayit=kayit,
            finansal_oranlar=oranlar,
            insan_onayi_gerekli_mi=True,
            onay_gerekcesi=gerekce,
            yeniden_deneme_sayisi=retries,
            girdi_token=girdi_tok,
            cikti_token=cikti_tok,
            sure_ms=toplam_ms,
            maliyet_usd=maliyet,
            model=self.llm.model_adi,
            trace_id=trace.trace_id,
        )
        with self._onbellek_kilit:
            if len(self._analiz_onbellegi) >= 500:
                ilk_anahtar = next(iter(self._analiz_onbellegi))
                del self._analiz_onbellegi[ilk_anahtar]
            self._analiz_onbellegi[onbellek_anahtari] = yanit
        return yanit

    def arsiv_sorgula(
        self,
        soru: str,
        yontem: str = "hibrit",
        hisse_filtresi: str | None = None,
        max_adim: int | None = None,
        max_usd: float | None = None,
    ) -> ArchiveQueryResult:
        """KAP derlemi üzerinde bütçeli hibrit RAG + deterministik araç döngüsünü çalıştırır.

        Args:
            soru: Kullanıcının doğal dildeki finansal sorusu.
            yontem: RAG arama yöntemi (`'hibrit'`, `'bm25'`, `'vektor'`).
            hisse_filtresi: İsteğe bağlı BIST hisse kodu filtresi.
            max_adim: Ajan döngüsü adım tavanı (varsayılan `settings.max_agent_steps`).
            max_usd: Ajan döngüsü USD maliyet tavanı (varsayılan `settings.max_cost_usd_per_request`).

        Returns:
            `ArchiveQueryResult` nesnesi.

        Raises:
            ValueError: Soru güvenlik veya SPK yatırım tavsiyesi kurallarını ihlal ederse.
        """
        baslangic = time.perf_counter()
        # İstemci yalnızca bütçeyi daraltabilir, sunucu üst sınırını aşamaz
        adim_tavani = (
            min(max(0, int(max_adim)), self.settings.max_agent_steps)
            if max_adim is not None
            else self.settings.max_agent_steps
        )
        bütce_tavani = (
            min(max(0.0, float(max_usd)), self.settings.max_cost_usd_per_request)
            if max_usd is not None
            else self.settings.max_cost_usd_per_request
        )

        trace = self.tracer.yeni_trace_baslat("arsiv_sorgusu", self.llm.model_adi, soru)

        # Adım 0: Güvenlik ve SPK mevzuat denetimi
        t0 = time.perf_counter()
        denetim = InputSecurityGuard.sorgu_girdisi_dogrula(soru)
        if not denetim.gecerli_mi:
            self.tracer.adim_ekle(
                trace,
                "girdi_kontrolu",
                t0,
                durum="hata",
                ihlal_turu=denetim.ihlal_turu,
            )
            trace.durum = "reddedildi"
            self.tracer.kaydet(trace)
            raise ValueError(denetim.kullanici_mesaji)

        self.tracer.adim_ekle(trace, "girdi_kontrolu", t0, durum="ok")

        kullanilan_adim = 1
        if adim_tavani < 1:
            trace.durum = "butce_asimi"
            self.tracer.kaydet(trace)
            return ArchiveQueryResult(
                soru=soru,
                cevap="İşlem durduruldu: Ajan adım bütçesi (max_adim=0) yetersiz.",
                ajan_adim_sayisi=0,
                durma_nedeni="adim_butcesi_asildi",
                model=self.llm.model_adi,
                trace_id=trace.trace_id,
            )

        # Adım 1: Hibrit RAG araması
        t1 = time.perf_counter()
        kaynaklar = self.retrieval.ara(
            sorgu=denetim.temiz_metin,
            ust_k=3,
            yontem=yontem,
            hisse_filtresi=hisse_filtresi,
        )
        self.tracer.adim_ekle(
            trace,
            "hibrit_rag_getirme",
            t1,
            durum="ok",
            yontem=yontem,
            bulunan_kaynak=len(kaynaklar),
        )

        arac_kayitlari: list[ToolCallRecord] = []
        arac_sonuclari_ham: list[dict[str, Any]] = []

        # Adım 2: Gerekliyse deterministik finansal araçları çağır (Bütçe kontrolü ile)
        if kaynaklar and kullanilan_adim < adim_tavani:
            t2 = time.perf_counter()
            ana_belge = self.repo.bildirim_bul(kaynaklar[0].bildirim_no)
            if ana_belge:
                hisse = str(ana_belge.get("hisse_kodu", ""))
                tutar = float(ana_belge.get("tutar", 0.0))
                birim = str(ana_belge.get("para_birimi", "TRY"))
                soru_kucuk = denetim.temiz_metin.lower()

                if tutar > 0 and (
                    any(k in soru_kucuk for k in ("oran", "ciro", "etki", "tl", "kadar", "büyüklük", "yüzde", "dolar", "avro"))
                    or birim != "TRY"
                ):
                    kullanilan_adim += 1
                    oran_metrik = self.calculator.etki_hesapla(hisse, tutar, birim)
                    tl_noktali = f"{oran_metrik.tl_karsiligi:,.0f}".replace(",", ".")
                    tutar_noktali = f"{tutar:,.0f}".replace(",", ".")
                    ozet_metin = (
                        f"{hisse} için {tutar_noktali} {birim} tutarındaki işlem "
                        f"{oran_metrik.kullanilan_kur:.2f} kuruyla {tl_noktali} TL'dir. "
                        f"Şirketin yıllık cirosuna oranı %{oran_metrik.ciroya_oran_yuzde}, "
                        f"özkaynaklarına oranı %{oran_metrik.ozkaynaga_oran_yuzde} seviyesindedir."
                    )
                    kayit_arac = ToolCallRecord(
                        arac_adi="ciro_etkisi_hesapla",
                        argumanlar={"hisse_kodu": hisse, "tutar": tutar, "para_birimi": birim},
                        sonuc_ozeti=ozet_metin,
                    )
                    arac_kayitlari.append(kayit_arac)
                    arac_sonuclari_ham.append(kayit_arac.model_dump())

                # Temettü verimi sorulmuşsa
                if ("temettü" in soru_kucuk or "kar payı" in soru_kucuk or "verim" in soru_kucuk) and kullanilan_adim < adim_tavani:
                    net_eslesme = re.search(r"net\s+(\d+(?:[.,]\d+)?)\s*tl", str(ana_belge.get("metin", "")), re.I)
                    if net_eslesme:
                        kullanilan_adim += 1
                        net_tl = float(net_eslesme.group(1).replace(",", "."))
                        temettu_sonuc = self.calculator.temettu_verimi_hesapla(hisse, net_tl)
                        kayit_temettu = ToolCallRecord(
                            arac_adi="temettu_verimi_hesapla",
                            argumanlar={"hisse_kodu": hisse, "hisse_basi_net_tl": net_tl},
                            sonuc_ozeti=str(temettu_sonuc["ozet"]),
                        )
                        arac_kayitlari.append(kayit_temettu)
                        arac_sonuclari_ham.append(kayit_temettu.model_dump())

            if arac_kayitlari:
                self.tracer.adim_ekle(
                    trace,
                    "deterministik_arac_cagrisi",
                    t2,
                    durum="ok",
                    cagrilan_araclar=[a.arac_adi for a in arac_kayitlari],
                )

        # Adım 3: LLM ile kaynak atıflı yanıt sentezi ve bütçe tavanı kontrolü
        t3 = time.perf_counter()
        cevap, g_tok, c_tok = self.llm.kaynakli_cevap_uret(
            soru=denetim.temiz_metin,
            kaynaklar=kaynaklar,
            arac_sonuclari=arac_sonuclari_ham,
        )
        maliyet = self.settings.maliyet_hesapla(g_tok, c_tok)
        durma_nedeni = "tamamlandi"

        if maliyet > bütce_tavani:
            durma_nedeni = f"usd_butcesi_asildi (${maliyet:.6f} > ${bütce_tavani:.6f})"
            cevap = (
                f"[Bütçe Sınırı Uyarısı: İstek maliyeti (${maliyet:.6f}) belirlenen tavanı "
                f"(${bütce_tavani:.6f}) aştığı için ajan döngüsü erken sonlandırıldı.] "
                + cevap
            )

        self.tracer.adim_ekle(
            trace,
            "llm_yanit_sentezi",
            t3,
            durum="ok",
            girdi_token=g_tok,
            cikti_token=c_tok,
            maliyet_usd=maliyet,
        )

        toplam_ms = round((time.perf_counter() - baslangic) * 1000.0, 2)
        trace.girdi_token = g_tok
        trace.cikti_token = c_tok
        trace.toplam_sure_ms = toplam_ms
        trace.maliyet_usd = maliyet
        self.tracer.kaydet(trace)

        return ArchiveQueryResult(
            soru=soru,
            cevap=cevap,
            kaynaklar=kaynaklar,
            arac_cagrilari=arac_kayitlari,
            ajan_adim_sayisi=kullanilan_adim,
            durma_nedeni=durma_nedeni,
            girdi_token=g_tok,
            cikti_token=c_tok,
            sure_ms=toplam_ms,
            maliyet_usd=maliyet,
            model=self.llm.model_adi,
            trace_id=trace.trace_id,
        )

    def analist_onayi_kaydet(self, istek: AnalystApprovalRequest) -> dict[str, Any]:
        """İnsan onayı (Human-in-the-loop) kararını denetim izine kaydeder."""
        t0 = time.perf_counter()
        trace = self.tracer.yeni_trace_baslat("insan_onayi", self.llm.model_adi, istek.analist_notu)
        kayit = {
            "trace_id": istek.trace_id,
            "onay_trace_id": trace.trace_id,
            "hisse_kodu": istek.hisse_kodu.upper(),
            "onaylandi_mi": istek.onaylandi_mi,
            "analist_notu": istek.analist_notu,
            "durum": "ONAYLANDI" if istek.onaylandi_mi else "REDDEDILDI",
        }
        self._onaylanan_raporlar[istek.trace_id] = kayit
        self.tracer.adim_ekle(
            trace,
            "analist_onay_kaydi",
            t0,
            durum="ok",
            hisse_kodu=kayit["hisse_kodu"],
            onay_durumu=kayit["durum"],
        )
        self.tracer.kaydet(trace)
        return kayit
