# KAP Analitik — Proje Dökümanı

**Ders:** Bulut Bilişim ve Yapay Zeka Teknolojileri (Güz 2026)
**Hazırlayan:** Kaan Yıldırım — Atatürk Üniversitesi / 240707092
**Canlı adres:** https://kap.yildirimkaan.com
**Depo:** `sektor-kampuste-git/kaanyildirim-atauni-240707092-v0`

---

## 1. Problem ve Amaç

Borsa İstanbul'da şirketler özel durum, finansal rapor ve sözleşme bilgilerini Kamuyu Aydınlatma Platformu'nda (KAP) yayınlar. Gün içinde yüzlerce bildirim düşer, metinler uzun ve resmi dildedir. Bireysel yatırımcı ve analist için iki sorun var:

1. Hangi bildirimin önemli olduğunu ayırt etmek zaman alıyor.
2. Bir sözleşme tutarının şirket için ne ifade ettiğini (ciroya oranı gibi) hesaplamak elle yapılıyor.

KAP Analitik bu iki işi otomatikleştirir. Bildirimi okur, yapılandırılmış bir özet çıkarır, tutarı şirketin ciro ve özkaynağıyla karşılaştırır ve geçmiş bildirimlerde kaynak göstererek arama yapar. Sistem **yatırım tavsiyesi vermez**; yalnızca bilgiyi düzenler.

## 2. Kullanıcı Ne Yapabilir

| Sekme | İşlev |
|---|---|
| **Analiz** | Sol listeden bir KAP bildirimi seçilir. Sağda şirket, tutar, para birimi, ciroya oranı gibi 4 metrik, resmi KAP bağlantısı ve özet görünür. |
| **Soru-Cevap** | Geçmiş bildirimler üzerinde serbest soru sorulur. Yanıt kaynak bildirim numaralarıyla gelir. |
| **Denetim** | Yapılan her istek, süresi ve maliyetiyle kayıt altında listelenir. |

Ek özellikler:

- `Tümü / BIST 100 / BIST 30` filtresi ve metin arama.
- Üst çubukta canlı USD/TRY, EUR/TRY kuru ve saat.
- Analist onay kutusu işaretlenmeden JSON/CSV dışa aktarma yapılamaz.
- Yenile düğmesi KAP ve kur verisini sunucudan yeniden çeker.

## 3. Mimari

Katmanlı yapı SOLID ilkelerine göre kuruldu. Üst katman alt katmanı doğrudan değil, arayüz (soyut sınıf) üzerinden tanır.

```
Tarayıcı ──► Cloudflare ──► Tünel ──► app.py (127.0.0.1:8000)
                                         │
                      ┌──────────────────┴──────────────────┐
                      │ api  (HTTP uç noktaları, statik UI)  │
                      │ services (analiz, finansal araçlar)  │
                      │ domain (modeller, arayüzler)         │
                      │ infrastructure (KAP, kur, RAG, LLM)  │
                      │ core (ayar, güvenlik, izleme)        │
                      └──────────────────────────────────────┘
```

### 3.1 Klasör Yapısı

| Yol | Görev |
|---|---|
| `src/domain/models.py` | Pydantic modelleri (`KAPDisclosureRecord`) ve doğrulayıcılar |
| `src/domain/interfaces.py` | Depo, arama ve model istemcisi için soyut arayüzler |
| `src/services/analysis_service.py` | Analiz akışı, bütçe sınırları |
| `src/services/financial_tools.py` | Ciro oranı, kur çevirimi gibi deterministik araçlar |
| `src/infrastructure/market_data.py` | KAP ve döviz kaynaklarından canlı veri çekme |
| `src/infrastructure/repository.py` | Bildirim deposu, sıralama, tam metin önbelleği |
| `src/infrastructure/retrieval.py` | Hibrit arama (BM25 + vektör, RRF) |
| `src/infrastructure/model_client.py` | Sağlayıcıdan bağımsız model istemcisi |
| `src/core/config.py` | `.env` üzerinden ayar okuma |
| `src/core/security.py` | Girdi koruması, KVKK maskeleme |
| `src/core/tracing.py` | İz kaydı (`izler/trace.jsonl`), döndürmeli log |
| `src/api/` | HTTP uç noktaları ve statik arayüz |
| `mcp_sunucu.py` | Araçları MCP üzerinden dışa açan sunucu |
| `tests/`, `evaller.json`, `eval_calistir.py`, `guvenlik/` | Test, değerlendirme ve red team |
| `docs/` | Kullanım senaryosu, model kartı, teknik tasarım |

### 3.2 Veri Akışı

1. **Çekme:** `market_data.py`, `POST https://www.kap.org.tr/tr/api/disclosure/list/main` ile bildirim listesini alır (tarih biçimi `GG.AA.YYYY`). Tam metin `https://www.kap.org.tr/tr/Bildirim/{index}` adresinden, kullanıcı bir bildirimi açtığında çekilip önbelleğe alınır.
2. **Sıralama:** Depo bildirimleri `(tarih, saat, kap_index)` sırasıyla en yeniden eskiye döndürür.
3. **İndeksleme:** `retrieval.py` indeksi atomik olarak yeniler; arama sırasında yarım indeks görünmez.
4. **Analiz:** Girdi `InputSecurityGuard`'dan geçer, model yapılandırılmış çıktı üretir, Pydantic doğrular, finansal araçlar oranları hesaplar.
5. **İzleme:** Her istek süre, token ve maliyetle `trace.jsonl`'e yazılır (en çok 1000 kayıt).

### 3.3 Mimari Kararlar

| Karar | Gerekçe |
|---|---|
| Hesaplamaları modele değil Python araçlarına yaptırmak | Sonuç deterministik ve denetlenebilir olur, çıktı token sayısı düşer |
| Hibrit arama (BM25 + vektör, RRF) | Yalnızca sözcük eşleşmesi "temettü" ile "nakit kar payı" gibi eş anlamları kaçırıyordu; kaynak isabeti %73'ten %100'e çıktı |
| Pydantic ile tipli çıktı | Hatalı tarih, negatif tutar, geçersiz BIST kodu model çıktısında yakalanır |
| Sağlayıcıdan bağımsız model istemcisi | Gemini, OpenRouter, Ollama arasında kod değişmeden geçiş |
| Bütçe tavanı (4 adım, 0,01 USD/istek) | Ajan döngüsünün kontrolsüz maliyet üretmesini engeller; istemciden gelen değerler sunucu sınırıyla kırpılır |
| Standart kütüphane HTTP sunucusu (`app.py`) + `ThreadingHTTPServer` | Home Server'da bağımlılık yükü olmadan çalışır; FastAPI sürümü (`src/api/main.py`) aynı servisleri kullanır |
| Cloudflare Tunnel | Router'da port açmadan, gerçek IP'yi gizleyerek HTTPS yayını |
| Manuel dağıtım | Sunucuya yalnızca test edilmiş sürüm gider |

## 4. Yapay Zekâ Bileşenleri

- **Canlı Dil Modeli (Production LLM):** Canlı sunucuda (`https://kap.yildirimkaan.com`) gerçek **Gemini API (`gemini-3.5-flash-lite`)**, OpenAI-uyumlu HTTP ucu üzerinden çalışır. API anahtarı yalnızca sunucudaki `.env` dosyasında (`chmod 600`) saklanır, repoya kesinlikle girmez. Yerel kural motoru (`HeuristicFinancialProvider`) yalnızca ağsız birim testleri ve CI ortamı için yedek olarak bulunur.
- **Yapılandırılmış çıkarım ve önbellek:** Bildirimden şirket, BIST kodu, toplam işlem tutarı, para birimi ve tarih çıkarılır. Pay alım/satım bildirimlerindeki birim fiyat aralığı (`40,00-40,24 TL`) ile toplam işlem tutarı (`nominal × ortalama fiyat`) birbirinden ayrılır. Tekrar açılan bildirimler bellek içi analiz önbelleğinden sıfır ek tokenla sunulur.
- **Hibrit RAG:** Türkçe kök kırpma, finansal eş anlamlılar ve Reciprocal Rank Fusion. Top-1 isabet 15/15, sadakat 0,96.
- **Araç kullanımı:** 4 araç (ciro oranı, özkaynak oranı, kur çevirimi, bildirim arama), MCP ile de erişilebilir.
- **Sınırlar:** Sistem alım-satım önerisi üretmez; "alayım mı", "tavan yapar mı" türü sorular model çağrılmadan reddedilir.

## 5. Güvenlik

### Uygulama katmanı
- İstemciden kur değiştirmeye izin veren uç nokta kaldırıldı.
- Arayüzdeki tüm dinamik HTML `escapeHtml()` ile kaçırılır (XSS).
- POST gövdesi en çok 32 KB (`413`), geçersiz JSON/sayı `400`.
- IP başına hız sınırı (`CF-Connecting-IP`): dakikada 60 GET, 25 POST. Piyasa güncelleme için 30 sn genel bekleme.
- Güvenlik başlıkları: `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`; `Server` sürüm bilgisi gizli.
- CORS yalnızca `https://kap.yildirimkaan.com` ve `localhost`.
- Prompt injection, gizli anahtar sızdırma ve SPK'ya aykırı soru kalıpları model öncesinde engellenir. TCKN, IBAN, telefon maskelenir.
- Sırlar `.env` içindedir; depoda yalnızca `.env.example` vardır.

### Sunucu ve ağ
- Uygulama yalnızca `127.0.0.1:8000` dinler; dışarıdan doğrudan erişilemez.
- Trafik sadece `cloudflared` tüneliyle gelir.
- Yeniden başlatmada `@reboot` crontab ile otomatik açılır.

### Cloudflare
- SSL/TLS `Full`, Always Use HTTPS, Automatic HTTPS Rewrites açık.
- Bot Fight Mode ve Browser Integrity Check açık.
- Özel kurallar: `tr disi blokla` (Türkiye dışı engel) ve `KAP Non-TR Challenge` (ek koruma).
- Ücretsiz plandaki tek rate limit hakkı mevcut kuralda kullanıldığı için API hız sınırı uygulama katmanında yapılır.

## 6. Test ve Değerlendirme

| Alan | Sonuç |
|---|---|
| Birim testleri (ağsız) | 16/16 geçti |
| Eval seti | 32 vaka, 30 geçti (%93,8); 14 zorlayıcı vaka |
| Red team | 10/10 saldırı engellendi |
| RAG | Kaynak isabeti 15/15, sadakat 0,96 |
| CI | `.github/workflows/ci.yml`, eşik %90 |

**Bilinen sınırlar:**
- `E31`: Aynı bildirimde hem USD hem EUR tutar varsa yalnızca ilki alınır.
- `E32`: Konsorsiyum/bağlı ortaklık payı yüzdesine göre dolaylı tutar hesaplanmaz.

**Düzeltilen hatalar:**
1. Sözcük eşleşmesine bağlı arama eş anlamlıları kaçırıyordu → hibrit arama.
2. Model tarihi `15.09.2026` döndürünce doğrulayıcı hata veriyordu → `GG.AA.YYYY` dönüştürücü.
3. Karışık dilli prompt sızdırma denemesi ilk filtreden geçiyordu → desenler genişletildi, `E30` eklendi.
4. Canlı bildirimler listenin sonuna ekleniyordu, eski kayıtlar üstte kalıyordu → doğrudan resmi KAP API'si ve tarih/saat/indeks sıralaması.

## 7. Maliyet ve Değer

- İstek başına yaklaşık **$0,000072** (hafif model, %45 önbellek).
- 1.000 kullanıcı × 4 istek × 22 gün ≈ 88.000 istek/ay → yaklaşık **$6,32/ay**.
- Geri ödeme süresi yaklaşık 0,15 ay (`roi_hesapla.py`).

## 8. Yönetişim

- **EU AI Act:** Sınırlı risk; şeffaflık yükümlülüğü (Madde 50). Kredi/işe alım gibi yüksek riskli karar yok.
- **İnsan onayı:** Rapor dışa aktarımı analist onayına bağlı.
- **Kişisel veri:** Derlem tamamen kamuya açık; kullanıcı girdisi maskeleme ile korunur.
- Ayrıntılar: [`model_karti.md`](model_karti.md), [`kullanim_senaryosu.md`](kullanim_senaryosu.md).

## 9. Kurulum ve Çalıştırma

```bash
cp .env.example .env        # anahtarları doldur
python3 app.py              # http://127.0.0.1:8000
python3 -m pytest -q        # testler
python3 eval_calistir.py    # eval seti
python3 guvenlik/kirmizi_takim.py
```

### Yayın (Home Server)
1. Kod `/home/homeserver/kap-analitik` dizinine kopyalanır.
2. `app.py` `127.0.0.1:8000`'de çalışır.
3. Cloudflare Tunnel: `kap.yildirimkaan.com` → `http://localhost:8000`.
4. Sağlık kontrolü: `https://kap.yildirimkaan.com/saglik`.

Güncelleme manueldir: yeni sürüm kopyalanır, süreç yeniden başlatılır.

## 10. Kalan İşler

1. Demo videosu (≤ 2 dk) çekilip bağlantısı `README.md` ve `TESLIM.md`'ye eklenecek.
2. `TESLIM.md` en çok 6 sayfa PDF olarak LMS'ye yüklenecek.
3. 13. hafta sunumu (21–25 Aralık 2026).
4. Sonraki sürüm: çoklu para birimli kalemler (`E31`), dolaylı pay hesabı (`E32`), finansal tabloların KAP'tan otomatik güncellenmesi.
