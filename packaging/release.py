"""Publishes a release of QL Highlights to GitHub.

    python packaging\\release.py            (after bumping VERSION in app.py and adding it to CHANGELOG.md)

1. checks: committed and pushed, the version is new, CHANGELOG.md has notes for it
2. builds the app (build.py) -> QL_Highlights_<v>.zip
3. makes the code update app-<v>-r<runtime>.zip and signs it with the release key
   (%USERPROFILE%\\.ql-highlights\\release-signing-key.pem, never in the repository; keep a backup of it:
   without it, installed copies can't take code updates any more and people must download the full zip)
4. tags v<v> and creates the GitHub release with all three files
"""
import json, os, re, shutil, subprocess, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import build                                                    # noqa: E402
KEY = os.path.join(os.path.expanduser("~"), ".ql-highlights", "release-signing-key.pem")


def gh():
    return shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"


def out(*a):
    return subprocess.run(a, cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def notes_for(v):
    text = open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8").read()
    m = re.search(r"^## %s\b[^\n]*\n(.*?)(?=^## |\Z)" % re.escape(v), text, re.M | re.S)
    if not m or not m.group(1).strip(): sys.exit(f"CHANGELOG.md has no notes under '## {v}'.")
    return m.group(1).strip()


def main():
    v = re.search(r'^VERSION = "([^"]+)"', open(os.path.join(ROOT, "app.py"), encoding="utf-8").read(), re.M).group(1)
    runtime = int(re.search(r"^RUNTIME = (\d+)", open(os.path.join(HERE, "launch.py"), encoding="utf-8").read(), re.M).group(1))
    if out("git", "status", "--porcelain"): sys.exit("Commit your changes first (git status is not clean).")
    out("git", "fetch", "--tags", "origin")
    if out("git", "tag", "-l", f"v{v}"): sys.exit(f"v{v} is already released: bump VERSION in app.py.")
    if out("git", "rev-list", "--count", "@{u}..HEAD") != "0": sys.exit("Push your commits first (git push).")
    notes = notes_for(v)
    if not os.path.isfile(KEY): sys.exit(f"Release key not found: {KEY}")

    subprocess.run([build.PY if os.path.isfile(build.PY) else sys.executable, os.path.join(HERE, "build.py")], check=True)
    full = os.path.join(build.DIST, f"QL_Highlights_{v}.zip")

    code = os.path.join(build.DIST, f"app-{v}-r{runtime}.zip")
    with zipfile.ZipFile(code, "w", zipfile.ZIP_DEFLATED) as z:
        for n in build.STUDIO_MODULES + build.HELPER_MODULES + ["ui.html"]:
            z.write(os.path.join(build.SRC, n), n)
        z.write(build.RUST_DLL, "qlhdemo.dll")             # the fast demo reader travels with code updates too
        z.writestr("manifest.json", json.dumps({"version": v, "runtime": runtime}))
    sign = ("from cryptography.hazmat.primitives import serialization as s; import sys\n"
            "k = s.load_pem_private_key(open(sys.argv[1], 'rb').read(), None)\n"
            "open(sys.argv[2] + '.sig', 'wb').write(k.sign(open(sys.argv[2], 'rb').read()))\n")
    subprocess.run([build.PY, "-c", sign, KEY, code], check=True)
    import ed25519, updates                                     # check it the way the app will
    if not ed25519.verify(bytes.fromhex(updates.PUBLIC_KEY), open(code, "rb").read(), open(code + ".sig", "rb").read()):
        sys.exit("The signature does not match the public key in updates.py. Not releasing.")

    nf = os.path.join(build.BUILD, "notes.md"); open(nf, "w", encoding="utf-8").write(notes)
    out("git", "tag", "-a", f"v{v}", "-m", f"QL Highlights {v}"); out("git", "push", "origin", f"v{v}")
    subprocess.run([gh(), "release", "create", f"v{v}", full, code, code + ".sig", "--title", f"QL Highlights {v}",
                    "--notes-file", nf, "--verify-tag"], cwd=ROOT, check=True)
    print(f"\nReleased QL Highlights {v}. Installed copies will offer the update.")


if __name__ == "__main__":
    main()
