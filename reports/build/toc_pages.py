"""Find the page of each H1 in the rendered PDF and store it in the spec."""
import json, subprocess, sys
spec_path, pdf = sys.argv[1], sys.argv[2]
spec = json.load(open(spec_path))
n = int([l for l in subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout.splitlines() if l.startswith("Pages")][0].split()[1])
pages = [subprocess.run(["pdftotext", "-f", str(i), "-l", str(i), "-layout", pdf, "-"], capture_output=True, text=True).stdout for i in range(1, n + 1)]
heads = [b[1] for b in spec["blocks"] if b[0] == "h1"]
toc_pg = next(i + 1 for i in range(n) if any(l.strip() == 'Contents' for l in pages[i].splitlines()))
entries, start = [], toc_pg + 1
for h in heads:
    key = " ".join(h.split()[:6])
    pg = next((i + 1 for i in range(start - 1, n) if any(" ".join(l.split()).startswith(key) for l in pages[i].splitlines())), None)
    if pg is None:
        sys.exit("not found: " + h)
    entries.append([h, pg]); start = pg
if "--check" in sys.argv:
    bad = [(a, b) for a, b in zip(spec.get("toc_entries", []), entries) if a != b]
    print("contents page numbers", "OK" if not bad else f"MISMATCH {bad}")
else:
    spec["toc_entries"] = entries
    json.dump(spec, open(spec_path, "w"), indent=1)
    print(len(entries), "entries")
