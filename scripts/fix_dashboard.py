import pathlib

f = pathlib.Path("C:/Users/K-ai/autozd/templates/dashboard.html")
c = f.read_text("utf-8")

c = c.replace(
    '<h1 class="page-title">\U0001f4ca \u4eea\u8868\u76d8</h1>',
    '<div class="page-title" style="justify-content: space-between; align-items: center;">\n'
    '    <span>\U0001f4ca \u4eea\u8868\u76d8</span>\n'
    '    <div class="date-nav" x-data>\n'
    '        <a class="date-nav-btn" href="javascript:void(0)"\n'
    '           @click="window.location.href=\x27{{ url_for(\x5c\x22dashboard\x5c\x22) }}?show_date=\x27'
    '           + window.dateUtils.addDays(\x27{{ show_date }}\x27, -1)">\u2039</a>\n'
    '        <span class="date-nav-label">{{ show_date }}</span>\n'
    '        <a class="date-nav-btn" href="javascript:void(0)"\n'
    '           @click="window.location.href=\x27{{ url_for(\x5c\x22dashboard\x5c\x22) }}?show_date=\x27'
    '           + window.dateUtils.addDays(\x27{{ show_date }}\x27, 1)">\u203a</a>\n'
    '        {% if show_date != today %}\n'
    '        <a href="{{ url_for(\x27dashboard\x27) }}" class="btn btn-sm btn-outline" style="margin-left:4px;">\u4eca\u5929</a>\n'
    '        {% endif %}\n'
    '    </div>\n'
    '</div>'
)

c = c.replace('<span id="selectedCount">0</span>', '<span x-text="selected.length">0</span>')
c = c.replace('<span id="selectedCount2">0</span>', '<span x-text="selected.length">0</span>')
c = c.replace(
    '<input type="checkbox" onchange="toggleAll(this)"> \u5168\u9009',
    '<input type="checkbox" @change="if($el.checked) { selected = [...document.querySelectorAll(\x27.bill-check\x27)].map(c => c.value); } else { selected = []; }"> \u5168\u9009'
)
c = c.replace('onchange="updateBatchBtn()"', 'x-model="selected"')
c = c.replace(
    '<div class="empty-text">\u4eca\u65e5\u6682\u65e0\u8d26\u5355\u6570\u636e</div>',
    '<div class="empty-text">{{ show_date }} \u6682\u65e0\u8d26\u5355\u6570\u636e</div>'
)
c = c.replace(
    'function $(id) { return document.getElementById(id); }',
    'function initCharts() {\nfunction $(id) { return document.getElementById(id); }'
)
c = c.replace('checkFeishuStatus();', '}\ninitCharts();\ncheckFeishuStatus();')
c = c.replace('new Chart(drCtx, {', 'if (window.drChart) window.drChart.destroy();\n    window.drChart = new Chart(drCtx, {')
c = c.replace('new Chart(dtCtx, {', 'if (window.dtChart) window.dtChart.destroy();\n    window.dtChart = new Chart(dtCtx, {')

idx = c.rfind("});\n}\n\nfunction")
if idx > 0:
    c = c[:idx] + "});\n}\n\ndocument.addEventListener('htmx:afterSwap', function() { initCharts(); });\n\nfunction"

f.write_text(c, "utf-8")
print("OK")
