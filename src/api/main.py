"""KAP Analitik FastAPI Uygulaması ve REST API Uç Noktaları.

Bu modül, kurumsal web arayüzünü (`index.html`) ve JSON tabanlı REST API
uç noktalarını sunar. Tüm hatalar kullanıcıya anlaşılır Türkçe mesajlarla döner;
teknik stack-trace dışarı sızdırılmaz.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from src.api.dependencies import get_analysis_service
from src.domain.models import (
    AnalystApprovalRequest,
    ArchiveQueryResult,
    DisclosureAnalysisResponse,
)
from src.services.analysis_service import DisclosureAnalysisService

STATIK_DIZIN = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="KAP Analitik — BIST Özel Durum ve Finansal Etki Platformu",
    description=(
        "Borsa İstanbul (BIST) Kamuyu Aydınlatma Platformu bildirimleri için "
        "yapılandırılmış finansal analiz, ciro etki hesaplama ve kaynak referanslı arşiv sorgulama servisi."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://kap.yildirimkaan.com",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def guvenlik_basliklari_ekle(request: Request, call_next):
    """Tüm yanıtlara temel HTTP güvenlik başlıklarını ekler."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'"
    )
    return response


class BildirimAnalizIstegi(BaseModel):
    """Özel durum açıklaması analiz isteği modeli."""

    metin: str = Field(..., description="Analiz edilecek KAP bildirimi metni.")
    kaynak_bildirim_no: str = Field(
        default="KULLANICI-METNI",
        description="Varsa resmi KAP bildirim referans numarası.",
    )


class ArsivSorguIstegi(BaseModel):
    """Kurumsal bildirim arşivi sorgulama isteği modeli."""

    soru: str = Field(..., description="Doğal dilde finansal araştırma sorusu.")
    yontem: str = Field(default="hibrit", description="Arama yöntemi: hibrit, bm25, vektor.")
    hisse_filtresi: str | None = Field(default=None, description="İsteğe bağlı BIST hisse kodu filtresi.")
    max_adim: int | None = Field(default=None, description="Maksimum ajan adım sınırı.")
    max_usd: float | None = Field(default=None, description="Maksimum USD bütçe sınırı.")


class KurGuncellemeIstegi(BaseModel):
    """İstemci tarafı canlı döviz kuru senkronizasyon modeli."""

    kurlar: dict[str, float] = Field(..., description="USD, EUR, GBP döviz kurları.")
    kaynak: str = Field(default="Uluslararası Döviz Piyasası Canlı Kur", description="Kur veri kaynağı.")


@app.get("/saglik", tags=["Sistem"])
def saglik_kontrolu(
    servis: DisclosureAnalysisService = Depends(get_analysis_service),
) -> dict[str, Any]:
    """Sistemin çalışma durumunu, aktif model bilgisini ve derlem boyutunu döndürür."""
    return {
        "durum": "ok",
        "servis": "kap-analitik",
        "aktif_model": servis.llm.model_adi,
        "canli_api_bagli": servis.settings.canli_api_hazir_mi(),
        "derlem_bildirim_sayisi": len(servis.repo.tum_bildirimleri_getir()),
        "max_ajan_adimi": servis.settings.max_agent_steps,
        "max_istek_maliyeti_usd": servis.settings.max_cost_usd_per_request,
    }


@app.on_event("startup")
def acilista_canli_kap_yukle() -> None:
    """Sunucu açılır açılmaz resmi kap.org.tr bildirimlerini ve TCMB kurlarını senkronize eder."""
    try:
        servis = get_analysis_service()
        servis.repo.canli_piyasa_senkronize_et()
        servis.retrieval.indeksi_yenile()
    except Exception:
        pass


@app.get("/api/v1/bildirimler", tags=["Veri"])
def bildirimleri_listele(
    hisse: str | None = None,
    servis: DisclosureAnalysisService = Depends(get_analysis_service),
) -> dict[str, Any]:
    """Derlemde yer alan KAP bildirimlerini ve şirket finansal özetlerini listeler."""
    tum_bildirimler = servis.repo.tum_bildirimleri_getir()
    if hisse:
        kod = hisse.strip().upper()
        tum_bildirimler = [b for b in tum_bildirimler if str(b.get("hisse_kodu", "")).upper() == kod]

    return {
        "toplam": len(tum_bildirimler),
        "bildirimler": tum_bildirimler,
        "kur_kaynagi": servis.repo.kur_kaynagi,
        "son_guncelleme": servis.repo.son_senkronizasyon,
        "kurlar": {
            "USD": servis.repo.doviz_kuru_getir("USD"),
            "EUR": servis.repo.doviz_kuru_getir("EUR"),
            "GBP": servis.repo.doviz_kuru_getir("GBP"),
        },
    }


@app.get("/api/v1/bildirim-detay", tags=["Veri"])
def bildirim_detayi_getir(
    no: str,
    servis: DisclosureAnalysisService = Depends(get_analysis_service),
) -> dict[str, Any]:
    """Seçilen resmi KAP bildiriminin tam Türkçe metnini `kap.org.tr`'den anlık çeker."""
    kayit = servis.repo.bildirim_detayini_zenginlestir(no)
    if not kayit:
        raise HTTPException(status_code=404, detail="Bildirim bulunamadı.")
    return kayit


@app.post("/api/v1/piyasa-guncelle", tags=["Veri"])
def canli_piyasa_verilerini_guncelle(
    servis: DisclosureAnalysisService = Depends(get_analysis_service),
) -> dict[str, Any]:
    """TCMB günlük döviz kurlarını ve güncel BIST/KAP bildirimlerini canlı senkronize eder."""
    sonuc = servis.repo.canli_piyasa_senkronize_et()
    servis.retrieval.indeksi_yenile()
    return sonuc


@app.post("/api/v1/analiz", response_model=DisclosureAnalysisResponse, tags=["Analiz"])
def bildirim_analiz_et(
    istek: BildirimAnalizIstegi,
    servis: DisclosureAnalysisService = Depends(get_analysis_service),
) -> DisclosureAnalysisResponse:
    """Gönderilen KAP bildirimini analiz eder, şemayı doğrular ve ciro etkisini hesaplar."""
    try:
        return servis.bildirim_analiz_et(
            metin=istek.metin,
            kaynak_bildirim_no=istek.kaynak_bildirim_no,
        )
    except ValueError as hata:
        raise HTTPException(status_code=400, detail=str(hata)) from hata
    except Exception as beklenmeyen:
        raise HTTPException(
            status_code=500,
            detail="Bildirim analizi sırasında beklenmeyen bir sistem hatası oluştu.",
        ) from beklenmeyen


@app.post("/api/v1/sorgu", response_model=ArchiveQueryResult, tags=["Arşiv Sorgulama"])
def arsiv_sorgula(
    istek: ArsivSorguIstegi,
    servis: DisclosureAnalysisService = Depends(get_analysis_service),
) -> ArchiveQueryResult:
    """KAP bildirim arşivi üzerinde kaynak referanslı arama ve oran hesaplaması yapar."""
    try:
        return servis.arsiv_sorgula(
            soru=istek.soru,
            yontem=istek.yontem,
            hisse_filtresi=istek.hisse_filtresi,
            max_adim=istek.max_adim,
            max_usd=istek.max_usd,
        )
    except ValueError as hata:
        raise HTTPException(status_code=400, detail=str(hata)) from hata
    except Exception as beklenmeyen:
        raise HTTPException(
            status_code=500,
            detail="Arşiv sorgulaması sırasında beklenmeyen bir sistem hatası oluştu.",
        ) from beklenmeyen


@app.post("/api/v1/onay", tags=["Yönetişim"])
def analist_onayi(
    istek: AnalystApprovalRequest,
    servis: DisclosureAnalysisService = Depends(get_analysis_service),
) -> dict[str, Any]:
    """Analistin finansal raporu inceleyip onayladığını kayıt altına alır."""
    return servis.analist_onayi_kaydet(istek)


@app.get("/api/v1/izler", tags=["Gözlemlenebilirlik"])
def son_izleri_listele(
    limit: int = 20,
    servis: DisclosureAnalysisService = Depends(get_analysis_service),
) -> dict[str, Any]:
    """Son gerçekleştirilen işlemlerin denetim izlerini (trace) döndürür."""
    izler = servis.tracer.son_izleri_getir(limit=min(50, max(1, limit)))
    return {"toplam": len(izler), "izler": izler}


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def kurumsal_arayuz():
    """Kurumsal BIST/KAP Analiz Terminali web arayüzünü sunar."""
    index_dosyasi = STATIK_DIZIN / "index.html"
    if index_dosyasi.exists():
        return FileResponse(index_dosyasi)
    return HTMLResponse("<h1>KAP Analitik Servisi Çalışıyor</h1>")


@app.get("/static/styles.css", include_in_schema=False)
def statik_css():
    """Kurumsal arayüz CSS stil dosyasını sunar."""
    return FileResponse(STATIK_DIZIN / "styles.css", media_type="text/css")


@app.get("/static/app.js", include_in_schema=False)
def statik_js():
    """Kurumsal arayüz JavaScript istemci dosyasını sunar."""
    return FileResponse(STATIK_DIZIN / "app.js", media_type="application/javascript")
