"""Gözlemlenebilirlik (Observability) ve denetim izi (Audit Trace) modülü.

Her analiz ve sorgu işleminin alt adımlarını (span), gecikme sürelerini (ms),
token tüketimini ve USD maliyetini yerel JSONL dosyasına kaydeder.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class TraceSpan:
    """Tek bir işlem adımının (span) ölçüm kaydı."""

    adim_adi: str
    durum: str
    sure_ms: float
    detay: dict[str, Any] = field(default_factory=dict)


@dataclass
class TraceKaydi:
    """Uçtan uca bir kullanıcı isteğinin iz (trace) kaydı."""

    trace_id: str
    zaman_damgasi: str
    islem_turu: str
    model: str
    girdi_ozeti: str
    girdi_token: int = 0
    cikti_token: int = 0
    toplam_sure_ms: float = 0.0
    maliyet_usd: float = 0.0
    durum: str = "basarili"
    adimlar: list[TraceSpan] = field(default_factory=list)


class TraceLogger:
    """Uygulama içi işlem adımlarını kaydeden ve sorgulayan izleyici sınıfı."""

    MAX_KAYIT_SAYISI: int = 1000

    def __init__(self, dosya_yolu: Path) -> None:
        """TraceLogger örneğini başlatır.

        Args:
            dosya_yolu: İzlerin kaydedileceği JSONL dosyasının tam yolu.
        """
        self.dosya_yolu = dosya_yolu
        self.dosya_yolu.parent.mkdir(parents=True, exist_ok=True)
        self._kilit = threading.Lock()

    def yeni_trace_baslat(self, islem_turu: str, model: str, girdi_metni: str) -> TraceKaydi:
        """Yeni bir iz kaydı nesnesi oluşturur.

        Args:
            islem_turu: İşlemin kategorisi ('bildirim_analizi', 'arsiv_sorgusu', 'guvenlik_reddi').
            model: Aktif dil modeli adı.
            girdi_metni: Kullanıcının gönderdiği metin (ilk 120 karakteri saklanır).

        Returns:
            Başlatılmış `TraceKaydi` nesnesi.
        """
        kisa_girdi = girdi_metni.strip().replace("\n", " ")[:120]
        return TraceKaydi(
            trace_id=f"tr-{uuid.uuid4().hex[:10]}",
            zaman_damgasi=datetime.now(timezone.utc).isoformat(),
            islem_turu=islem_turu,
            model=model,
            girdi_ozeti=kisa_girdi,
        )

    def adim_ekle(
        self,
        kayit: TraceKaydi,
        adim_adi: str,
        baslangic_zamani: float,
        durum: str = "ok",
        **detay: Any,
    ) -> None:
        """Mevcut iz kaydına tamamlanan bir alt adım (span) ekler.

        Args:
            kayit: Güncellenecek `TraceKaydi`.
            adim_adi: Span adı (ör. 'girdi_kontrolu', 'hibrit_rag', 'arac_cagrisi', 'llm_cagrisi').
            baslangic_zamani: `time.perf_counter()` ile alınan başlangıç zamanı.
            durum: Adım sonucu ('ok', 'uyari', 'hata').
            **detay: Adıma ait ek metrik veya parametreler.
        """
        gecen_ms = round((time.perf_counter() - baslangic_zamani) * 1000.0, 2)
        kayit.adimlar.append(
            TraceSpan(
                adim_adi=adim_adi,
                durum=durum,
                sure_ms=gecen_ms,
                detay=detay,
            )
        )

    def kaydet(self, kayit: TraceKaydi) -> dict[str, Any]:
        """İz kaydını tamamlar ve JSONL dosyasına iş-parçacığı güvenli (thread-safe) biçimde yazar.

        Args:
            kayit: Kaydedilecek `TraceKaydi` nesnesi.

        Returns:
            Sözlük (dict) formatına çevrilmiş iz verisi.
        """
        if kayit.toplam_sure_ms <= 0 and kayit.adimlar:
            kayit.toplam_sure_ms = round(sum(a.sure_ms for a in kayit.adimlar), 2)

        veri = asdict(kayit)
        satir_metni = json.dumps(veri, ensure_ascii=False) + "\n"

        with self._kilit:
            with self.dosya_yolu.open("a", encoding="utf-8") as f:
                f.write(satir_metni)

            # Uzun süreli Home Server çalışmasında dosya boyutunu dengede tut
            try:
                if self.dosya_yolu.stat().st_size > 2_000_000:
                    son_satirlar = deque(
                        self.dosya_yolu.read_text(encoding="utf-8").splitlines(),
                        maxlen=self.MAX_KAYIT_SAYISI,
                    )
                    self.dosya_yolu.write_text("\n".join(son_satirlar) + "\n", encoding="utf-8")
            except OSError:
                pass

        return veri

    def son_izleri_getir(self, limit: int = 15) -> list[dict[str, Any]]:
        """Kaydedilmiş son N iz kaydını yeniden eskiye doğru döndürür.

        Args:
            limit: Döndürülecek maksimum kayıt sayısı.

        Returns:
            İz kayıtları listesi.
        """
        with self._kilit:
            if not self.dosya_yolu.exists():
                return []
            with self.dosya_yolu.open("r", encoding="utf-8") as f:
                son_kuyruk = deque((s.strip() for s in f if s.strip()), maxlen=max(1, limit))

        sonuc: list[dict[str, Any]] = []
        for satir in reversed(son_kuyruk):
            try:
                sonuc.append(json.loads(satir))
            except json.JSONDecodeError:
                continue
        return sonuc
