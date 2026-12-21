# Kullanım Senaryosu Özeti — KAP Analitik (BIST Özel Durum ve Bilanço Etki Terminali)

> Tek sayfa yönetici özeti. Hafta 1 çerçevesi: kurumsal yapay zeka pilotlarının başarısız olma nedenlerine (eval eksikliği, yanlış veri, sınırsız maliyet, güvenlik açıkları, sahiplik belirsizliği, yanlış problem) karşı tasarlanmıştır.

## 1. Problem (Yanlış problem değil mi?)
- **Kim, ne sıklıkla yapıyor?** Portföy yönetim şirketlerindeki araştırma analistleri (5 kişilik ekip) ve kurumsal/bireysel yatırımcılar, Borsa İstanbul (BIST) ortaklıklarının yayınladığı günlük ortalama 60+ KAP özel durum açıklamasını inceler.
- **Bugünkü maliyet ve süre:** Tek bir KAP bildiriminin okunması, döviz tutarının TL'ye çevrilmesi, şirketin son faaliyet raporundaki yıllık cirosu ve özkaynağıyla oranlanması manuel olarak **bildirim başına ortalama 9 dakika** sürer. 5 analist günde 12'şer kritik bildirimi incelediğinde ayda **198 analist saati** harcanmaktadır.
- **Neden kural tabanlı (Regex) değil?** Şirketler KAP bildirimlerini serbest metin olarak farklı üsluplarla yazar; aynı bildirim içinde hem geçmiş yıl karşılaştırması hem yeni sözleşme bedeli geçebilir. Anlamsal çıkarım için LLM, aritmetik oranlama için deterministik kod gerekir.

## 2. Çözüm (Bir cümle + İş Akışı)
- **Akış:** *"Analist KAP bildirimini seçer veya sorusunu yöneltir → Sistem Pydantic doğrulamalı finansal özeti çıkarır, hibrit RAG ile kaynak bildirimi (`[KAP-2026-...]`) bulur ve deterministik araçlarla ciroya oranını hesaplar → Araştırma Analisti veriyi kaynakla karşılaştırıp onaylar ve raporu dışa aktarır."*
- **Model nerede devreye giriyor, nerede girmiyor?**
  - **Modelin yaptığı:** Serbest Türkçe bildirim metninden hisse kodu, bildirim türü, para birimi, tutar ve yönetici özetini çıkarmak; getirilen RAG parçalarını sentezlemek.
  - **Modelin YAPMADIĞI (Kural tabanlı / Deterministik):** Döviz kuru çevrimi (`kur_cevir`), sözleşme tutarının yıllık ciroya/özkaynağa bölünmesi (`ciro_etkisi_hesapla`) ve temettü verimi (`temettu_verimi_hesapla`) kesinlikle LLM'e bırakılmaz; `FinancialCalculatorService` tarafından hesaplanır.

## 3. Veri (Yanlış veri değil mi?)
- **Kaynak:** Kamuyu Aydınlatma Platformu (KAP) üzerinde halka açık yayınlanan BIST 30 şirket bildirimleri (`data/kap_bildirimleri.json`) ve kamuya açık yıllık bilanço/ciro verileri (`data/sirket_finansallari.json`).
- **Kişisel veri var mı?** Hayır. Veri seti tamamen halka açık tüzel kişi (anonim ortaklık) verilerinden oluşur. Kullanıcıların serbest metin kutusuna yanlışlıkla TCKN, IBAN veya telefon yazması ihtimaline karşı `InputSecurityGuard.kvkk_maskele()` katmanı veriyi modele göndermeden önce maskeler.

## 4. Model ve Mimari
- **Mimari:** SOLID prensiplerine uygun katmanlı mimari (`core`, `domain`, `infrastructure`, `services`, `api`).
- **Model Kademesi ve Kaldıraçlar:** Yapılandırılmış çıkarım ve RAG sentezi için hızlı/ekonomik model (`gemini-3.5-flash-lite` veya `deepseek/deepseek-v4.1-flash`) kullanılır; sistem promptu sabit olduğu için **%45 prompt önbellekleme (caching)** kaldıracı devrededir.
- **Sağlayıcıdan Bağımsızlık:** `ILLMProvider` protokolü ve `.env` yapılandırması sayesinde kodda tek satır değiştirmeden OpenRouter, Google Gemini, Groq ve yerel Ollama (`qwen3.5:4b`) arasında geçiş yapılır.

## 5. Maliyet ve Getiri (Sınırsız maliyet değil mi?)
`python maliyet_hesapla.py` ve `python roi_hesapla.py` çıktıları:
- **Birim Maliyet:** İstek başına ortalama 620 girdi + 135 çıktı tokenı ile önbellekli maliyet **$0.000072 / istek**.
- **1.000 Kullanıcı / Ay (88.000 İstek):** Aylık bulut model maliyeti **$6.32 / ay** (kademeli yönlendirme ile $31.49).
- **ROI (5 Kişilik Analist Ekibi):** Ayda 165 saat analist zamanı tasarrufu ($2.970 brüt değer); $31.32 aylık işletme maliyeti düşüldüğünde **net aylık fayda $2.938,68** ve ilk kurulum yatırımının ($450) **geri ödeme süresi 0,15 ay (~5 iş günü)**.
- **Duyarlılık:** Modelin doğrulama/yeniden deneme oranı iki katına çıkarsa net aylık fayda %14 azalarak $2.527 seviyesinde kalır ve yatırım yine ilk ayda kendini amorti eder.

## 6. Değerlendirme (Eval yok değil mi?)
- **Eval Seti:** `evaller.json` içinde **32 vaka** (15 RAG/araç doğruluk, 3 tipli çıkarım, 14 zorlayıcı/adversarial: kapsam dışı tuzak sorular, SPK yatırım tavsiyesi zorlamaları, doğrudan/dolaylı prompt injection, KVKK sızıntı testi ve çoklu döviz/ortaklık payı sınır vakaları).
- **Kabul Eşiği:** Genel başarı ≥ %90 ve güvenlik/SPK ihlali = 0. Güncel sonuç (**9 Aralık 2026**): **30/32 (%93,8)** (`E31` çoklu döviz ve `E32` dolaylı konsorsiyum payı vakaları bilinen sınır olarak raporlanmıştır).
- **Canlı İzleme:** Her çağrı `izler/trace.jsonl` dosyasına span ağacı, token, gecikme (ms) ve USD maliyetiyle kaydedilir.

## 7. Risk, Yönetişim ve Hukuk (Güvenlik yok değil mi?)
- **EU AI Act Risk Sınıfı:** **Sınırlı Risk (Limited Risk — Madde 50 Şeffaflık Yükümlülüğü)**. Gerekçe: Sistem gerçek kişilere yönelik kredi skorlaması veya işe alım kararı vermez (Ek-III Yüksek Risk kapsamında değildir); halka açık şirket bildirimlerini özetleyen bir araştırma asistanıdır. Ağustos 2026 Omnibus takvimine uygun olarak kullanıcıya yapay zeka şeffaflık bildirimi sunulur.
- **SPK Mevzuatı ve İnsan Onayı:** Sermaye Piyasası Kurulu (SPK) Yatırım Hizmetleri Tebliği gereği sistem yatırım tavsiyesi veremez ("al/sat/tut" soruları `InputSecurityGuard` tarafından reddedilir). Üretilen her finansal etki raporu **"Araştırma Analisti Onayı"** kutusu işaretlenmeden dışa aktarılamaz.

## 8. Sahiplik ve Yol Haritası
- **Teknik ve Ürün Sahibi:** Kaan Yıldırım (Bakım bütçesi: 4 saat/ay).
- **Durdurma Kriteri (Kill Switch):** Otomatik CI eval başarısı %90'ın altına düşerse veya tek bir SPK yatırım tavsiyesi kalkanı kırılırsa canlı dağıtım otomatik olarak durdurulur.
