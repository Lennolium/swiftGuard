#include <stddef.h>
#include <stdio.h>
#include <libproc.h>
#include <sys/proc_info.h>
#include <sys/proc.h>
#include <sys/un.h>

int main(void) {
    printf("%zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu "
           "%zu %zu %zu %zu %zu %zu %zu %zu %zu %d %d %d %d %d\n",
        sizeof(struct proc_bsdinfo), _Alignof(struct proc_bsdinfo),
        offsetof(struct proc_bsdinfo, pbi_flags),
        offsetof(struct proc_bsdinfo, pbi_status),
        offsetof(struct proc_bsdinfo, pbi_xstatus),
        offsetof(struct proc_bsdinfo, pbi_pid),
        offsetof(struct proc_bsdinfo, pbi_ppid),
        offsetof(struct proc_bsdinfo, pbi_uid),
        offsetof(struct proc_bsdinfo, pbi_gid),
        offsetof(struct proc_bsdinfo, pbi_ruid),
        offsetof(struct proc_bsdinfo, pbi_rgid),
        offsetof(struct proc_bsdinfo, pbi_svuid),
        offsetof(struct proc_bsdinfo, pbi_svgid),
        offsetof(struct proc_bsdinfo, rfu_1),
        offsetof(struct proc_bsdinfo, pbi_comm),
        offsetof(struct proc_bsdinfo, pbi_name),
        offsetof(struct proc_bsdinfo, pbi_nfiles),
        offsetof(struct proc_bsdinfo, pbi_pgid),
        offsetof(struct proc_bsdinfo, pbi_pjobc),
        offsetof(struct proc_bsdinfo, e_tdev),
        offsetof(struct proc_bsdinfo, e_tpgid),
        offsetof(struct proc_bsdinfo, pbi_nice),
        offsetof(struct proc_bsdinfo, pbi_start_tvsec),
        offsetof(struct proc_bsdinfo, pbi_start_tvusec),
        PROC_PIDTBSDINFO, PROC_UID_ONLY, PROC_FLAG_SYSTEM, SZOMB, LOCAL_PEERTOKEN);
    printf("%zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %zu %d\n",
        sizeof(struct proc_bsdshortinfo), _Alignof(struct proc_bsdshortinfo),
        offsetof(struct proc_bsdshortinfo, pbsi_pid),
        offsetof(struct proc_bsdshortinfo, pbsi_ppid),
        offsetof(struct proc_bsdshortinfo, pbsi_pgid),
        offsetof(struct proc_bsdshortinfo, pbsi_status),
        offsetof(struct proc_bsdshortinfo, pbsi_comm),
        offsetof(struct proc_bsdshortinfo, pbsi_flags),
        offsetof(struct proc_bsdshortinfo, pbsi_uid),
        offsetof(struct proc_bsdshortinfo, pbsi_gid),
        offsetof(struct proc_bsdshortinfo, pbsi_ruid),
        offsetof(struct proc_bsdshortinfo, pbsi_rgid),
        offsetof(struct proc_bsdshortinfo, pbsi_svuid),
        offsetof(struct proc_bsdshortinfo, pbsi_svgid),
        offsetof(struct proc_bsdshortinfo, pbsi_rfu),
        PROC_PIDT_SHORTBSDINFO);
    return 0;
}
