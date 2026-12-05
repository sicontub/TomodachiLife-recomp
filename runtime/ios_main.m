/* iOS / iPadOS: SDL's UIKit application delegate calls SDL_main on the main thread (SDL_main.h). The game's files are in
 * the app's Documents folder, which the Files app shows as "On My iPhone > Tomodachi Life" (Info.plist:
 * UIFileSharingEnabled, LSSupportsOpeningDocumentsInPlace), laid out as on Android (docs/IOS.md):
 *     TomodachiLife/game/      main.elf, sdk.elf, main.npdm (the converted dump, build/binaries/<version>) and romfs/
 *     TomodachiLife/fonts/     the console's fonts or the open-source ones (runtime/fonts_open)
 *     TomodachiLife/ui/        the settings page's fonts
 *     TomodachiLife/userdata/  the saves (made at the first start)
 * The log of the last start is Documents/last_run.log; Documents/env.txt sets environment variables for a start. The working
 * folder and the shader caches are in Library/Caches (iOS may empty it when storage runs low: the shaders are then
 * prepared again). Nothing of the game is in the app: the game library (tomodachi_game.dylib, scripts/ios) is the code
 * compiled on the player's own PC from their own dump. */
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#include <SDL3/SDL.h>
#include <SDL3/SDL_main.h>

int tomo_main(int argc, char **argv);                 /* boot.c's main, compiled under that name for iOS (build.py) */
extern int __argc;                                    /* plat_posix.c */
extern char **__argv;

static int stop(const char *msg) {
    SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, "Tomodachi Life", msg, NULL);
    printf("ios: %s\n", msg);
    fflush(stdout);
    return 1;
}

static void load_env(const char *docs) {               /* NAME=value lines; # starts a comment */
    char p[1024], line[512];
    snprintf(p, sizeof p, "%s/env.txt", docs);
    FILE *f = fopen(p, "r");
    if (!f) return;
    while (fgets(line, sizeof line, f)) {
        char *eq = strchr(line, '=');
        line[strcspn(line, "\r\n")] = 0;
        if (line[0] == '#' || !eq || eq == line) continue;
        *eq = 0;
        setenv(line, eq + 1, 1);
        printf("ios: env.txt: %s=%s\n", line, eq + 1);
    }
    fclose(f);
}

/* Memory facts the port depends on: 3 GB devices (iPhone SE 2nd gen, iPad 7th gen) have far less room than the game asks
 * for, so every start logs what iOS allows. Under 5 GB of RAM the low-memory defaults apply (env.txt still wins). */
#include <os/proc.h>
#include <sys/sysctl.h>
static void memory_defaults(void) {
    char model[64] = "";
    size_t n = sizeof model;
    sysctlbyname("hw.machine", model, &n, NULL, 0);
    double ram = NSProcessInfo.processInfo.physicalMemory / 1073741824.0;
    printf("ios: %s, iOS %s, %.1f GB RAM, %.2f GB available to the app now\n", model,
           UIDevice.currentDevice.systemVersion.UTF8String, ram, os_proc_available_memory() / 1073741824.0);
    if (ram < 5.0) {
        setenv("TOMO_LOWMEM", "1", 0);
        printf("ios: low-memory device: TOMO_LOWMEM=%s\n", getenv("TOMO_LOWMEM"));
    }
}

/* The game's software keyboard (nnapplet.c kbd_run_dialog): a text alert, run modally on the main thread. Returns 1 with
 * the text in out (UTF-8), 0 when cancelled. */
int ios_text_prompt(const char *info, const char *initial, int password, char *out, size_t cap) {
    if (![NSThread isMainThread]) {                  /* the game's thread: the alert is made on the main thread (its window loop runs it) */
        __block int r = 0;
        dispatch_sync(dispatch_get_main_queue(), ^{ r = ios_text_prompt(info, initial, password, out, cap); });
        return r;
    }
    __block int done = 0, ok = 0;
    __block NSString *result = nil;
    UIWindow *win = nil;
    for (UIScene *s in UIApplication.sharedApplication.connectedScenes)
        if ([s isKindOfClass:UIWindowScene.class]) for (UIWindow *w in ((UIWindowScene *)s).windows) if (w.isKeyWindow) win = w;
    UIViewController *top = win.rootViewController;
    while (top.presentedViewController) top = top.presentedViewController;
    if (!top) return 0;
    UIAlertController *a = [UIAlertController alertControllerWithTitle:@"Tomodachi Life" message:@(info)
                                                        preferredStyle:UIAlertControllerStyleAlert];
    [a addTextFieldWithConfigurationHandler:^(UITextField *t) { t.text = @(initial); t.secureTextEntry = password != 0; }];
    [a addAction:[UIAlertAction actionWithTitle:@"Cancel" style:UIAlertActionStyleCancel handler:^(UIAlertAction *x) { done = 1; }]];
    [a addAction:[UIAlertAction actionWithTitle:@"OK" style:UIAlertActionStyleDefault handler:^(UIAlertAction *x) {
        result = a.textFields.firstObject.text; ok = 1; done = 1;
    }]];
    [top presentViewController:a animated:YES completion:nil];
    while (!done) CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.05, true);
    if (ok && out && cap) snprintf(out, cap, "%s", result.UTF8String ? result.UTF8String : "");
    return ok;
}

/* The address space iOS gives the app (TOMO_VMPROBE, on by default for now): the game's image wants a fixed address
 * (hostrt.h GUEST_BASE), and without the extended-virtual-addressing entitlement iOS keeps apps far lower than the
 * Switch's 0x7100000000. Logged: the largest reservation that succeeds, the free gaps of 256 MB or more, and which
 * candidate fixed addresses can be reserved, to choose the base an iOS build lifts the game at. */
#include <mach/mach.h>
#include <sys/mman.h>
static void vm_probe(void) {
    const char *e = getenv("TOMO_VMPROBE");
    if (e && !atoi(e)) return;
    uint64_t lo = 0, hi = 256ull << 30;                /* largest single reservation, to 1 MB */
    while (hi - lo > (1ull << 20)) {
        uint64_t mid = lo + (hi - lo) / 2;
        void *p = mmap(NULL, mid, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
        if (p != MAP_FAILED) { munmap(p, mid); lo = mid; } else hi = mid;
    }
    printf("vmprobe: largest reservation %.2f GB\n", lo / 1073741824.0);
    vm_address_t a = 0, prev_end = 0;
    for (;;) {
        vm_size_t sz = 0;
        natural_t depth = 0;
        vm_region_submap_info_data_64_t info;
        mach_msg_type_number_t cnt = VM_REGION_SUBMAP_INFO_COUNT_64;
        if (vm_region_recurse_64(mach_task_self(), &a, &sz, &depth, (vm_region_recurse_info_t)&info, &cnt) != KERN_SUCCESS) break;
        if (prev_end && a - prev_end >= (256ull << 20))
            printf("vmprobe: free 0x%llx..0x%llx (%.2f GB)\n", (unsigned long long)prev_end, (unsigned long long)a, (a - prev_end) / 1073741824.0);
        prev_end = a + sz;
        a += sz;
    }
    printf("vmprobe: last mapping ends at 0x%llx\n", (unsigned long long)prev_end);
    static const uint64_t cand[] = {0x100000000ull, 0x200000000ull, 0x280000000ull, 0x300000000ull, 0x400000000ull, 0x600000000ull,
                                    0x800000000ull, 0xc00000000ull, 0xf00000000ull, 0x1000000000ull, 0x7100000000ull};
    for (size_t i = 0; i < sizeof cand / sizeof *cand; i++)
        for (uint64_t size = 1ull << 30; size <= (8ull << 30); size <<= 1) {
            void *p = mmap((void *)(uintptr_t)cand[i], size, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
            int at = p == (void *)(uintptr_t)cand[i];
            if (p != MAP_FAILED) munmap(p, size);
            if (!at) { printf("vmprobe: 0x%llx: %s at %llu GB\n", (unsigned long long)cand[i], size == (1ull << 30) ? "NOT reservable" : "stops", (unsigned long long)(size >> 30)); break; }
            if (size == (8ull << 30)) printf("vmprobe: 0x%llx: 8 GB reservable\n", (unsigned long long)cand[i]);
        }
    fflush(stdout);
}

#include <pthread.h>
int display_ios_window_wanted(void);                  /* display.c */
void display_ios_window_loop(void);
static void *game_thread(void *arg) {
    (void)arg;
    int rc = tomo_main(2, __argv);
    fflush(stdout);
    exit(rc);
}

int SDL_main(int argc, char *argv[]) {
    (void)argc; (void)argv;
    @autoreleasepool {
        NSString *docsNs = NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject;
        NSString *cachesNs = NSSearchPathForDirectoriesInDomains(NSCachesDirectory, NSUserDomainMask, YES).firstObject;
        if (!docsNs || !cachesNs) return stop("The app's folders are not available.");
        char docs[1024], caches[1024], base[1100], p[1200], elf[1200], msg[1600];
        snprintf(docs, sizeof docs, "%s", docsNs.fileSystemRepresentation);
        snprintf(caches, sizeof caches, "%s", cachesNs.fileSystemRepresentation);
        snprintf(p, sizeof p, "%s/last_run.log", docs);
        if (freopen(p, "w", stdout)) dup2(fileno(stdout), 2);
        setvbuf(stdout, NULL, _IOLBF, 0);
        load_env(docs);
        memory_defaults();
        vm_probe();
        snprintf(base, sizeof base, "%s/TomodachiLife", docs);
        mkdir(base, 0755);
        snprintf(elf, sizeof elf, "%s/game/main.elf", base);
        if (access(elf, R_OK)) {
            snprintf(msg, sizeof msg, "The game's files were not found. In the Files app, copy the TomodachiLife folder your PC made "
                     "(docs/IOS.md) into On My iPhone > Tomodachi Life, so that TomodachiLife/game/main.elf is there.");
            return stop(msg);
        }
        printf("ios: the game's files: %s\n", base);
        snprintf(p, sizeof p, "%s/game/romfs", base); setenv("SSBU_ROMFS", p, 1);
        snprintf(p, sizeof p, "%s/fonts", base); setenv("SSBU_FONTS", p, 1);
        snprintf(p, sizeof p, "%s/ui", base); setenv("SSBU_UI_DIR", p, 1);
        snprintf(p, sizeof p, "%s/userdata", base); mkdir(p, 0755); setenv("SSBU_USERDATA", p, 1);
        snprintf(p, sizeof p, "%s/mods", base); mkdir(p, 0755); setenv("TOMO_MODS", p, 0);
        setenv("SSBU_RENDERER", "vk", 1);             /* Vulkan through MoltenVK (the OpenGL renderer is desktop only) */
        {   /* SDL's UIKit Vulkan loader looks for libvulkan.dylib only: name the MoltenVK framework in the app (its hint) */
            NSString *mvk = [[[NSBundle mainBundle] privateFrameworksPath] stringByAppendingPathComponent:@"MoltenVK.framework/MoltenVK"];
            setenv("SDL_VULKAN_LIBRARY", mvk.fileSystemRepresentation, 0);
            printf("ios: Vulkan library %s%s\n", getenv("SDL_VULKAN_LIBRARY"), access(getenv("SDL_VULKAN_LIBRARY"), R_OK) ? " (NOT found)" : "");
        }
        setenv("SSBU_OS_CONSOLE_CORES", "1", 0);
        snprintf(p, sizeof p, "%s/cache", caches); mkdir(p, 0755);
        snprintf(p, sizeof p, "%s/config", caches); mkdir(p, 0755);
        snprintf(p, sizeof p, "%s/work", caches); mkdir(p, 0755);
        if (chdir(p)) return stop("The app's working folder cannot be used.");
        static char prog[] = "tomodachi";
        static char elf_arg[1200];
        static char *args[3];
        snprintf(elf_arg, sizeof elf_arg, "%s", elf);
        args[0] = prog; args[1] = elf_arg;
        __argc = 2; __argv = args;                   /* plat_posix.c's: what Windows' CRT gives (sdk.elf, the shader store find main.elf by it) */
    }
    /* UIKit is main-thread only: SDL's window and its events must stay on this thread. So the game runs on a thread of its
     * own, and this thread runs display.c's window loop once the game asks for the window (display_init). */
    /* SDL takes the thread that starts its events (and video) for the main thread: start them here, before the game's
     * thread does (nnpad_sdl.c's SDL_Init then only counts up) */
    if (!SDL_Init(SDL_INIT_EVENTS | SDL_INIT_GAMEPAD | SDL_INIT_JOYSTICK)) printf("ios: SDL_Init: %s\n", SDL_GetError());
    pthread_attr_t at;
    pthread_t game;
    pthread_attr_init(&at);
    pthread_attr_setstacksize(&at, 16u << 20);
    if (pthread_create(&game, &at, game_thread, NULL)) return stop("The game's thread cannot be started.");
    while (!display_ios_window_wanted()) CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.01, true);
    display_ios_window_loop();                       /* does not return */
    return 0;
}
