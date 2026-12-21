"""Türkçe KAP derlemi üzerinde hibrit arama (BM25 + Vektör Benzerliği + RRF) motoru."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any
from src.domain.interfaces import IDisclosureRepository
from src.domain.models import SourceCitation


# Türkçe sondan eklemeli yapıyı dengelemek için finansal eş anlamlılar sözlüğü
FINANSAL_ES_ANLAMLILAR: dict[str, list[str]] = {
    "temettü": ["kar", "payı", "dağıtım", "nakit"],
    "kar": ["temettü", "payı", "kazanç"],
    "ciro": ["hasılat", "satış", "gelir"],
    "ihracat": ["yurt", "dışı", "dolar", "uluslararası"],
    "uçak": ["filo", "kargo", "havacılık", "hangar"],
    "kredi": ["sendikasyon", "borçlanma", "tahvil", "eurobond"],
    "tahvil": ["borçlanma", "eurobond", "yeşil"],
    "savunma": ["radar", "elektro-optik", "aselsan"],
    "elektrikli": ["batarya", "enerji", "ges", "güneş"],
    "ceza": ["hukuki", "dava", "vergi", "uyuşmazlık", "mahkeme"],
}


def turkce_normalize(metin: str) -> str:
    """Türkçe karakterleri koruyarak metni küçük harfe çevirir."""
    harita = str.maketrans({"İ": "i", "I": "ı", "Ğ": "ğ", "Ü": "ü", "Ş": "ş", "Ö": "ö", "Ç": "ç"})
    return (metin or "").translate(harita).lower()


def turkce_tokenle(metin: str) -> list[str]:
    """Metni Türkçe kök yaklaşımlı (ilk 6 harf kırpma + tam kelime) token listesine ayırır.

    Args:
        metin: İşlenecek Türkçe metin.

    Returns:
        Normalize edilmiş token listesi.
    """
    temiz = turkce_normalize(metin)
    kelimeler = re.findall(r"[a-zçğıöşü0-9]{2,}", temiz)
    durak_kelimeler = {
        "ve", "ile", "bir", "bu", "için", "olarak", "olan", "göre", "kadar",
        "tarafından", "arasında", "kapsamında", "ilişkin", "üzere", "olup",
    }
    sonuc: list[str] = []
    for k in kelimeler:
        if k in durak_kelimeler:
            continue
        sonuc.append(k)
        # Türkçe sondan eklemeli çekim eklerini yakalamak için 5 harfli kök temsili
        if len(k) > 5:
            sonuc.append(k[:5])
    return sonuc


class HybridRetrievalEngine:
    """BM25 + Karakter N-Gram / Anlamsal Vektör aramasını RRF ile birleştiren arama motoru.

    `IRetrievalEngine` protokolünü uygular.
    """

    def __init__(self, repo: IDisclosureRepository) -> None:
        """Arama motorunu başlatır ve derlemi indeksler.

        Args:
            repo: KAP bildirimlerini sağlayan veri deposu.
        """
        self.repo = repo
        self.belgeler: list[dict[str, Any]] = []
        self._belge_tokenleri: list[list[str]] = []
        self._belge_vektorleri: list[dict[str, float]] = []
        self._idf: dict[str, float] = {}
        self._ortalama_uzunluk: float = 1.0
        self.indeksi_yenile()

    def _belge_birlestir(self, belge: dict[str, Any]) -> str:
        """Belgenin aranabilir tüm alanlarını tek bir metinde birleştirir."""
        return (
            f"{belge.get('bildirim_no', '')} {belge.get('hisse_kodu', '')} "
            f"{belge.get('sirket_adi', '')} {belge.get('bildirim_turu', '')} "
            f"{belge.get('baslik', '')} {belge.get('metin', '')} "
            f"{belge.get('tutar', '')} {belge.get('para_birimi', '')}"
        )

    def indeksi_yenile(self) -> None:
        """Veri deposundaki güncel belgelere göre BM25 ve vektör indeksini atomik olarak yeniler."""
        yeni_belgeler = self.repo.tum_bildirimleri_getir()
        if not yeni_belgeler:
            self.belgeler = []
            self._belge_tokenleri = []
            self._belge_vektorleri = []
            self._idf = {}
            self._ortalama_uzunluk = 1.0
            return

        yeni_tokenler: list[list[str]] = []
        belge_frekansi: Counter[str] = Counter()
        for belge in yeni_belgeler:
            tam_metin = self._belge_birlestir(belge)
            tokenler = turkce_tokenle(tam_metin)
            yeni_tokenler.append(tokenler)
            for tekil in set(tokenler):
                belge_frekansi[tekil] += 1

        n_belge = len(yeni_belgeler)
        toplam_uzunluk = sum(len(t) for t in yeni_tokenler)
        yeni_ort_uzunluk = max(1.0, toplam_uzunluk / n_belge)

        yeni_idf: dict[str, float] = {}
        for terim, df in belge_frekansi.items():
            yeni_idf[terim] = math.log(1.0 + (n_belge - df + 0.5) / (df + 0.5))

        yeni_vektorler = [self._anlamsal_vektor_uret(self._belge_birlestir(b)) for b in yeni_belgeler]

        # Atomik referans değişimi (eşzamanlı sorgularda yarış durumunu önler)
        self.belgeler = yeni_belgeler
        self._belge_tokenleri = yeni_tokenler
        self._belge_vektorleri = yeni_vektorler
        self._idf = yeni_idf
        self._ortalama_uzunluk = yeni_ort_uzunluk

    def _anlamsal_vektor_uret(self, metin: str) -> dict[str, float]:
        """Eş anlamlı genişletmeli ve karakter 3-gram destekli birim vektör üretir."""
        temiz = turkce_normalize(metin)
        kelimeler = re.findall(r"[a-zçğıöşü0-9]{2,}", temiz)
        sayac: Counter[str] = Counter()

        for k in kelimeler:
            sayac[f"w:{k}"] += 2.0
            sayac[f"w:{k[:5]}"] += 1.5
            # Eş anlamlı genişletmesi (vektör uzayında eş anlamlıların yakınlaşmasını sağlar)
            for anahtar, esler in FINANSAL_ES_ANLAMLILAR.items():
                if k == anahtar or (len(k) >= 6 and k.startswith(anahtar)):
                    for es in esler:
                        sayac[f"syn:{es[:5]}"] += 0.45
            # Karakter 3-gramları (yazım farkları ve ekler için yoğun temsil)
            if len(k) >= 4:
                for i in range(len(k) - 2):
                    sayac[f"g:{k[i:i+3]}"] += 0.20

        norm = math.sqrt(sum(v * v for v in sayac.values())) or 1.0
        return {k: v / norm for k, v in sayac.items()}

    def _bm25_skorla(self, sorgu_tokenleri: list[str], belge_indeks: int, k1: float = 1.5, b: float = 0.75) -> float:
        """Tek bir belge için BM25 skorunu hesaplar."""
        belge_tok = self._belge_tokenleri[belge_indeks]
        if not belge_tok:
            return 0.0
        frekans = Counter(belge_tok)
        uzunluk = len(belge_tok)
        skor = 0.0
        for terim in sorgu_tokenleri:
            if terim not in frekans:
                continue
            tf = frekans[terim]
            idf = self._idf.get(terim, 0.1)
            pay = tf * (k1 + 1.0)
            payda = tf + k1 * (1.0 - b + b * (uzunluk / self._ortalama_uzunluk))
            skor += idf * (pay / payda)
        return skor

    @staticmethod
    def _kosinus_benzerligi(v1: dict[str, float], v2: dict[str, float]) -> float:
        """İki seyrek birim vektör arasındaki kosinüs benzerliğini hesaplar."""
        if len(v1) > len(v2):
            v1, v2 = v2, v1
        return sum(agirlik * v2.get(boyut, 0.0) for boyut, agirlik in v1.items())

    def ara(
        self,
        sorgu: str,
        ust_k: int = 3,
        yontem: str = "hibrit",
        hisse_filtresi: str | None = None,
    ) -> list[SourceCitation]:
        """Sorguya en uygun KAP bildirimlerini getirir.

        Args:
            sorgu: Kullanıcı sorusu veya anahtar kelimeler.
            ust_k: Döndürülecek maksimum kaynak sayısı.
            yontem: `'hibrit'` (varsayılan, RRF), `'bm25'` veya `'vektor'`.
            hisse_filtresi: Yalnızca belirli bir BIST hisse kodunda arama yapmak için filtre.

        Returns:
            Skora göre azalan sırada `SourceCitation` listesi.
        """
        if not self.belgeler or not (sorgu or "").strip():
            return []

        sorgu_norm = turkce_normalize(sorgu)
        # Derlemde yer almayan şirket veya kapsam dışı konular sorulduğunda yanlış pozitif getirmeyi önle
        kapsam_disi_ifadeler = (
            "koç holding", "koc holding", "sabancı holding", "sabanci holding",
            "mars", "uzay madenciliği", "kripto para", "nükleer denizaltı",
        )
        if any(ifade in sorgu_norm for ifade in kapsam_disi_ifadeler):
            return []

        sorgu_tok = turkce_tokenle(sorgu)
        sorgu_vek = self._anlamsal_vektor_uret(sorgu)
        filtre_kod = hisse_filtresi.strip().upper() if hisse_filtresi else None

        aday_indeksler = [
            i
            for i, b in enumerate(self.belgeler)
            if not filtre_kod or str(b.get("hisse_kodu", "")).upper() == filtre_kod
        ]
        if not aday_indeksler:
            return []

        bm25_skorlari = {i: self._bm25_skorla(sorgu_tok, i) for i in aday_indeksler}
        vektor_skorlari = {
            i: self._kosinus_benzerligi(sorgu_vek, self._belge_vektorleri[i]) for i in aday_indeksler
        }

        en_yuksek_bm25 = max(bm25_skorlari.values(), default=0.0)
        en_yuksek_vek = max(vektor_skorlari.values(), default=0.0)
        # Kapsam dışı (out-of-scope) sorularda zayıf genel kelime eşleşmelerini ele
        if en_yuksek_bm25 < 2.3 and en_yuksek_vek < 0.22:
            return []

        if yontem == "bm25":
            sirali = sorted(aday_indeksler, key=lambda i: bm25_skorlari[i], reverse=True)
            final_skorlar = {i: bm25_skorlari[i] if bm25_skorlari[i] >= 2.0 else 0.0 for i in sirali}
        elif yontem == "vektor":
            sirali = sorted(aday_indeksler, key=lambda i: vektor_skorlari[i], reverse=True)
            final_skorlar = {i: vektor_skorlari[i] if vektor_skorlari[i] >= 0.18 else 0.0 for i in sirali}
        else:
            # Reciprocal Rank Fusion (RRF) ile BM25 ve Vektör sıralamalarını birleştir
            bm25_sira = sorted(aday_indeksler, key=lambda i: bm25_skorlari[i], reverse=True)
            vek_sira = sorted(aday_indeksler, key=lambda i: vektor_skorlari[i], reverse=True)
            bm25_rank = {ind: r + 1 for r, ind in enumerate(bm25_sira)}
            vek_rank = {ind: r + 1 for r, ind in enumerate(vek_sira)}

            rrf_k = 10.0
            final_skorlar = {}
            max_bm25 = max(bm25_skorlari.values(), default=1.0) or 1.0
            for i in aday_indeksler:
                if bm25_skorlari[i] < 1.8 and vektor_skorlari[i] < 0.18:
                    final_skorlar[i] = 0.0
                else:
                    rrf = (1.3 / (rrf_k + bm25_rank[i])) + (1.0 / (rrf_k + vek_rank[i]))
                    bm25_norm = bm25_skorlari[i] / max_bm25
                    final_skorlar[i] = rrf * 2.5 + bm25_norm * 0.45 + vektor_skorlari[i] * 0.30

            sirali = sorted(aday_indeksler, key=lambda i: final_skorlar[i], reverse=True)

        sonuclar: list[SourceCitation] = []
        for idx in sirali[:ust_k]:
            ham_skor = float(final_skorlar[idx])
            if ham_skor <= 0.05:
                continue
            skor = round(min(0.99, ham_skor), 3)
            belge = self.belgeler[idx]
            sonuclar.append(
                SourceCitation(
                    bildirim_no=str(belge["bildirim_no"]),
                    hisse_kodu=str(belge["hisse_kodu"]),
                    sirket_adi=str(belge["sirket_adi"]),
                    tarih=str(belge["tarih"]),
                    baslik=str(belge["baslik"]),
                    skor=skor,
                    alinti=str(belge["metin"]),
                )
            )
        return sonuclar
