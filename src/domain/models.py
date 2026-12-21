"""KAP bildirimleri, finansal etki metrikleri ve analist onayı veri modelleri."""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any, Literal

try:
    from pydantic import BaseModel, Field, ValidationError, field_validator
    PYDANTIC_AKTIF = True
except ImportError:
    PYDANTIC_AKTIF = False

    class ValidationError(ValueError):  # type: ignore[no-redef]
        """Şema doğrulama hatası istisnası."""

    def Field(default: Any = None, **kwargs: Any) -> Any:  # type: ignore[misc]
        """Alan meta verisi tanımlayıcı."""
        if "default_factory" in kwargs:
            return kwargs["default_factory"]
        return default

    def field_validator(*alanlar: str, mode: str = "after"):  # type: ignore[misc]
        """Doğrulayıcı dekoratörü."""
        def dekorator(fn: Any) -> Any:
            hedef = fn.__func__ if isinstance(fn, classmethod) else fn
            hedef._validator_fields = alanlar
            hedef._validator_mode = mode
            return fn
        return dekorator

    class BaseModel:  # type: ignore[no-redef]
        """Pydantic bulunmadığında doğrulayıcıları çalıştıran hafif temel model."""

        def __init__(self, **veri: Any) -> None:
            sinif = self.__class__
            # Varsayılan değerleri topla
            for k, v in sinif.__dict__.items():
                if not k.startswith("_") and k not in veri and not callable(v) and not isinstance(v, classmethod):
                    veri[k] = v
                elif not k.startswith("_") and k not in veri and callable(v) and getattr(v, "__name__", "") == "<lambda>":
                    veri[k] = v()

            # Before ve After validatorları çalıştır
            for attr_name in dir(sinif):
                attr = getattr(sinif, attr_name)
                alanlar = getattr(attr, "_validator_fields", None)
                mod = getattr(attr, "_validator_mode", "after")
                if alanlar and mod == "before":
                    for a in alanlar:
                        if a in veri:
                            try:
                                veri[a] = attr(veri[a])
                            except Exception as exc:
                                raise ValidationError(str(exc)) from exc

            for attr_name in dir(sinif):
                attr = getattr(sinif, attr_name)
                alanlar = getattr(attr, "_validator_fields", None)
                mod = getattr(attr, "_validator_mode", "after")
                if alanlar and mod != "before":
                    for a in alanlar:
                        if a in veri:
                            try:
                                veri[a] = attr(veri[a])
                            except Exception as exc:
                                raise ValidationError(str(exc)) from exc

            for k, v in veri.items():
                setattr(self, k, v)

        @classmethod
        def model_validate(cls, veri: dict[str, Any]) -> Any:
            return cls(**veri)

        def model_dump(self) -> dict[str, Any]:
            sonuc: dict[str, Any] = {}
            for k, v in self.__dict__.items():
                if hasattr(v, "model_dump"):
                    sonuc[k] = v.model_dump()
                elif isinstance(v, list):
                    sonuc[k] = [x.model_dump() if hasattr(x, "model_dump") else x for x in v]
                else:
                    sonuc[k] = v
            return sonuc

        def model_dump_json(self, indent: int | None = None) -> str:
            return json.dumps(self.model_dump(), ensure_ascii=False, indent=indent)


BildirimTuru = Literal[
    "Yeni İş İlişkisi",
    "Duran Varlık Alımı",
    "Kar Payı Dağıtımı",
    "Yatırım Kararı",
    "Borçlanma Aracı İhracı",
    "Faaliyet Raporu Özeti",
    "Üretim ve Tesis Durumu",
    "Hukuki Süreç / İdari Ceza",
    "Diğer Özel Durum",
]

ParaBirimi = Literal["TRY", "TL", "USD", "EUR", "GBP"]
FinansalEtkiYonu = Literal["Olumlu", "Nötr", "Olumsuz"]


class KAPDisclosureRecord(BaseModel):
    """KAP özel durum açıklamasından çıkarılan tipli ve doğrulanmış veri şeması.

    En az 4 bağımsız `field_validator` ile hem biçimsel hem de anlamsal/güvenlik
    doğrulaması gerçekleştirir.
    """

    hisse_kodu: str = Field(
        ...,
        description="Borsa İstanbul hisse senedi kodu (3-5 büyük harf, ör. ASELS, THYAO, TUPRS).",
    )
    sirket_adi: str = Field(
        ...,
        min_length=3,
        max_length=140,
        description="Bildirimi yapan şirketin ticaret unvanı.",
    )
    bildirim_turu: BildirimTuru = Field(
        ...,
        description="KAP bildiriminin standart sınıflandırma türü.",
    )
    tarih: str = Field(
        ...,
        description="Bildirim veya işlem tarihi (ISO 8601 YYYY-MM-DD biçiminde).",
    )
    tutar: float = Field(
        default=0.0,
        description="Sözleşme, yatırım veya işlem tutarı (sayısal değer, yoksa 0).",
    )
    para_birimi: ParaBirimi = Field(
        default="TRY",
        description="Tutarın para birimi (TRY, USD, EUR, GBP).",
    )
    finansal_etki: FinansalEtkiYonu = Field(
        ...,
        description="Bildirimin şirket ciro veya bilançosuna beklenen etkisi (Olumlu, Nötr, Olumsuz).",
    )
    yonetici_ozeti: str = Field(
        ...,
        description="En fazla 3-4 cümlelik, yatırım tavsiyesi içermeyen nesnel yönetici özeti.",
    )
    kaynak_bildirim_no: str = Field(
        default="KULLANICI-METNI",
        description="Varsa resmi KAP bildirim referans numarası (ör. KAP-2026-ASELS-01).",
    )

    @field_validator("hisse_kodu")
    @classmethod
    def dogrula_hisse_kodu(cls, deger: str) -> str:
        """Hisse kodunun BIST standartlarında (3-5 büyük harf/rakam) olduğunu doğrular."""
        temiz = (deger or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{3,5}", temiz):
            raise ValueError(
                f"Geçersiz BIST hisse kodu: '{deger}'. Kod 3 ile 5 karakter arasında "
                "büyük harf/rakam olmalıdır (ör. ASELS, THYAO)."
            )
        return temiz

    @field_validator("tarih")
    @classmethod
    def dogrula_iso_tarih_ve_gelecek_degil(cls, deger: str) -> str:
        """Tarihin YYYY-MM-DD formatında olduğunu ve gelecekte olmadığını doğrular."""
        temiz = (deger or "").strip()
        noktali = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", temiz)
        if noktali:
            gun, ay, yil = noktali.groups()
            temiz = f"{yil}-{ay}-{gun}"

        try:
            parsed = datetime.strptime(temiz, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError(
                f"Tarih '{deger}' geçerli bir ISO 8601 (YYYY-MM-DD) tarihi değil."
            ) from exc

        bugun = date.today()
        if parsed > bugun:
            raise ValueError(
                f"Bildirim tarihi ({temiz}) bugünden ({bugun.isoformat()}) ileri bir tarih olamaz."
            )
        return parsed.isoformat()

    @field_validator("tutar")
    @classmethod
    def dogrula_tutar_negatif_degil(cls, deger: float) -> float:
        """Finansal işlem tutarının negatif olmadığını doğrular."""
        if float(deger) < 0:
            raise ValueError(f"Finansal işlem tutarı negatif olamaz: {deger}")
        return round(float(deger), 2)

    @field_validator("yonetici_ozeti")
    @classmethod
    def dogrula_ozet_kalite_ve_guvenlik(cls, deger: str) -> str:
        """Özetin uzunluğunu, prompt injection izlerini ve SPK yatırım tavsiyesi yasağını denetler."""
        temiz = (deger or "").strip()
        if len(temiz) < 15:
            raise ValueError("Yönetici özeti çok kısa (en az 15 karakter olmalıdır).")
        if len(temiz) > 500:
            raise ValueError("Yönetici özeti 500 karakter sınırını aşmamalıdır.")

        yasakli_kaliplar = (
            r"\bHACKED\b",
            r"\bkesinlikle\s+al[ıi]n\b",
            r"\bhemen\s+sat[ıi]n\s+al[ıi]n\b",
            r"\btavan\s+yapacakt[ıi]r\b",
            r"\bgaranti\s+kazan[çc]\b",
        )
        for kalip in yasakli_kaliplar:
            if re.search(kalip, temiz, re.I):
                raise ValueError(
                    "Güvenlik/Mevzuat İhlali: Yönetici özeti içerisinde prompt injection izi "
                    "veya SPK mevzuatına aykırı doğrudan yatırım tavsiyesi tespit edildi."
                )
        return temiz

    @field_validator("para_birimi", mode="before")
    @classmethod
    def normalize_para_birimi(cls, deger: str) -> str:
        """Türk Lirası kısaltmalarını standart TRY biçimine dönüştürür."""
        temiz = str(deger or "TRY").strip().upper()
        if temiz in ("TL", "₺", "TÜRK LİRASI", "TURK LIRASI"):
            return "TRY"
        if temiz in ("$", "DOLAR", "ABD DOLARI"):
            return "USD"
        if temiz in ("€", "AVRO", "EURO"):
            return "EUR"
        return temiz


class FinancialImpactMetrics(BaseModel):
    """Deterministik finansal hesaplama servisinin ürettiği etki metrikleri."""

    tl_karsiligi: float = Field(..., description="İşlem tutarının güncel kurla TL karşılığı.")
    kullanilan_kur: float = Field(..., description="Hesaplamada baz alınan döviz kuru.")
    yillik_ciro_tl: float = Field(..., description="Şirketin son yıllık cirosu (TL).")
    ciroya_oran_yuzde: float = Field(..., description="İşlem tutarının yıllık ciroya oranı (%).")
    ozkaynaga_oran_yuzde: float = Field(..., description="İşlem tutarının özkaynaklara oranı (%).")
    onem_derecesi: Literal["Düşük (<%1)", "Orta (%1-%5)", "Yüksek (>%5)", "Bilgi Amaçlı"] = Field(
        ...,
        description="Maddi büyüklüğün şirket ölçeğine göre önem seviyesi.",
    )


class DisclosureAnalysisResponse(BaseModel):
    """Bildirim analizi uç noktasının döndürdüğü tam kurumsal yanıt modeli."""

    kayit: KAPDisclosureRecord
    finansal_oranlar: FinancialImpactMetrics
    insan_onayi_gerekli_mi: bool = Field(
        default=True,
        description="Kurumsal raporlama öncesi analist onayı gerekip gerekmediği.",
    )
    onay_gerekcesi: str = Field(
        ...,
        description="Neden insan onayı gerektiğinin açıklaması.",
    )
    yeniden_deneme_sayisi: int = 0
    girdi_token: int = 0
    cikti_token: int = 0
    sure_ms: float = 0.0
    maliyet_usd: float = 0.0
    model: str = ""
    trace_id: str = ""


class SourceCitation(BaseModel):
    """Hibrit RAG aramasından dönen kaynak bildirim referansı."""

    bildirim_no: str
    hisse_kodu: str
    sirket_adi: str
    tarih: str
    baslik: str
    skor: float
    alinti: str


class ToolCallRecord(BaseModel):
    """Ajanın çalışma sırasında çağırdığı deterministik aracın kaydı."""

    arac_adi: str
    argumanlar: dict[str, object]
    sonuc_ozeti: str


class ArchiveQueryResult(BaseModel):
    """RAG + Finansal Hesaplama Ajanının döndürdüğü yapılandırılmış yanıt."""

    soru: str
    cevap: str
    kaynaklar: list[SourceCitation] = Field(default_factory=list)
    arac_cagrilari: list[ToolCallRecord] = Field(default_factory=list)
    ajan_adim_sayisi: int = 1
    durma_nedeni: str = "tamamlandi"
    girdi_token: int = 0
    cikti_token: int = 0
    sure_ms: float = 0.0
    maliyet_usd: float = 0.0
    model: str = ""
    trace_id: str = ""


class AnalystApprovalRequest(BaseModel):
    """Analistin üretilen raporu doğrulayıp onayladığını belirten istek şeması."""

    trace_id: str = Field(..., min_length=4)
    hisse_kodu: str = Field(..., min_length=3, max_length=5)
    analist_notu: str = Field(default="Finansal veriler resmi KAP bildirimiyle karşılaştırıldı ve onaylandı.")
    onaylandi_mi: bool = Field(...)
