let tumBildirimler = [];
let suzulenBildirimler = [];
let sonAnalizYaniti = null;
let seciliBildirimNo = null;
let aktifEndeks = 'BIST TÜM';
let aktifKapsam = 'canli';
let sadeceOnemli = false;
let sadeceFavoriler = false;

const ONEMLI_TURLER = new Set([
  'Yeni İş İlişkisi',
  'Yatırım Kararı',
  'Kar Payı Dağıtımı',
  'Duran Varlık Alımı',
  'Hukuki Süreç / İdari Ceza',
  'Borçlanma Aracı İhracı',
  'Faaliyet Raporu Özeti',
  'Üretim ve Tesis Durumu'
]);

function favorileriYukle() {
  try {
    const ham = localStorage.getItem('kap_favori_hisseler');
    const liste = ham ? JSON.parse(ham) : [];
    return new Set(Array.isArray(liste) ? liste : []);
  } catch (_) {
    return new Set();
  }
}

let favoriHisseler = favorileriYukle();

function favorileriKaydet() {
  try {
    localStorage.setItem('kap_favori_hisseler', JSON.stringify(Array.from(favoriHisseler)));
  } catch (_) {
    // Depolama kısıtlıysa sessizce geç
  }
}

function bugunTarihISO() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const g = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${g}`;
}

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

function escapeHtml(metin) {
  return String(metin ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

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

function kurlariEkranaYaz(kurlar) {
  if (!kurlar) return;
  if (kurlar.USD) document.getElementById('fx-usd').textContent = sayiFormatla(kurlar.USD, 2) + ' ₺';
  if (kurlar.EUR) document.getElementById('fx-eur').textContent = sayiFormatla(kurlar.EUR, 2) + ' ₺';
}

async function baslangicVerileriniYukle() {
  saatiGuncelle();
  setInterval(saatiGuncelle, 15000);
  setInterval(() => canliPiyasaSenkronizeEt(true), 60000);

  try {
    const res = await fetch('/api/v1/bildirimler');
    const veri = await res.json();
    kurlariEkranaYaz(veri.kurlar);
    tumBildirimler = veri.bildirimler || [];
    bildirimleriFiltrele(true);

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
    await fetch('/api/v1/piyasa-guncelle', { method: 'POST' });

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

function kapsamSec(btnEl) {
  document.querySelectorAll('[data-scope]').forEach(b => b.classList.remove('active'));
  btnEl.classList.add('active');
  aktifKapsam = btnEl.getAttribute('data-scope') || 'canli';
  bildirimleriFiltrele(true);
}

function onemliFiltreDegistir() {
  sadeceOnemli = !sadeceOnemli;
  const btn = document.getElementById('btn-filter-important');
  if (btn) btn.classList.toggle('active', sadeceOnemli);
  bildirimleriFiltrele(false);
}

function favoriFiltreDegistir() {
  sadeceFavoriler = !sadeceFavoriler;
  const btn = document.getElementById('btn-filter-favorites');
  if (btn) btn.classList.toggle('active', sadeceFavoriler);
  bildirimleriFiltrele(false);
}

function favoriDegistir(hisseKodu) {
  const kod = (hisseKodu || '').trim().toUpperCase();
  if (!kod) return;
  if (favoriHisseler.has(kod)) {
    favoriHisseler.delete(kod);
  } else {
    favoriHisseler.add(kod);
  }
  favorileriKaydet();
  bildirimleriFiltrele(false);
}

function bildirimleriFiltrele(ilkKaydiSec = false) {
  const arama = (document.getElementById('disclosure-search-input').value || '').trim().toLowerCase();
  const canliMevcut = tumBildirimler.some(b => b.kaynak_tipi === 'canli' || Boolean(b.kap_index));
  const bugun = bugunTarihISO();

  suzulenBildirimler = tumBildirimler.filter(b => {
    const canliMi = b.kaynak_tipi === 'canli' || Boolean(b.kap_index);
    if (aktifKapsam === 'canli' && canliMevcut && !canliMi) return false;
    if (aktifKapsam === 'bugun' && b.tarih !== bugun) return false;
    if (aktifKapsam === 'arsiv' && canliMi) return false;

    if (!endeksKapsaminaUygunMu(b.endeks, aktifEndeks)) return false;

    if (sadeceOnemli) {
      const baslikAlt = (b.baslik || '').toLowerCase();
      if (!ONEMLI_TURLER.has(b.bildirim_turu) || baslikAlt.includes('devre kesici')) {
        return false;
      }
    }

    if (sadeceFavoriler && !favoriHisseler.has((b.hisse_kodu || '').toUpperCase())) {
      return false;
    }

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
  const ozetSerit = document.getElementById('list-summary-strip');
  if (sayac) sayac.textContent = `${liste.length} kayıt`;

  if (ozetSerit) {
    let olumlu = 0;
    let olumsuz = 0;
    liste.forEach(b => {
      if (b.finansal_etki === 'Olumlu') olumlu += 1;
      else if (b.finansal_etki === 'Olumsuz') olumsuz += 1;
    });
    const kapsamEtiket = aktifKapsam === 'bugun' ? 'Bugün' : (aktifKapsam === 'arsiv' ? 'Örnek Arşiv' : 'Son 7 Gün');
    ozetSerit.innerHTML = `
      <span>${kapsamEtiket}: <strong>${liste.length}</strong> bildirim</span>
      <span><span class="summary-pos">${olumlu} Olumlu</span> · <span class="summary-neg">${olumsuz} Olumsuz</span></span>
    `;
  }

  if (liste.length === 0) {
    const bosMesaj = sadeceFavoriler && favoriHisseler.size === 0
      ? 'Takip listeniz boş. Bildirimlerin yanındaki yıldız (★) simgesine tıklayarak hisse ekleyebilirsiniz.'
      : 'Seçili filtrelerle eşleşen bildirim bulunamadı.';
    kapsayici.innerHTML = `<div style="padding: 20px; color: var(--text-muted); font-size: 13px;">${bosMesaj}</div>`;
    return;
  }

  kapsayici.innerHTML = liste.map(b => {
    const seciliSinif = b.bildirim_no === seciliBildirimNo ? 'selected' : '';
    const saatMetni = b.saat ? ` · ${escapeHtml(b.saat)}` : '';
    const guvenliNo = escapeHtml(b.bildirim_no);
    const guvenliKod = escapeHtml(b.hisse_kodu);
    const yildizli = favoriHisseler.has((b.hisse_kodu || '').toUpperCase());
    return `
      <div class="disclosure-item ${seciliSinif}" data-no="${guvenliNo}" onclick="bildirimSec(this.dataset.no)">
        <div class="item-top">
          <div class="item-left">
            <button type="button" class="star-btn ${yildizli ? 'starred' : ''}" data-ticker="${guvenliKod}" onclick="event.stopPropagation(); favoriDegistir(this.dataset.ticker)" title="Takip listesine ekle/çıkar">${yildizli ? '★' : '☆'}</button>
            <span class="ticker-tag">${guvenliKod}</span>
          </div>
          <span class="item-date">${escapeHtml(b.tarih)}${saatMetni}</span>
        </div>
        <div class="item-title">${escapeHtml(b.baslik)}</div>
        <div class="item-sub">${escapeHtml(b.bildirim_turu)}</div>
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

    const modelEtiket = document.getElementById('res-model-badge');
    if (modelEtiket && veri.model) {
      modelEtiket.textContent = `${veri.model} ile analiz edildi`;
      modelEtiket.classList.remove('hidden');
    }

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

    const ragModelEtiket = document.getElementById('rag-model-badge');
    if (ragModelEtiket && veri.model) {
      ragModelEtiket.textContent = `${veri.model} ile yanıtlandı`;
      ragModelEtiket.classList.remove('hidden');
    }

    if (veri.arac_cagrilari && veri.arac_cagrilari.length > 0) {
      aracKutusu.innerHTML = veri.arac_cagrilari.map(a => `<div>• ${escapeHtml(a.sonuc_ozeti)}</div>`).join('');
      aracKutusu.classList.remove('hidden');
    } else {
      aracKutusu.classList.add('hidden');
    }

    const kaynakListe = document.getElementById('rag-sources-list');
    if (veri.kaynaklar && veri.kaynaklar.length > 0) {
      kaynakListe.innerHTML = veri.kaynaklar.map(k => `
        <div class="source-item">
          <div style="display: flex; justify-content: space-between; margin-bottom: 4px;">
            <span><strong class="ticker-tag">${escapeHtml(k.hisse_kodu)}</strong> <strong style="margin-left: 6px;">${escapeHtml(k.bildirim_no)}</strong></span>
            <span style="font-family: var(--font-mono); font-size: 11.5px; color: var(--text-muted);">${escapeHtml(k.tarih)}</span>
          </div>
          <div style="color: var(--text-secondary);">${escapeHtml(k.alinti)}</div>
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
          <td style="font-family: var(--font-mono);">${escapeHtml(iz.trace_id)}</td>
          <td style="font-family: var(--font-mono); color: var(--text-muted);">${escapeHtml(zaman)}</td>
          <td>${escapeHtml(islemAdi)}</td>
          <td>${escapeHtml(iz.girdi_ozeti || '-')}</td>
          <td style="font-family: var(--font-mono);">${escapeHtml(iz.toplam_sure_ms)} ms</td>
          <td style="font-family: var(--font-mono);">$${Number(iz.maliyet_usd || 0).toFixed(6)}</td>
          <td><span class="badge ${rozet}">${escapeHtml(iz.durum)}</span></td>
        </tr>
      `;
    }).join('');
  } catch (_) {
    tbody.innerHTML = '<tr><td colspan="7">Kayıtlar okunamadı.</td></tr>';
  }
}

window.addEventListener('DOMContentLoaded', baslangicVerileriniYukle);
