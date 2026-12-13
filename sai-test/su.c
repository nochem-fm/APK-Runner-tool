/* Minimal su for the 4.4 test emulator only (x86): no C library, direct Linux syscalls, so it runs on any kernel.
   Any app gets a root shell, like a granted SuperSU / Magisk prompt. */
static long sys1(long n, long a) { long r; __asm__ volatile("int $0x80" : "=a"(r) : "a"(n), "b"(a) : "memory"); return r; }
static long sys3(long n, long a, long b, long c) { long r; __asm__ volatile("int $0x80" : "=a"(r) : "a"(n), "b"(a), "c"(b), "d"(c) : "memory"); return r; }
__attribute__((used)) void start_c(long *sp) {
    long argc = sp[0]; char **argv = (char **)(sp + 1); char **envp = argv + argc + 1;
    sys1(214, 0); sys1(213, 0);                      /* setgid32(0), setuid32(0) */
    char sh[] = "/system/bin/sh", n[] = "sh", c[] = "-c";
    if (argc > 2 && argv[1][0] == '-' && argv[1][1] == 'c' && argv[1][2] == 0) {
        char *a[] = {n, c, argv[2], 0}; sys3(11, (long)sh, (long)a, (long)envp);
    }
    char *a[] = {n, 0}; sys3(11, (long)sh, (long)a, (long)envp);   /* execve */
    sys1(1, 127);                                    /* exit */
}
__asm__(".globl _start\n_start:\n xor %ebp,%ebp\n mov %esp,%eax\n and $-16,%esp\n sub $12,%esp\n push %eax\n call start_c\n hlt\n");
