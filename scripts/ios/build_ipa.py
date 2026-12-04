#!/usr/bin/env python3
"""The iPhone / iPad app, packed on the PC from scripts/ios/build_libs.py's binaries (build-ios/bin): an unsigned .ipa that
SideStore or AltStore signs with your Apple ID when it installs it. Optionally the TomodachiLife folder the app reads its
game files from is laid out too (--push), to copy to the device with the Files app, Finder or iTunes file sharing: the
game's files are not in the app (6 GB), they come from your own PC build of your own dump (runtime/ios_main.m).

    python3 scripts/ios/build_ipa.py [--bin build-ios/bin] [--out build-ios/TomodachiLife.ipa] [--push <PC build folder>]
"""
import argparse
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUNDLE_ID = 'org.tomodachirecomp.game'
NEEDED = ('TomodachiLife', 'tomodachi_game.dylib', 'SDL3.framework', 'MoltenVK.framework')


def info_plist(version):
    return {
        'CFBundleDevelopmentRegion': 'en', 'CFBundleExecutable': 'TomodachiLife', 'CFBundleIdentifier': BUNDLE_ID,
        'CFBundleInfoDictionaryVersion': '6.0', 'CFBundleName': 'Tomodachi Life', 'CFBundleDisplayName': 'Tomodachi Life',
        'CFBundlePackageType': 'APPL', 'CFBundleShortVersionString': version, 'CFBundleVersion': version,
        'CFBundleSupportedPlatforms': ['iPhoneOS'], 'MinimumOSVersion': '15.0', 'DTPlatformName': 'iphoneos',
        'LSRequiresIPhoneOS': True, 'UIDeviceFamily': [1, 2],
        'UIRequiredDeviceCapabilities': ['arm64', 'metal'],
        'UIRequiresFullScreen': True, 'UIStatusBarHidden': True, 'UILaunchScreen': {},
        'UISupportedInterfaceOrientations': ['UIInterfaceOrientationLandscapeLeft', 'UIInterfaceOrientationLandscapeRight'],
        'UISupportedInterfaceOrientations~ipad': ['UIInterfaceOrientationLandscapeLeft', 'UIInterfaceOrientationLandscapeRight'],
        # the TomodachiLife folder is copied into Documents with the Files app or Finder / iTunes file sharing
        'UIFileSharingEnabled': True, 'LSSupportsOpeningDocumentsInPlace': True,
        'GCSupportsControllerUserInteraction': True, 'GCSupportedGameControllers': [{'ProfileName': 'ExtendedGamepad'}],
        'NSLocalNetworkUsageDescription': 'Local Play with friends on the same network.',
    }


# Asked for; kept only where the installing Apple ID allows them (SideStore / AltStore re-sign with the account's own).
# increased-memory-limit matters most on 3 GB devices; extended-virtual-addressing lets the game reserve its address space.
ENTITLEMENTS = {'com.apple.developer.kernel.increased-memory-limit': True,
                'com.apple.developer.kernel.extended-virtual-addressing': True,
                'get-task-allow': True}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--bin', default=os.path.join(REPO, 'build-ios', 'bin'))
    ap.add_argument('--out', default=os.path.join(REPO, 'build-ios', 'TomodachiLife.ipa'))
    ap.add_argument('--version', default=open(os.path.join(REPO, 'version.txt')).read().strip())
    ap.add_argument('--push', help='a finished PC build folder: lay out build-ios/TomodachiLife (game files, fonts) to copy to the device')
    a = ap.parse_args()
    missing = [n for n in NEEDED if not os.path.exists(os.path.join(a.bin, n))]
    if missing:
        sys.exit('missing in %s: %s (run scripts/ios/build_libs.py first)' % (a.bin, ', '.join(missing)))
    out = os.path.abspath(a.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = tempfile.mkdtemp(prefix='ipa_', dir=os.path.dirname(out))
    try:
        app = os.path.join(tmp, 'Payload', 'TomodachiLife.app')
        os.makedirs(os.path.join(app, 'Frameworks'))
        for n in ('TomodachiLife', 'tomodachi_game.dylib'):
            shutil.copy2(os.path.join(a.bin, n), os.path.join(app, n))
        for fw in ('SDL3.framework', 'MoltenVK.framework'):
            shutil.copytree(os.path.join(a.bin, fw), os.path.join(app, 'Frameworks', fw), ignore=shutil.ignore_patterns('Headers', '*.md', '*.txt'))
        with open(os.path.join(app, 'Info.plist'), 'wb') as f:
            plistlib.dump(info_plist(a.version), f, fmt=plistlib.FMT_BINARY)
        with open(os.path.join(app, 'PkgInfo'), 'w') as f:
            f.write('APPL????')
        ent = os.path.join(tmp, 'entitlements.plist')
        with open(ent, 'wb') as f:
            plistlib.dump(ENTITLEMENTS, f)
        ldid = shutil.which('ldid')                     # optional: an ad-hoc signature carrying the entitlements the installer keeps
        if ldid:
            for p in (os.path.join(app, 'Frameworks', 'SDL3.framework', 'SDL3'), os.path.join(app, 'Frameworks', 'MoltenVK.framework', 'MoltenVK'),
                      os.path.join(app, 'tomodachi_game.dylib')):
                subprocess.run([ldid, '-S', p], check=True)
            subprocess.run([ldid, '-S' + ent, os.path.join(app, 'TomodachiLife')], check=True)
        else:
            print('(ldid not found: the .ipa is unsigned; SideStore / AltStore sign it, without the memory entitlements)')
        if os.path.exists(out):
            os.remove(out)
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
            for root, _, files in os.walk(os.path.join(tmp, 'Payload')):
                for n in files:
                    p = os.path.join(root, n)
                    zi = zipfile.ZipInfo.from_file(p, os.path.relpath(p, tmp))
                    zi.external_attr = (0o755 if os.access(p, os.X_OK) else 0o644) << 16
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    with open(p, 'rb') as f:
                        z.writestr(zi, f.read())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('%s: %.1f MB' % (out, os.path.getsize(out) / 1048576.0))
    if a.push:
        build = os.path.abspath(a.push)
        state = json.load(open(os.path.join(build, 'state.json')))
        dst = os.path.join(REPO, 'build-ios', 'TomodachiLife')
        os.makedirs(os.path.join(dst, 'game'), exist_ok=True)
        os.makedirs(os.path.join(dst, 'fonts'), exist_ok=True)
        binaries = os.path.join(build, 'binaries', state.get('game_version', '1.0.0'))
        for n in os.listdir(binaries):
            shutil.copy2(os.path.join(binaries, n), os.path.join(dst, 'game', n))
        for fonts in (os.path.join(REPO, 'runtime', 'fonts_open'), os.path.join(build, 'sysdata', 'fonts')):
            for n in os.listdir(fonts) if os.path.isdir(fonts) else []:
                if n.lower().endswith(('.ttf', '.bfttf', '.otf')):
                    shutil.copy2(os.path.join(fonts, n), os.path.join(dst, 'fonts', n))
        ui = os.path.join(build, 'work', 'ui')
        if os.path.isdir(ui):
            shutil.copytree(ui, os.path.join(dst, 'ui'), dirs_exist_ok=True)
        print('copying the RomFS (6 GB) into %s ...' % dst, flush=True)
        shutil.copytree(state['dump']['romfs'], os.path.join(dst, 'game', 'romfs'), dirs_exist_ok=True)
        print('copy %s into the app\'s folder on the device (Files: On My iPhone > Tomodachi Life), see docs/IOS.md' % dst)
    return 0


if __name__ == '__main__':
    sys.exit(main())
