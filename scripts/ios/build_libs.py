#!/usr/bin/env python3
"""The iPhone / iPad app's binaries, made on a PC from a finished PC build (scripts/setup.py): the game library
tomodachi_game.dylib (the lifted code the PC build made, compiled again for iOS) and the runtime, the app's executable
TomodachiLife, with clang + ld64.lld and an iPhoneOS SDK. No Mac and no Xcode. On Windows it runs as it is, with the
installer's Python: it downloads LLVM 19 (clang, ld64.lld) and CMake + Ninja (from PyPI) into deps/ once. On Linux it
takes the system's (Ubuntu: sudo apt install clang lld llvm cmake ninja-build python3). scripts/ios/build_ipa.py packs
the result.

    python3 scripts/ios/build_libs.py [--pc-build <build folder>] [--jobs N] [--host-only]

Into build-ios/: work/ (the PC build's sources and generated tables, its lifted C by a link, objects of its own) and
bin/ (TomodachiLife, tomodachi_game.dylib, SDL3.framework, MoltenVK.framework). What is missing of the rest is made once,
in deps/: the iPhoneOS SDK (theos/sdks), SDL's source (built as SDL3.framework), MoltenVK (Vulkan on Metal, the Khronos
release), Vulkan-Headers and Dear ImGui (as the installer gets them). Each download is checked against a fixed SHA-256.

The PC build may be a Windows one, used from WSL as /mnt/c/Games/TomodachiLife/build (the lifted C is plain C).
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, 'scripts'))                     # install.py: download(), fetch()
sys.path.insert(0, os.path.join(REPO, 'scripts', 'android'))          # build_libs.py: sdl3_source(), stage()
OUT = os.path.join(REPO, 'build-ios')
DEPS = os.path.join(REPO, 'deps')
IOS_MIN = '15.0'                                                      # iPhone 6s / SE (1st gen) and later; iPad 5th gen and later
IOS_SDK = ('https://github.com/theos/sdks/releases/download/master-146e41f/iPhoneOS16.5.sdk.tar.xz',
           '5e0fd3f01266cce4ce012d4a99b38eb56578fca40d09edc81cd83dee958202fb', 'iPhoneOS16.5.sdk')
WIN_LLVM = ('https://github.com/llvm/llvm-project/releases/download/llvmorg-19.1.7/clang+llvm-19.1.7-x86_64-pc-windows-msvc.tar.xz',
            'b4557b4f012161f56a2f5d9e877ab9635cafd7a08f7affe14829bd60c9d357f0', 'clang+llvm-19.1.7-x86_64-pc-windows-msvc')
MOLTENVK = ('https://github.com/KhronosGroup/MoltenVK/releases/download/v1.4.0/MoltenVK-ios.tar',
            '7da86f3cfb7df7a8c13d76ed1b855283bce552573ae476c040090f4859c8cbfe')


def win_llvm_bin():
    """Windows: deps/<LLVM 19>/bin, downloaded once (the installer's LLVM 9 is too old for Mach-O linking)."""
    url, sha, name = WIN_LLVM
    d = os.path.join(DEPS, name, 'bin')
    if not os.path.isfile(os.path.join(d, 'ld64.lld.exe')):
        print('LLVM 19 for the iOS build (about 850 MB, once) ...', flush=True)
        with tarfile.open(fetch_checked(url, sha, os.path.basename(url))) as t:
            t.extractall(DEPS)
    return d


def win_cmake_ninja():
    """Windows: CMake and Ninja from PyPI into deps/pytools (no installer, no admin rights)."""
    d = os.path.join(DEPS, 'pytools')
    cm = os.path.join(d, 'cmake', 'data', 'bin', 'cmake.exe')
    nj = [os.path.join(d, 'ninja', 'data', 'bin'), os.path.join(d, 'bin')]      # (the ninja 1.13 wheel puts it in bin\)
    if not (os.path.isfile(cm) and any(os.path.isfile(os.path.join(x, 'ninja.exe')) for x in nj)):
        subprocess.run([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '--target', d, 'cmake', 'ninja'], check=True)
    return [os.path.dirname(cm)] + nj


TOOL_DIRS = []                                                        # searched before PATH (Windows: the downloaded tools)


def tool(*names):
    for n in names:
        for d in TOOL_DIRS:
            for ext in ('.exe', ''):
                if os.path.isfile(os.path.join(d, n + ext)):
                    return os.path.join(d, n + ext)
        p = shutil.which(n)
        if p:
            return p
    sys.exit('not found: %s (Ubuntu / WSL: sudo apt install clang lld llvm cmake ninja-build)' % ' or '.join(names))


def fetch_checked(url, sha, name):
    """deps/<name> downloaded and checked; returns its path."""
    os.makedirs(DEPS, exist_ok=True)
    dst = os.path.join(DEPS, name)
    if os.path.isfile(dst):
        return dst
    import install
    print('downloading %s' % url, flush=True)
    install.download(url, dst + '.part')
    with open(dst + '.part', 'rb') as f:
        if hashlib.sha256(f.read()).hexdigest() != sha:
            os.remove(dst + '.part')
            sys.exit('%s does not match its SHA-256: refused' % url)
    os.replace(dst + '.part', dst)
    return dst


def ios_sdk():
    url, sha, name = IOS_SDK
    d = os.environ.get('RECOMP_IOS_SDK') or os.path.join(DEPS, name)
    if os.path.isdir(os.path.join(d, 'usr', 'include')):
        return d
    with tarfile.open(fetch_checked(url, sha, os.path.basename(url))) as t:
        t.extractall(DEPS)
    return os.path.join(DEPS, name)


def toolchain_file(sdk, clang, clangxx):
    """A CMake toolchain for iOS with this machine's clang and lld (CMake's iOS support otherwise asks Xcode)."""
    llvm = lambda n: tool('llvm-' + n, *['llvm-%s-%d' % (n, v) for v in range(22, 14, -1)])
    p = os.path.join(OUT, 'ios.toolchain.cmake')
    os.makedirs(OUT, exist_ok=True)
    sdk, clang, clangxx = (x.replace('\\', '/') for x in (sdk, clang, clangxx))
    with open(p, 'w', newline='\n') as f:
        f.write('\n'.join([
            'set(CMAKE_SYSTEM_NAME iOS)', 'set(CMAKE_SYSTEM_PROCESSOR arm64)', 'set(CMAKE_OSX_ARCHITECTURES arm64)',
            'set(CMAKE_OSX_SYSROOT "%s")' % sdk, 'set(CMAKE_OSX_DEPLOYMENT_TARGET %s)' % IOS_MIN,
            'set(CMAKE_C_COMPILER "%s")' % clang, 'set(CMAKE_CXX_COMPILER "%s")' % clangxx, 'set(CMAKE_OBJC_COMPILER "%s")' % clang,
            'set(CMAKE_C_COMPILER_TARGET arm64-apple-ios%s)' % IOS_MIN, 'set(CMAKE_CXX_COMPILER_TARGET arm64-apple-ios%s)' % IOS_MIN,
            'set(CMAKE_OBJC_COMPILER_TARGET arm64-apple-ios%s)' % IOS_MIN,
            'set(CMAKE_AR "%s")' % llvm('ar').replace('\\', '/'), 'set(CMAKE_RANLIB "%s")' % llvm('ranlib').replace('\\', '/'),
            'set(CMAKE_INSTALL_NAME_TOOL "%s")' % llvm('install-name-tool').replace('\\', '/'),
            'set(CMAKE_EXE_LINKER_FLAGS_INIT "-fuse-ld=lld")', 'set(CMAKE_SHARED_LINKER_FLAGS_INIT "-fuse-ld=lld")',   # (its own checks link too)
            'set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)', '']))
    return p


def rt_object(sdk, clang):
    """runtime/ios_rt.c: clang's availability checks, which a non-Apple clang has no library for (SDL3 uses them)."""
    o = os.path.join(OUT, 'ios_rt.o')
    subprocess.run([clang, '-target', 'arm64-apple-ios' + IOS_MIN, '-isysroot', sdk, '-O2', '-c',
                    os.path.join(REPO, 'runtime', 'ios_rt.c'), '-o', o], check=True)
    return o


def sdl3_framework(src, sdk, clang, clangxx, bin_dir):
    out = os.path.join(bin_dir, 'SDL3.framework')
    if os.path.isfile(os.path.join(out, 'SDL3')):
        return out
    b = os.path.join(OUT, 'sdl3-build')
    shutil.rmtree(b, ignore_errors=True)
    print('building SDL3.framework for iOS ...', flush=True)
    subprocess.run([tool('cmake'), '-S', src, '-B', b, '-G', 'Ninja', '-DCMAKE_MAKE_PROGRAM=' + tool('ninja'),
                    '-DCMAKE_TOOLCHAIN_FILE=' + toolchain_file(sdk, clang, clangxx),
                    '-DCMAKE_BUILD_TYPE=Release', '-DSDL_SHARED=ON', '-DSDL_STATIC=OFF', '-DSDL_TESTS=OFF', '-DSDL_EXAMPLES=OFF',
                    '-DSDL_FRAMEWORK=ON', '-DCMAKE_SHARED_LINKER_FLAGS=-fuse-ld=lld "%s"' % rt_object(sdk, clang).replace('\\', '/')],
                   check=True, stdout=subprocess.DEVNULL)
    # CMake 4 on a Windows host writes self-referencing aliases for the framework ("build SDL3.framework/SDL3: phony
    # SDL3.framework/SDL3"), which ninja refuses (multiple rules generate it): they are dropped
    nf = os.path.join(b, 'build.ninja')
    with open(nf, encoding='utf-8', errors='surrogateescape') as f:
        lines = f.read().split('\n')
    keep = [l for l in lines if not (l.startswith('build ') and ': phony ' in l and l[6:].split(': phony ', 1)[0].strip() == l.split(': phony ', 1)[1].strip())]
    if len(keep) != len(lines):
        with open(nf, 'w', encoding='utf-8', errors='surrogateescape', newline='\n') as f:
            f.write('\n'.join(keep))
    subprocess.run([tool('cmake'), '--build', b], check=True, stdout=subprocess.DEVNULL)
    shutil.copytree(os.path.join(b, 'SDL3.framework'), out, dirs_exist_ok=True)
    # found through the app's rpath (@executable_path/Frameworks), not the folder it was built in
    subprocess.run([tool('llvm-install-name-tool', *['llvm-install-name-tool-%d' % v for v in range(22, 14, -1)]),
                    '-id', '@rpath/SDL3.framework/SDL3', os.path.join(out, 'SDL3')], check=True)
    shutil.rmtree(b, ignore_errors=True)
    return out


def moltenvk_framework(bin_dir):
    out = os.path.join(bin_dir, 'MoltenVK.framework')
    if os.path.isfile(os.path.join(out, 'MoltenVK')):
        return out
    url, sha = MOLTENVK
    tmp = os.path.join(OUT, 'moltenvk')
    with tarfile.open(fetch_checked(url, sha, 'MoltenVK-ios-1.4.0.tar')) as t:
        t.extractall(tmp)
    shutil.copytree(os.path.join(tmp, 'MoltenVK', 'MoltenVK', 'dynamic', 'MoltenVK.xcframework', 'ios-arm64', 'MoltenVK.framework'),
                    out, dirs_exist_ok=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return out


# This tree's runtime and lifter, laid out as scripts/stage.py does: the PC build's copies may be older (its lifter
# then ignores RECOMP_GUEST_BASE), so these win over the stage step's
REPO_PLAN = [('runtime', ''), ('tools/lifter', ''), ('tools/nro', 'ro_study'), ('tools/audit', 'tools_audit'), ('fighter_sdk', 'fighter_sdk')]


def repo_top_names():
    """The files the overlay puts at the top of the work folder: the stage step leaves them alone."""
    return [f for src, dst in REPO_PLAN if not dst and os.path.isdir(os.path.join(REPO, src))
            for f in os.listdir(os.path.join(REPO, src)) if os.path.isfile(os.path.join(REPO, src, f))]


def overlay_repo(work):
    """Copy this tree's sources over work where their content differs (unchanged files keep their time, so the
    objects built from them are not compiled again)."""
    import filecmp
    n = 0
    for src, dst in REPO_PLAN:
        root_src = os.path.join(REPO, src)
        for root, dirs, files in os.walk(root_src):
            dirs[:] = [d for d in dirs if d != '__pycache__']
            out = os.path.join(work, dst, os.path.relpath(root, root_src))
            os.makedirs(out, exist_ok=True)
            for f in files:
                s_, d_ = os.path.join(root, f), os.path.join(out, f)
                if not os.path.isfile(d_) or not filecmp.cmp(s_, d_, shallow=False):
                    shutil.copy2(s_, d_)
                    n += 1
    return n


# What the lifters write with the guest addresses in it: the iOS build lifts its own (relift()), not the PC build's
REBASED = ('gen_eh_o2', 'eh_tests.h', 'sdklift_gen.c', 'eh_main_tables.json')


def relift(work, env, jobs):
    """Lift main and the SDK again for the iOS layout (setup.py's tables, lift and sdk steps) unless work already
    holds that lift. gen_eh_o2 may be the stage step's link to the PC build's folder: only the link is removed, never the
    PC build's files."""
    import hashlib
    h = hashlib.sha1()
    for n in ('recomp.py', 'recomp_eh.py', 'sdklift.py', 'gen_eh_tests.py'):   # a lift by another lifter is not reused
        with open(os.path.join(work, n), 'rb') as f:
            h.update(f.read())
    base = ('pic' if env.get('RECOMP_PIC') else env['RECOMP_GUEST_BASE']) + ' ' + env['RECOMP_GUEST_STRIDE'] + ' ' + h.hexdigest()[:12]
    gen, mark = os.path.join(work, 'gen_eh_o2'), os.path.join(work, 'guest_base.txt')
    done = os.path.isfile(mark) and open(mark).read().strip() == base
    if done and os.path.isdir(gen) and any(n.endswith('.c') for n in os.listdir(gen)):
        print('lifted code for guest base %s already in %s' % (base, gen), flush=True)
        return
    linked = os.path.islink(gen) or getattr(os.path, 'isjunction', lambda p: False)(gen) or \
        (os.path.exists(gen) and os.path.normcase(os.path.realpath(gen)) != os.path.normcase(os.path.abspath(gen)))
    if linked:                                   # a symlink or a Windows junction: remove the link alone
        os.rmdir(gen) if os.name == 'nt' else os.unlink(gen)
    elif os.path.isdir(gen):
        shutil.rmtree(gen)
    for n in ('eh_main_tables.json', 'sdklift_gen.c', 'eh_tests.h', mark):
        if os.path.exists(os.path.join(work, n)):
            os.remove(os.path.join(work, n))
    py = sys.executable
    for argv in ([py, 'gen_eh_tests.py'], [py, 'sdklift.py', 'gen'], [py, 'recomp_eh.py', 'gen_eh_o2', str(jobs)]):
        print('lifting for guest base %s: %s' % (base, ' '.join(argv[1:])), flush=True)
        subprocess.run(argv, cwd=work, env=env, check=True)
    with open(mark, 'w') as f:
        f.write(base + '\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--pc-build', default=os.path.join(REPO, 'build'))
    ap.add_argument('--jobs', type=int, default=max(1, (os.cpu_count() or 8) - 2))
    ap.add_argument('--host-only', action='store_true', help='only the app executable (the game library is not compiled again)')
    ap.add_argument('--guest-base', default=os.environ.get('RECOMP_GUEST_BASE', ''),
                    help='a fixed address for the game (hex) instead of one chosen at start-up. iOS moves its free address '
                         'space on every launch, so the default is a position-independent lift (RECOMP_PIC, tools/lifter/pic.py)')
    ap.add_argument('--guest-stride', default=os.environ.get('RECOMP_GUEST_STRIDE') or '0x10000000',
                    help='the distance between main, the modules, the placeholders and the SDK (default 256 MB: about '
                         '1 GB of address space in all)')
    a = ap.parse_args()
    pc_work = os.path.join(os.path.abspath(a.pc_build), 'work')
    if not a.host_only and not os.path.isdir(os.path.join(pc_work, 'gen_eh_o2')):
        sys.exit('no lifted code in %s: run scripts/setup.py first (or give --pc-build)' % pc_work)
    if os.name == 'nt':
        TOOL_DIRS.extend([win_llvm_bin()] + win_cmake_ninja())
    clang = tool('clang', *['clang-%d' % v for v in range(22, 14, -1)])
    clangxx = tool('clang++', *['clang++-%d' % v for v in range(22, 14, -1)])
    tool('ld64.lld', *['ld64.lld-%d' % v for v in range(22, 14, -1)])
    sdk = ios_sdk()
    bin_dir = os.path.join(OUT, 'bin')
    os.makedirs(bin_dir, exist_ok=True)
    import build_libs as android                                 # scripts/android/build_libs.py: the same staging and SDL source
    sdl = android.sdl3_source()
    sdl3_framework(sdl, sdk, clang, clangxx, bin_dir)
    moltenvk_framework(bin_dir)
    work = os.path.join(OUT, 'work')
    if os.path.isdir(os.path.join(pc_work, 'gen_eh_o2')):
        skip = set(REBASED) | set(repo_top_names())
        print('staged %d changed files into %s' % (android.stage(pc_work, work, skip), work), flush=True)
        print('%d runtime and lifter files of this tree laid over them' % overlay_repo(work), flush=True)
        # the iOS sources of this tree, which a PC build's work folder may not have (and the stage step skips .m files)
        for n in ('ios_main.m', 'ios_rt.c'):
            shutil.copy2(os.path.join(REPO, 'runtime', n), os.path.join(work, n))
    else:                                                        # --host-only without a PC build: the runtime's own sources
        subprocess.run([sys.executable, os.path.join(REPO, 'scripts', 'stage.py')], check=True)
        work = os.path.join(REPO, 'build', 'work')
    vulkan = os.environ.get('VULKAN_HEADERS') or os.path.join(DEPS, 'Vulkan-Headers')
    imgui = os.environ.get('IMGUI_ROOT') or os.path.join(DEPS, 'imgui')
    if not (os.path.isdir(vulkan) and os.path.isdir(imgui)):
        import install
        vulkan = vulkan if os.path.isdir(vulkan) else install.fetch('vulkan-headers')
        imgui = imgui if os.path.isdir(imgui) else install.fetch('imgui')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('RECOMP_', 'SSBU_'))}
    env.update(RECOMP_TARGET='ios', RECOMP_IOS_SDK=sdk, RECOMP_IOS_MIN=IOS_MIN, RECOMP_CLANG=clang, RECOMP_GEN='gen_eh_o2',
               RECOMP_OBJ='obj_ios_o1', RECOMP_DLL='tomodachi_game.dylib', RECOMP_INLINE='0', RECOMP_EXE='TomodachiLife',
               PYTHONUNBUFFERED='1', SDL3_ROOT=sdl, IOS_SDL3_FRAMEWORKS=bin_dir, VULKAN_HEADERS=vulkan, IMGUI_ROOT=imgui)
    state = os.path.join(os.path.abspath(a.pc_build), 'state.json')
    if os.path.isfile(state):
        import json
        env['RECOMP_BIN'] = os.path.join(os.path.abspath(a.pc_build), 'binaries', json.load(open(state)).get('game_version', '1.0.0'))
    py = sys.executable
    # the game lifted for iOS in build-ios/work (about as long as the PC build's lift step): position-independent, or at
    # --guest-base. Both the lifters and build.py read these.
    env['RECOMP_GUEST_STRIDE'] = '%#x' % int(a.guest_stride, 0)
    if a.guest_base:
        env['RECOMP_GUEST_BASE'] = '%#x' % int(a.guest_base, 0)
    else:
        env['RECOMP_PIC'] = '1'
    if not a.host_only:
        relift(work, env, a.jobs)
    if not os.path.isfile(os.path.join(work, 'sdktest_data.h')):
        import install
        subprocess.run([py, 'gen_sdktest.py'], cwd=work, env=dict(env, SUYU_ROOT=install.fetch_suyu()), check=True)
    if not os.path.isfile(os.path.join(work, 'quad_tests.h')):
        subprocess.run([py, 'gen_quad_tests.py'], cwd=work, env=env, check=True)
    if not a.host_only:
        r = subprocess.run([py, 'build_opt.py', 'main', str(a.jobs)], cwd=work, env=env)
        if r.returncode:
            return r.returncode
    r = subprocess.run([py, 'build.py', 'host' if a.host_only else 'link'], cwd=work, env=env)
    if r.returncode:
        return r.returncode
    for n in ('TomodachiLife', 'tomodachi_game.dylib'):
        if os.path.isfile(os.path.join(work, n)):
            shutil.copy2(os.path.join(work, n), os.path.join(bin_dir, n))
    print('binaries in %s: %s' % (bin_dir, ', '.join(sorted(os.listdir(bin_dir)))))
    print('next: python3 scripts/ios/build_ipa.py --push %s' % os.path.abspath(a.pc_build))
    return 0


if __name__ == '__main__':
    sys.exit(main())
