import pathlib

f = pathlib.Path("C:/Users/K-ai/autozd/templates/dashboard.html")
c = f.read_text("utf-8")

old_url_for = '''window.location.href='{{ url_for("dashboard") }}?show_date='           + window.dateUtils.addDays('{{ show_date }}', -1)'''
new_url_for = "window.location.href='/dashboard?show_date=' + window.dateUtils.addDays('{{ show_date }}', -1)"
c = c.replace(old_url_for, new_url_for)

old_url_for2 = '''window.location.href='{{ url_for("dashboard") }}?show_date='           + window.dateUtils.addDays('{{ show_date }}', 1)'''
new_url_for2 = "window.location.href='/dashboard?show_date=' + window.dateUtils.addDays('{{ show_date }}', 1)"
c = c.replace(old_url_for2, new_url_for2)

f.write_text(c, "utf-8")
print("Fixed")
