import pathlib

p = pathlib.Path("C:/Users/K-ai/autozd/templates/dashboard.html")
c = p.read_text("utf-8")

c = c.replace("'{{ /dashboard }}?show_date='", "'/dashboard?show_date='")

p.write_text(c, "utf-8")
print("OK")
