/* su for the Android 4.4 TEST EMULATOR only, built the way SuperSU / Magisk work since Android 4.3 (apps cannot gain root
 * through a setuid file any more): "su --daemon" runs as root and listens on an abstract unix socket; "su" (run by the app)
 * connects and hands over its stdin/stdout/stderr (SCM_RIGHTS); the daemon runs /system/bin/sh as root on them and sends the
 * shell's exit code back, so "su" exits with it, exactly like a real su. No prompt: every app is granted. */
#define _GNU_SOURCE
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <fcntl.h>
#include <signal.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#define NAME "sai_su_test"
#ifndef SH
#define SH "/system/bin/sh"
#endif
static socklen_t addr(struct sockaddr_un *a) {
    memset(a, 0, sizeof *a); a->sun_family = AF_UNIX; strcpy(a->sun_path + 1, NAME);
    return offsetof(struct sockaddr_un, sun_path) + 1 + strlen(NAME);
}
static int send_fds(int s, const int *fds, const char *data, int len) {
    struct msghdr m; memset(&m, 0, sizeof m); struct iovec io = {(void *)data, (size_t)len};
    char cb[CMSG_SPACE(sizeof(int) * 3)]; memset(cb, 0, sizeof cb);
    m.msg_iov = &io; m.msg_iovlen = 1; m.msg_control = cb; m.msg_controllen = sizeof cb;
    struct cmsghdr *c = CMSG_FIRSTHDR(&m); c->cmsg_level = SOL_SOCKET; c->cmsg_type = SCM_RIGHTS; c->cmsg_len = CMSG_LEN(sizeof(int) * 3);
    memcpy(CMSG_DATA(c), fds, sizeof(int) * 3);
    return sendmsg(s, &m, 0);
}
static int recv_fds(int s, int *fds, char *data, int len) {
    struct msghdr m; memset(&m, 0, sizeof m); struct iovec io = {data, (size_t)len};
    char cb[CMSG_SPACE(sizeof(int) * 3)];
    m.msg_iov = &io; m.msg_iovlen = 1; m.msg_control = cb; m.msg_controllen = sizeof cb;
    int r = recvmsg(s, &m, 0); struct cmsghdr *c = CMSG_FIRSTHDR(&m);
    if (r <= 0 || !c) return -1;
    memcpy(fds, CMSG_DATA(c), sizeof(int) * 3); return r;
}
static int daemon_main(void) {
    int s = socket(AF_UNIX, SOCK_STREAM, 0); struct sockaddr_un a; socklen_t l = addr(&a);
    if (bind(s, (struct sockaddr *)&a, l) || listen(s, 16)) { perror("su daemon"); return 1; }
    /* fully detach before adb's shell session ends: old adbd sends SIGHUP to everything on its terminal */
    signal(SIGHUP, SIG_IGN); signal(SIGPIPE, SIG_IGN);
    pid_t p1 = fork();
    if (p1) { waitpid(p1, 0, 0); usleep(300000); printf("su daemon started\n"); return 0; }
    setsid();
    if (fork()) _exit(0);          /* the grandchild is the daemon: no session leader, no controlling terminal */
    int dn = open("/dev/null", O_RDWR); dup2(dn, 0); dup2(dn, 1); dup2(dn, 2);
    for (;;) {
        int c = accept(s, 0, 0); if (c < 0) continue;
        { int f = open("/data/local/tmp/su_count", O_WRONLY | O_CREAT | O_APPEND, 0644); if (f >= 0) { if (write(f, "x\n", 2) < 0) { } close(f); } }
        if (fork() == 0) {
            close(s);
            int fds[3]; static char cmd[65536]; memset(cmd, 0, sizeof cmd);
            if (recv_fds(c, fds, cmd, sizeof cmd - 1) < 0) _exit(1);
            pid_t p = fork();
            if (p == 0) {
                dup2(fds[0], 0); dup2(fds[1], 1); dup2(fds[2], 2); close(fds[0]); close(fds[1]); close(fds[2]); close(c); setsid();
                if (cmd[0] == 'C') execl(SH, "sh", "-c", cmd + 1, (char *)0); else execl(SH, "sh", (char *)0);
                _exit(127);
            }
            close(fds[0]); close(fds[1]); close(fds[2]);
            int st = 0; waitpid(p, &st, 0);
            int code = WIFEXITED(st) ? WEXITSTATUS(st) : 128 + WTERMSIG(st);
            if (write(c, &code, sizeof code) < 0) { }
            _exit(0);
        }
        close(c);
        while (waitpid(-1, 0, WNOHANG) > 0) { }
    }
}
int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "--daemon")) return daemon_main();
    if (argc > 1 && (!strcmp(argv[1], "-v") || !strcmp(argv[1], "-V"))) { printf("sai-test-su\n"); return 0; }
    int s = socket(AF_UNIX, SOCK_STREAM, 0); struct sockaddr_un a; socklen_t l = addr(&a);
    if (connect(s, (struct sockaddr *)&a, l)) { fprintf(stderr, "su: permission denied (no su daemon)\n"); return 1; }
    static char buf[65536]; int len;
    if (argc > 2 && !strcmp(argv[1], "-c")) { buf[0] = 'C'; strncpy(buf + 1, argv[2], sizeof buf - 2); len = strlen(buf) + 1; }
    else { buf[0] = 'I'; buf[1] = 0; len = 2; }
    int fds[3] = {0, 1, 2};
    if (send_fds(s, fds, buf, len) < 0) { perror("su"); return 1; }
    int code = 1; if (read(s, &code, sizeof code) != sizeof code) code = 1;
    return code;
}
