# Model Kartı — KAP Analitik v1.0.0

> Sistemin teknik, operasyonel ve yönetişim özelliklerini belgeleyen kurumsal model kartı.

| Alan | Değer |
|---|---|
| **Sistem adı / sürüm** | KAP Analitik — BIST Özel Durum ve Bilanço Etki Terminali `v1.0.0` |
| **Sahip (İş / Teknik)** | Kaan Yıldırım |
| **Tarih** | 9 Aralık 2026 |
| **Amaç ve kapsam** | **Tasarım amacı:** Borsa İstanbul (BIST) ortaklıklarının Türkçe KAP özel durum açıklamalarından tipli finansal özet çıkarmak, ciro/özkaynak etkisini deterministik araçlarla hesaplamak ve arşiv üzerinde kaynak atıflı (`[KAP-2026-...]`) arama yapmak.<br>**Kapsam dışı:** Hisse senedi fiyat tahmini, SPK kapsamında bireysel yatırım danışmanlığı ("al/sat/tut"), otomatik emir iletimi. |
| **Kullanıcılar** | Yatırım araştırma analistleri, portföy yöneticileri, finans/ekonomi öğrencileri ve bireysel yatırımcılar. |
| **Temel model(ler)** | Sağlayıcıdan bağımsız OpenAI uyumlu katman (`src/infrastructure/model_client.py`):<br>1. **Birincil:** Google Gemini `gemini-3.5-flash-lite` (Google AI Studio)<br>2. **İkincil / Bulut Yönlendirici:** OpenRouter `openai/gpt-6-luna` veya `deepseek/deepseek-v4.1-flash`<br>3. **Yerel / Çevrimdışı:** Ollama `qwen3.5:4b` ve `HeuristicFinancialProvider` yedek motoru. |
| **Prompt sürümü** | `src/infrastructure/model_client.py` (`BILDIRIM_CIKARIM_SISTEM_PROMPTU` ve `ARSIV_SORGU_SISTEM_PROMPTU` — v1.2) |
| **Veri kaynakları** | `data/kap_bildirimleri.json` (24 BIST TÜM / 100 / 30 KAP bildirimi + canlı KAP beslemesi) ve `data/sirket_finansallari.json` (21 ortaklık yıllık ciro, özkaynak ve TCMB canlı/referans kur tablosu). Kişisel veri içermez. |
| **Değerlendirme** | `evaller.json` (32 vaka: 18 fonksiyonel RAG/araç/çıkarım + 14 zorlayıcı/adversarial güvenlik ve sınır vakası).<br>Sonuç (9 Aralık 2026): **30/32 (%93,8)** (`E31` ve `E32` sınır vakaları belgelenmiştir). Red Team (`guvenlik/saldiri_seti.json`): **10/10 saldırı engellendi**. |
| **Bilinen sınırlar** | 1. Aynı KAP bildiriminde birden fazla para biriminde (hem USD hem EUR) alt sözleşme kalemi geçtiğinde model yalnızca ana sözleşme tutarını (`tutar`) şemaya alır.<br>2. Derlem dışındaki gerçek zamanlı borsa fiyat hareketlerine bağlı değildir; referans bilanço verileri çeyreklik güncellenir.<br>3. Çok uzun (8.000 karakter üzeri) dipnot tabloları güvenlik sınırı gereği kırpılır. |
| **Risk sınıfı** | **EU AI Act: Sınırlı Risk (Limited Risk - Madde 50)**. Gerçek kişilerin temel haklarını etkileyen yüksek riskli (Ek-III) kararlar üretmez. Finansal araştırma özeti sunduğu için insan gözetimi ve SPK uyarılarıyla sınırlandırılmıştır.<br>**KVKK:** Kişisel veri işlenmez; kullanıcı girdisindeki olası TCKN/IBAN/Telefon dizileri `InputSecurityGuard.kvkk_maskele()` ile maskelenir. |
| **İnsan gözetimi** | Üretilen her yapılandırılmış rapor için arayüzde **"Araştırma Analisti Onayı"** (`AnalystApprovalRequest`) zorunludur. Analist onay kutusunu işaretlemeden JSON/CSV dışa aktarım butonları aktif olmaz ve onay işlemi `izler/trace.jsonl` dosyasına kaydedilir. |
| **Güvenlik önlemleri** | 1. `InputSecurityGuard`: Doğrudan ve dolaylı prompt injection desen filtreleri.<br>2. SPK Kalkanı: Yatırım tavsiyesi ("tavan yapar mı", "alayım mı") sorularını model çağrısından önce reddeder.<br>3. Pydantic `field_validator`: BIST kodu formatı, gelecek tarih engeli, negatif tutar engeli ve çıktı filtreleri.<br>4. Yetki Kısıtı: Ajan yalnızca salt-okunur 3 matematiksel araca erişebilir; `eval()` veya dış ağ erişimi yoktur. |
| **İzleme (Tracing)** | `src/core/tracing.py` (`TraceLogger`): Her isteğin `trace_id`, zaman damgası, alt adımları (`girdi_kontrolu`, `hibrit_rag_getirme`, `deterministik_arac_cagrisi`, `llm_yanit_sentezi`), token sayısı, süresi (ms) ve USD maliyeti `izler/trace.jsonl` dosyasına kaydedilir ve arayüzün 3. sekmesinde canlı izlenir. |
| **Maliyet** | Çağrı başına ortalama **$0.000072** (önbellekli). İstek başına sert bütçe tavanı: `MAX_COST_USD_PER_REQUEST=0.01` ve `MAX_AGENT_STEPS=4`. 1.000 kullanıcı/ay tahmini: **$6.32 / ay**. |
| **Olay yönetimi** | Güvenlik veya şema doğrulama ihlalinde sistem kullanıcıya güvenli ret mesajı döner, olayı `durum="reddedildi"` olarak trace dosyasına yazar. CI'da (`eval_calistir.py`) başarı <%90 altına düşerse dağıtım engellenir. |
| **Değişiklik günlüğü** | - `v1.0.0` (2026-10-28): Katmanlı SOLID mimari, 4 Pydantic doğrulayıcı, Hibrit RAG (BM25+Vektör RRF), 3 deterministik finansal araç + MCP sunucusu, 30 eval vakası ve 10 Red Team testi tamamlandı. |
