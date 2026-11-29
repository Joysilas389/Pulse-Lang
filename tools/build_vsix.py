"""Package the VS Code extension (editors/vscode) as a .vsix file, with Python only.

    cd editors/vscode && npm install --omit=dev      (once: fetches vscode-languageclient)
    python tools/build_vsix.py                       writes editors/vscode/pulse-lang-<version>.vsix

A .vsix is a zip file with a manifest; this writes the same layout as Microsoft's `vsce package`.
"""
import json
import os
import sys
import zipfile
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = os.path.join(ROOT, "editors", "vscode")
SKIP_DIRS = {".vscode", "test", ".git"}
SKIP_FILES = {".vscodeignore", ".gitignore", "package-lock.json"}

CONTENT_TYPES = {".json": "application/json", ".js": "application/javascript", ".md": "text/markdown",
                 ".txt": "text/plain", ".vsixmanifest": "text/xml", ".xml": "text/xml", ".ts": "text/plain",
                 ".map": "application/json", ".png": "image/png", ".svg": "image/svg+xml"}


def files():
    for base, dirs, names in os.walk(EXT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for n in sorted(names):
            if n in SKIP_FILES or n.endswith(".vsix"):
                continue
            full = os.path.join(base, n)
            rel = os.path.relpath(full, EXT).replace(os.sep, "/")
            if rel == "LICENSE":
                yield full, "extension/LICENSE.txt"
            else:
                yield full, "extension/" + rel


def manifest(pkg: dict) -> str:
    repo = (pkg.get("repository") or {}).get("url", "")
    tags = ",".join(pkg.get("keywords", []) + ["pulse", "__ext_pulse"])
    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{escape(pkg['name'])}" Version="{escape(pkg['version'])}" Publisher="{escape(pkg['publisher'])}" />
    <DisplayName>{escape(pkg.get('displayName', pkg['name']))}</DisplayName>
    <Description xml:space="preserve">{escape(pkg.get('description', ''))}</Description>
    <Tags>{escape(tags)}</Tags>
    <Categories>{escape(','.join(pkg.get('categories', [])))}</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{escape(pkg['engines']['vscode'])}" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace" />
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value="" />
      <Property Id="Microsoft.VisualStudio.Services.Links.Source" Value="{escape(repo)}" />
      <Property Id="Microsoft.VisualStudio.Services.Links.Getstarted" Value="{escape(repo)}" />
      <Property Id="Microsoft.VisualStudio.Services.Links.GitHub" Value="{escape(repo)}" />
      <Property Id="Microsoft.VisualStudio.Services.Content.Pricing" Value="Free" />
    </Properties>
    <License>extension/LICENSE.txt</License>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Changelog" Path="extension/CHANGELOG.md" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true" />
  </Assets>
</PackageManifest>
"""


def main() -> int:
    with open(os.path.join(EXT, "package.json"), encoding="utf-8") as fh:
        pkg = json.load(fh)
    deps = pkg.get("dependencies", {})
    missing = [d for d in deps if not os.path.isdir(os.path.join(EXT, "node_modules", d))]
    if missing:
        print(f"missing {', '.join(missing)}: run  cd editors/vscode && npm install --omit=dev", file=sys.stderr)
        return 1
    entries = list(files())
    exts = sorted({os.path.splitext(a)[1] for _, a in entries} | {".vsixmanifest"})
    types = "".join(f'<Default Extension="{e}" ContentType="{CONTENT_TYPES.get(e, "application/octet-stream")}"/>'
                    for e in exts if e)
    out = os.path.join(EXT, f"{pkg['name']}-{pkg['version']}.vsix")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="utf-8"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   + types + "</Types>")
        z.writestr("extension.vsixmanifest", manifest(pkg))
        for full, arc in entries:
            z.write(full, arc)
    print(f"wrote {os.path.relpath(out, ROOT)} ({len(entries)} files, {os.path.getsize(out) // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
