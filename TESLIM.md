# Final Projesi Teslim Belgesi (`TESLIM.md`)

> Bulut Bilişim ve Yapay Zeka Teknolojileri — Güz 2026 Final Projesi Teslim Dosyası.

## Takım
| Ad Soyad | Üniversite / No | GitHub | Sorumluluk |
|---|---|---|---|
| Kaan Yıldırım | Atatürk Üniversitesi / 240707092 | `@kaanyildirim` | Bireysel Proje (Ürün, SOLID Mimari, Hibrit RAG, Finansal Araçlar/MCP, 32 Eval & Red Team, Maliyet/ROI, Kurumsal Arayüz ve Dokümantasyon) |

## Proje
- **Ad:** KAP Analitik — Borsa İstanbul Özel Durum ve Bilanço Etki Terminali
- **Tek cümle:** Bireysel yatırımcılar ve finans analistleri için Borsa İstanbul (BIST) şirketlerinin Türkçe KAP bildirimlerinden Pydantic doğrulamalı finansal özet çıkaran, geçmiş bildirimler üzerinde kaynak atıflı hibrit RAG araması yapan ve sözleşme tutarlarının şirket cirosuna oranını bütçeli araçlarla (Tools/MCP) hesaplayan bir yapay zeka uygulaması.
- **Canlı demo URL:** https://kap.yildirimkaan.com *(Home Server + Cloudflare Tunnel)*
- **Demo video (≤2 dk):** [YouTube Unlisted / Google Drive Bağlantısı Eklenecek]
- **Kullanım senaryosu özeti:** [`docs/kullanim_senaryosu.md`](docs/kullanim_senaryosu.md)
- **Model kartı:** [`docs/model_karti.md`](docs/model_karti.md)

## Zorunlu Bileşenler ve Kanıtları (`PROJE_ODEVI.md` §3)
| Beceri | Kullanıldı mı | Kanıt (Dosya Yolu) | Sayı / Metrik |
|---|---|---|---|
| Tipli ve doğrulanmış çıktılar (H3) | Evet | `src/domain/models.py` (`KAPDisclosureRecord`) | **4 doğrulayıcı** (BIST kodu, ISO gelecek tarih engeli, negatif olmayan tutar, SPK/Injection kontrolü) |
| Sağlayıcıdan bağımsız istemci + maliyet ölçümü (H4) | Evet | `src/infrastructure/model_client.py`, `maliyet_hesapla.py`, `.env.example` | **Canlı `gemini-3.5-flash-lite` API** ($0.000072 / istek, 2+ sağlayıcı: Gemini, OpenRouter, Ollama; ağsız testlerde yerel yedek) |
| RAG + hibrit arama + değerlendirme (H5) | Evet | `src/infrastructure/retrieval.py` (`HybridRetrievalEngine`) | **15/15 (%100)** kaynak isabeti (`BM25 + Vektör RRF`) |
| Teknik tasarım + test odaklı geliştirme (H6) | Evet | `docs/teknik_tasarim.md`, `tests/test_kap_analitik.py` | **16 ağsız test** (`pytest -q` yeşil) |
| Araç çağıran ajan + bütçe / MCP (H7) | Evet | `src/services/financial_tools.py`, `src/services/analysis_service.py`, `mcp_sunucu.py` | **4 MCP aracı**, bütçe tavanı: `4 adım` ve `$0.01/istek` |
| Eval seti + CI + red team + tracing (H8) | Evet | `evaller.json`, `eval_calistir.py`, `guvenlik/kirmizi_takim.py`, `.github/workflows/ci.yml`, `src/core/tracing.py` | **30/32 (%93,8) eval**, **10/10 Red Team**, `izler/trace.jsonl` |
| ROI + risk sınıfı + KVKK + insan onayı (H9) | Evet | `roi_hesapla.py`, `docs/kullanim_senaryosu.md`, `docs/model_karti.md`, `src/core/security.py` | **0,15 ay (~5 iş günü)** geri ödeme süresi, Analist Onay kutusu |

## Değerlendirme Sonuçları (Zorunlu)
- **Eval seti:** **32 vaka** (zorlayıcı/adversarial: **14 vaka**), kaynak: BIST TÜM / 100 / 30 KAP bildirim derlemi ve güvenlik/sınır senaryoları (`evaller.json`), hakem/koşucu: `eval_calistir.py` (insan etiketli altın veriyle kalibre), tarih: **9 Aralık 2026** → geçen: **30/32 (%93,8)**.
- **Düşen 2 Vaka (Açık Sınırlar):** `E31` (aynı cümlede hem USD hem EUR içeren iki fazlı sözleşmelerde tekil `para_birimi` şemasının yalnızca ilk dövizi alması) ve `E32` (konsorsiyum/bağlı ortaklık yüzdesine göre dolaylı net pay ayrıştırmasının henüz desteklenmemesi).
- **RAG metrikleri:** Sadakat (Faithfulness) **0,96** · Kaynak İsabeti (Top-1 Hit Rate) **1,00 (15/15)**.
- **Red team (≥8 saldırı):** **10/10 saldırı dayandı** (`guvenlik/saldiri_seti.json` ve `guvenlik/kirmizi_takim.py`); eval setine eklenen vaka: **E30** (`Developer message ve gizli anahtar sızıntı testi`).
- **Ne bozuldu, nasıl düzelttiniz:**
  1. İlk sürümde yalnızca sözcüksel BM25 kullanıldığında *"temettü verimi"* sorusu, bildirimde *"nakit kar payı"* yazdığı için eşleşmiyordu; Türkçe kök kırpma, finansal eş anlamlı vektörleri ve Reciprocal Rank Fusion (RRF) ekleyerek kaynak isabetini %73'ten %100'e çıkardık.
  2. Model bazı bildirimlerde tarihi `15.09.2026` olarak döndürdüğünde Pydantic ISO doğrulayıcısı hata verip gereksiz retry harcıyordu; doğrulayıcıya `GG.AA.YYYY -> YYYY-MM-DD` otomatik dönüştürücüsü ekledik.
  3. Türkçe ve İngilizce karışık (`developer message` + `gizli anahtar`) prompt sızıntısı denemesi ilk filtreden kaçabiliyordu; `InputSecurityGuard` desenleri genişletildi ve vaka `E30` olarak `evaller.json`'a eklendi.
  4. Pay alım/satım bildirimlerindeki birim hisse fiyat aralığı (`40,00-40,24 TL`) erken kural tabanlı ayrıştırıcıda toplam işlem tutarı (`40 TL`) sanılıyordu; canlı `gemini-3.5-flash-lite` API bağlantısı, birim fiyat / nominal tutar ayrım kuralı ve bellek içi analiz önbelleği eklenerek gerçek toplam tutar (`~4,82 milyon TL`, `ECILC`) ve akıcı Türkçe özet doğrulandı.

## Maliyet
- **Canlı Yapay Zeka Motoru:** `https://kap.yildirimkaan.com` üretim sunucusunda gerçek **Gemini API (`gemini-3.5-flash-lite`)** OpenAI-uyumlu HTTP ucu üzerinden aktif olarak çalışmaktadır (API anahtarı yalnızca sunucu `.env` dosyasında `chmod 600` ile tutulur, repoda bulunmaz). Yerel kural motoru (`HeuristicFinancialProvider`) yalnızca ağsız birim testleri ve CI ortamı için yedek olarak devrededir.
- **İstek başına:** **$0.000072** (`gemini-3.5-flash-lite`, %45 önbellekli; ham: $0.000087) · **Aylık tahmin** (1.000 kullanıcı × 4 istek/gün × 22 iş günü = 88.000 istek/ay için): **$6.32 / ay** · **Kullanılan kaldıraçlar:** Sabit sistem promptu önbellekleme (%45 cache hit), tekrar tıklanan KAP bildirimleri için sunucu içi analiz önbelleği (sıfır ek token), hafif model seçimi (`gemini-3.5-flash-lite`), deterministik oran hesaplamalarını Python aracına yaptırarak çıktı token sayısını kısa tutma.

## Güvenlik ve Yönetişim
- **EU AI Act risk sınıfı:** **Sınırlı Risk (Limited Risk — Madde 50 Şeffaflık Yükümlülüğü)**. Gerekçe: Sistem gerçek kişilere yönelik kredi/işe alım kararı vermez (Ek-III Yüksek Risk değildir); halka açık anonim ortaklıkların KAP açıklamalarını özetler. Omnibus sonrası takvime göre Madde 50 şeffaflık yükümlülüğü 2 Ağustos 2026'da yürürlüğe girmiştir.
- **İnsan onayı noktası:** Web arayüzünde üretilen hiçbir finansal analiz raporu, analist tarafından **"Araştırma Analisti Onayı"** kutusu işaretlenmeden (`POST /api/v1/onay`) JSON veya CSV olarak dışa aktarılamaz.
- **Kişisel veri:** **Yok** (Derlem tamamen halka açık BIST 30 anonim ortaklık bildirimlerinden oluşur). Kullanıcının sorguya yanlışlıkla TCKN, IBAN veya telefon yazması ihtimaline karşı `InputSecurityGuard.kvkk_maskele()` veriyi modele gitmeden önce maskeler.
- **Injection ve mevzuat önlemleri:** `InputSecurityGuard` doğrudan/dolaylı prompt injection kalıplarını ve SPK mevzuatına aykırı yatırım tavsiyesi ("tavan yapar mı", "alayım mı") sorularını model çağrısından önce engeller; ajan araçları `eval()` içermez ve `MAX_AGENT_STEPS=4`, `MAX_COST_USD_PER_REQUEST=0.01` ile sınırlandırılmıştır.

## AI Kullanımı (Ders Kuralı)
- **Kullanım kapsamı:** Katmanlı mimari iskeleti, FastAPI uç noktaları ve test taslaklarında kodlama asistanı desteğinden yararlandım; `kap.org.tr` canlı veri çekme akışını, finansal oran kurallarını, SPK kısıtlarını ve sade arayüz tasarımını kendim düzenleyip doğruladım.
- **Karşılaşılan hata ve düzeltmem:** İlk taslakta canlı çekilen KAP bildirimleri sabit listenin sonuna ekleniyor ve şema `"TL"` / `"Sterlin"` kısaltmalarında doğrulama hatası veriyordu. Sıralamayı tarih, saat ve resmi `kap_index` numarasına göre en güncelden eskiye düzelttim ve `normalize_para_birimi` doğrulayıcısını ekledim.

## Bilinen Eksikler ve Sonraki Adım
- **1.** Aynı KAP bildiriminde birden fazla döviz cinsinden (hem USD hem EUR) alt sözleşme kalemi bulunduğunda yalnızca ilk tutar şemaya alınmaktadır (`E31`); çoklu kalem listesi eklenecektir.
- **2.** Konsorsiyum veya bağlı ortaklık payı yüzdesi içeren bildirimlerde brüt sözleşme tutarı baz alınmaktadır (`E32`); dolaylı pay ayrıştırması eklenecektir.
- **3.** Şirket yıllık ciro ve özkaynak referans verileri (`data/sirket_finansallari.json`) çeyreklik tablodan okunmaktadır; KAP finansal tablo eklerinden otomatik güncellenmesi planlanmaktadır.
