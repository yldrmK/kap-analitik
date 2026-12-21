let tumBildirimler = [];
let suzulenBildirimler = [];
let sonAnalizYaniti = null;
let seciliBildirimNo = null;
let aktifEndeks = 'BIST TÜM';

const ORNEK_SORGULAR = [
  "Aselsan'ın yurt dışı ihracat sözleşmesi kaç dolardır ve yıllık cirosuna oranı nedir?",
  "Tüpraş 2026 yılında pay başına kaç TL net nakit temettü dağıtmaktadır ve temettü verimi kaçtır?",
  "Ford Otomotiv'in Kocaeli batarya montaj yatırımı kaç Avro ve yıllık cirosuna oranı nedir?",
  "Garanti Bankası uluslararası piyasalardan ne kadar sendikasyon kredisi sağlamıştır ve yenileme oranı kaçtır?"
];

const ISLEM_TIPI_ETIKETLERI = {
  bildirim_analizi: 'Bildirim Analizi',
  arsiv_sorgusu: 'Arşiv Sorgusu',
  insan_onayi: 'Analist Onayı'
};

function sayiFormatla(deger, kesir = 0) {
  return Number(deger || 0).toLocaleString('tr-TR', {
    minimumFractionDigits: kesir,
    maximumFractionDigits: kesir
  });
}

function sekmeDegistir(sekme) {
  ['analiz', 'sorgu', 'denetim'].forEach(ad => {
    document.getElementById('view-' + ad).classList.add('hidden');
    document.getElementById('tab-btn-' + ad).classList.remove('active');
  });
  document.getElementById('view-' + sekme).classList.remove('hidden');
  document.getElementById('tab-btn-' + sekme).classList.add('active');
  if (sekme === 'denetim') {
    izleriYukle();
  }
}

function saatiGuncelle() {
  const el = document.getElementById('live-clock');
  if (!el) return;
  const simdi = new Date();
  el.textContent = simdi.toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit' });
}

async function tarayicidanCanliKurYedegiCek() {
  try {
    const res = await fetch('https://open.er-api.com/v6/latest/TRY');
    const data = await res.json();
    if (data && data.rates && data.rates.USD && data.rates.EUR) {
      const kurlar = {
        USD: Number((1 / data.rates.USD).toFixed(4)),
        EUR: Number((1 / data.rates.EUR).toFixed(4)),
        GBP: Number((1 / (data.rates.GBP || 0.022)).toFixed(4)),
        TRY: 1.0,
        TL: 1.0
      };
      await fetch('/api/v1/kurlar-guncelle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ kurlar, kaynak: 'Canlı Döviz Servisi' })
      });
      return kurlar;
    }
  } catch (_) {
    // Çevrimdışı modda yerel referans kuru korunur
  }
  return null;
}

function kurlariEkranaYaz(kurlar) {
  if (!kurlar) return;
  if (kurlar.USD) document.getElementById('fx-usd').textContent = sayiFormatla(kurlar.USD, 2) + ' ₺';
  if (kurlar.EUR) document.getElementById('fx-eur').textContent = sayiFormatla(kurlar.EUR, 2) + ' ₺';
}

async function baslangicVerileriniYukle() {
  saatiGuncelle();
  setInterval(saatiGuncelle, 15000);
  // 30 saniyede bir sessizce resmi kap.org.tr canlı akışını ve kurları tazele
  setInterval(() => canliPiyasaSenkronizeEt(true), 30000);

  try {
    const res = await fetch('/api/v1/bildirimler');
    const veri = await res.json();
    kurlariEkranaYaz(veri.kurlar);
    tumBildirimler = veri.bildirimler || [];
    bildirimleriFiltrele(true);

    // Eğer sunucu açılışında canlı KAP henüz çekilmediyse arka planda tamamla ve en günceli göster
    const canliVarMi = tumBildirimler.some(b => Boolean(b.kap_index));
    if (!canliVarMi) {
      await canliPiyasaSenkronizeEt(true);
      bildirimleriFiltrele(true);
    }
  } catch (err) {
    console.error('Veri yükleme hatası:', err);
  }
}

async function canliPiyasaSenkronizeEt(sessiz = false) {
  const btn = document.getElementById('btn-sync-market');
  if (btn && !sessiz) {
    btn.textContent = 'Yenileniyor...';
    btn.disabled = true;
  }
  try {
    const syncRes = await fetch('/api/v1/piyasa-guncelle', { method: 'POST' });
    const syncVeri = await syncRes.json();
    if (!syncVeri.kur_guncellendi) {
      await tarayicidanCanliKurYedegiCek();
    }

    const res = await fetch('/api/v1/bildirimler');
    const veri = await res.json();
    kurlariEkranaYaz(veri.kurlar);
    tumBildirimler = veri.bildirimler || [];
    bildirimleriFiltrele(false);
  } catch (err) {
    console.error('Senkronizasyon hatası:', err);
  } finally {
    if (btn && !sessiz) {
      btn.textContent = 'Verileri Yenile';
      btn.disabled = false;
    }
  }
}

function endeksKapsaminaUygunMu(bildirimEndeksi, secili) {
  const e = (bildirimEndeksi || 'BIST TÜM').toUpperCase();
  if (secili === 'BIST 30') return e === 'BIST 30';
  if (secili === 'BIST 100') return e === 'BIST 30' || e === 'BIST 100';
  return true;
}

function endeksSec(btnEl) {
  document.querySelectorAll('.pill-btn').forEach(b => b.classList.remove('active'));
  btnEl.classList.add('active');
  aktifEndeks = btnEl.getAttribute('data-index') || 'BIST TÜM';
  bildirimleriFiltrele(true);
}

function bildirimleriFiltrele(ilkKaydiSec = false) {
  const arama = (document.getElementById('disclosure-search-input').value || '').trim().toLowerCase();
  suzulenBildirimler = tumBildirimler.filter(b => {
    if (!endeksKapsaminaUygunMu(b.endeks, aktifEndeks)) return false;
    if (!arama) return true;
    const metin = `${b.hisse_kodu} ${b.sirket_adi} ${b.baslik} ${b.bildirim_turu}`.toLowerCase();
    return metin.includes(arama);
  });

  listeyiCiz(suzulenBildirimler);
  if (ilkKaydiSec && suzulenBildirimler.length > 0) {
    bildirimSec(suzulenBildirimler[0].bildirim_no);
  }
}

function listeyiCiz(liste) {
  const kapsayici = document.getElementById('disclosure-list-container');
  const sayac = document.getElementById('filtered-count-badge');
  if (sayac) sayac.textContent = `${liste.length} kayıt`;

  if (liste.length === 0) {
    kapsayici.innerHTML = '<div style="padding: 20px; color: var(--text-muted); font-size: 13px;">Aramanızla eşleşen bildirim bulunamadı.</div>';
    return;
  }

  kapsayici.innerHTML = liste.map(b => {
    const seciliSinif = b.bildirim_no === seciliBildirimNo ? 'selected' : '';
    const saatMetni = b.saat ? ` · ${b.saat}` : '';
    return `
      <div class="disclosure-item ${seciliSinif}" onclick="bildirimSec('${b.bildirim_no}')">
        <div class="item-top">
          <span class="ticker-tag">${b.hisse_kodu}</span>
          <span class="item-date">${b.tarih}${saatMetni}</span>
        </div>
        <div class="item-title">${b.baslik}</div>
        <div class="item-sub">${b.bildirim_turu}</div>
      </div>
    `;
  }).join('');
}

async function bildirimSec(bildirimNo) {
  let secilen = tumBildirimler.find(b => b.bildirim_no === bildirimNo);
  if (!secilen) return;
  seciliBildirimNo = bildirimNo;
  listeyiCiz(suzulenBildirimler);

  const kapLink = document.getElementById('link-official-kap');
  if (kapLink) {
    kapLink.href = secilen.kap_url || 'https://www.kap.org.tr/tr/bildirim-sorgu';
  }

  document.getElementById('disclosure-input').value = secilen.metin;
  document.getElementById('active-ref-code').textContent = secilen.bildirim_no;

  // Resmi kap.org.tr kaydının tam metni henüz çekilmediyse anlık çek
  if (secilen.kap_index && !secilen.detay_cekildi) {
    try {
      const detayRes = await fetch(`/api/v1/bildirim-detay?no=${encodeURIComponent(bildirimNo)}`);
      if (detayRes.ok) {
        const guncel = await detayRes.json();
        Object.assign(secilen, guncel);
        document.getElementById('disclosure-input').value = secilen.metin;
      }
    } catch (_) {
      // Bağlantı kesintisinde mevcut özet korunur
    }
  }

  analizCalistir(secilen.bildirim_no);
}

function metniTemizle() {
  document.getElementById('disclosure-input').value = '';
  document.getElementById('active-ref-code').textContent = 'MANUEL-GİRDİ';
  document.getElementById('disclosure-input').focus();
}

function manuelGirdiIsaretle() {
  document.getElementById('active-ref-code').textContent = 'MANUEL-GİRDİ';
}

async function analizCalistir(ozelRefNo = null) {
  const metin = document.getElementById('disclosure-input').value;
  const refNo = ozelRefNo || document.getElementById('active-ref-code').textContent.trim();
  const hataKutusu = document.getElementById('analiz-error-box');
  const rozet = document.getElementById('res-impact-badge');
  const btn = document.getElementById('btn-run-analysis');

  hataKutusu.classList.add('hidden');
  document.getElementById('chk-analyst-approval').checked = false;
  onayDurumuDegisti();

  if (btn) {
    btn.textContent = 'Analiz Ediliyor...';
    btn.disabled = true;
  }

  try {
    const yanit = await fetch('/api/v1/analiz', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ metin, kaynak_bildirim_no: refNo })
    });
    const veri = await yanit.json();

    if (!yanit.ok) {
      hataKutusu.textContent = veri.detail || 'Bildirim doğrulanamadı.';
      hataKutusu.classList.remove('hidden');
      rozet.textContent = 'Reddedildi';
      rozet.className = 'badge badge-Olumsuz';
      return;
    }

    sonAnalizYaniti = veri;
    const k = veri.kayit;
    const o = veri.finansal_oranlar;

    document.getElementById('res-company-header').textContent = `${k.hisse_kodu} — ${k.sirket_adi}`;
    document.getElementById('res-category-sub').textContent = `(${k.bildirim_turu} · ${k.tarih})`;

    const etkiSinifi = k.finansal_etki === 'Olumlu' ? 'badge-Olumlu' : (k.finansal_etki === 'Olumsuz' ? 'badge-Olumsuz' : 'badge-Notr');
    rozet.textContent = `${k.finansal_etki} Etki`;
    rozet.className = `badge ${etkiSinifi}`;

    document.getElementById('res-orig-amount').textContent = k.tutar > 0 ? `${sayiFormatla(k.tutar, 0)} ${k.para_birimi}` : 'Tutar Belirtilmedi';
    document.getElementById('res-try-amount').textContent = o.tl_karsiligi > 0 ? `${sayiFormatla(o.tl_karsiligi, 0)} TL` : '-';
    document.getElementById('res-rev-ratio').textContent = o.ciroya_oran_yuzde > 0 ? `%${sayiFormatla(o.ciroya_oran_yuzde, 2)}` : '%0,00';
    document.getElementById('res-materiality').textContent = o.onem_derecesi;
    document.getElementById('res-exec-summary').textContent = k.yonetici_ozeti;

    const toplamToken = (veri.girdi_token || 0) + (veri.cikti_token || 0);
    document.getElementById('telemetry-analiz-left').textContent = `Kayıt: ${veri.trace_id}`;
    document.getElementById('telemetry-analiz-right').textContent =
      `Süre: ${veri.sure_ms} ms · ${toplamToken} token · $${Number(veri.maliyet_usd || 0).toFixed(6)}`;
  } catch (err) {
    hataKutusu.textContent = 'Sunucuya bağlanılamadı: ' + err.message;
    hataKutusu.classList.remove('hidden');
  } finally {
    if (btn) {
      btn.textContent = 'Analiz Et';
      btn.disabled = false;
    }
  }
}

async function onayDurumuDegisti() {
  const onayli = document.getElementById('chk-analyst-approval').checked;
  document.getElementById('btn-export-json').disabled = !onayli;
  document.getElementById('btn-export-csv').disabled = !onayli;

  if (onayli && sonAnalizYaniti) {
    await fetch('/api/v1/onay', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        trace_id: sonAnalizYaniti.trace_id,
        hisse_kodu: sonAnalizYaniti.kayit.hisse_kodu,
        onaylandi_mi: true
      })
    });
  }
}

function raporIndir(format) {
  if (!sonAnalizYaniti) return;
  const k = sonAnalizYaniti.kayit;
  const o = sonAnalizYaniti.finansal_oranlar;
  let icerik = '';
  let mime = 'application/json';
  let uzanti = 'json';

  if (format === 'json') {
    icerik = JSON.stringify({
      kayit_no: sonAnalizYaniti.trace_id,
      bildirim: k,
      finansal_oranlar: o,
      analist_onayi: true
    }, null, 2);
  } else {
    mime = 'text/csv;charset=utf-8;';
    uzanti = 'csv';
    icerik = 'bildirim_no,hisse_kodu,sirket_adi,tarih,bildirim_turu,tutar,para_birimi,tl_karsiligi,ciroya_oran_yuzde,finansal_etki,yonetici_ozeti\n';
    icerik += `"${k.kaynak_bildirim_no}","${k.hisse_kodu}","${k.sirket_adi}","${k.tarih}","${k.bildirim_turu}",${k.tutar},"${k.para_birimi}",${o.tl_karsiligi},${o.ciroya_oran_yuzde},"${k.finansal_etki}","${k.yonetici_ozeti.replace(/"/g, '""')}"\n`;
  }

  const blob = new Blob([icerik], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `kap_rapor_${k.hisse_kodu}_${k.tarih}.${uzanti}`;
  a.click();
  URL.revokeObjectURL(url);
}

function ornekSorguYukle(indeks) {
  document.getElementById('rag-query-input').value = ORNEK_SORGULAR[indeks] || '';
  arsivSorgula();
}

async function arsivSorgula() {
  const soru = document.getElementById('rag-query-input').value;
  const hataKutusu = document.getElementById('rag-error-box');
  const btn = document.getElementById('btn-rag-ask');
  const aracKutusu = document.getElementById('rag-tools-box');
  const kaynakSarici = document.getElementById('rag-sources-wrapper');

  hataKutusu.classList.add('hidden');
  if (btn) {
    btn.textContent = 'Aranıyor...';
    btn.disabled = true;
  }

  try {
    const yanit = await fetch('/api/v1/sorgu', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ soru, yontem: 'hibrit' })
    });
    const veri = await yanit.json();

    if (!yanit.ok) {
      hataKutusu.textContent = veri.detail || 'Sorgu işlenemedi.';
      hataKutusu.classList.remove('hidden');
      return;
    }

    document.getElementById('rag-answer-text').textContent = veri.cevap;

    if (veri.arac_cagrilari && veri.arac_cagrilari.length > 0) {
      aracKutusu.innerHTML = veri.arac_cagrilari.map(a => `<div>• ${a.sonuc_ozeti}</div>`).join('');
      aracKutusu.classList.remove('hidden');
    } else {
      aracKutusu.classList.add('hidden');
    }

    const kaynakListe = document.getElementById('rag-sources-list');
    if (veri.kaynaklar && veri.kaynaklar.length > 0) {
      kaynakListe.innerHTML = veri.kaynaklar.map(k => `
        <div class="source-item">
          <div style="display: flex; justify-content: space-between; margin-bottom: 4px;">
            <span><strong class="ticker-tag">${k.hisse_kodu}</strong> <strong style="margin-left: 6px;">${k.bildirim_no}</strong></span>
            <span style="font-family: var(--font-mono); font-size: 11.5px; color: var(--text-muted);">${k.tarih}</span>
          </div>
          <div style="color: var(--text-secondary);">${k.alinti}</div>
        </div>
      `).join('');
      kaynakSarici.classList.remove('hidden');
    } else {
      kaynakSarici.classList.add('hidden');
    }

    const toplamToken = (veri.girdi_token || 0) + (veri.cikti_token || 0);
    document.getElementById('telemetry-rag-left').textContent = `Referans: ${veri.trace_id} (${veri.ajan_adim_sayisi} adım)`;
    document.getElementById('telemetry-rag-right').textContent =
      `Süre: ${veri.sure_ms} ms · ${toplamToken} token · $${Number(veri.maliyet_usd || 0).toFixed(6)}`;
  } catch (err) {
    hataKutusu.textContent = 'Sorgu hatası: ' + err.message;
    hataKutusu.classList.remove('hidden');
  } finally {
    if (btn) {
      btn.textContent = 'Sor';
      btn.disabled = false;
    }
  }
}

async function izleriYukle() {
  const tbody = document.getElementById('audit-table-body');
  try {
    const res = await fetch('/api/v1/izler?limit=20');
    const veri = await res.json();
    const izler = veri.izler || [];
    if (izler.length === 0) {
      tbody.innerHTML = '<tr><td colspan="7" style="color: var(--text-muted);">Henüz işlem kaydı bulunmuyor.</td></tr>';
      return;
    }
    tbody.innerHTML = izler.map(iz => {
      const islemAdi = ISLEM_TIPI_ETIKETLERI[iz.islem_turu] || iz.islem_turu;
      const rozet = iz.durum === 'basarili' ? 'badge-Olumlu' : 'badge-Olumsuz';
      const zaman = (iz.zaman_damgasi || '').replace('T', ' ').slice(0, 16);
      return `
        <tr>
          <td style="font-family: var(--font-mono);">${iz.trace_id}</td>
          <td style="font-family: var(--font-mono); color: var(--text-muted);">${zaman}</td>
          <td>${islemAdi}</td>
          <td>${iz.girdi_ozeti || '-'}</td>
          <td style="font-family: var(--font-mono);">${iz.toplam_sure_ms} ms</td>
          <td style="font-family: var(--font-mono);">$${Number(iz.maliyet_usd || 0).toFixed(6)}</td>
          <td><span class="badge ${rozet}">${iz.durum}</span></td>
        </tr>
      `;
    }).join('');
  } catch (_) {
    tbody.innerHTML = '<tr><td colspan="7">Kayıtlar okunamadı.</td></tr>';
  }
}

window.addEventListener('DOMContentLoaded', baslangicVerileriniYukle);
