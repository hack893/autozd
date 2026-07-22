import pathlib
p = pathlib.Path("C:/Users/K-ai/autozd/src/web_ui.py")
c = p.read_text("utf-8")
c = c.replace('''static_folder=str(ROOT / "static"),''', 'static_folder=None,')
c = c.replace('''    static_url_path="/static",\n''', '')
p.write_text(c, "utf-8")
print("Reverted")
