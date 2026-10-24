"""Build the Mac control panel with Xcode command-line tools (macOS only)."""
from pathlib import Path
import plistlib,shutil,subprocess
root=Path(__file__).resolve().parent;build=root/'build';build.mkdir(exist_ok=True)
app=build/'주식 관측소.app';contents=app/'Contents'
(contents/'MacOS').mkdir(parents=True,exist_ok=True);(contents/'Resources').mkdir(exist_ok=True)
sources=[root/'Sources'/n for n in ['MarketDesk.swift','DeskMaterials.swift','ChartFolio.swift','Briefing.swift','InvestmentLedger.swift']]
cmd=['xcrun','swiftc','-parse-as-library','-swift-version','5','-O','-module-cache-path',str(build/'ModuleCache')]
for f in ['SwiftUI','AppKit','Security','LocalAuthentication','WebKit']:cmd+=['-framework',f]
subprocess.run(cmd+[str(p) for p in sources]+['-o',str(contents/'MacOS/PulseDesk')],check=True)
subprocess.run(['xcrun','swiftc','-module-cache-path',str(build/'ModuleCache'),str(root/'Sources/MakeIcon.swift'),'-o',str(build/'MakeIcon')],check=True)
subprocess.run([str(build/'MakeIcon'),str(build/'AppIcon.iconset')],check=True)
subprocess.run(['iconutil','-c','icns',str(build/'AppIcon.iconset'),'-o',str(contents/'Resources/AppIcon.icns')],check=True)
shutil.copytree(root/'Resources',contents/'Resources',dirs_exist_ok=True)
(contents/'Info.plist').write_bytes(plistlib.dumps(dict(CFBundleName='주식 관측소',CFBundleDisplayName='주식 관측소',CFBundleExecutable='PulseDesk',CFBundleIdentifier='local.investing.pulsedesk',CFBundleVersion='10',CFBundleShortVersionString='0.10.0',CFBundlePackageType='APPL',CFBundleIconFile='AppIcon',NSHighResolutionCapable=True,LSMinimumSystemVersion='14.0',NSPrincipalClass='NSApplication')))
subprocess.run(['codesign','--force','--deep','--sign','-',str(app)],check=True)
print(app)
