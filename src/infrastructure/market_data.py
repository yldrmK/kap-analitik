"""TCMB Canlı Döviz Kurları ve Resmi KAP (kap.org.tr) Gerçek Zamanlı Bildirim Servisi.

Bu modül:
1. Doğrudan Kamuyu Aydınlatma Platformu'nun (KAP) resmi canlı bildirim servisinden
   (`POST https://www.kap.org.tr/tr/api/disclosure/list/main`) Borsa İstanbul'da işlem gören
   şirketlerin (`IGS`) anlık bildirimlerini (tarih, saniye hassasiyetinde saat, hisse kodu,
   şirket unvanı, bildirim numarası ve özet) çeker.
2. Seçilen resmi KAP bildiriminin (`https://www.kap.org.tr/tr/Bildirim/{disclosureIndex}`)
   detay sayfasından Türkçe açıklama metnini ve sözleşme tutarını gerçek zamanlı ayrıştırır.
3. Türkiye Cumhuriyet Merkez Bankası (`tcmb.gov.tr/kurlar/today.xml`) ve uluslararası spot
   kur servislerinden güncel USD/TRY, EUR/TRY ve GBP/TRY kurlarını çeker.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import ssl
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any


BIST_30_KODLARI: set[str] = {
    "AKBNK", "ALARK", "ASELS", "ASTOR", "BIMAS", "BRSAN", "DOAS", "EKGYO",
    "ENKAI", "EREGL", "FROTO", "GARAN", "GUBRF", "HEKTS", "ISCTR", "KCHOL",
    "KONTR", "KOZAL", "KRDMD", "MGROS", "OYAKC", "PETKM", "PGSUS", "SAHOL",
    "SASA", "SISE", "TCELL", "THYAO", "TOASO", "TUPRS", "ULKER", "YKBNK",
}

BIST_100_EK_KODLAR: set[str] = {
    "AEFES", "AGHOL", "AGROT", "AHGAZ", "AKCNS", "AKFGY", "AKFYE", "AKSA",
    "AKSEN", "ALFAS", "ALTNY", "ANSGR", "ARCLK", "ARDYZ", "BERA", "BFEN",
    "BIENY", "BINHO", "BTCIM", "CANTE", "CCOLA", "CIMSA", "CLEBI", "CWENE",
    "DOHOL", "ECILC", "ECZYT", "EGEEN", "ENERY", "ENJSA", "EUPWR", "EUREN",
    "FENER", "GESAN", "GOLTS", "GSRAY", "HALKB", "IPEKE", "ISGYO", "ISMEN",
    "IZENR", "KAYSE", "KCAER", "KLSER", "KMPUR", "KOZAA", "KTLEV", "LMKDC",
    "MAGEN", "MAVI", "MIATK", "NTHOL", "OBAMS", "ODAS", "OTKAR", "PASEU",
    "PEKGY", "QUAGR", "REEDR", "RYGYO", "SDTTR", "SKBNK", "SMRTG", "SOKM",
    "TABGD", "TAVHL", "TKFEN", "TMSN", "TRGYO", "TSKB", "TTKOM", "TTRAK",
    "TUKAS", "TURSG", "VAKBN", "VESBE", "VESTL", "YEOTK", "YYLGD", "ZOREN",
}


def _ssl_baglami_olustur() -> ssl.SSLContext:
    """macOS Python kurulumlarında sertifika hatasını önleyen SSL bağlamı üretir."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        baglam = ssl.create_default_context()
        baglam.check_hostname = False
        baglam.verify_mode = ssl.CERT_NONE
        return baglam


def _url_istek(
    url: str,
    timeout: float = 7.0,
    method: str = "GET",
    json_veri: dict[str, Any] | None = None,
    ek_basliklar: dict[str, str] | None = None,
) -> bytes:
    """Verilen URL'ye GET veya POST isteği gönderir ve yanıt gövdesini döndürür."""
    basliklar = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, application/xml, text/html, */*",
    }
    if ek_basliklar:
        basliklar.update(ek_basliklar)

    govde: bytes | None = None
    if json_veri is not None:
        govde = json.dumps(json_veri).encode("utf-8")
        basliklar["Content-Type"] = "application/json"

    istek = urllib.request.Request(url, data=govde, headers=basliklar, method=method)
    try:
        with urllib.request.urlopen(istek, timeout=timeout, context=_ssl_baglami_olustur()) as yanit:
            return yanit.read()
    except Exception:
        esnek_baglam = ssl._create_unverified_context()
        with urllib.request.urlopen(istek, timeout=timeout, context=esnek_baglam) as yanit:
            return yanit.read()


class LiveMarketDataService:
    """Resmi KAP (`kap.org.tr`) canlı bildirimlerini ve TCMB döviz kurlarını çeken servis."""

    TCMB_TODAY_URL = "https://www.tcmb.gov.tr/kurlar/today.xml"
    FALLBACK_FX_URL = "https://open.er-api.com/v6/latest/TRY"
    FRANKFURTER_FX_URL = "https://api.frankfurter.app/latest?from=TRY&to=USD,EUR,GBP"
    KAP_LIST_API_URL = "https://www.kap.org.tr/tr/api/disclosure/list/main"
    KAP_DETAIL_BASE_URL = "https://www.kap.org.tr/tr/Bildirim"

    @staticmethod
    def endeks_belirle(hisse_kodu: str) -> str:
        """Hisse kodunun BIST 30, BIST 100 veya BIST TÜM üyeliğini döndürür."""
        kod = (hisse_kodu or "").strip().upper()
        if kod in BIST_30_KODLARI:
            return "BIST 30"
        if kod in BIST_100_EK_KODLAR:
            return "BIST 100"
        return "BIST TÜM"

    @classmethod
    def canli_kurlari_cek(cls, timeout: float = 5.0) -> dict[str, Any]:
        """TCMB resmi XML servisinden veya yedek API'den güncel döviz kurlarını çeker."""
        simdi = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        # 1. Öncelik: TCMB Resmi XML Servisi (today.xml)
        try:
            xml_veri = _url_istek(cls.TCMB_TODAY_URL, timeout=timeout)
            kok = ET.fromstring(xml_veri)
            kurlar: dict[str, float] = {"TRY": 1.0, "TL": 1.0}
            for doviz in kok.findall("Currency"):
                kod = doviz.attrib.get("CurrencyCode", "").strip().upper()
                if kod in ("USD", "EUR", "GBP"):
                    satis_el = doviz.find("ForexSelling")
                    if satis_el is None or not (satis_el.text or "").strip():
                        satis_el = doviz.find("BanknoteSelling")
                    if satis_el is not None and (satis_el.text or "").strip():
                        kurlar[kod] = round(float(satis_el.text.strip().replace(",", ".")), 4)
            if "USD" in kurlar and "EUR" in kurlar:
                return {
                    "basarili": True,
                    "kaynak": "TCMB Resmi Kur Servisi (tcmb.gov.tr)",
                    "guncelleme_zamani": simdi,
                    "kurlar": kurlar,
                }
        except Exception:
            pass

        # 2. Öncelik: Uluslararası Açık Kur API'si (open.er-api.com)
        try:
            ham = _url_istek(cls.FALLBACK_FX_URL, timeout=timeout)
            veri = json.loads(ham.decode("utf-8"))
            oranlar = veri.get("rates", {})
            if oranlar.get("USD") and oranlar.get("EUR"):
                usd_try = round(1.0 / float(oranlar["USD"]), 4)
                eur_try = round(1.0 / float(oranlar["EUR"]), 4)
                gbp_try = round(1.0 / float(oranlar.get("GBP", 0.022)), 4)
                return {
                    "basarili": True,
                    "kaynak": "Canlı Spot Döviz Piyasası",
                    "guncelleme_zamani": simdi,
                    "kurlar": {"USD": usd_try, "EUR": eur_try, "GBP": gbp_try, "TRY": 1.0, "TL": 1.0},
                }
        except Exception:
            pass

        # 3. Öncelik: ECB / Frankfurter Kur Servisi
        try:
            ham2 = _url_istek(cls.FRANKFURTER_FX_URL, timeout=timeout)
            veri2 = json.loads(ham2.decode("utf-8"))
            oranlar2 = veri2.get("rates", {})
            if oranlar2.get("USD") and oranlar2.get("EUR"):
                usd_try = round(1.0 / float(oranlar2["USD"]), 4)
                eur_try = round(1.0 / float(oranlar2["EUR"]), 4)
                gbp_try = round(1.0 / float(oranlar2.get("GBP", 0.022)), 4)
                return {
                    "basarili": True,
                    "kaynak": "ECB / Frankfurter Spot Kur",
                    "guncelleme_zamani": simdi,
                    "kurlar": {"USD": usd_try, "EUR": eur_try, "GBP": gbp_try, "TRY": 1.0, "TL": 1.0},
                }
        except Exception:
            pass

        return {
            "basarili": False,
            "kaynak": "Yerel Referans Tablosu",
            "guncelleme_zamani": simdi,
            "kurlar": {},
        }

    @staticmethod
    def _html_temizle(metin: str) -> str:
        """HTML etiketlerini ve özel karakter varlıklarını temizler."""
        temiz = re.sub(r"<[^>]+>", " ", metin or "")
        temiz = html.unescape(temiz)
        return re.sub(r"\s+", " ", temiz).strip()

    @staticmethod
    def _tutar_ve_birim_ayikla(metin: str) -> tuple[float, str]:
        """Bildirim metninden sözleşme tutarını ve para birimini ayıklar."""
        kalip = re.search(
            r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)\s*(milyar|milyon|bin)?\s*"
            r"(ABD Doları|USD|Dolar|Avro|EUR|Euro|İngiliz Sterlini|Sterlin|GBP|TL|TRY|Türk Lirası)",
            metin or "",
            re.I,
        )
        if not kalip:
            return 0.0, "TRY"
        sayi_str, carpan_str, birim_str = kalip.groups()
        try:
            if "." in sayi_str and "," in sayi_str:
                deger = float(sayi_str.replace(".", "").replace(",", "."))
            elif "." in sayi_str:
                parcalar = sayi_str.split(".")
                if len(parcalar) > 2 or (len(parcalar[-1]) == 3 and not carpan_str):
                    deger = float(sayi_str.replace(".", ""))
                else:
                    deger = float(sayi_str)
            else:
                deger = float(sayi_str.replace(",", "."))
        except ValueError:
            return 0.0, "TRY"

        if carpan_str:
            c = carpan_str.lower()
            if "milyar" in c:
                deger *= 1_000_000_000
            elif "milyon" in c:
                deger *= 1_000_000
            elif "bin" in c:
                deger *= 1_000

        b_ust = birim_str.upper()
        if "DOLAR" in b_ust or "USD" in b_ust:
            birim = "USD"
        elif "AVRO" in b_ust or "EUR" in b_ust or "EURO" in b_ust:
            birim = "EUR"
        elif "STERL" in b_ust or "GBP" in b_ust:
            birim = "GBP"
        else:
            birim = "TRY"
        return round(deger, 2), birim

    @staticmethod
    def _tur_ve_etki_belirle(baslik_ve_ozet: str) -> tuple[str, str]:
        """KAP bildirim başlığına göre standart bildirim türünü ve finansal yönünü belirler."""
        alt = (baslik_ve_ozet or "").lower()
        if any(k in alt for k in ("ceza", "dava", "iptal", "fesih", "uyuşmazlık")):
            return "Hukuki Süreç / İdari Ceza", "Olumsuz"
        if any(k in alt for k in ("kar payı", "temettü", "kâr payı")):
            return "Kar Payı Dağıtımı", "Nötr"
        if any(k in alt for k in ("yeni iş ilişkisi", "ihale", "sipariş", "sözleşme imzalan", "ihracat")):
            return "Yeni İş İlişkisi", "Olumlu"
        if any(k in alt for k in ("duran varlık", "taşınmaz", "gayrimenkul alım", "uçak alım")):
            return "Duran Varlık Alımı", "Olumlu"
        if any(k in alt for k in ("yatırım", "teşvik", "kapasite", "ges", "modernizasyon")):
            return "Yatırım Kararı", "Olumlu"
        if any(k in alt for k in ("borçlanma", "tahvil", "bono", "kira sertifikası", "sendikasyon", "kredi")):
            return "Borçlanma Aracı İhracı", "Olumlu"
        if any(k in alt for k in ("finansal rapor", "faaliyet raporu", "bilanço", "gelir tablosu", "trafik")):
            return "Faaliyet Raporu Özeti", "Olumlu"
        if any(k in alt for k in ("üretim", "tesis", "fabrika", "fırın")):
            return "Üretim ve Tesis Durumu", "Olumlu"
        if any(k in alt for k in ("devre kesici", "tedbir", "pay alım satım", "esas sözleşme")):
            return "Diğer Özel Durum", "Nötr"
        return "Diğer Özel Durum", "Olumlu"

    @staticmethod
    def _kap_tarih_saat_ayir(publish_date: str) -> tuple[str, str]:
        """KAP '09.12.2026 20:55:25' tarihini ('2026-12-09', '20:55') olarak ayırır."""
        temiz = (publish_date or "").strip()
        eslesme = re.match(r"(\d{2})\.(\d{2})\.(\d{4})\s+(\d{2}:\d{2})", temiz)
        if eslesme:
            gun, ay, yil, saat = eslesme.groups()
            return f"{yil}-{ay}-{gun}", saat
        simdi = datetime.now()
        return simdi.strftime("%Y-%m-%d"), simdi.strftime("%H:%M")

    @classmethod
    def resmi_kap_bildirim_detayi_cek(cls, disclosure_index: int | str, timeout: float = 6.0) -> str | None:
        """`kap.org.tr/tr/Bildirim/{disclosureIndex}` sayfasından tam Türkçe açıklama metnini çeker."""
        try:
            url = f"{cls.KAP_DETAIL_BASE_URL}/{disclosure_index}"
            ham_html = _url_istek(url, timeout=timeout).decode("utf-8", "replace")
            temiz_html = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", ham_html, flags=re.S | re.I)
            duz_metin = re.sub(r"<[^>]+>", "\n", html.unescape(temiz_html))
            satirlar = [s.strip() for s in duz_metin.splitlines() if len(s.strip()) > 2]

            # 1) 'oda_ExplanationTextBlock|' veya 'Açıklamalar' bölümünden sonraki Türkçe paragrafları yakala
            paragraflar: list[str] = []
            yakala = False
            ingilizce_kaliplar = (
                "our company", "the contract", "in accordance with", "it is expected",
                "hereby", "respectfully announced", "this material event", "we kindly",
                "following this transaction", "pursuant to", "with this transaction",
                "share purchase", "detailed information regarding",
            )
            atla_kaliplar = (
                "yukarıdaki açıklamalarımızın, sermaye piyasası kurulu",
                "merkezi saklama ve veri depolama",
                "aşağıdaki öneriler, sadece endeks",
                "oda_",
                "explanations",
                "açıklamalar",
                "bildirim içeriği",
            )

            for satir in satirlar:
                kucuk = satir.lower()
                if "oda_explanationtextblock" in kucuk or satir in ("Açıklamalar", "Explanations"):
                    yakala = True
                    continue
                if yakala:
                    if "yukarıdaki açıklamalarımızın, sermaye piyasası" in kucuk or "imza tablosu" in kucuk:
                        break
                    if len(satir) < 30:
                        continue
                    if any(k in kucuk for k in atla_kaliplar) or any(k in kucuk for k in ingilizce_kaliplar):
                        continue
                    if satir not in paragraflar:
                        paragraflar.append(satir)
                    if sum(len(p) for p in paragraflar) > 1400:
                        break

            # 2) Eğer standart şablonda değilse sayfadaki gerçek Türkçe açıklama paragraflarını tara
            if not paragraflar:
                for p_raw in re.findall(r"<p[^>]*>(.*?)</p>", temiz_html, flags=re.S | re.I):
                    p_txt = cls._html_temizle(p_raw)
                    kucuk = p_txt.lower()
                    if len(p_txt) < 45:
                        continue
                    if any(k in kucuk for k in atla_kaliplar) or any(k in kucuk for k in ingilizce_kaliplar):
                        continue
                    if "kapat gönderim tarihi" in kucuk or "tüm kategoriler" in kucuk:
                        continue
                    if p_txt not in paragraflar:
                        paragraflar.append(p_txt)
                    if len(paragraflar) >= 4:
                        break

            if paragraflar:
                birlesik = " ".join(paragraflar)[:2500]
                ing_kesim = re.search(
                    r"\b(Please find|Following this transaction|In accordance with|Pursuant to|"
                    r"With this transaction|Material Event Disclosure|Within the scope of|"
                    r"Details regarding|The details of|Our Company|It is hereby|We kindly)\b",
                    birlesik,
                )
                if ing_kesim and ing_kesim.start() > 40:
                    birlesik = birlesik[: ing_kesim.start()].strip()
                return birlesik
        except Exception:
            return None
        return None

    @classmethod
    def resmi_kap_bildirimlerini_cek(
        cls,
        limit: int = 200,
        timeout: float = 8.0,
        gun_sayisi: int = 7,
    ) -> list[dict[str, Any]]:
        """Doğrudan `kap.org.tr` resmi canlı API'sinden bugünün ve son günlerin BIST bildirimlerini çeker."""
        bugun = date.today()
        baslangic = bugun - timedelta(days=max(1, gun_sayisi))
        payload = {
            "fromDate": baslangic.strftime("%d.%m.%Y"),
            "toDate": bugun.strftime("%d.%m.%Y"),
            "disclosureTypes": None,
            "memberTypes": ["IGS"],
            "mkkMemberOid": None,
        }

        ham_yanit = _url_istek(
            cls.KAP_LIST_API_URL,
            timeout=timeout,
            method="POST",
            json_veri=payload,
            ek_basliklar={
                "Referer": "https://www.kap.org.tr/tr",
                "Origin": "https://www.kap.org.tr",
            },
        )
        ogeler = json.loads(ham_yanit.decode("utf-8", "replace"))
        if not isinstance(ogeler, list):
            return []

        sonuclar: list[dict[str, Any]] = []
        detay_cekilen = 0

        for oge in ogeler:
            temel = oge.get("disclosureBasic") if isinstance(oge, dict) else None
            if not isinstance(temel, dict) or temel.get("isBlocked"):
                continue

            ham_kod = str(temel.get("stockCode") or "").strip().upper()
            if not ham_kod:
                continue
            hisse_kodu = ham_kod.split(",")[0].strip()
            if not re.fullmatch(r"[A-Z0-9]{3,5}", hisse_kodu):
                continue

            kap_index = temel.get("disclosureIndex")
            if not kap_index:
                continue

            sirket_adi = str(temel.get("companyTitle") or f"{hisse_kodu} Ortaklığı A.Ş.").strip()
            tur_baslik = str(temel.get("title") or "Özel Durum Açıklaması").strip()
            ozet_bilgi = str(temel.get("summary") or "").strip()
            tarih_iso, saat_str = cls._kap_tarih_saat_ayir(str(temel.get("publishDate") or ""))

            # Görünür başlık: Özet bilgi varsa başlıkla birleştir, yoksa doğrudan kategori başlığını kullan
            if ozet_bilgi and ozet_bilgi.lower() != tur_baslik.lower():
                gosterim_baslik = f"{ozet_bilgi}"
            else:
                gosterim_baslik = tur_baslik

            birlesik_ipucu = f"{tur_baslik} {ozet_bilgi}"
            bildirim_turu, finansal_etki = cls._tur_ve_etki_belirle(birlesik_ipucu)

            # İlk 6 kritik 'Yeni İş İlişkisi / Sözleşme / Yatırım' bildiriminin tam metnini hemen çek
            tam_metin: str | None = None
            detay_tamam = False
            if detay_cekilen < 6 and bildirim_turu in ("Yeni İş İlişkisi", "Yatırım Kararı", "Duran Varlık Alımı", "Kar Payı Dağıtımı"):
                tam_metin = cls.resmi_kap_bildirim_detayi_cek(kap_index, timeout=3.5)
                if tam_metin:
                    detay_cekilen += 1
                    detay_tamam = True

            if not tam_metin:
                ozet_cumle = f"Özet Bilgi: {ozet_bilgi}." if ozet_bilgi else ""
                tam_metin = (
                    f"{sirket_adi} ({hisse_kodu}) tarafından {tarih_iso} saat {saat_str} itibarıyla "
                    f"Kamuyu Aydınlatma Platformu'na (KAP #{kap_index}) gönderilen '{tur_baslik}' bildirimi. "
                    f"{ozet_cumle}"
                ).strip()

            tutar, para_birimi = cls._tutar_ve_birim_ayikla(tam_metin)

            sonuclar.append(
                {
                    "bildirim_no": f"KAP-{kap_index}",
                    "kap_index": int(kap_index),
                    "kap_url": f"{cls.KAP_DETAIL_BASE_URL}/{kap_index}",
                    "hisse_kodu": hisse_kodu,
                    "endeks": cls.endeks_belirle(hisse_kodu),
                    "sirket_adi": sirket_adi,
                    "tarih": tarih_iso,
                    "saat": saat_str,
                    "bildirim_turu": bildirim_turu,
                    "baslik": gosterim_baslik[:150],
                    "tutar": tutar,
                    "para_birimi": para_birimi,
                    "finansal_etki": finansal_etki,
                    "metin": tam_metin,
                    "detay_cekildi": detay_tamam,
                    "kaynak_tipi": "canli",
                }
            )
            if len(sonuclar) >= limit:
                break

        return sonuclar

    @classmethod
    def canli_bist_bildirim_haberleri_cek(
        cls,
        limit: int = 200,
        timeout: float = 8.0,
        gun_sayisi: int = 7,
    ) -> list[dict[str, Any]]:
        """Önce doğrudan resmi `kap.org.tr` canlı API'sini çeker; erişilemezse RSS yedeğine düşer."""
        try:
            resmi_liste = cls.resmi_kap_bildirimlerini_cek(
                limit=limit,
                timeout=timeout,
                gun_sayisi=gun_sayisi,
            )
            if resmi_liste:
                return resmi_liste
        except Exception:
            pass

        # Yedek: Google News KAP RSS akışı
        try:
            sorgu = urllib.parse.quote('KAP bildirimi OR "Kamuyu Aydınlatma Platformu" when:3d')
            rss_url = f"https://news.google.com/rss/search?q={sorgu}&hl=tr&gl=TR&ceid=TR:tr"
            xml_icerik = _url_istek(rss_url, timeout=timeout)
            kok = ET.fromstring(xml_icerik)
            kanal = kok.find("channel")
            if kanal is None:
                return []

            yedek_sonuclar: list[dict[str, Any]] = []
            bugun = date.today()
            for item in kanal.findall("item")[:limit]:
                baslik_ham = cls._html_temizle(item.findtext("title") or "")
                pub_date_ham = (item.findtext("pubDate") or "").strip()
                kap_desen = re.search(r"KAP \*\*\*\s*(.*?)\s*\*\*\*\s*([A-Z0-9,\s]+?)\s*\*\*\*\s*(.*)", baslik_ham, re.I)
                if not kap_desen:
                    continue
                sirket_ham, kodlar_ham, tur_ham = kap_desen.groups()
                hisse_kodu = kodlar_ham.split(",")[0].strip().upper()
                if not re.fullmatch(r"[A-Z0-9]{3,5}", hisse_kodu):
                    continue
                try:
                    dt = parsedate_to_datetime(pub_date_ham)
                    tarih_str = min(dt.date(), bugun).isoformat()
                    saat_str = dt.strftime("%H:%M")
                except Exception:
                    tarih_str = bugun.isoformat()
                    saat_str = datetime.now().strftime("%H:%M")

                temiz_tur = re.sub(r"\s+-\s+[^-]+$", "", tur_ham).strip()
                tekil_hash = hashlib.sha1(f"{hisse_kodu}:{temiz_tur}".encode("utf-8")).hexdigest()[:6].upper()
                bildirim_turu, finansal_etki = cls._tur_ve_etki_belirle(temiz_tur)
                yedek_sonuclar.append(
                    {
                        "bildirim_no": f"KAP-CANLI-{hisse_kodu}-{tekil_hash}",
                        "hisse_kodu": hisse_kodu,
                        "endeks": cls.endeks_belirle(hisse_kodu),
                        "sirket_adi": sirket_ham.strip(),
                        "tarih": tarih_str,
                        "saat": saat_str,
                        "bildirim_turu": bildirim_turu,
                        "baslik": temiz_tur[:140],
                        "tutar": 0.0,
                        "para_birimi": "TRY",
                        "finansal_etki": finansal_etki,
                        "metin": f"{sirket_ham.strip()} ({hisse_kodu}) KAP bildirimi: {temiz_tur} ({tarih_str} {saat_str}).",
                        "detay_cekildi": True,
                    }
                )
            return yedek_sonuclar
        except Exception:
            return []
