from pathlib import Path

settings = Path("upstream/TMessagesProj/src/main/java/org/telegram/ui/QwbzrqgramSettingsActivity.java")
if not settings.exists():
    raise SystemExit("QWBZRQGRAM settings activity was not generated.")

data = settings.read_text(encoding="utf-8")
start_marker = '        HeaderCell adminHeader = new HeaderCell(context);'
end_marker = '        fragmentView = content;'

if start_marker not in data:
    if "adminToken" not in data and "ADMIN_TOKEN Cloudflare" not in data:
        print("Administrator token field is already absent.")
        raise SystemExit(0)
    raise SystemExit("Could not safely locate administrator token settings block.")

start = data.index(start_marker)
end = data.find(end_marker, start)
if end < 0:
    raise SystemExit("Could not safely locate end of administrator token settings block.")

data = data[:start] + data[end:]
settings.write_text(data, encoding="utf-8")
print("Removed administrator token input from QWBZRQGRAM settings.")
