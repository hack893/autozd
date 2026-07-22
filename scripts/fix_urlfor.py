import pathlib
p = pathlib.Path("C:/Users/K-ai/autozd/templates/dashboard.html")
c = p.read_text("utf-8")

# Replace the broken Jinja2 expressions using literal backslash-quote
import re

# Match: url_for(\"dashboard\")
c = re.sub(r'url_for\(\\"dashboard\\"\)', '/dashboard', c)

p.write_text(c, "utf-8")
print("Fixed")
