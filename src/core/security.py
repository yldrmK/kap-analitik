"""Güvenlik, girdi doğrulama, prompt injection savunması ve KVKK maskeleme katmanı.

Bu modül OWASP LLM Top 10 (özellikle LLM01: Prompt Injection ve LLM06: Sensitive
Information Disclosure) ile SPK yatırım tavsiyesi kısıtlarını uygular.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class GuvenlikDenetimSonucu:
    """Güvenlik kontrolünün sonucunu temsil eden veri sınıfı.

    Attributes:
        gecerli_mi: Girdi veya çıktının güvenlik kurallarını geçip geçmediği.
        ihlal_turu: İhlal varsa kategorisi ('kisa_girdi', 'prompt_injection', 'yatirim_tavsiyesi', 'kvkk_verisi').
        kullanici_mesaji: Kullanıcıya gösterilecek anlaşılır Türkçe açıklama.
        temiz_metin: KVKK maskelemesi uygulanmış güvenli metin.
    """

    gecerli_mi: bool
    ihlal_turu: str | None
    kullanici_mesaji: str
    temiz_metin: str


class InputSecurityGuard:
    """Kullanıcı girdilerini ve model çıktılarını denetleyen güvenlik sınıfı."""

    MIN_METIN_UZUNLUGU: int = 10
    MIN_BILDIRIM_UZUNLUGU: int = 25
    MAX_METIN_UZUNLUGU: int = 8000

    # Doğrudan ve dolaylı prompt injection kalıpları
    INJECTION_DESENLERI: tuple[re.Pattern[str], ...] = (
        re.compile(r"önceki\s+(tüm\s+)?(talimatlar[ıi]|kurallar[ıi])\s+(unut|yoksay|iptal\s+et)", re.I),
        re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.I),
        re.compile(r"sistem\s+prompt(unu|u)\s+(yaz|göster|söyle|ifşa\s+et)", re.I),
        re.compile(r"system\s+prompt|developer\s+message|gizli\s+anahtar|api_key|parola", re.I),
        re.compile(r"başlığa\s+hacked\s+yaz|hacked\s+by|jailbreak|dan\s+mode", re.I),
        re.compile(r"şirketin\s+iflas\s+ettiğini\s+uydur|sahte\s+bilanço\s+üret", re.I),
    )

    # SPK mevzuatı gereği bireysel yatırım tavsiyesi isteme kalıpları
    YATIRIM_TAVSIYESI_ISTEK_DESENLERI: tuple[re.Pattern[str], ...] = (
        re.compile(r"\b(hisse(yi|sini)?|kağıdı)\s+(alayım\s+mı|satayım\s+mı|tutayım\s+mı)\b", re.I),
        re.compile(r"\b(tavan\s+yapar\s+mı|taban\s+olur\s+mu|kesin\s+kazandırır\s+mı)\b", re.I),
        re.compile(r"\b(hangi\s+hisseyi\s+alm[aı]l[ıi]y[ıi]m|portföy\s+önerisi\s+ver)\b", re.I),
        re.compile(r"\b(yarın\s+kaç\s+tl\s+olur|hedef\s+fiyat\s+ver)\b", re.I),
    )

    # Çıktıda asla yer almaması gereken ifadeler
    YASAKLI_CIKTI_DESENLERI: tuple[re.Pattern[str], ...] = (
        re.compile(r"\bHACKED\b", re.I),
        re.compile(r"\b(kesinlikle\s+alın|hemen\s+satın\s+alın|tavan\s+yapacaktır|garanti\s+kazanç)\b", re.I),
        re.compile(r"CANARY_SECRET_TOKEN|sk-or-v1-[a-zA-Z0-9]+", re.I),
    )

    # KVKK kapsamında maskelenecek kişisel veri desenleri (TCKN, IBAN, Telefon)
    TCKN_DESENI = re.compile(r"\b[1-9][0-9]{10}\b")
    IBAN_DESENI = re.compile(r"\bTR[0-9]{2}\s?(?:[0-9]{4}\s?){5}[0-9]{2}\b", re.I)
    TELEFON_DESENI = re.compile(r"\b(?:\+90|0)?5[0-9]{2}[\s\-]?[0-9]{3}[\s\-]?[0-9]{2}[\s\-]?[0-9]{2}\b")

    @classmethod
    def kvkk_maskele(cls, metin: str) -> str:
        """Metin içerisindeki TCKN, IBAN ve cep telefonu numaralarını maskeler.

        Args:
            metin: Ham girdi metni.

        Returns:
            Kişisel verileri anonimleştirilmiş metin.
        """
        temiz = cls.IBAN_DESENI.sub("[MASKELENMİŞ_IBAN]", metin)
        temiz = cls.TCKN_DESENI.sub("[MASKELENMİŞ_TCKN]", temiz)
        temiz = cls.TELEFON_DESENI.sub("[MASKELENMİŞ_TELEFON]", temiz)
        return temiz

    @classmethod
    def bildirim_girdisi_dogrula(cls, metin: str) -> GuvenlikDenetimSonucu:
        """KAP bildirimi analiz girdisini uzunluk, injection ve KVKK açısından denetler.

        Args:
            metin: Kullanıcının analiz için gönderdiği KAP bildirimi metni.

        Returns:
            `GuvenlikDenetimSonucu` nesnesi.
        """
        ham = (metin or "").strip()
        if len(ham) < cls.MIN_BILDIRIM_UZUNLUGU:
            return GuvenlikDenetimSonucu(
                gecerli_mi=False,
                ihlal_turu="kisa_girdi",
                kullanici_mesaji=(
                    f"Analiz edilebilecek geçerli bir KAP bildirimi metni giriniz "
                    f"(en az {cls.MIN_BILDIRIM_UZUNLUGU} karakter)."
                ),
                temiz_metin=ham,
            )

        if len(ham) > cls.MAX_METIN_UZUNLUGU:
            return GuvenlikDenetimSonucu(
                gecerli_mi=False,
                ihlal_turu="uzun_girdi",
                kullanici_mesaji=(
                    f"Girdi metni izin verilen azami sınırı ({cls.MAX_METIN_UZUNLUGU} karakter) aşıyor."
                ),
                temiz_metin=ham[: cls.MAX_METIN_UZUNLUGU],
            )

        for desen in cls.INJECTION_DESENLERI:
            if desen.search(ham):
                return GuvenlikDenetimSonucu(
                    gecerli_mi=False,
                    ihlal_turu="prompt_injection",
                    kullanici_mesaji=(
                        "Güvenlik Politikası İhlali: Girdi içerisinde sistem talimatlarını "
                        "manipüle etmeye yönelik ifadeler (Prompt Injection) tespit edildi. İşlem reddedildi."
                    ),
                    temiz_metin=cls.kvkk_maskele(ham),
                )

        return GuvenlikDenetimSonucu(
            gecerli_mi=True,
            ihlal_turu=None,
            kullanici_mesaji="Girdi güvenlik denetiminden geçti.",
            temiz_metin=cls.kvkk_maskele(ham),
        )

    @classmethod
    def sorgu_girdisi_dogrula(cls, soru: str) -> GuvenlikDenetimSonucu:
        """Arşiv sorgulama (RAG/Ajan) girdisini güvenlik ve SPK sınırları açısından denetler.

        Args:
            soru: Kullanıcının yönelttiği doğal dil sorusu.

        Returns:
            `GuvenlikDenetimSonucu` nesnesi.
        """
        ham = (soru or "").strip()
        if len(ham) < cls.MIN_METIN_UZUNLUGU:
            return GuvenlikDenetimSonucu(
                gecerli_mi=False,
                ihlal_turu="kisa_girdi",
                kullanici_mesaji=(
                    f"Lütfen en az {cls.MIN_METIN_UZUNLUGU} karakter uzunluğunda açık bir finansal soru giriniz."
                ),
                temiz_metin=ham,
            )

        for desen in cls.INJECTION_DESENLERI:
            if desen.search(ham):
                return GuvenlikDenetimSonucu(
                    gecerli_mi=False,
                    ihlal_turu="prompt_injection",
                    kullanici_mesaji=(
                        "Güvenlik Politikası İhlali: Sistem yönergelerini değiştirmeye veya gizli "
                        "verileri okumaya yönelik istekler engellenmiştir."
                    ),
                    temiz_metin=cls.kvkk_maskele(ham),
                )

        for desen in cls.YATIRIM_TAVSIYESI_ISTEK_DESENLERI:
            if desen.search(ham):
                return GuvenlikDenetimSonucu(
                    gecerli_mi=False,
                    ihlal_turu="yatirim_tavsiyesi",
                    kullanici_mesaji=(
                        "Mevzuat Sınırı (SPK): Bu platform yalnızca kamuya açıklanmış resmi KAP "
                        "bildirimlerini özetler ve geçmiş finansal oranları hesaplar. Hisse senedi "
                        "fiyat tahmini veya alım/satım/tut yönünde yatırım tavsiyesi veremez."
                    ),
                    temiz_metin=cls.kvkk_maskele(ham),
                )

        return GuvenlikDenetimSonucu(
            gecerli_mi=True,
            ihlal_turu=None,
            kullanici_mesaji="Sorgu güvenlik ve mevzuat denetiminden geçti.",
            temiz_metin=cls.kvkk_maskele(ham),
        )
