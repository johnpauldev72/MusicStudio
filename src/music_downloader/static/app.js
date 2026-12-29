const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));

function initDownloadPage() {
  let lastCount = -1;

  async function start() {
    const res = await fetch('/api/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        urls: $('urls').value.split(/\r?\n/),
        trim_silence: $('trimSilence').checked,
        silence_db: Number($('silenceDb').value),
        trim_non_music: $('trimNonMusic').checked,
      }),
    });
    const data = await res.json();
    if (!res.ok) alert(data.error || 'Failed to start');
    poll();
  }

  async function poll() {
    const res = await fetch('/api/status');
    const s = await res.json();
    $('go').disabled = s.running;
    $('fill').style.width = s.percent + '%';
    $('status').textContent = s.status;
    $('log').textContent = s.logs.join('\n') || 'Ready.';
    $('log').scrollTop = $('log').scrollHeight;

    if (s.files.length !== lastCount) {
      lastCount = s.files.length;
      $('count').textContent = s.files.length;
      $('files').innerHTML = s.files.length
        ? s.files.map(f =>
            `<div class="track"><span>${esc(f)}</span><audio controls preload="none" src="/files/${encodeURIComponent(f)}"></audio><a class="dl" href="/files/${encodeURIComponent(f)}?download=1">Download</a></div>`
          ).join('')
        : 'No tracks yet.';
    }
  }

  $('go').addEventListener('click', start);
  poll();
  setInterval(poll, 1200);
}

function initTrimPage() {
  let lastDownloadsKey = '', lastTrimmedKey = '', uploading = false;

  async function startTrim() {
    const file = $('trimFile').files[0];
    const existing = $('existingTrack').value;
    if (!file && !existing) { alert('Pick a downloaded track or upload an audio file.'); return; }

    const params = new URLSearchParams({
      lead_in: $('leadInSec').value || '2.0',
      db: $('trimDb').value || '-35',
    });
    if ($('startSec').value.trim()) params.set('start_sec', $('startSec').value.trim());
    if ($('endSec').value.trim()) params.set('end_sec', $('endSec').value.trim());

    if (file) {
      if (file.size > 1024 * 1024 * 1024) { alert('File exceeds 1 GB limit.'); return; }
      uploading = true;
      $('trimBtn').disabled = true;
      $('tFill').style.width = '0%';
      $('tStatus').textContent = `Uploading ${file.name}...`;

      const xhr = new XMLHttpRequest();
      xhr.upload.onprogress = e => {
        if (e.lengthComputable) {
          const pct = Math.round(e.loaded * 100 / e.total);
          $('tFill').style.width = pct + '%';
          $('tStatus').textContent = `Uploading ${file.name} (${pct}%)...`;
        }
      };
      xhr.onload = () => {
        uploading = false;
        try {
          const d = JSON.parse(xhr.responseText || '{}');
          if (xhr.status >= 400) alert(d.error || 'Trim failed');
        } catch {}
        poll();
      };
      xhr.onerror = () => { uploading = false; $('trimBtn').disabled = false; $('tStatus').textContent = 'Upload failed.'; };
      xhr.open('POST', '/api/trim?' + params.toString());
      xhr.setRequestHeader('X-Filename', encodeURIComponent(file.name));
      xhr.send(file);
    } else {
      params.set('existing', existing);
      const res = await fetch('/api/trim?' + params.toString(), { method: 'POST' });
      const data = await res.json();
      if (!res.ok) alert(data.error || 'Trim failed');
      poll();
    }
  }

  async function poll() {
    const res = await fetch('/api/status');
    const s = await res.json();

    const dlKey = JSON.stringify(s.files);
    if (dlKey !== lastDownloadsKey) {
      lastDownloadsKey = dlKey;
      const prev = $('existingTrack').value;
      $('existingTrack').innerHTML = '<option value="">-- Choose a downloaded track --</option>' +
        s.files.map(f => `<option value="${esc(f)}">${esc(f)}</option>`).join('');
      $('existingTrack').value = prev;
    }

    if (!uploading) {
      $('trimBtn').disabled = s.trim.running;
      $('tStatus').textContent = s.trim.status;
      $('tFill').style.width = (s.trim.running || s.trim.done) ? '100%' : '0%';
    }

    const tKey = JSON.stringify(s.trim.files);
    if (tKey !== lastTrimmedKey) {
      lastTrimmedKey = tKey;
      $('tCount').textContent = s.trim.files.length;
      $('tFiles').innerHTML = s.trim.files.length
        ? s.trim.files.map(f =>
            `<div class="track"><span>${esc(f)}</span><audio controls preload="none" src="/trimmed/${encodeURIComponent(f)}"></audio><a class="dl" href="/trimmed/${encodeURIComponent(f)}?download=1">Download</a></div>`
          ).join('')
        : 'No trimmed tracks yet.';
    }
  }

  $('trimBtn').addEventListener('click', startTrim);
  poll();
  setInterval(poll, 1200);
}

function initCompressPage() {
  let lastCompressedKey = '', uploading = false;

  function uploadAndCompress() {
    const file = $('fileInput').files[0];
    if (!file) { alert('Choose a file first.'); return; }
    if (file.size > 1024 * 1024 * 1024) { alert('File exceeds the 1 GB limit.'); return; }

    const target = $('targetMb').value.trim();
    const qs = target ? `?target_mb=${encodeURIComponent(target)}` : '';
    const xhr = new XMLHttpRequest();
    uploading = true;
    $('compressBtn').disabled = true;
    $('cFill').style.width = '0%';
    $('cStatus').textContent = `Uploading ${file.name}...`;

    xhr.upload.onprogress = e => {
      if (e.lengthComputable) {
        const pct = Math.round(e.loaded * 100 / e.total);
        $('cFill').style.width = pct + '%';
        $('cStatus').textContent = `Uploading ${file.name} (${pct}%)...`;
      }
    };
    xhr.onload = () => {
      uploading = false;
      try {
        const data = JSON.parse(xhr.responseText || '{}');
        if (xhr.status >= 400) alert(data.error || 'Upload failed');
      } catch {}
      poll();
    };
    xhr.onerror = () => { uploading = false; $('compressBtn').disabled = false; $('cStatus').textContent = 'Upload failed.'; };
    xhr.open('POST', '/api/compress' + qs);
    xhr.setRequestHeader('X-Filename', encodeURIComponent(file.name));
    xhr.send(file);
  }

  async function poll() {
    const res = await fetch('/api/status');
    const s = await res.json();
    if (!uploading) {
      $('compressBtn').disabled = s.compress.running;
      $('cStatus').textContent = s.compress.status;
      $('cFill').style.width = (s.compress.running || s.compress.done) ? '100%' : '0%';
    }
    const cKey = JSON.stringify(s.compress.files);
    if (cKey !== lastCompressedKey) {
      lastCompressedKey = cKey;
      $('cCount').textContent = s.compress.files.length;
      $('cFiles').innerHTML = s.compress.files.length
        ? s.compress.files.map(f =>
            `<div class="track"><span>${esc(f.name)} (${f.size_mb} MB)</span><a class="dl" href="/compressed/${encodeURIComponent(f.name)}">Download</a></div>`
          ).join('')
        : 'No compressed files yet.';
    }
  }

  $('compressBtn').addEventListener('click', uploadAndCompress);
  poll();
  setInterval(poll, 1200);
}

function initCutPage() {
  let lastCutKey = '', uploading = false, previewUrl = null;
  const fmtTime = sec => {
    const m = Math.floor(sec / 60);
    const s = (sec % 60).toFixed(1).padStart(4, '0');
    return `${String(m).padStart(2, '0')}:${s}`;
  };

  $('cutFile').addEventListener('change', () => {
    const file = $('cutFile').files[0];
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    if (file) {
      previewUrl = URL.createObjectURL(file);
      $('cutPreview').src = previewUrl;
      $('cutPreview').style.display = 'block';
    } else {
      $('cutPreview').style.display = 'none';
    }
  });

  $('markStart').addEventListener('click', () => {
    if ($('cutPreview').src) $('cutStart').value = fmtTime($('cutPreview').currentTime || 0);
  });
  $('markEnd').addEventListener('click', () => {
    if ($('cutPreview').src) $('cutEnd').value = fmtTime($('cutPreview').currentTime || 0);
  });

  function startCut() {
    const file = $('cutFile').files[0];
    if (!file) { alert('Choose a video file first.'); return; }
    if (file.size > 1024 * 1024 * 1024) { alert('File exceeds the 1 GB limit.'); return; }

    const params = new URLSearchParams({
      start: $('cutStart').value.trim() || '0',
      fast_copy: $('fastCopy').checked ? '1' : '0',
    });
    if ($('cutEnd').value.trim()) params.set('end', $('cutEnd').value.trim());

    uploading = true;
    $('cutBtn').disabled = true;
    $('vFill').style.width = '0%';
    $('vStatus').textContent = `Uploading ${file.name}...`;

    const xhr = new XMLHttpRequest();
    xhr.upload.onprogress = e => {
      if (e.lengthComputable) {
        const pct = Math.round(e.loaded * 100 / e.total);
        $('vFill').style.width = pct + '%';
        $('vStatus').textContent = `Uploading ${file.name} (${pct}%)...`;
      }
    };
    xhr.onload = () => {
      uploading = false;
      try {
        const data = JSON.parse(xhr.responseText || '{}');
        if (xhr.status >= 400) alert(data.error || 'Cut failed');
      } catch {}
      poll();
    };
    xhr.onerror = () => { uploading = false; $('cutBtn').disabled = false; $('vStatus').textContent = 'Upload failed.'; };
    xhr.open('POST', '/api/cut?' + params.toString());
    xhr.setRequestHeader('X-Filename', encodeURIComponent(file.name));
    xhr.send(file);
  }

  async function poll() {
    const res = await fetch('/api/status');
    const s = await res.json();
    if (!uploading) {
      $('cutBtn').disabled = s.cut.running;
      $('vStatus').textContent = s.cut.status;
      $('vFill').style.width = (s.cut.running || s.cut.done) ? '100%' : '0%';
    }
    const vKey = JSON.stringify(s.cut.files);
    if (vKey !== lastCutKey) {
      lastCutKey = vKey;
      $('vCount').textContent = s.cut.files.length;
      $('vFiles').innerHTML = s.cut.files.length
        ? s.cut.files.map(f =>
            `<div class="track"><span>${esc(f.name)} (${f.size_mb} MB)</span><video class="clip-video" controls preload="metadata" src="/cut_videos/${encodeURIComponent(f.name)}"></video><a class="dl" href="/cut_videos/${encodeURIComponent(f.name)}?download=1">Download</a></div>`
          ).join('')
        : 'No cut videos yet.';
    }
  }

  $('cutBtn').addEventListener('click', startCut);
  poll();
  setInterval(poll, 1200);
}

async function runCleanup(scope) {
  if (scope === 'all' && !confirm('Delete ALL uploaded and processed files (downloads, trimmed, cut_videos, compressed, uploads)?')) return;
  const res = await fetch('/api/cleanup?scope=' + encodeURIComponent(scope), { method: 'POST' });
  const data = await res.json();
  if (!res.ok) { alert(data.error || 'Cleanup failed'); return; }
  alert(`Cleaned ${data.deleted} file(s), freed ${data.freed_mb} MB.`);
  window.location.reload();
}

document.addEventListener('DOMContentLoaded', () => {
  if ($('cleanUploads')) $('cleanUploads').addEventListener('click', () => runCleanup('uploads'));
  if ($('cleanAll')) $('cleanAll').addEventListener('click', () => runCleanup('all'));
});
