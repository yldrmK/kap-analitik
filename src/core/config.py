"""Uygulama ortam değişkenleri ve merkezi yapılandırma yönetimi.

Bu modül, SOLID prensiplerinden Tek Sorumluluk İlkesine (SRP) uygun olarak
tüm ortam değişkenlerinin (.env) okunması, doğrulanması ve varsayılan değerlerin
sağlanmasından sorumludur.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJE_KOK_DIZINI = Path(__file__).resolve().parent.parent.parent


def _yerel_env_yukle(env_yolu: Path) -> None:
    """python-dotenv kurulu değilse .env dosyasını standart kütüphaneyle okur."""
    if not env_yolu.exists():
        return
    for satir in env_yolu.read_text(encoding="utf-8").splitlines():
        temiz = satir.strip()
        if not temiz or temiz.startswith("#") or "=" not in temiz:
            continue
        anahtar, deger = temiz.split("=", 1)
        anahtar = anahtar.strip()
        deger = deger.strip().strip("'").strip('"')
        if anahtar and anahtar not in os.environ:
            os.environ[anahtar] = deger


try:
    from dotenv import find_dotenv, load_dotenv
    load_dotenv(find_dotenv(usecwd=True), override=False)
except ImportError:
    _yerel_env_yukle(PROJE_KOK_DIZINI / ".env")


@dataclass(frozen=True)
class ModelFiyatBirimleri:
    """1 milyon token başına USD cinsinden girdi ve çıktı maliyet tablosu."""

    girdi_1m_usd: float
    cikti_1m_usd: float
    onbellek_girdi_1m_usd: float


VARSAYILAN_FIYAT_TABLOSU: dict[str, ModelFiyatBirimleri] = {
    "gemini-3.5-flash-lite": ModelFiyatBirimleri(0.075, 0.30, 0.018),
    "gemini-3.5-flash": ModelFiyatBirimleri(0.15, 0.60, 0.037),
    "openai/gpt-6-luna": ModelFiyatBirimleri(0.15, 0.60, 0.075),
    "deepseek/deepseek-v4.1-flash": ModelFiyatBirimleri(0.14, 0.28, 0.014),
    "llama-4-scout": ModelFiyatBirimleri(0.10, 0.30, 0.05),
    "qwen3.5:4b": ModelFiyatBirimleri(0.0, 0.0, 0.0),
    "sahte-model": ModelFiyatBirimleri(0.0, 0.0, 0.0),
}


@dataclass(frozen=True)
class AppSettings:
    """Uygulama genelinde kullanılan tip güvenli yapılandırma sınıfı.

    Attributes:
        llm_base_url: OpenAI uyumlu API uç noktası adresi.
        llm_api_key: Sağlayıcı API anahtarı (gizli).
        llm_model: Kullanılacak dil modeli kimliği.
        embed_base_url: Gömme (embedding) modeli API adresi.
        embed_api_key: Gömme modeli API anahtarı.
        embed_model: Gömme modeli adı.
        max_agent_steps: Ajan döngüsünün maksimum adım sayısı sınırı.
        max_cost_usd_per_request: Tek bir istek için izin verilen azami USD maliyeti.
        request_timeout_seconds: Ağ istekleri için zaman aşımı süresi.
        trace_log_path: İz (trace) kayıtlarının yazılacağı JSONL dosya yolu.
        kap_data_path: KAP bildirimleri veri setinin dosya yolu.
        financials_data_path: Şirket finansal verilerinin dosya yolu.
    """

    llm_base_url: str
    llm_api_key: str
    llm_model: str
    embed_base_url: str
    embed_api_key: str
    embed_model: str
    max_agent_steps: int = 4
    max_cost_usd_per_request: float = 0.01
    request_timeout_seconds: int = 30
    trace_log_path: Path = field(default_factory=lambda: PROJE_KOK_DIZINI / "izler" / "trace.jsonl")
    kap_data_path: Path = field(default_factory=lambda: PROJE_KOK_DIZINI / "data" / "kap_bildirimleri.json")
    financials_data_path: Path = field(default_factory=lambda: PROJE_KOK_DIZINI / "data" / "sirket_finansallari.json")

    @classmethod
    def from_env(cls) -> "AppSettings":
        """Ortam değişkenlerinden `AppSettings` nesnesi oluşturur.

        Önce standart `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` değişkenlerini okur;
        bunlar tanımlı değilse geriye dönük uyumluluk için `BASE_URL`, `API_KEY`, `MODEL`
        veya `GEMINI_API_KEY` değişkenlerine bakar.

        Returns:
            Yapılandırılmış `AppSettings` örneği.
        """
        base_url = (
            os.getenv("LLM_BASE_URL")
            or os.getenv("BASE_URL")
            or "https://generativelanguage.googleapis.com/v1beta/openai/"
        ).strip()

        api_key = (
            os.getenv("LLM_API_KEY")
            or os.getenv("API_KEY")
            or os.getenv("GEMINI_API_KEY")
            or ""
        ).strip()

        model = (
            os.getenv("LLM_MODEL")
            or os.getenv("MODEL")
            or os.getenv("GEMINI_MODEL")
            or "gemini-3.5-flash-lite"
        ).strip()

        embed_base = (os.getenv("EMBED_BASE_URL") or base_url).strip()
        embed_key = (os.getenv("EMBED_API_KEY") or api_key).strip()
        embed_model = (os.getenv("EMBED_MODEL") or "gemini-embedding-001").strip()

        max_steps = int(os.getenv("MAX_AGENT_STEPS", "4"))
        max_cost = float(os.getenv("MAX_COST_USD_PER_REQUEST", "0.01"))
        timeout = int(os.getenv("REQUEST_TIMEOUT_SECONDS", "30"))

        trace_rel = os.getenv("LOG_TRACE_PATH", "izler/trace.jsonl")
        trace_path = Path(trace_rel) if Path(trace_rel).is_absolute() else PROJE_KOK_DIZINI / trace_rel

        return cls(
            llm_base_url=base_url,
            llm_api_key=api_key,
            llm_model=model,
            embed_base_url=embed_base,
            embed_api_key=embed_key,
            embed_model=embed_model,
            max_agent_steps=max_steps,
            max_cost_usd_per_request=max_cost,
            request_timeout_seconds=timeout,
            trace_log_path=trace_path,
        )

    def canli_api_hazir_mi(self) -> bool:
        """Geçerli bir API anahtarının tanımlı olup olmadığını kontrol eder.

        Returns:
            Anahtar gerçek bir değere sahipse True, şablon değerindeyse veya boşsa False.
        """
        gecersiz_sablonlar = {
            "",
            "BURAYA_GEMINI_ANAHTARINIZ",
            "BURAYA_GEMINI_API_ANAHTARINIZI_YAZIN",
            "HOCANIN_VERDIGI_ANAHTAR",
            "sk-or-v1-BURAYA_OPENROUTER_ANAHTARINIZI_YAZIN",
            "gsk_BURAYA_GROQ_ANAHTARINIZI_YAZIN",
        }
        return self.llm_api_key not in gecersiz_sablonlar

    def maliyet_hesapla(self, girdi_token: int, cikti_token: int, onbellek_orani: float = 0.0) -> float:
        """Verilen token sayılarına göre çağrı maliyetini USD cinsinden hesaplar.

        Args:
            girdi_token: Girdi (prompt) token sayısı.
            cikti_token: Çıktı (completion) token sayısı.
            onbellek_orani: Önbellekten (prompt cache) karşılanan girdi oranı (0.0 - 1.0).

        Returns:
            Tahmini USD maliyeti.
        """
        birim = VARSAYILAN_FIYAT_TABLOSU.get(
            self.llm_model,
            ModelFiyatBirimleri(0.15, 0.60, 0.05),
        )
        onbellek_orani = max(0.0, min(1.0, onbellek_orani))
        normal_girdi = girdi_token * (1.0 - onbellek_orani)
        onbellek_girdi = girdi_token * onbellek_orani

        girdi_maliyet = (normal_girdi / 1_000_000) * birim.girdi_1m_usd + (
            (onbellek_girdi / 1_000_000) * birim.onbellek_girdi_1m_usd
        )
        cikti_maliyet = (cikti_token / 1_000_000) * birim.cikti_1m_usd
        return round(girdi_maliyet + cikti_maliyet, 7)
