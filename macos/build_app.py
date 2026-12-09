"""Build the Mac control panel with Xcode command-line tools (macOS only)."""
from pathlib import Path
import plistlib,shutil,subprocess
root=Path(__file__).resolve().parent;build=root/'build';build.mkdir(exist_ok=True)
app=build/'주식 관측소.app';contents=app/'Contents'
(contents/'MacOS').mkdir(parents=True,exist_ok=True);(contents/'Resources').mkdir(exist_ok=True)
sources=sorted(p for p in (root/'Sources').glob('*.swift') if p.name!='MakeIcon.swift')
cmd=['xcrun','swiftc','-parse-as-library','-swift-version','5','-O','-module-cache-path',str(build/'ModuleCache')]
for f in ['SwiftUI','AppKit','Security','LocalAuthentication','WebKit']:cmd+=['-framework',f]
subprocess.run(cmd+[str(p) for p in sources]+['-o',str(contents/'MacOS/PulseDesk')],check=True)
subprocess.run(['xcrun','swiftc','-module-cache-path',str(build/'ModuleCache'),str(root/'Sources/MakeIcon.swift'),'-o',str(build/'MakeIcon')],check=True)
subprocess.run([str(build/'MakeIcon'),str(build/'AppIcon.iconset')],check=True)
subprocess.run(['iconutil','-c','icns',str(build/'AppIcon.iconset'),'-o',str(contents/'Resources/AppIcon.icns')],check=True)
shutil.copytree(root/'Resources',contents/'Resources',dirs_exist_ok=True)
shutil.copytree(root/'engine/decision_support',contents/'Resources/DecisionSupport/decision_support',dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
shutil.copytree(root/'engine/edge_lab',contents/'Resources/DecisionSupport/edge_lab',dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
(contents/'Info.plist').write_bytes(plistlib.dumps(dict(CFBundleName='주식 관측소',CFBundleDisplayName='주식 관측소',CFBundleExecutable='PulseDesk',CFBundleIdentifier='local.investing.pulsedesk',CFBundleVersion='2026120901',CFBundleShortVersionString='1.2.0',CFBundlePackageType='APPL',CFBundleIconFile='AppIcon',NSHighResolutionCapable=True,LSMinimumSystemVersion='14.0',NSPrincipalClass='NSApplication')))
subprocess.run(['codesign','--force','--deep','--sign','-',str(app)],check=True)
print(app)
