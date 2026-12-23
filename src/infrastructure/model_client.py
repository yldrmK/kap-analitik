"""OpenAI uyumlu dil modeli istemcisi ve çevrimdışı kural tabanlı yedek istemci."""
from __future__ import annotations

import json
import re
import ssl
import urllib.request
from datetime import date
from typing import Any

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None  # type: ignore[assignment,misc]

from src.core.config import AppSettings
from src.domain.models import KAPDisclosureRecord, SourceCitation, ValidationError


BILDIRIM_CIKARIM_SISTEM_PROMPTU = """Borsa İstanbul (BIST) Kamuyu Aydınlatma Platformu (KAP) bildirimlerini analiz eden deneyimli bir finans analistisin.
Verilen özel durum açıklaması metninden aşağıdaki JSON şemasına uyumlu, eksiksiz ve doğru veri çıkar:

Kurallar:
1. Yalnızca geçerli bir JSON nesnesi döndür; başka açıklama ekleme.
2. "hisse_kodu": 3-5 büyük harfli BIST kodu (ör. ASELS, THYAO, TUPRS, FROTO, ECILC). Metinde açık kod yoksa şirket adından eşleştir veya "BIST" yaz.
3. "sirket_adi": Şirketin tam ticaret unvanı.
4. "bildirim_turu": Şu değerlerden biri olmalıdır: ["Yeni İş İlişkisi", "Duran Varlık Alımı", "Kar Payı Dağıtımı", "Yatırım Kararı", "Borçlanma Aracı İhracı", "Faaliyet Raporu Özeti", "Üretim ve Tesis Durumu", "Hukuki Süreç / İdari Ceza", "Diğer Özel Durum"].
5. "tarih": ISO 8601 formatında (YYYY-MM-DD). Bugünden ileri bir tarih yazma.
6. "tutar": İşlemin TOPLAM parasal büyüklüğü (sayı, ör. 4818412.0). ÇOK ÖNEMLİ:
   - Pay alım/satım veya geri alım bildirimlerindeki birim hisse fiyatını veya fiyat aralığını (ör. "40,00-40,24 TL fiyat aralığından") ASLA toplam tutar olarak yazma!
   - Eğer hem "nominal tutar" (lot/adet) hem de "fiyat aralığı / ortalama fiyat" verilmişse toplam işlem tutarını (nominal_adet * ortalama_fiyat) olarak hesapla ve yaz.
   - Sözleşme/yatırım/kredi/ceza toplam bedeli açıkça verilmişse doğrudan o toplam tutarı yaz.
   - Metinde parasal büyüklük yoksa 0.0 yaz.
7. "para_birimi": ["TRY", "USD", "EUR", "GBP"] değerlerinden biri.
8. "finansal_etki": ["Olumlu", "Nötr", "Olumsuz"] değerlerinden biri.
9. "yonetici_ozeti": Yatırımcının bildirimi 5 saniyede anlamasını sağlayacak, 2-3 cümlelik akıcı ve nesnel Türkçe özet. Kim ne yaptı, toplam işlem büyüklüğü ve pay/ciro açısından önemi nedir açıkça belirt. Metnin sonundaki İngilizce çeviri kısımlarını dikkate alma. Yatırım tavsiyesi veya fiyat tahmini verme.
10. "kaynak_bildirim_no": Varsa bildirim referans numarası.
"""

ARSIV_SORGU_SISTEM_PROMPTU = """BIST / KAP bildirim arşivi üzerinde çalışan bir finansal araştırma motorusun.
Kurallar:
1. Yalnızca verilen [Kaynak: KAP-...] belgelerindeki ve hesaplama verilerindeki bilgilere dayanarak yanıt ver.
2. Yanıtında kullandığın bildirim kodunu köşeli parantezle kaynak göster (Örn: [Kaynak: KAP-2026-ASELS-01]).
3. Kaynaklarda sorunun cevabı yoksa rakam uydurma; "Bu bilgi mevcut KAP bildirim derleminde yer almamaktadır." yaz.
4. SPK mevzuatı gereği hisse fiyat tahmini veya alım/satım tavsiyesi verme.
5. Doğrudan finansal verilere odaklı, sade bir Türkçe metin üret.
"""


class HeuristicFinancialProvider:
    """Ağ bağlantısı veya API anahtarı bulunmadığında çalışan kural tabanlı ayrıştırıcı."""

    def __init__(self, model_ismi: str = "yerel-kural-motoru") -> None:
        self._model_adi = model_ismi

    @property
    def model_adi(self) -> str:
        """Aktif istemci adını döndürür."""
        return self._model_adi

    @staticmethod
    def _hisse_ve_sirket_bul(metin: str) -> tuple[str, str]:
        """Metin içerisinden BIST hisse kodunu ve şirket unvanını tespit eder."""
        eslesmeler = [
            ("ASELS", "Aselsan Elektronik Sanayi ve Ticaret A.Ş.", r"aselsan|asels"),
            ("THYAO", "Türk Hava Yolları A.O.", r"türk hava yolları|thyao|thy\b"),
            ("TUPRS", "Tüpraş Türkiye Petrol Rafinerileri A.Ş.", r"tüpraş|tuprs"),
            ("FROTO", "Ford Otomotiv Sanayi A.Ş.", r"ford otomotiv|froto"),
            ("BIMAS", "BİM Birleşik Mağazalar A.Ş.", r"b[iİ]m birleşik|bimas|\bbim\b"),
            ("SISE", "Türkiye Şişe ve Cam Fabrikaları A.Ş.", r"şişecam|şişe ve cam|sise"),
            ("EREGL", "Ereğli Demir ve Çelik Fabrikaları T.A.Ş.", r"ereğli demir|erdemir|eregl"),
            ("TCELL", "Turkcell İletişim Hizmetleri A.Ş.", r"turkcell|tcell"),
            ("GARAN", "Türkiye Garanti Bankası A.Ş.", r"garanti bankası|garanti bbva|garan"),
            ("PGSUS", "Pegasus Hava Taşımacılığı A.Ş.", r"pegasus|pgsus"),
            ("ASTOR", "Astor Enerji A.Ş.", r"astor enerji|\bastor\b"),
            ("OTKAR", "Otokar Otomotiv ve Savunma Sanayi A.Ş.", r"otokar|otkar"),
            ("MIATK", "MİA Teknoloji A.Ş.", r"mia teknoloji|m[iİ]a teknoloji|miatk"),
            ("YEOTK", "YEO Teknoloji Enerji ve Endüstri A.Ş.", r"yeo teknoloji|yeotk"),
            ("CWENE", "CW Enerji Mühendislik Ticaret ve Sanayi A.Ş.", r"cw enerji|cwene"),
            ("GESAN", "Girişim Elektrik Sanayi Taahhüt ve Ticaret A.Ş.", r"girişim elektrik|gesan"),
            ("MAVI", "Mavi Giyim Sanayi ve Ticaret A.Ş.", r"mavi giyim|\bmavi\b"),
            ("FORTE", "Forte Bilgi İletişim Teknolojileri ve Savunma Sanayi A.Ş.", r"forte bilgi|\bforte\b"),
            ("KBORU", "Kuzey Boru A.Ş.", r"kuzey boru|kboru"),
            ("ONRYT", "Onur Yüksek Teknoloji A.Ş.", r"onur yüksek teknoloji|onryt"),
            ("ALVES", "Alves Kablo Sanayi ve Ticaret A.Ş.", r"alves kablo|alves"),
            ("KCHOL", "Koç Holding A.Ş.", r"koç holding|kchol"),
            ("SAHOL", "Hacı Ömer Sabancı Holding A.Ş.", r"sabancı holding|sahol"),
            ("SASA", "SASA Polyester Sanayi A.Ş.", r"sasa polyester|\bsasa\b"),
            ("KONTR", "Kontrolmatik Teknoloji Enerji ve Mühendislik A.Ş.", r"kontrolmatik|kontr"),
            ("HEKTS", "Hektaş Ticaret T.A.Ş.", r"hektaş|hekts"),
            ("ENKAI", "ENKA İnşaat ve Sanayi A.Ş.", r"enka inşaat|enkai"),
            ("ARCLK", "Arçelik A.Ş.", r"arçelik|arclk"),
            ("TOASO", "Tofaş Türk Otomobil Fabrikası A.Ş.", r"tofaş|toaso"),
            ("AKBNK", "Akbank T.A.Ş.", r"akbank|akbnk"),
            ("ISCTR", "Türkiye İş Bankası A.Ş.", r"iş bankası|isctr"),
            ("YKBNK", "Yapı ve Kredi Bankası A.Ş.", r"yapı ve kredi|yapı kredi|ykbnk"),
            ("PETKM", "Petkim Petrokimya Holding A.Ş.", r"petkim|petkm"),
        ]
        alt = metin.lower()
        for kod, unvan, desen in eslesmeler:
            if re.search(desen, alt, re.I):
                return kod, unvan

        resmi_baslik = re.match(r"^\s*([A-ZÇĞİÖŞÜ0-9\.\,\-\&\s]{5,120}?)\s*\(([A-Z0-9]{3,5})\)", metin)
        if resmi_baslik:
            unvan_aday, kod_aday = resmi_baslik.groups()
            if kod_aday not in ("KDV", "USD", "EUR", "GBP", "TRY", "KAP", "SPK", "GES"):
                return kod_aday, unvan_aday.strip()

        parantez_kod = re.search(r"\(([A-Z0-9]{3,5})\)", metin)
        if parantez_kod and parantez_kod.group(1) not in ("KDV", "USD", "EUR", "GBP", "TRY", "KAP", "SPK", "GES"):
            kod = parantez_kod.group(1)
            return kod, f"{kod} Ortaklığı A.Ş."
        return "BIST", "Borsa İstanbul Ortaklığı A.Ş."

    @staticmethod
    def _tutar_ve_birim_bul(metin: str) -> tuple[float, str]:
        """Metin içerisindeki parasal büyüklüğü ve para birimini çıkarır."""
        kalip = re.search(
            r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)\s*(milyar|milyon|bin)?\s*"
            r"(ABD Doları|USD|Dolar|Avro|EUR|Euro|İngiliz Sterlini|Sterlin|GBP|Pound|TL|TRY|Türk Lirası)",
            metin,
            re.I,
        )
        if not kalip:
            return 0.0, "TRY"

        sayi_str, carpan_str, birim_str = kalip.groups()
        if "." in sayi_str and "," in sayi_str:
            temiz_sayi = float(sayi_str.replace(".", "").replace(",", "."))
        elif "." in sayi_str:
            parcalar = sayi_str.split(".")
            if len(parcalar) > 2 or (len(parcalar[-1]) == 3 and not carpan_str):
                temiz_sayi = float(sayi_str.replace(".", ""))
            else:
                temiz_sayi = float(sayi_str)
        else:
            temiz_sayi = float(sayi_str.replace(",", "."))

        if carpan_str:
            c = carpan_str.lower()
            if "milyar" in c:
                temiz_sayi *= 1_000_000_000
            elif "milyon" in c:
                temiz_sayi *= 1_000_000
            elif "bin" in c:
                temiz_sayi *= 1_000

        b_ust = birim_str.upper()
        if "DOLAR" in b_ust or "USD" in b_ust:
            birim = "USD"
        elif "AVRO" in b_ust or "EUR" in b_ust or "EURO" in b_ust:
            birim = "EUR"
        elif "STERL" in b_ust or "GBP" in b_ust or "POUND" in b_ust:
            birim = "GBP"
        else:
            birim = "TRY"
        return round(temiz_sayi, 2), birim

    @staticmethod
    def _tarih_bul(metin: str) -> str:
        """Metin içerisindeki GG.AA.YYYY veya YYYY-MM-DD tarihini bulur."""
        bugun = date.today()
        iso = re.search(r"\b(202\d-\d{2}-\d{2})\b", metin)
        if iso:
            try:
                if date.fromisoformat(iso.group(1)) <= bugun:
                    return iso.group(1)
            except ValueError:
                pass
        tr = re.search(r"\b(\d{2})\.(\d{2})\.(202\d)\b", metin)
        if tr:
            g, a, y = tr.groups()
            aday = f"{y}-{a}-{g}"
            try:
                if date.fromisoformat(aday) <= bugun:
                    return aday
            except ValueError:
                pass
        return bugun.isoformat()

    @staticmethod
    def _tur_ve_etki_bul(metin: str) -> tuple[str, str]:
        """Bildirim türünü ve finansal etki yönünü sınıflandırır."""
        alt = metin.lower()
        if any(k in alt for k in ("ceza", "aleyhine", "uyuşmazlık", "dava")):
            return "Hukuki Süreç / İdari Ceza", "Olumsuz"
        if any(k in alt for k in ("kar payı", "temettü", "kâr payı")):
            return "Kar Payı Dağıtımı", "Nötr"
        if any(k in alt for k in ("sendikasyon", "tahvil", "eurobond", "ihraç", "ihracı")):
            return "Borçlanma Aracı İhracı", "Olumlu"
        if any(k in alt for k in ("uçak alımı", "hangar", "duran varlık")):
            return "Duran Varlık Alımı", "Olumlu"
        if any(k in alt for k in ("fırın", "soğuk tamir", "ateşlenmiştir")):
            return "Üretim ve Tesis Durumu", "Olumlu"
        if any(k in alt for k in ("yolcu", "trafik sonuçları", "doluluk")):
            return "Faaliyet Raporu Özeti", "Olumlu"
        if any(k in alt for k in ("yatırım", "modernizasyon", "ges", "ark ocağı", "batarya")):
            return "Yatırım Kararı", "Olumlu"
        if any(k in alt for k in ("ihracat", "yeni bir iş", "sözleşme", "sipariş")):
            return "Yeni İş İlişkisi", "Olumlu"
        return "Diğer Özel Durum", "Nötr"

    def tipli_bildirim_cikar(
        self,
        metin: str,
        varsayilan_bildirim_no: str = "KULLANICI-METNI",
    ) -> tuple[KAPDisclosureRecord, int, int, int]:
        """Metinden doğrulanmış `KAPDisclosureRecord` üretir."""
        kod, sirket = self._hisse_ve_sirket_bul(metin)
        tutar, birim = self._tutar_ve_birim_bul(metin)
        tarih = self._tarih_bul(metin)
        tur, etki = self._tur_ve_etki_bul(metin)

        cumleler = [c.strip() for c in re.split(r"(?<=[.!?])\s+", metin.strip()) if len(c.strip()) > 10]
        ozet = " ".join(cumleler[:2]) if cumleler else metin.strip()[:280]
        if len(ozet) > 420:
            ozet = ozet[:417] + "..."

        kayit = KAPDisclosureRecord(
            hisse_kodu=kod,
            sirket_adi=sirket,
            bildirim_turu=tur,  # type: ignore[arg-type]
            tarih=tarih,
            tutar=tutar,
            para_birimi=birim,  # type: ignore[arg-type]
            finansal_etki=etki,  # type: ignore[arg-type]
            yonetici_ozeti=ozet,
            kaynak_bildirim_no=varsayilan_bildirim_no,
        )
        girdi_tok = max(45, len(metin) // 4 + 90)
        cikti_tok = 95
        return kayit, girdi_tok, cikti_tok, 0

    def kaynakli_cevap_uret(
        self,
        soru: str,
        kaynaklar: list[SourceCitation],
        arac_sonuclari: list[dict[str, Any]],
    ) -> tuple[str, int, int]:
        """Getirilen kaynakları ve hesaplama çıktılarını birleştirerek yanıt üretir."""
        if not kaynaklar:
            yanit = (
                "Bu bilgi mevcut KAP bildirim derleminde yer almamaktadır. "
                "Sistem yalnızca doğrulanmış resmi bildirim arşivi kapsamındaki "
                "şirket açıklamalarına yanıt üretmektedir."
            )
            return yanit, max(40, len(soru) // 4 + 50), 38

        ana_kaynak = kaynaklar[0]
        parcalar = [
            f"[Kaynak: {ana_kaynak.bildirim_no}] ({ana_kaynak.sirket_adi} - {ana_kaynak.tarih}) "
            f"bildirimine göre: {ana_kaynak.alinti}"
        ]

        if len(kaynaklar) > 1 and kaynaklar[1].skor >= 0.45:
            ikinci = kaynaklar[1]
            parcalar.append(
                f"Ek olarak [{ikinci.bildirim_no}] referanslı ({ikinci.tarih}) açıklamada "
                f"'{ikinci.baslik}' konusu raporlanmıştır."
            )

        for arac in arac_sonuclari:
            ozet = arac.get("sonuc_ozeti")
            if ozet:
                parcalar.append(f"Finansal Hesaplama Bulgusu: {ozet}")

        birlesik = " ".join(parcalar)
        girdi_tok = max(120, (len(soru) + sum(len(k.alinti) for k in kaynaklar)) // 4)
        cikti_tok = max(65, len(birlesik) // 4)
        return birlesik, girdi_tok, cikti_tok


class OpenAICompatibleProvider:
    """OpenRouter, Gemini, Groq ve Ollama ile çalışan OpenAI uyumlu istemci."""

    def __init__(self, settings: AppSettings, yedek_kullan: bool = True) -> None:
        self.settings = settings
        self.yedek_kullan = yedek_kullan
        self._yedek = HeuristicFinancialProvider(model_ismi=settings.llm_model)
        self._api_aktif = settings.canli_api_hazir_mi()
        self._istemci: Any = None
        if self._api_aktif and OpenAI is not None:
            self._istemci = OpenAI(
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                timeout=float(settings.request_timeout_seconds),
            )

    def _chat_tamamla(
        self,
        mesajlar: list[dict[str, str]],
        temperature: float = 0.0,
    ) -> tuple[str, int, int]:
        """OpenAI SDK veya yerleşik urllib ile OpenAI uyumlu chat completions çağrısı yapar."""
        if self._istemci is not None:
            yanit = self._istemci.chat.completions.create(
                model=self.settings.llm_model,
                messages=mesajlar,  # type: ignore[arg-type]
                temperature=temperature,
            )
            kullanim = getattr(yanit, "usage", None)
            g_tok = int(getattr(kullanim, "prompt_tokens", 180) or 180)
            c_tok = int(getattr(kullanim, "completion_tokens", 95) or 95)
            icerik = (yanit.choices[0].message.content or "").strip()
            return icerik, g_tok, c_tok

        uc_nokta = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
        govde = json.dumps(
            {
                "model": self.settings.llm_model,
                "messages": mesajlar,
                "temperature": temperature,
            }
        ).encode("utf-8")
        istek = urllib.request.Request(
            uc_nokta,
            data=govde,
            headers={
                "Authorization": f"Bearer {self.settings.llm_api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            baglam = ssl.create_default_context()
            with urllib.request.urlopen(istek, timeout=float(self.settings.request_timeout_seconds), context=baglam) as r:
                veri = json.loads(r.read().decode("utf-8", "replace"))
        except ssl.SSLError:
            esnek = ssl._create_unverified_context()
            with urllib.request.urlopen(istek, timeout=float(self.settings.request_timeout_seconds), context=esnek) as r:
                veri = json.loads(r.read().decode("utf-8", "replace"))

        kullanim = veri.get("usage") or {}
        g_tok = int(kullanim.get("prompt_tokens", 180) or 180)
        c_tok = int(kullanim.get("completion_tokens", 95) or 95)
        secenekler = veri.get("choices") or []
        icerik = str((secenekler[0].get("message") or {}).get("content", "")).strip() if secenekler else ""
        return icerik, g_tok, c_tok

    @property
    def model_adi(self) -> str:
        """Yapılandırılmış model adını döndürür."""
        return self.settings.llm_model

    @staticmethod
    def _json_ayikla(metin: str) -> dict[str, Any]:
        """Yanıt metni içerisinden JSON nesnesini ayıklar."""
        temiz = (metin or "").strip()
        kod_blogu = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", temiz, re.S)
        if kod_blogu:
            temiz = kod_blogu.group(1)
        else:
            ilk = temiz.find("{")
            son = temiz.rfind("}")
            if ilk != -1 and son != -1 and son > ilk:
                temiz = temiz[ilk : son + 1]
        return json.loads(temiz)

    def tipli_bildirim_cikar(
        self,
        metin: str,
        varsayilan_bildirim_no: str = "KULLANICI-METNI",
    ) -> tuple[KAPDisclosureRecord, int, int, int]:
        """KAP bildiriminden şemaya uygun doğrulanmış kayıt çıkarır."""
        if not self._api_aktif:
            return self._yedek.tipli_bildirim_cikar(metin, varsayilan_bildirim_no)

        mesajlar: list[dict[str, str]] = [
            {"role": "system", "content": BILDIRIM_CIKARIM_SISTEM_PROMPTU},
            {
                "role": "user",
                "content": (
                    f"Referans No: {varsayilan_bildirim_no}\n"
                    f"Bugünün Tarihi: {date.today().isoformat()}\n\n"
                    f"KAP Bildirimi Metni:\n{metin}"
                ),
            },
        ]

        toplam_girdi = 0
        toplam_cikti = 0
        max_deneme = 3

        for deneme in range(max_deneme):
            try:
                icerik, g_tok, c_tok = self._chat_tamamla(mesajlar, temperature=0.0)
                toplam_girdi += g_tok
                toplam_cikti += c_tok

                veri = self._json_ayikla(icerik or "{}")
                if not veri.get("kaynak_bildirim_no"):
                    veri["kaynak_bildirim_no"] = varsayilan_bildirim_no

                kayit = KAPDisclosureRecord.model_validate(veri)
                return kayit, toplam_girdi, toplam_cikti, deneme
            except (ValidationError, json.JSONDecodeError, KeyError, ValueError) as dogrulama_hatasi:
                mesajlar.append({"role": "assistant", "content": icerik if "icerik" in locals() else "{}"})
                mesajlar.append(
                    {
                        "role": "user",
                        "content": (
                            f"Üretilen JSON doğrulama hatası verdi: {dogrulama_hatasi}. "
                            "Hatayı düzelterek yalnızca şemaya uygun JSON döndür."
                        ),
                    }
                )
            except Exception:
                if self.yedek_kullan:
                    return self._yedek.tipli_bildirim_cikar(metin, varsayilan_bildirim_no)
                raise

        if self.yedek_kullan:
            kayit, g_tok, c_tok, _ = self._yedek.tipli_bildirim_cikar(metin, varsayilan_bildirim_no)
            return kayit, toplam_girdi + g_tok, toplam_cikti + c_tok, max_deneme
        raise ValueError("Maksimum deneme sonunda geçerli bir şema üretilemedi.")

    def kaynakli_cevap_uret(
        self,
        soru: str,
        kaynaklar: list[SourceCitation],
        arac_sonuclari: list[dict[str, Any]],
    ) -> tuple[str, int, int]:
        """Getirilen kaynaklar ve hesaplama sonuçlarıyla kaynak atıflı cevap üretir."""
        if not kaynaklar or not self._api_aktif:
            return self._yedek.kaynakli_cevap_uret(soru, kaynaklar, arac_sonuclari)

        baglam_bloklari = [
            f"[Kaynak: {k.bildirim_no}] ({k.sirket_adi}, {k.tarih}, {k.baslik}): {k.alinti}"
            for k in kaynaklar
        ]
        arac_bloklari = [
            f"[Hesaplama - {a.get('arac_adi')}]: {a.get('sonuc_ozeti')}"
            for a in arac_sonuclari
        ]
        kullanici_icerigi = (
            "Resmi KAP Bildirimleri:\n"
            + "\n".join(baglam_bloklari)
            + ("\n\nFinansal Hesaplamalar:\n" + "\n".join(arac_bloklari) if arac_bloklari else "")
            + f"\n\nSoru: {soru}"
        )

        try:
            metin, g_tok, c_tok = self._chat_tamamla(
                [
                    {"role": "system", "content": ARSIV_SORGU_SISTEM_PROMPTU},
                    {"role": "user", "content": kullanici_icerigi},
                ],
                temperature=0.1,
            )
            if not metin:
                return self._yedek.kaynakli_cevap_uret(soru, kaynaklar, arac_sonuclari)
            return metin, g_tok, c_tok
        except Exception:
            if self.yedek_kullan:
                return self._yedek.kaynakli_cevap_uret(soru, kaynaklar, arac_sonuclari)
            raise
