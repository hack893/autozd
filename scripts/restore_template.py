import pathlib

p = pathlib.Path("C:/Users/K-ai/autozd/templates/dashboard.html")
c = p.read_text("utf-8")

# The file was truncated at the last "});\n}\n\nfunction" match.
# Append all missing content below.
restore = '''
toggleFeishu() {
    fetch('/api/feishu/status').then(function(r) { return r.json(); }).then(function(s) {
        if (s.running) {
            fetch('/api/feishu/stop', { method: 'POST' }).then(function() {
                updateFeishuBtn(false);
                showMsg('飞书报价已停止', false);
            });
        } else {
            fetch('/api/feishu/start', { method: 'POST' }).then(function() {
                updateFeishuBtn(true);
                showMsg('飞书报价已启动', false);
            });
        }
    });
}

function dismissAnomaly(id) {
    fetch('/api/anomalies/' + id + '/dismiss', { method: 'POST' })
        .then(function(r) { return r.json(); })
        .then(function(d) {
            if (d.success) {
                var el = document.getElementById('anomaly-' + id);
                if (el) el.style.display = 'none';
            }
        });
}
function clearAnomalies(level) {
    if (!confirm('确定清除所有' + ({info:'提示',high:'警告',critical:'报错'}[level] || '') + '吗？')) return;
    fetch('/api/anomalies/clear', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ level: level })
    })
    .then(function(r) { return r.json(); })
    .then(function(d) {
        if (d.success) location.reload();
    });
}

function addRule(anomalyId, btn) {
    btn.disabled = true;
    btn.textContent = '添加中..';
    fetch('/api/anomalies/' + anomalyId + '/add-rule', { method: 'POST' })
        .then(function(r){ return r.json(); })
        .then(function(d){
            if (d.success) {
                var row = document.getElementById('anomaly-' + anomalyId);
                if (row) row.style.display = 'none';
                showMsg('ok' + d.message, false);
            } else {
                alert('添加失败: ' + (d.error || '未知错误'));
                btn.disabled = false;
                btn.textContent = '+ 添加规则';
            }
        })
        .catch(function() {
            alert('请求失败');
            btn.disabled = false;
            btn.textContent = '+ 添加规则';
        });
}

var editingId = null;
function editBill(id, mp, w, h, t, q, amt) {
    editingId = id;
    $('editMp').value = mp || '';
    $('editWidth').value = w || '';
    $('editHeight').value = h || '';
    $('editThick').value = t || '';
    $('editQty').value = q || 1;
    $('editAmount').value = amt || 0;
    $('editModal').style.display = 'flex';
}
function cancelEdit() {
    editingId = null;
    $('editModal').style.display = 'none';
}
function saveBill() {
    var data = {
        material_process: $('editMp').value.trim(),
        width_cm: parseFloat($('editWidth').value) || null,
        height_cm: parseFloat($('editHeight').value) || null,
        thickness_mm: parseFloat($('editThick').value) || null,
        quantity: parseInt($('editQty').value) || 1,
        amount: parseFloat($('editAmount').value) || 0,
    };
    fetch('/api/bills/' + editingId + '/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
    })
    .then(function(r) { return r.json(); })
    .then(function(d) {
        if (d.success) { location.reload(); }
        else { alert('保存失败: ' + (d.error || '未知错误')); }
    })
    .catch(function() { alert('请求失败'); });
}

function recalcPrice() {
    var btn = $('btnRecalc');
    btn.disabled = true;
    btn.textContent = '计算中..';
    $('recalcResult').textContent = '';
    $('recalcDetail').innerHTML = '';
    var data = {
        material_process: $('editMp').value.trim(),
        width_cm: parseFloat($('editWidth').value) || 0,
        height_cm: parseFloat($('editHeight').value) || 0,
        thickness_mm: parseFloat($('editThick').value) || null,
        quantity: parseInt($('editQty').value) || 1,
    };
    fetch('/api/bills/' + editingId + '/recalc', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
    })
    .then(function(r) { return r.json(); })
    .then(function(d) {
        btn.disabled = false;
        btn.textContent = '按此尺寸算价';
        if (d.success) {
            $('editAmount').value = d.amount.toFixed(2);
            $('recalcResult').textContent = '已自动计算 单价' + d.unit_price + '元';
            $('recalcDetail').innerHTML =
                '材料: ' + (d.material_name || '-') +
                ' | 工艺: ' + (d.process_name || '-') +
                ' | 材料费 ' + (d.material_fee || 0).toFixed(2) +
                ' | 工艺费 ' + (d.process_fee || 0).toFixed(2) +
                ' | 面积: ' + (d.area_cm2 || 0).toFixed(1) + 'cm';
        } else {
            $('recalcResult').textContent = 'E:' + (d.error || '计算失败');
        }
    })
    .catch(function() {
        btn.disabled = false;
        btn.textContent = '按此尺寸算价';
        $('recalcResult').textContent = '请求失败';
    });
}

checkFeishuStatus();

var _ctxBid = null;
function uploadThumb(bid, file, cell) {
    if (!file || !file.type.startsWith('image/')) return;
    cell.classList.add('uploading');
    var reader = new FileReader();
    reader.onload = function(ev) {
        fetch('/api/bills/' + bid + '/thumbnail', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ image: ev.target.result })
        })
        .then(function(r) { return r.json(); })
        .then(function(d) {
            if (d.success) {
                cell.classList.remove('no-thumb', 'uploading');
                var img = cell.querySelector('img');
                if (!img) {
                    img = document.createElement('img');
                    img.alt = '';
                    img.style.cssText = 'width:50px;height:50px;object-fit:cover;display:block;border-radius:3px;';
                    cell.insertBefore(img, cell.firstChild);
                }
                img.src = '/api/bills/' + bid + '/thumbnail?' + Date.now();
                img.onerror = null;
                img.style.display = 'block';
            } else {
                cell.classList.remove('uploading');
            }
        })
        .catch(function() { cell.classList.remove('uploading'); });
    };
    reader.readAsDataURL(file);
}

function deleteThumb(bid, cell) {
    fetch('/api/bills/' + bid + '/thumbnail', { method: 'DELETE' })
    .then(function(r) { return r.json(); })
    .then(function(d) {
        if (d.success) {
            cell.classList.add('no-thumb');
            var img = cell.querySelector('img');
            if (img) img.style.display = 'none';
        }
    });
}

document.addEventListener('paste', function(e) {
    var cell = document.activeElement;
    if (!cell || !cell.classList.contains('thumb-cell')) return;
    var bid = cell.dataset.bid;
    if (!bid) return;
    var file = e.clipboardData && e.clipboardData.files && e.clipboardData.files[0];
    if (!file) return;
    e.preventDefault();
    uploadThumb(bid, file, cell);
});

document.addEventListener('contextmenu', function(e) {
    var cell = e.target.closest('.thumb-cell');
    var menu = document.getElementById('thumbCtxMenu');
    if (!cell || !menu) return;
    e.preventDefault();
    _ctxBid = cell.dataset.bid;
    var hasThumb = !cell.classList.contains('no-thumb');
    document.getElementById('ctxDelete').style.display = hasThumb ? '' : 'none';
    menu.style.left = e.clientX + 'px';
    menu.style.top = e.clientY + 'px';
    menu.style.display = 'block';
});
document.addEventListener('click', function(e) {
    var cell = e.target.closest('.thumb-cell');
    if (cell) cell.focus();
    if (!e.target.closest('.ctx-menu')) {
        document.getElementById('thumbCtxMenu').style.display = 'none';
    }
});
document.getElementById('thumbCtxMenu').addEventListener('click', function(e) {
    var item = e.target.closest('.ctx-menu-item');
    if (!item || !_ctxBid) return;
    var action = item.dataset.action;
    this.style.display = 'none';
    var cell = document.querySelector('.thumb-cell[data-bid="' + _ctxBid + '"]');
    if (!cell) return;
    if (action === 'paste') {
        cell.focus();
    } else if (action === 'select') {
        var input = document.getElementById('thumbFileInput');
        input.value = '';
        input.click();
        input.onchange = function() {
            if (input.files && input.files[0]) {
                uploadThumb(_ctxBid, input.files[0], cell);
            }
        };
    } else if (action === 'delete') {
        deleteThumb(_ctxBid, cell);
    }
});

(function autoRefresh() {
  setTimeout(function() {
    fetch('/api/status')
      .then(function(r) { return r.json(); })
      .then(function(s) {
        if (s.today_bills > 0) {
          location.reload();
        } else {
          autoRefresh();
        }
      })
      .catch(function() { autoRefresh(); });
  }, 30000);
})();
</script>

<div id="editModal" class="modal-overlay" style="display:none;">
  <div class="modal-box">
    <h3>编辑账单</h3>
    <div style="display:grid; grid-template-columns:1fr 1fr; gap:12px;">
      <label style="grid-column:1/-1; font-size:13px; font-weight:500; color:var(--color-text-secondary);">材料工艺</label>
      <input id="editMp" class="form-input" style="grid-column:1/-1;">
      <label style="font-size:13px; color:var(--color-text-secondary);">宽(cm)</label>
      <label style="font-size:13px; color:var(--color-text-secondary);">高(cm)</label>
      <input id="editWidth" type="number" step="0.1" class="form-input">
      <input id="editHeight" type="number" step="0.1" class="form-input">
      <label style="font-size:13px; color:var(--color-text-secondary);">厚度 (mm)</label>
      <label style="font-size:13px; color:var(--color-text-secondary);">数量</label>
      <input id="editThick" type="number" step="0.1" class="form-input">
      <input id="editQty" type="number" class="form-input">
      <label style="grid-column:1/-1; font-size:13px; color:var(--color-text-secondary);">金额 (元) <span id="recalcResult" style="font-weight:400; font-size:11px; color:var(--color-text-muted); margin-left:4px;"></span></label>
      <div style="grid-column:1/-1; display:flex; gap:8px;">
        <input id="editAmount" type="number" step="0.01" class="form-input" style="flex:1; font-size:14px; font-weight:600;">
        <button class="btn btn-outline btn-sm" onclick="recalcPrice()" id="btnRecalc">按尺寸算价</button>
      </div>
      <div id="recalcDetail" style="grid-column:1/-1; font-size:11px; color:var(--color-text-muted); min-height:0;"></div>
    </div>
    <div class="modal-actions">
      <button class="btn btn-outline" onclick="cancelEdit()">取消</button>
      <button class="btn btn-primary" onclick="saveBill()">保存</button>
    </div>
  </div>
</div>

<div class="thumb-lightbox" id="thumbLightbox"><img id="thumbLightboxImg" src="" alt=""></div>

<script>
(function() {
    var lb = document.getElementById('thumbLightbox');
    var lbImg = document.getElementById('thumbLightboxImg');
    if (!lb || !lbImg) return;
    lb.addEventListener('click', function() { lb.classList.remove('show'); });
    document.addEventListener('keydown', function(e) {
        if (e.key === 'Escape' && lb.classList.contains('show')) lb.classList.remove('show');
    });
    document.addEventListener('dblclick', function(e) {
        var cell = e.target.closest('.thumb-cell');
        if (!cell) return;
        var img = cell.querySelector('img');
        if (!img || !img.src || img.style.display === 'none') return;
        lbImg.src = img.src.split('?')[0] + '?_=' + Date.now();
        lb.classList.add('show');
    });
    var popup = document.createElement('div');
    popup.className = 'thumb-preview-popup';
    var popupImg = document.createElement('img');
    popup.appendChild(popupImg);
    document.body.appendChild(popup);
    var _hid = null;
    document.addEventListener('mouseover', function(e) {
        var cell = e.target.closest('.thumb-cell');
        if (cell === _hid) return;
        _hid = cell;
        if (!cell) { popup.classList.remove('show'); return; }
        var img = cell.querySelector('img');
        if (!img || !img.src || img.style.display === 'none') { popup.classList.remove('show'); return; }
        popupImg.src = img.src.split('?')[0];
        popup.classList.add('show');
        positionPreview(e);
    });
    document.addEventListener('mousemove', function(e) {
        if (!popup.classList.contains('show')) return;
        positionPreview(e);
    });
    document.addEventListener('mouseout', function(e) {
        if (_hid && _hid.contains(e.relatedTarget)) return;
        _hid = null;
        popup.classList.remove('show');
    });
    function positionPreview(e) {
        var pw = 280;
        var x = e.clientX + 16, y = e.clientY + 16;
        if (x + pw > window.innerWidth - 16) x = e.clientX - pw - 16;
        if (y + 200 > window.innerHeight - 16) y = Math.max(8, window.innerHeight - 216);
        popup.style.left = x + 'px';
        popup.style.top = y + 'px';
    }
})();
</script>

{% endblock %}
'''

c = c.rstrip('\n') + restore
p.write_text(c, "utf-8")
print("Restored OK")
