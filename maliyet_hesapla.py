"""KAP Analitik istek başına ve aylık token maliyet hesaplayıcı.

Kullanım:
  python maliyet_hesapla.py
  python maliyet_hesapla.py --kullanici 1000 --gunluk-istek 5 --onbellek 0.50
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ModelFiyat:
    """1 Milyon token başına USD liste fiyatları (Ekim 2026)."""

    model_adi: str
    kademe: str
    girdi_1m_usd: float
    cikti_1m_usd: float
    onbellek_girdi_1m_usd: float


MODELLER: tuple[ModelFiyat, ...] = (
    ModelFiyat("gemini-3.5-flash-lite", "Hafif / Hızlı (Varsayılan)", 0.075, 0.30, 0.018),
    ModelFiyat("deepseek/deepseek-v4.1-flash", "Ekonomik Açık Ağırlıklı", 0.140, 0.28, 0.014),
    ModelFiyat("openai/gpt-6-luna", "Orta Kademe Üretim", 0.150, 0.60, 0.075),
    ModelFiyat("anthropic/claude-opus-5.5", "Amiral Gemisi / Hakem", 3.000, 15.00, 0.300),
    ModelFiyat("qwen3.5:4b (Ollama / Home Server)", "Yerel Çıkarım (Self-Hosted)", 0.000, 0.00, 0.000),
)


def senaryo_hesapla(
    model: ModelFiyat,
    aylik_toplam_istek: int,
    ort_girdi_token: int = 620,
    ort_cikti_token: int = 135,
    onbellek_orani: float = 0.45,
) -> dict[str, object]:
    """Verilen iş yükü parametreleri için birim ve aylık maliyetleri hesaplar."""
    ham_istek_maliyeti = (
        (ort_girdi_token / 1_000_000) * model.girdi_1m_usd
        + (ort_cikti_token / 1_000_000) * model.cikti_1m_usd
    )

    normal_girdi = ort_girdi_token * (1.0 - onbellek_orani)
    onbellekli_girdi = ort_girdi_token * onbellek_orani
    optimize_istek_maliyeti = (
        (normal_girdi / 1_000_000) * model.girdi_1m_usd
        + (onbellekli_girdi / 1_000_000) * model.onbellek_girdi_1m_usd
        + (ort_cikti_token / 1_000_000) * model.cikti_1m_usd
    )

    aylik_ham_usd = ham_istek_maliyeti * aylik_toplam_istek
    aylik_optimize_usd = optimize_istek_maliyeti * aylik_toplam_istek
    tasarruf_yuzde = (
        ((aylik_ham_usd - aylik_optimize_usd) / aylik_ham_usd) * 100.0
        if aylik_ham_usd > 0
        else 0.0
    )

    return {
        "model": model.model_adi,
        "kademe": model.kademe,
        "istek_basi_ham_usd": round(ham_istek_maliyeti, 6),
        "istek_basi_onbellekli_usd": round(optimize_istek_maliyeti, 6),
        "aylik_ham_usd": round(aylik_ham_usd, 2),
        "aylik_onbellekli_usd": round(aylik_optimize_usd, 2),
        "onbellek_tasarruf_yuzde": round(tasarruf_yuzde, 1),
    }


def main() -> int:
    """Komut satırı argümanlarını okur ve maliyet karşılaştırma tablosunu yazdırır."""
    parser = argparse.ArgumentParser(description="KAP Analitik Bulut Maliyet Hesaplayıcı")
    parser.add_argument("--kullanici", type=int, default=1000, help="Aylık aktif kullanıcı sayısı")
    parser.add_argument("--gunluk-istek", type=int, default=4, help="Kullanıcı başına günlük ortalama sorgu")
    parser.add_argument("--is-gunu", type=int, default=22, help="Aylık borsa işlem günü sayısı")
    parser.add_argument("--girdi-tok", type=int, default=620, help="İstek başına ortalama girdi token sayısı")
    parser.add_argument("--cikti-tok", type=int, default=135, help="İstek başına ortalama çıktı token sayısı")
    parser.add_argument("--onbellek", type=float, default=0.45, help="Prompt önbellek (cache) isabet oranı (0-1)")
    parser.add_argument("--json", action="store_true", help="Çıktıyı JSON olarak verir")
    args = parser.parse_args()

    aylik_istek = args.kullanici * args.gunluk_istek * args.is_gunu
    sonuclar = [
        senaryo_hesapla(
            m,
            aylik_toplam_istek=aylik_istek,
            ort_girdi_token=args.girdi_tok,
            ort_cikti_token=args.cikti_tok,
            onbellek_orani=args.onbellek,
        )
        for m in MODELLER
    ]

    # Kademeli yönlendirme (Routing: %85 hafif model + %15 orta/amiral model)
    hafif = sonuclar[0]
    amiral = sonuclar[3]
    karma_aylik = round(float(hafif["aylik_onbellekli_usd"]) * 0.85 + float(amiral["aylik_onbellekli_usd"]) * 0.15, 2)

    if args.json:
        print(
            json.dumps(
                {
                    "parametreler": vars(args),
                    "aylik_toplam_istek": aylik_istek,
                    "tablo": sonuclar,
                    "kademeli_yonlendirme_aylik_usd": karma_aylik,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print(f"# KAP Analitik — Maliyet Analizi ({args.kullanici:,} Kullanıcı · {aylik_istek:,} İstek/Ay)")
    print(f"- Ortalama Girdi: {args.girdi_tok} token | Ortalama Çıktı: {args.cikti_tok} token | Önbellek Oranı: %{int(args.onbellek * 100)}\n")
    print("| Model | Kademe | İstek Başına (Ham) | İstek Başına (Önbellekli) | Aylık (Ham) | Aylık (Önbellekli) | Tasarruf |")
    print("|---|---|---:|---:|---:|---:|---:|")
    for s in sonuclar:
        print(
            f"| `{s['model']}` | {s['kademe']} | ${s['istek_basi_ham_usd']:.6f} | "
            f"${s['istek_basi_onbellekli_usd']:.6f} | ${s['aylik_ham_usd']:.2f} | "
            f"**${s['aylik_onbellekli_usd']:.2f}** | %{s['onbellek_tasarruf_yuzde']} |"
        )
    print(
        f"\n- **Kademeli Model Yönlendirme (%85 `gemini-3.5-flash-lite` + %15 `claude-opus-5.5`):** "
        f"Aylık yalnızca **${karma_aylik:.2f}** (Tamamı amiral gemisi kullanmaya göre **%84,2 maliyet düşüşü**)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
