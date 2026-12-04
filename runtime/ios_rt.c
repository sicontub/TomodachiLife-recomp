/* The availability checks (`@available`, `__builtin_available`) of clang call these. Apple's clang has them in its
 * compiler-rt library (libclang_rt.ios.a), which a Linux or Windows clang lacks, so the iOS build links this file into
 * the app executable (build.py) and SDL3 (scripts/ios/build_libs.py). The running iOS version comes from sysctl kern.osproductversion. */
#include <stdint.h>
#include <stdio.h>
#include <sys/sysctl.h>

static uint32_t g_ver[3];
static int g_have;

static void read_version(void) {
    char s[32] = "";
    size_t n = sizeof s;
    unsigned a = 0, b = 0, c = 0;
    if (sysctlbyname("kern.osproductversion", s, &n, NULL, 0) == 0) sscanf(s, "%u.%u.%u", &a, &b, &c);
    g_ver[0] = a; g_ver[1] = b; g_ver[2] = c;
    g_have = 1;
}

__attribute__((visibility("hidden"))) int32_t __isPlatformVersionAtLeast(uint32_t platform, uint32_t major, uint32_t minor, uint32_t sub) {
    (void)platform;                                   /* one platform per build: iOS */
    if (!g_have) read_version();
    if (g_ver[0] != major) return g_ver[0] > major;
    if (g_ver[1] != minor) return g_ver[1] > minor;
    return g_ver[2] >= sub;
}

__attribute__((visibility("hidden"))) int32_t __isOSVersionAtLeast(int32_t major, int32_t minor, int32_t sub) {
    return __isPlatformVersionAtLeast(2, (uint32_t)major, (uint32_t)minor, (uint32_t)sub);
}
