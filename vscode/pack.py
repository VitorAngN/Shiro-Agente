"""Empacota a extensão em ``dist/shiro-vscode.vsix`` sem precisar do Node."""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

HERE = Path(__file__).parent
TARGET = HERE.parent / "dist" / "shiro-vscode.vsix"

TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension=".json" ContentType="application/json"/>
<Default Extension=".js" ContentType="application/javascript"/>
<Default Extension=".md" ContentType="text/markdown"/>
<Default Extension=".vsixmanifest" ContentType="text/xml"/>
</Types>
"""


def manifest(package: dict[str, object]) -> str:
    engine = package["engines"]["vscode"]  # type: ignore[index]
    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
<Metadata>
<Identity Language="en-US" Id={quoteattr(str(package["name"]))}
 Version={quoteattr(str(package["version"]))} Publisher={quoteattr(str(package["publisher"]))}/>
<DisplayName>{escape(str(package["displayName"]))}</DisplayName>
<Description xml:space="preserve">{escape(str(package["description"]))}</Description>
<Properties>
<Property Id="Microsoft.VisualStudio.Code.Engine" Value={quoteattr(str(engine))}/>
<Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="ui"/>
</Properties>
</Metadata>
<Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
<Dependencies/>
<Assets>
<Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json"
 Addressable="true"/>
<Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md"
 Addressable="true"/>
</Assets>
</PackageManifest>
"""


def pack(target: Path = TARGET) -> Path:
    package = json.loads((HERE / "package.json").read_text("utf-8"))
    files = [HERE / "package.json", HERE / "README.md", HERE / "extension.js"]
    files += sorted((HERE / "lib").glob("*.js"))
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("[Content_Types].xml", TYPES)
        out.writestr("extension.vsixmanifest", manifest(package))
        for file in files:
            out.write(file, f"extension/{file.relative_to(HERE).as_posix()}")
    return target


if __name__ == "__main__":
    sys.stdout.write(f"{pack()}\n")
