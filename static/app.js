/* =============================================================
   自动账单系统 - 前端模块
   =============================================================
   使用: <script src="{{ url_for('static', filename='app.js') }}"></script>
   所有 JS 以 App 命名空间组织，避免全局污染。
   ============================================================= */

var App = window.App || {};

// ===== Helper =====
function $(id) { return document.getElementById(id); }
function $$(sel) { return document.querySelectorAll(sel); }

// ===== Toast 通知系统 =====
App.toast = {
  _container: null,
  _ensureContainer: function() {
    if (!this._container) {
      this._container = $('toast-container');
      if (!this._container) {
        this._container = document.createElement('div');
        this._container.id = 'toast-container';
        this._container.className = 'toast-container';
        document.body.appendChild(this._container);
      }
    }
    return this._container;
  },
  show: function(message, type, duration) {
    type = type || 'success';
    duration = duration || 3000;
    var container = this._ensureContainer();
    var el = document.createElement('div');
    el.className = 'toast toast-' + type;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(function() {
      el.classList.add('toast-out');
      setTimeout(function() { el.remove(); }, 200);
    }, duration);
  },
  success: function(msg, dur) { this.show(msg, 'success', dur); },
  error: function(msg, dur) { this.show(msg, 'error', dur || 5000); },
  warning: function(msg, dur) { this.show(msg, 'warning', dur || 4000); },
  info: function(msg, dur) { this.show(msg, 'info', dur); },
};

// ===== AJAX 封装 =====
App.fetch = function(url, options) {
  options = options || {};
  options.headers = options.headers || {};
  if (options.body && typeof options.body === 'object' && !(options.body instanceof FormData)) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(options.body);
  }
  options.headers['X-Requested-With'] = 'XMLHttpRequest';
  return fetch(url, options)
    .then(function(r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json().catch(function() { return null; });
    })
    .catch(function(err) {
      App.toast.error('请求失败: ' + err.message);
      throw err;
    });
};

// ===== 确认对话框 =====
App.confirm = function(message) { return window.confirm(message); };

// ===== 缩略图操作 =====
App.Thumbnail = {
  _bid: null,
  init: function() { this._setupPaste(); this._setupContextMenu(); this._setupLightbox(); this._setupPreview(); },
  upload: function(bid, file, cell) {
    if (!file || !file.type.startsWith('image/')) return;
    cell.classList.add('uploading');
    var self = this;
    var reader = new FileReader();
    reader.onload = function(ev) {
      App.fetch('/api/bills/' + bid + '/thumbnail', { method: 'POST', body: { image: ev.target.result } })
        .then(function(d) {
          if (d && d.success) {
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
          } else { cell.classList.remove('uploading'); }
        }).catch(function() { cell.classList.remove('uploading'); });
    };
    reader.readAsDataURL(file);
  },
  remove: function(bid, cell) {
    App.fetch('/api/bills/' + bid + '/thumbnail', { method: 'DELETE' })
      .then(function(d) { if (d && d.success) { cell.classList.add('no-thumb'); var img = cell.querySelector('img'); if (img) img.style.display = 'none'; } });
  },
  _setupPaste: function() {
    var self = this;
    document.addEventListener('paste', function(e) {
      var cell = document.activeElement;
      if (!cell || !cell.classList.contains('thumb-cell')) return;
      var bid = cell.dataset.bid;
      if (!bid) return;
      var file = e.clipboardData && e.clipboardData.files && e.clipboardData.files[0];
      if (!file) return;
      e.preventDefault();
      self.upload(bid, file, cell);
    });
  },
  _setupContextMenu: function() {
    var self = this;
    var menu = document.getElementById('thumbCtxMenu');
    if (!menu) return;
    document.addEventListener('contextmenu', function(e) {
      var cell = e.target.closest('.thumb-cell');
      if (!cell || !menu) return;
      e.preventDefault();
      self._bid = cell.dataset.bid;
      var hasThumb = !cell.classList.contains('no-thumb');
      var delItem = document.getElementById('ctxDelete');
      if (delItem) delItem.style.display = hasThumb ? '' : 'none';
      menu.style.left = e.clientX + 'px';
      menu.style.top = e.clientY + 'px';
      menu.style.display = 'block';
    });
    document.addEventListener('click', function(e) {
      var cell = e.target.closest('.thumb-cell');
      if (cell) cell.focus();
      if (!e.target.closest('.ctx-menu')) menu.style.display = 'none';
    });
    menu.addEventListener('click', function(e) {
      var item = e.target.closest('.ctx-menu-item');
      if (!item || !self._bid) return;
      var action = item.dataset.action;
      menu.style.display = 'none';
      var cell = document.querySelector('.thumb-cell[data-bid="' + self._bid + '"]');
      if (!cell) return;
      if (action === 'paste') { cell.focus(); }
      else if (action === 'select') {
        var input = document.getElementById('thumbFileInput');
        if (input) { input.value = ''; input.click(); input.onchange = function() { if (input.files && input.files[0]) self.upload(self._bid, input.files[0], cell); }; }
      } else if (action === 'delete') { self.remove(self._bid, cell); }
    });
  },
  _setupLightbox: function() {
    var lb = document.getElementById('thumbLightbox');
    var lbImg = document.getElementById('thumbLightboxImg');
    if (!lb || !lbImg) return;
    lb.addEventListener('click', function() { lb.classList.remove('show'); });
    document.addEventListener('keydown', function(e) { if (e.key === 'Escape' && lb.classList.contains('show')) lb.classList.remove('show'); });
    document.addEventListener('dblclick', function(e) {
      var cell = e.target.closest('.thumb-cell');
      if (!cell) return;
      var img = cell.querySelector('img');
      if (!img || !img.src || img.style.display === 'none') return;
      lbImg.src = img.src.split('?')[0] + '?_=' + Date.now();
      lb.classList.add('show');
    });
  },
  _setupPreview: function() {
    var popup = document.createElement('div');
    popup.className = 'thumb-preview-popup';
    var popupImg = document.createElement('img');
    popup.appendChild(popupImg);
    document.body.appendChild(popup);
    var hid = null;
    var _pos = function(e, el) { var pw=280,x=e.clientX+16,y=e.clientY+16;if(x+pw>window.innerWidth-16)x=e.clientX-pw-16;if(y+200>window.innerHeight-16)y=Math.max(8,window.innerHeight-216);el.style.left=x+'px';el.style.top=y+'px'; };
    document.addEventListener('mouseover', function(e) {
      var cell = e.target.closest('.thumb-cell');
      if (cell === hid) return; hid = cell;
      if (!cell) { popup.classList.remove('show'); return; }
      var img = cell.querySelector('img');
      if (!img || !img.src || img.style.display === 'none') { popup.classList.remove('show'); return; }
      popupImg.src = img.src.split('?')[0];
      popup.classList.add('show');
      _pos(e, popup);
    });
    document.addEventListener('mousemove', function(e) { if (popup.classList.contains('show')) _pos(e, popup); });
    document.addEventListener('mouseout', function(e) { if (hid && hid.contains(e.relatedTarget)) return; hid = null; popup.classList.remove('show'); });
  }
};

// ===== 账单操作 =====
App.Bills = {
  // --- 手动下单 ---
  _createCustomerTimer: null,
  showCreateModal: function() {
    var modal = $('createModal');
    if (!modal) return;
    $('createCustomer').value = '';
    $('createCustomerDropdown').style.display = 'none';
    $('createDate').value = new Date().toISOString().slice(0,10);
    $('createQty').value = '1';
    $('createMp').value = '';
    $('createWidth').value = '';
    $('createHeight').value = '';
    $('createThick').value = '';
    $('createAmount').value = '';
    $('createRecalcDetail').innerHTML = '';
    modal.style.display = 'flex';
    setTimeout(function() { $('createCustomer').focus(); }, 100);
  },
  cancelCreate: function() {
    $('createModal').style.display = 'none';
  },
  createRecalc: function() {
    var btn = $('btnCreateRecalc'); if (!btn) return;
    btn.disabled = true; btn.textContent = '计算中..';
    $('createRecalcDetail').innerHTML = '';
    var data = {
      material_process: $('createMp').value.trim(),
      width_cm: parseFloat($('createWidth').value) || 0,
      height_cm: parseFloat($('createHeight').value) || 0,
      thickness_mm: parseFloat($('createThick').value) || null,
      quantity: parseInt($('createQty').value) || 1,
    };
    App.fetch('/api/bills/recalc', { method: 'POST', body: data })
      .then(function(d) {
        btn.disabled = false; btn.textContent = '按尺寸算价';
        if (d && d.success) {
          $('createAmount').value = d.amount.toFixed(2);
          $('createRecalcDetail').innerHTML = '材料: ' + (d.material_name || '-') + ' | 工艺: ' + (d.process_name || '-') + ' | 材料费 ¥' + (d.material_fee || 0).toFixed(2) + ' | 工艺费 ¥' + (d.process_fee || 0).toFixed(2) + ' | 面积: ' + (d.area_cm2 || 0).toFixed(1) + 'cm²';
        } else {
          $('createRecalcDetail').innerHTML = '<span style="color:var(--color-warning);">计算失败: ' + (d && d.error || '未知') + '</span>';
        }
      }).catch(function() { btn.disabled = false; btn.textContent = '按尺寸算价'; });
  },
  submitCreate: function() {
    var customer = $('createCustomer').value.trim();
    if (!customer) { App.toast.error('请输入客户名'); $('createCustomer').focus(); return; }
    if ($('btnCreateRecalc').disabled) { App.toast.warning('请等待算价完成'); return; }
    var data = {
      customer: customer,
      bill_date: $('createDate').value,
      material_process: $('createMp').value.trim(),
      width_cm: parseFloat($('createWidth').value) || null,
      height_cm: parseFloat($('createHeight').value) || null,
      thickness_mm: parseFloat($('createThick').value) || null,
      quantity: parseInt($('createQty').value) || 1,
      amount: parseFloat($('createAmount').value) || 0,
    };
    App.fetch('/api/bills/create', { method: 'POST', body: data })
      .then(function(d) {
        if (d && d.success) {
          App.toast.success(d.message || '订单已创建 ✅');
          App.Bills.cancelCreate();
          setTimeout(function() { location.reload(); }, 500);
        } else {
          App.toast.error('创建失败: ' + (d && d.error || '未知错误'));
        }
      });
  },
  _setupCustomerAutocomplete: function() {
    var input = $('createCustomer');
    var dropdown = $('createCustomerDropdown');
    if (!input || !dropdown) return;
    var self = this;
    input.addEventListener('input', function() {
      clearTimeout(self._createCustomerTimer);
      var q = input.value.trim();
      if (!q) { dropdown.style.display = 'none'; return; }
      self._createCustomerTimer = setTimeout(function() {
        App.fetch('/api/customers/search?q=' + encodeURIComponent(q))
          .then(function(d) {
            if (!d || !d.success) return;
            var list = d.customers || [];
            dropdown.innerHTML = '';
            if (list.length === 0) {
              dropdown.innerHTML = '<div style="padding:8px 12px;font-size:12px;color:var(--color-text-muted);">按回车创建新客户</div>';
              dropdown.style.display = 'block'; return;
            }
            list.forEach(function(c) {
              var item = document.createElement('div');
              item.textContent = c.name;
              item.style.cssText = 'padding:8px 12px;font-size:13px;cursor:pointer;';
              item.addEventListener('mouseenter', function() { this.style.background = 'var(--color-bg)'; });
              item.addEventListener('mouseleave', function() { this.style.background = ''; });
              item.addEventListener('click', function() { input.value = c.name; dropdown.style.display = 'none'; });
              dropdown.appendChild(item);
            });
            dropdown.style.display = 'block';
          });
      }, 200);
    });
    input.addEventListener('blur', function() { setTimeout(function() { dropdown.style.display = 'none'; }, 200); });
    input.addEventListener('focus', function() {
      if (input.value.trim() && dropdown.children.length) dropdown.style.display = 'block';
    });
    input.addEventListener('keydown', function(e) {
      if (e.key === 'Enter' && dropdown.style.display === 'block' && dropdown.firstChild) {
        var first = dropdown.firstChild;
        if (first.textContent && first.textContent !== '按回车创建新客户') {
          input.value = first.textContent;
          dropdown.style.display = 'none';
          e.preventDefault();
        }
      }
    });
  },
  confirmOne: function(bid) { App.fetch('/bills/'+bid+'/confirm',{method:'POST'}).then(function(d){if(d&&d.success){App.toast.success('已确认');location.reload();}}); },
  resetOne: function(bid) { if(!App.confirm('重置为待确认？'))return; App.fetch('/bills/'+bid+'/reset',{method:'POST'}).then(function(d){if(d&&d.success)location.reload();}); },
  deleteOne: function(bid) { if(!App.confirm('确定删除此订单吗？此操作不可撤销。'))return; App.fetch('/bills/'+bid+'/delete',{method:'POST'}).then(function(d){if(d&&d.success)location.reload();else alert('删除失败');}); },
  _editingId: null,
  edit: function(id,mp,w,h,t,q,amt) {
    this._editingId=id;
    $('editMp').value=mp||''; $('editWidth').value=w||''; $('editHeight').value=h||''; $('editThick').value=t||''; $('editQty').value=q||1; $('editAmount').value=amt||0;
    $('editModal').style.display='flex';
  },
  cancelEdit: function() { this._editingId=null; $('editModal').style.display='none'; },
  saveEdit: function() {
    var data={material_process:$('editMp').value.trim(),width_cm:parseFloat($('editWidth').value)||null,height_cm:parseFloat($('editHeight').value)||null,thickness_mm:parseFloat($('editThick').value)||null,quantity:parseInt($('editQty').value)||1,amount:parseFloat($('editAmount').value)||0};
    App.fetch('/api/bills/'+this._editingId+'/update',{method:'POST',body:data}).then(function(d){if(d&&d.success)location.reload();else alert('保存失败: '+(d&&d.error||'未知错误'));});
  },
  recalcPrice: function() {
    var btn=$('btnRecalc');if(!btn)return;btn.disabled=true;btn.textContent='计算中..';
    $('recalcResult').textContent='';$('recalcDetail').innerHTML='';
    var data={material_process:$('editMp').value.trim(),width_cm:parseFloat($('editWidth').value)||0,height_cm:parseFloat($('editHeight').value)||0,thickness_mm:parseFloat($('editThick').value)||null,quantity:parseInt($('editQty').value)||1};
    App.fetch('/api/bills/'+this._editingId+'/recalc',{method:'POST',body:data}).then(function(d){btn.disabled=false;btn.textContent='按此尺寸算价';if(d&&d.success){$('editAmount').value=d.amount.toFixed(2);$('recalcResult').textContent='已自动计算 单价'+d.unit_price+'元';$('recalcDetail').innerHTML='材料: '+(d.material_name||'-')+' | 工艺: '+(d.process_name||'-')+' | 材料费 '+(d.material_fee||0).toFixed(2)+' | 工艺费 '+(d.process_fee||0).toFixed(2)+' | 面积: '+(d.area_cm2||0).toFixed(1)+'cm';}else{$('recalcResult').textContent='E:'+(d&&d.error||'计算失败');}}).catch(function(){btn.disabled=false;btn.textContent='按此尺寸算价';$('recalcResult').textContent='请求失败';});
  },
  updateBatchBtn: function() {
    var checks=document.querySelectorAll('.bill-check:checked'),count=checks.length;
    var e1=$('selectedCount'),e2=$('selectedCount2');if(e1)e1.textContent=count;if(e2)e2.textContent=count;
    var b1=$('btnBatchConfirm'),b2=$('btnBatchDelete');if(b1)b1.disabled=count===0;if(b2)b2.disabled=count===0;
  },
  toggleAll: function(el) { document.querySelectorAll('.bill-check').forEach(function(c){c.checked=el.checked;});App.Bills.updateBatchBtn(); },
  batchConfirm: function() {
    var ids=[];document.querySelectorAll('.bill-check:checked').forEach(function(c){ids.push(c.value);});if(!ids.length)return;
    App.fetch('/api/bills/confirm-batch',{method:'POST',body:{ids:ids}}).then(function(d){if(d&&d.success)location.reload();else alert('确认失败');});
  },
  batchDelete: function() {
    var ids=[];document.querySelectorAll('.bill-check:checked').forEach(function(c){ids.push(c.value);});if(!ids.length)return;
    if(!App.confirm('确定删除选中的 '+ids.length+' 条订单吗？此操作不可撤销。'))return;
    App.fetch('/api/bills/delete-batch',{method:'POST',body:{ids:ids}}).then(function(d){if(d&&d.success)location.reload();else alert('删除失败');});
  }
};
// 自动初始化手动下单的客户自动补全
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', function() { App.Bills._setupCustomerAutocomplete(); });
} else {
  setTimeout(function() { App.Bills._setupCustomerAutocomplete(); }, 100);
}

// ===== 飞书控制 =====
App.Feishu = {
  toggle: function() {
    App.fetch('/api/feishu/status').then(function(s){
      if(s&&s.running){App.fetch('/api/feishu/stop',{method:'POST'}).then(function(){App.Feishu._updateBtn(false);App.toast.info('飞书报价已停止');});}
      else{App.fetch('/api/feishu/start',{method:'POST'}).then(function(){App.Feishu._updateBtn(true);App.toast.success('飞书报价已启动');});}
    });
  },
  checkStatus: function() { App.fetch('/api/feishu/status').then(function(s){if(s)App.Feishu._updateBtn(s.running);}); },
  _updateBtn: function(running) {
    var btn=$('btnFeishu');if(!btn)return;
    var st=$('feishuStatus');
    if(running){btn.textContent='⏹ 停止飞书报价';btn.className='btn btn-danger';if(st){st.innerHTML='<span class="text-success">● 运行中</span>';}}
    else{btn.textContent='💬 启动飞书报价';btn.className='btn btn-outline';if(st){st.textContent='已停止';st.style.color='var(--color-text-muted)';}}
  }
};

// ===== 扫描操作 =====
App.Scan = {
  run: function() {
    var di=$('scanDate'),date=di?di.value:new Date().toISOString().slice(0,10);
    App.toast.info('⏳ 扫描已启动（'+date+'）...');
    App.fetch('/api/run-scan',{method:'POST',body:{date:date}}).then(function(d){
      if(!d||!d.success){App.toast.error('❌ '+(d&&d.error||'启动失败'));return;}
      // 轮询扫描状态，直到完成或超时兜底
      var done=false, elapsed=0, MAX_WAIT=180000;  // 最长等3分钟
      function reload(){if(done)return;done=true;location.reload();}
      (function poll(){
        if(elapsed>=MAX_WAIT){reload();return;}
        App.fetch('/api/scan-status').then(function(s){
          if(s&&!s.running){reload();return;}
          elapsed+=2000;
          setTimeout(poll,2000);
        }).catch(function(){elapsed+=2000;setTimeout(poll,2000);});
      })();
    });
  },
  runDaily: function() { App.toast.info('⏳ 正在执行日结...');App.fetch('/api/run-daily',{method:'POST'}).then(function(d){if(d&&d.success){App.toast.success('✅ 日结完成');location.reload();}else App.toast.error('❌ '+(d&&d.error||'失败'));}); },
  runConfirm: function() { App.toast.info('⏳ 正在确认...');App.fetch('/api/run-confirm',{method:'POST'}).then(function(d){if(d&&d.success){App.toast.success('✅ 已确认');location.reload();}else App.toast.error('❌ '+(d&&d.error||'失败'));}); }
};

// ===== 异常操作 =====
App.Anomaly = {
  dismiss: function(id) { App.fetch('/api/anomalies/'+id+'/dismiss',{method:'POST'}).then(function(d){if(d&&d.success){var el=$('anomaly-'+id);if(el)el.style.display='none';}}); },
  clearAll: function(level) {
    var labels={info:'提示',high:'警告',critical:'报错'};
    if(!App.confirm('确定清除所有'+(labels[level]||'')+'吗？'))return;
    App.fetch('/api/anomalies/clear',{method:'POST',body:{level:level}}).then(function(d){if(d&&d.success)location.reload();});
  },
  addRule: function(aid,btn) {
    btn.disabled=true;btn.textContent='添加中..';
    App.fetch('/api/anomalies/'+aid+'/add-rule',{method:'POST'}).then(function(d){
      if(d&&d.success){var row=$('anomaly-'+aid);if(row)row.style.display='none';App.toast.success(d.message||'规则已添加');}
      else{alert('添加失败: '+(d&&d.error||'未知错误'));btn.disabled=false;btn.textContent='+ 添加规则';}
    }).catch(function(){alert('请求失败');btn.disabled=false;btn.textContent='+ 添加规则';});
  }
};

// ===== AGENT 控制 =====
App.Agent = {
  _timer: null,
  checkStatus: function() {
    App.fetch('/api/agent/status').then(function(s){ if (s) App.Agent._updateUI(s); });
  },
  toggle: function() {
    App.fetch('/api/agent/status').then(function(s){
      if (s && s.running) {
        App.fetch('/api/agent/stop', {method:'POST'}).then(function(){
          App.toast.info('AGENT 已停止');
          App.Agent._updateUI({running:false});
        });
      } else {
        App.fetch('/api/agent/start', {method:'POST'}).then(function(){
          App.toast.success('AGENT 已启动');
          App.Agent.checkStatus();
        });
      }
    });
  },
  _updateUI: function(s) {
    var badge=$('agentStatusBadge'),btn=$('btnAgentToggle'),ind=$('agentIndicator');
    if (s && s.running) {
      if(badge){badge.textContent='● 运行中';badge.className='badge badge-green';}
      if(btn)btn.textContent='⏹ 停止';
      if(ind)ind.innerHTML='🤖 <span class="text-success">AGENT运行中</span>';
      var st=s.stats||{};
      if($('agentScanned'))$('agentScanned').textContent=st.files_scanned||0;
      if($('agentAutoConfirmed'))$('agentAutoConfirmed').textContent=st.bills_auto_confirmed||0;
      if($('agentPendingReview'))$('agentPendingReview').textContent=st.bills_pending_review||0;
      if($('agentStartTime'))$('agentStartTime').textContent=(st.started_at||'').slice(0,16).replace('T',' ')||'-';
    } else {
      if(badge){badge.textContent='● 已停止';badge.className='badge badge-red';}
      if(btn)btn.textContent='▶ 启动';
      if(ind)ind.innerHTML='🤖 <span class="text-muted">AGENT已停止</span>';
      ['agentScanned','agentAutoConfirmed','agentPendingReview'].forEach(function(id){var e=$(id);if(e)e.textContent='-';});
      if($('agentStartTime'))$('agentStartTime').textContent='-';
    }
  }
};

// ===== 仪表盘自动刷新 =====
App.autoRefresh = function(interval) {
  interval = interval || 30000;
  (function poll() {
    setTimeout(function() {
      App.fetch('/api/status').then(function(s) {
        if (s && s.today_bills > 0) { location.reload(); }
        else { poll(); }
      }).catch(function() { poll(); });
    }, interval);
  })();
};
