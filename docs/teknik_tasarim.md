# Teknik Tasarım ve Mimari Kurallar

## 1. Amaç ve Kapsam
Borsa İstanbul (BIST) ortaklıklarının Kamuyu Aydınlatma Platformu (KAP) üzerinden yayınladığı özel durum açıklamalarından yapılandırılmış finansal veri çıkarmak, sözleşme tutarlarının yıllık ciroya oranını hesaplamak ve bildirim arşivi üzerinde kaynak referanslı arama sunmak.

## 2. Kabul Kriterleri
- **K1 (Girdi Doğrulama):** 25 karakterden kısa veya boş bildirim metinleri reddedilir ve anlaşılır Türkçe hata mesajı döner.
- **K2 (Veri Şeması ve Doğrulayıcılar):** Analiz çıktısı `KAPDisclosureRecord` şemasına uyar ve 4 doğrulayıcıdan geçer (BIST kodu formatı, ISO tarih ve gelecek tarih kontrolü, negatif olmayan tutar, SPK yatırım tavsiyesi ve güvenlik kontrolü).
- **K3 (Hibrit Arama ve Kaynak Gösterimi):** BM25 ve vektör benzerliği RRF ile birleştirilir; yanıtlarda resmi bildirim kodu (`[KAP-...]`) referans gösterilir.
- **K4 (Finansal Oran Hesaplama ve Bütçe):** Kur dönüşümü, yıllık ciro oranı ve temettü verimi Python fonksiyonları (`FinancialCalculatorService`) tarafından hesaplanır; adım ve maliyet tavanı aşıldığında işlem güvenli şekilde durur.
- **K5 (Analist Onayı):** Üretilen raporların JSON/CSV olarak dışa aktarılması için analist doğrulama onayı zorunludur.
- **K6 (İzleme):** İşlem süreleri, token kullanımı ve tahmini maliyet `izler/trace.jsonl` dosyasına kaydedilir.
- **K7 (Sağlayıcıdan Bağımsızlık):** `.env` dosyası üzerinden kod değişikliği gerektirmeden farklı servis sağlayıcılarıyla çalışır.
- **K8 (Testler):** `pytest -q` komutu ağ bağlantısı gerektirmeden tüm birim testlerini çalıştırır.

## 3. Katmanlı Klasör Yapısı
- `src/core/`: Ortam değişkenleri (`config.py`), girdi güvenliği (`security.py`) ve işlem izleme (`tracing.py`).
- `src/domain/`: Veri modelleri (`models.py`) ve soyut arayüz protokolleri (`interfaces.py`).
- `src/infrastructure/`: Resmi `kap.org.tr` ve TCMB canlı veri istemcisi (`market_data.py`), model istemcisi (`model_client.py`), veri deposu (`repository.py`) ve arama motoru (`retrieval.py`).
- `src/services/`: Finansal hesaplama araçları (`financial_tools.py`) ve analiz servisi (`analysis_service.py`).
- `src/api/`: REST API uç noktaları (`main.py`) ve web arayüzü (`static/`).
