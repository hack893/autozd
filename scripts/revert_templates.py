import pathlib

# ===== Revert base.html =====
p = pathlib.Path("C:/Users/K-ai/autozd/templates/base.html")
c = p.read_text("utf-8")

# Remove external CSS link, add back inline style block
c = c.replace('<link rel="stylesheet" href="{{ url_for(\'static\', filename=\'css/style.css\') }}">\n', "")

# Remove HTMX and Alpine CDN scripts
c = c.replace('''<script src="https://cdn.jsdelivr.net/npm/htmx.org@2.0.4/dist/htmx.min.js"></script>
''', "")
c = c.replace('''<script defer src="https://cdn.jsdelivr.net/npm/alpinejs@3.14.8/dist/cdn.min.js"></script>
''', "")

# Remove hx-boost from body tag
c = c.replace(' hx-boost="true"', "")
c = c.replace(' hx-target="#main-content"', "")
c = c.replace(' hx-select="#main-content"', "")
c = c.replace(' hx-swap="outerHTML"', "")
c = c.replace(' hx-push-url="true"', "")

# Remove hx-boost="false" from dashboard sidebar link
c = c.replace('\n               hx-boost="false"', "")

# Remove the comment we added
c = c.replace('\n            <!-- 其余菜单项保持原样 -->', "")

# Remove external JS src
c = c.replace('''\n    <script src="{{ url_for(\'static\', filename=\'js/app.js\') }}"></script>
    {% block scripts %}{% endblock %}''', "")

p.write_text(c, "utf-8")
print("base.html reverted")

# ===== Revert dashboard.html - strip HTMX/Alpine additions =====
p2 = pathlib.Path("C:/Users/K-ai/autozd/templates/dashboard.html")
c2 = p2.read_text("utf-8")

# Replace date-nav page title back to simple h1
c2 = c2.replace('''<div class="page-title" style="justify-content: space-between; align-items: center;">
    <span>📊 仪表盘</span>
    <div class="date-nav" x-data>
        <a class="date-nav-btn" href="javascript:void(0)"
           @click="window.location.href='/dashboard?show_date='           + window.dateUtils.addDays('{{ show_date }}', -1)">‹</a>
        <span class="date-nav-label">{{ show_date }}</span>
        <a class="date-nav-btn" href="javascript:void(0)"
           @click="window.location.href='/dashboard?show_date='           + window.dateUtils.addDays('{{ show_date }}', 1)">›</a>
        {% if show_date != today %}
        <a href="{{ url_for('dashboard') }}" class="btn btn-sm btn-outline" style="margin-left:4px;">今天</a>
        {% endif %}
    </div>
</div>''', '<h1 class="page-title">📊 仪表盘</h1>')

# Remove x-data div wrapper
c2 = c2.replace('''<div style="margin-bottom: var(--space-sm);">
<div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: var(--space-sm);">''', '<div style="margin-bottom: var(--space-sm); display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">')

# Restore batch confirm button
c2 = c2.replace('''<button class="btn btn-success btn-sm" @click="if(selected.length && confirm('确认选中 ' + selected.length + ' 条？')) { fetch('/api/bills/confirm-batch', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids:selected})}).then(r=>r.json()).then(d=>{ if(d.success) { toast('已确认 ' + d.confirmed + ' 条', 'success'); selected = []; setTimeout(() => location.reload(), 500); } else { toast('确认失败', 'error'); } }) }" :disabled="selected.length === 0" id="btnBatchConfirm">''', '<button class="btn btn-success btn-sm" onclick="batchConfirm()" id="btnBatchConfirm" disabled>')

# Restore batch delete button
c2 = c2.replace('''<button class="btn btn-danger btn-sm" @click="if(selected.length && confirm('确定删除选中 ' + selected.length + ' 条？')) { fetch('/api/bills/delete-batch', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids:selected})}).then(r=>r.json()).then(d=>{ if(d.success) { toast('已删除 ' + d.deleted + ' 条', 'success'); selected = []; setTimeout(() => location.reload(), 500); } else { toast('删除失败', 'error'); } }) }" :disabled="selected.length === 0" id="btnBatchDelete">''', '<button class="btn btn-danger btn-sm" onclick="batchDelete()" id="btnBatchDelete" disabled>')

# Restore checkbox
c2 = c2.replace('''<input type="checkbox" @change="if($el.checked) { selected = [...document.querySelectorAll('.bill-check')].map(c => c.value); } else { selected = []; }"> 全选''', '<input type="checkbox" onchange="toggleAll(this)"> 全选')

# Restore x-text back to spans
c2 = c2.replace('<span x-text="selected.length">0</span>', '<span id="selectedCount">0</span>')

# Restore x-model to onchange
c2 = c2.replace('x-model="selected"', 'onchange="updateBatchBtn()"')

# Restore empty state text
c2 = c2.replace('{{ show_date }} 暂无账单数据', '今日暂无账单数据')
c2 = c2.replace('运行 python main.py daily 扫描文件，或切换日期查看历史', '运行 python main.py daily 扫描当日文件')

# Remove initCharts wrapper and HTMX listener
c2 = c2.replace('function initCharts() {\nfunction $(id) { return document.getElementById(id); }', 'function $(id) { return document.getElementById(id); }')
c2 = c2.replace('}\ninitCharts();\ncheckFeishuStatus();', 'checkFeishuStatus();')
c2 = c2.replace('if (window.drChart) window.drChart.destroy();\n    window.drChart = ', '')
c2 = c2.replace('if (window.dtChart) window.dtChart.destroy();\n    window.dtChart = ', '')
c2 = c2.replace("\ndocument.addEventListener('htmx:afterSwap', function() { initCharts(); });\n", "\n")

# Remove the extra function keyword that was duplicated
c2 = c2.replace('\nfunction\nfunction toggleFeishu', '\nfunction toggleFeishu')

p2.write_text(c2, "utf-8")
print("dashboard.html reverted")

print("All reverted")
