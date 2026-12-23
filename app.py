"""KAP Analitik uygulama giriş noktası (FastAPI, Yerleşik HTTP ve Streamlit Desteği).

Kullanım:
  1. Kurumsal Web Sunucusu (FastAPI veya Yerleşik HTTP Sunucusu - Docker / Home Server):
     python3 app.py
     veya: uvicorn src.api.main:app --host 0.0.0.0 --port 8000

  2. Streamlit Cloud Dağıtımı:
     streamlit run app.py
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def _streamlit_aktif_mi() -> bool:
    """Uygulamanın `streamlit run app.py` komutuyla başlatılıp başlatılmadığını kontrol eder."""
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx() is not None
    except Exception:
        return False


def yerlesik_http_sunucusu_calistir(host: str, port: int) -> None:
    """FastAPI/Uvicorn kurulu olmadığında devreye giren standart kütüphane web sunucusu."""
    from src.api.dependencies import get_analysis_service
    from src.domain.models import AnalystApprovalRequest

    servis = get_analysis_service()
    statik_dizin = Path(__file__).resolve().parent / "src" / "api" / "static"
    index_dosyasi = statik_dizin / "index.html"
    css_dosyasi = statik_dizin / "styles.css"
    js_dosyasi = statik_dizin / "app.js"

    MAX_BODY_BYTES = 32_768
    SYNC_COOLDOWN_SN = 30.0
    rate_lock = threading.Lock()
    get_istekleri: dict[str, deque[float]] = defaultdict(deque)
    post_istekleri: dict[str, deque[float]] = defaultdict(deque)
    son_senkron_zamani = [0.0]

    try:
        servis.repo.canli_piyasa_senkronize_et()
        servis.retrieval.indeksi_yenile()
        son_senkron_zamani[0] = time.monotonic()
    except Exception:
        pass

    def _arka_plan_senkron_dongusu() -> None:
        while True:
            time.sleep(300)
            try:
                servis.repo.canli_piyasa_senkronize_et()
                servis.retrieval.indeksi_yenile()
                son_senkron_zamani[0] = time.monotonic()
            except Exception:
                pass

    threading.Thread(target=_arka_plan_senkron_dongusu, daemon=True, name="kap-auto-sync").start()

    class TerminalHandler(BaseHTTPRequestHandler):
        def version_string(self) -> str:
            return "KAP-Analitik"

        def _guvenlik_basliklari_ekle(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            self.send_header("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'",
            )

        def _istemci_ip(self) -> str:
            cf_ip = (self.headers.get("CF-Connecting-IP") or "").strip()
            if cf_ip:
                return cf_ip
            return self.client_address[0] if self.client_address else "unknown"

        def _rate_limit_asildi_mi(
            self,
            kovasi: dict[str, deque[float]],
            pencere_sn: float = 60.0,
            limit: int = 120,
        ) -> bool:
            simdi = time.monotonic()
            ip = self._istemci_ip()
            with rate_lock:
                kuyruk = kovasi[ip]
                while kuyruk and (simdi - kuyruk[0]) > pencere_sn:
                    kuyruk.popleft()
                if len(kuyruk) >= limit:
                    return True
                kuyruk.append(simdi)
            return False

        def _json_gonder(self, kod: int, veri: object) -> None:
            govde = json.dumps(veri, ensure_ascii=False).encode("utf-8")
            self.send_response(kod)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(govde)))
            self._guvenlik_basliklari_ekle()
            self.end_headers()
            self.wfile.write(govde)

        def _statik_gonder(self, dosya: Path, mime: str) -> None:
            icerik = dosya.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(icerik)))
            self._guvenlik_basliklari_ekle()
            self.end_headers()
            self.wfile.write(icerik)

        def do_GET(self) -> None:  # noqa: N802
            ayristir = urlparse(self.path)
            yol = ayristir.path
            sorgu = parse_qs(ayristir.query)

            if yol in ("/", "/index.html"):
                self._statik_gonder(index_dosyasi, "text/html; charset=utf-8")
                return

            if yol == "/static/styles.css" and css_dosyasi.exists():
                self._statik_gonder(css_dosyasi, "text/css; charset=utf-8")
                return

            if yol == "/static/app.js" and js_dosyasi.exists():
                self._statik_gonder(js_dosyasi, "application/javascript; charset=utf-8")
                return

            if yol == "/saglik":
                self._json_gonder(
                    200,
                    {
                        "durum": "ok",
                        "servis": "kap-analitik",
                        "derlem_bildirim_sayisi": len(servis.repo.tum_bildirimleri_getir()),
                    },
                )
                return

            if self._rate_limit_asildi_mi(get_istekleri, pencere_sn=60.0, limit=180):
                self._json_gonder(429, {"detail": "Çok fazla istek gönderildi. Lütfen kısa süre sonra tekrar deneyin."})
                return

            if yol == "/api/v1/bildirimler":
                tum = servis.repo.tum_bildirimleri_getir()
                hisse = sorgu.get("hisse", [None])[0]
                if hisse:
                    tum = [b for b in tum if str(b.get("hisse_kodu", "")).upper() == hisse.upper()]
                self._json_gonder(
                    200,
                    {
                        "toplam": len(tum),
                        "bildirimler": tum,
                        "kur_kaynagi": servis.repo.kur_kaynagi,
                        "son_guncelleme": servis.repo.son_senkronizasyon,
                        "kurlar": {
                            "USD": servis.repo.doviz_kuru_getir("USD"),
                            "EUR": servis.repo.doviz_kuru_getir("EUR"),
                            "GBP": servis.repo.doviz_kuru_getir("GBP"),
                        },
                    },
                )
                return

            if yol == "/api/v1/bildirim-detay":
                no = sorgu.get("no", [""])[0][:40]
                kayit = servis.repo.bildirim_detayini_zenginlestir(no)
                if not kayit:
                    self._json_gonder(404, {"detail": "Bildirim bulunamadı."})
                else:
                    self._json_gonder(200, kayit)
                return

            if yol == "/api/v1/izler":
                try:
                    limit = min(50, max(1, int(sorgu.get("limit", ["20"])[0])))
                except ValueError:
                    limit = 20
                izler = servis.tracer.son_izleri_getir(limit=limit)
                self._json_gonder(200, {"toplam": len(izler), "izler": izler})
                return

            self._json_gonder(404, {"detail": "Uç nokta bulunamadı."})

        def do_POST(self) -> None:  # noqa: N802
            if self._rate_limit_asildi_mi(post_istekleri, pencere_sn=60.0, limit=90):
                self._json_gonder(429, {"detail": "İstek sınırı aşıldı. Lütfen bir dakika sonra tekrar deneyin."})
                return

            try:
                uzunluk = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._json_gonder(400, {"detail": "Geçersiz Content-Length başlığı."})
                return

            if uzunluk < 0 or uzunluk > MAX_BODY_BYTES:
                self._json_gonder(413, {"detail": "İstek boyutu izin verilen sınırı (32 KB) aşıyor."})
                return

            try:
                ham_govde = self.rfile.read(uzunluk).decode("utf-8") if uzunluk > 0 else "{}"
                veri = json.loads(ham_govde)
                if not isinstance(veri, dict):
                    raise ValueError("JSON nesnesi bekleniyor.")
            except Exception:
                self._json_gonder(400, {"detail": "Geçersiz JSON gövdesi."})
                return

            yol = urlparse(self.path).path

            if yol == "/api/v1/piyasa-guncelle":
                simdi = time.monotonic()
                if (simdi - son_senkron_zamani[0]) < SYNC_COOLDOWN_SN:
                    self._json_gonder(
                        200,
                        {
                            "kur_guncellendi": True,
                            "kur_kaynagi": servis.repo.kur_kaynagi,
                            "son_guncelleme": servis.repo.son_senkronizasyon,
                            "kurlar": {
                                "USD": servis.repo.doviz_kuru_getir("USD"),
                                "EUR": servis.repo.doviz_kuru_getir("EUR"),
                                "GBP": servis.repo.doviz_kuru_getir("GBP"),
                            },
                            "eklenen_canli_bildirim": 0,
                            "toplam_bildirim": len(servis.repo.tum_bildirimleri_getir()),
                        },
                    )
                    return
                son_senkron_zamani[0] = simdi
                sonuc = servis.repo.canli_piyasa_senkronize_et()
                servis.retrieval.indeksi_yenile()
                self._json_gonder(200, sonuc)
                return

            if yol == "/api/v1/analiz":
                try:
                    yanit = servis.bildirim_analiz_et(
                        metin=str(veri.get("metin", "")),
                        kaynak_bildirim_no=str(veri.get("kaynak_bildirim_no", "KULLANICI-METNI"))[:40],
                    )
                    self._json_gonder(200, yanit.model_dump())
                except ValueError as err:
                    self._json_gonder(400, {"detail": str(err)})
                except Exception:
                    self._json_gonder(500, {"detail": "Analiz sırasında beklenmeyen bir hata oluştu."})
                return

            if yol == "/api/v1/sorgu":
                try:
                    sonuc = servis.arsiv_sorgula(
                        soru=str(veri.get("soru", "")),
                        yontem=str(veri.get("yontem", "hibrit")),
                        hisse_filtresi=veri.get("hisse_filtresi"),
                        max_adim=veri.get("max_adim"),
                        max_usd=veri.get("max_usd"),
                    )
                    self._json_gonder(200, sonuc.model_dump())
                except ValueError as err:
                    self._json_gonder(400, {"detail": str(err)})
                except Exception:
                    self._json_gonder(500, {"detail": "Sorgulama sırasında beklenmeyen bir hata oluştu."})
                return

            if yol == "/api/v1/onay":
                try:
                    istek = AnalystApprovalRequest(
                        trace_id=str(veri.get("trace_id", "tr-0000"))[:32],
                        hisse_kodu=str(veri.get("hisse_kodu", "BIST"))[:5],
                        onaylandi_mi=bool(veri.get("onaylandi_mi", True)),
                    )
                    self._json_gonder(200, servis.analist_onayi_kaydet(istek))
                except Exception:
                    self._json_gonder(400, {"detail": "Geçersiz onay isteği."})
                return

            self._json_gonder(404, {"detail": "Uç nokta bulunamadı."})

    sunucu = ThreadingHTTPServer((host, port), TerminalHandler)
    sunucu.daemon_threads = True
    print(f"KAP Analitik Web Terminali aktif: http://{host}:{port}")
    sunucu.serve_forever()


def streamlit_arayuzu_calistir() -> None:
    """Streamlit Cloud dağıtımları için kurumsal, emoji içermeyen arayüz katmanı."""
    import streamlit as st
    from src.api.dependencies import get_analysis_service
    from src.domain.models import AnalystApprovalRequest

    st.set_page_config(
        page_title="KAP Analitik | BIST Özel Durum ve Bilanço Etki Terminali",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.markdown(
        """
        <style>
        .block-container { padding-top: 1.5rem; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
        h1, h2, h3 { letter-spacing: -0.01em; color: #0f172a; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    servis = get_analysis_service()
    bildirimler = servis.repo.tum_bildirimleri_getir()

    st.title("KAP ANALİTİK — Borsa İstanbul Özel Durum ve Bilanço Etki Terminali")
    st.caption(
        f"Veri Akışı: Konsolide Bilanço Bazlı | Kapsam: {len(bildirimler)} Resmi Bildirim | "
        f"Mevzuat: SPK II-15.1 Özel Durumlar Tebliği Uyumlu"
    )

    sekme1, sekme2, sekme3 = st.tabs([
        "Özel Durum Analizi ve Ciro Etkisi",
        "Kurumsal Arşiv Sorgulama ve Rasyo Analizi",
        "Kurumsal İşlem ve Onay Kayıtları",
    ])

    with sekme1:
        sol, sag = st.columns([1, 1.4])
        with sol:
            secenekler = {
                f"{b['bildirim_no']} — {b['hisse_kodu']} ({b['tarih']})": b
                for b in bildirimler
            }
            secilen_etiket = st.selectbox("Kayıtlı KAP Bildirimi Seçin", list(secenekler.keys()))
            secilen_kayit = secenekler[secilen_etiket]
            metin_girdisi = st.text_area(
                "KAP Özel Durum Açıklaması Metni",
                value=secilen_kayit["metin"],
                height=170,
            )
            analiz_butonu = st.button("Finansal Etki Analizini Çalıştır", type="primary", use_container_width=True)

        with sag:
            if analiz_butonu or "son_analiz" not in st.session_state:
                try:
                    st.session_state["son_analiz"] = servis.bildirim_analiz_et(
                        metin=metin_girdisi,
                        kaynak_bildirim_no=secilen_kayit["bildirim_no"],
                    )
                    st.session_state["analiz_hata"] = None
                except ValueError as err:
                    st.session_state["analiz_hata"] = str(err)

            if st.session_state.get("analiz_hata"):
                st.error(st.session_state["analiz_hata"])
            elif "son_analiz" in st.session_state:
                yanit = st.session_state["son_analiz"]
                k = yanit.kayit
                o = yanit.finansal_oranlar

                k1, k2, k3, k4 = st.columns(4)
                k1.metric("Ortaklık / Kodu", k.hisse_kodu, k.bildirim_turu)
                k2.metric("Açıklanan Tutar", f"{k.tutar:,.0f} {k.para_birimi}")
                k3.metric("TL Karşılığı", f"{o.tl_karsiligi:,.0f} TL")
                k4.metric("Yıllık Ciroya Oranı", f"%{o.ciroya_oran_yuzde:.2f}", o.onem_derecesi)

                st.markdown("**Yönetici Özeti**")
                st.info(k.yonetici_ozeti)
                st.caption(f"Yönetişim Notu: {yanit.onay_gerekcesi}")

                onay = st.checkbox(
                    "Araştırma Analisti Onayı: Çıkarılan finansal verileri resmi KAP bildirimiyle doğruladım.",
                    key="st_analyst_approve",
                )
                if onay:
                    servis.analist_onayi_kaydet(
                        AnalystApprovalRequest(
                            trace_id=yanit.trace_id,
                            hisse_kodu=k.hisse_kodu,
                            onaylandi_mi=True,
                        )
                    )
                    st.download_button(
                        "Onaylı Raporu İndir (JSON)",
                        data=yanit.model_dump_json(indent=2),
                        file_name=f"kap_rapor_{k.hisse_kodu}_{k.tarih}.json",
                        mime="application/json",
                    )

                st.caption(
                    f"Kayıt No: {yanit.trace_id.upper()} | Hesaplama Süresi: {yanit.sure_ms} ms"
                )

    with sekme2:
        soru = st.text_input(
            "Araştırma Sorusu",
            value="Aselsan'ın yurt dışı ihracat sözleşmesi kaç dolardır ve yıllık cirosuna oranı nedir?",
        )
        c1, c2, c3 = st.columns([1, 1, 1])
        yontem = c1.selectbox("Tarama Kapsamı", ["hibrit", "bm25", "vektor"])
        hisse = c2.selectbox("Ortaklık Filtresi", ["Tümü", "ASELS", "THYAO", "TUPRS", "FROTO", "BIMAS", "SISE", "EREGL", "TCELL", "GARAN", "PGSUS"])
        sorgu_butonu = c3.button("Arşivi Tara", type="primary", use_container_width=True)

        if sorgu_butonu:
            try:
                sonuc = servis.arsiv_sorgula(
                    soru=soru,
                    yontem=yontem,
                    hisse_filtresi=None if hisse == "Tümü" else hisse,
                )
                st.markdown("**Kaynak Referanslı Araştırma Bulgusu**")
                st.write(sonuc.cevap)

                if sonuc.arac_cagrilari:
                    st.markdown("**Hesaplanan Finansal Rasyolar ve Kur Dönüşümü**")
                    for a in sonuc.arac_cagrilari:
                        st.info(a.sonuc_ozeti)

                if sonuc.kaynaklar:
                    st.markdown("**Dayanak Resmi KAP Bildirimleri**")
                    st.dataframe([k.model_dump() for k in sonuc.kaynaklar], use_container_width=True)

                st.caption(
                    f"Referans No: {sonuc.trace_id.upper()} | Sorgulama Süresi: {sonuc.sure_ms} ms"
                )
            except ValueError as err:
                st.error(str(err))

    with sekme3:
        izler = servis.tracer.son_izleri_getir(limit=25)
        if izler:
            st.dataframe(izler, use_container_width=True)
        else:
            st.write("Henüz kayıtlı işlem izi bulunmuyor.")


if __name__ == "__main__":
    if _streamlit_aktif_mi():
        streamlit_arayuzu_calistir()
    else:
        port = int(os.getenv("APP_PORT", os.getenv("PORT", "8000")))
        host = os.getenv("APP_HOST", "127.0.0.1")
        try:
            import uvicorn
            uvicorn.run("src.api.main:app", host=host, port=port, reload=False)
        except ImportError:
            yerlesik_http_sunucusu_calistir(host=host, port=port)
elif _streamlit_aktif_mi():
    streamlit_arayuzu_calistir()
