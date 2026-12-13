/* Minimal su for the test emulator only: any app gets a root shell (like a granted SuperSU / Magisk prompt). */
#include <unistd.h>
#include <string.h>
int main(int argc, char **argv) {
    setgid(0); setuid(0);
    if (argc > 2 && strcmp(argv[1], "-c") == 0) { char *a[] = {"sh", "-c", argv[2], 0}; execv("/system/bin/sh", a); }
    char *a[] = {"sh", 0}; execv("/system/bin/sh", a);
    return 1;
}
