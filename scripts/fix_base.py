import pathlib
p = pathlib.Path("C:/Users/K-ai/autozd/templates/base.html")
c = p.read_text("utf-8")
c = c.replace(' hx-boost="true"', "")
p.write_text(c, "utf-8")
print("Fixed")
