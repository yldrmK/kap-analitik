"""Uygulama servislerinin bağımlılık enjeksiyonu (Dependency Injection) sağlayıcısı."""
from __future__ import annotations

from functools import lru_cache
from src.core.config import AppSettings
from src.core.tracing import TraceLogger
from src.infrastructure.model_client import OpenAICompatibleProvider
from src.infrastructure.repository import KAPDisclosureRepository
from src.infrastructure.retrieval import HybridRetrievalEngine
from src.services.analysis_service import DisclosureAnalysisService
from src.services.financial_tools import FinancialCalculatorService


@lru_cache(maxsize=1)
def get_analysis_service() -> DisclosureAnalysisService:
    """Tekil (Singleton) `DisclosureAnalysisService` örneğini bağımlılıklarıyla oluşturur.

    Returns:
        Yapılandırılmış `DisclosureAnalysisService` nesnesi.
    """
    settings = AppSettings.from_env()
    repo = KAPDisclosureRepository(
        kap_dosya_yolu=settings.kap_data_path,
        finans_dosya_yolu=settings.financials_data_path,
    )
    retrieval = HybridRetrievalEngine(repo=repo)
    calculator = FinancialCalculatorService(repo=repo)
    llm = OpenAICompatibleProvider(settings=settings, yedek_kullan=True)
    tracer = TraceLogger(dosya_yolu=settings.trace_log_path)

    return DisclosureAnalysisService(
        settings=settings,
        llm_provider=llm,
        retrieval_engine=retrieval,
        calculator=calculator,
        repository=repo,
        tracer=tracer,
    )
