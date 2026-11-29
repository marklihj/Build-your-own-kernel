#!/usr/bin/env python3
"""AVC log-spoofing glue for the SukiSU-Nova *builtin* branch.

The builtin branch implements AVC log spoofing behind a SUSFS command
(`CMD_SUSFS_ENABLE_AVC_LOG_SPOOFING` -> `susfs_set_avc_log_spoofing`) and has no
`KSU_FEATURE_AVC_SPOOF`, while the manager release (v3.0.0) addresses it through
the feature API with id 10003.  This script:

  1. teaches `ksu_get_feature()` / `ksu_set_feature()` about feature id 10003,
     returning the real static-key state;
  2. defaults the SUSFS static key to *on*.

The state must be read with `static_key_enabled(&key.key)`, NOT with
`static_branch_unlikely()`: the latter is a jump-label site and its polarity
does not match a STATIC_KEY_TRUE definition, so the read would always be 0.

Usage: patch_avc_compat.py <KernelSU-dir> <kernel-common-dir>
"""
import pathlib
import sys

FEATURE_ID = 10003
MARK = "KSU_FEATURE_AVC_SPOOF_COMPAT"

BLOCK = """#ifdef CONFIG_KSU_SUSFS
/* %s */
#define KSU_FEATURE_AVC_SPOOF_COMPAT %du
extern struct static_key_false susfs_is_avc_log_spoofing_enabled;

static int ksu_avc_spoof_compat_get(u64 *value, bool *supported)
{
    *supported = true;
    *value = static_key_enabled(&susfs_is_avc_log_spoofing_enabled.key) ? 1 : 0;
    return 0;
}

static int ksu_avc_spoof_compat_set(u64 value)
{
    if (value)
        static_branch_enable(&susfs_is_avc_log_spoofing_enabled);
    else
        static_branch_disable(&susfs_is_avc_log_spoofing_enabled);
    return 0;
}
#endif /* CONFIG_KSU_SUSFS */

""" % (MARK, FEATURE_ID)

GET_HOOK = """
#ifdef CONFIG_KSU_SUSFS
    if (feature_id == KSU_FEATURE_AVC_SPOOF_COMPAT) {
        if (!value || !supported)
            return -EINVAL;
        return ksu_avc_spoof_compat_get(value, supported);
    }
#endif"""

SET_HOOK = """
#ifdef CONFIG_KSU_SUSFS
    if (feature_id == KSU_FEATURE_AVC_SPOOF_COMPAT)
        return ksu_avc_spoof_compat_set(value);
#endif"""


def patch_feature_c(ks: pathlib.Path) -> None:
    p = ks / "kernel/policy/feature.c"
    if not p.exists():
        print("feature.c: not found, skipped")
        return
    s = p.read_text()
    if MARK in s:
        print("feature.c: already patched")
        return

    anchor = "static const struct ksu_feature_handler *feature_handlers[KSU_FEATURE_MAX];"
    get_head = "int ksu_get_feature(u32 feature_id, u64 *value, bool *supported)\n{\n    int ret = 0;"
    set_head = "int ksu_set_feature(u32 feature_id, u64 value)\n{\n    int ret = 0;"
    if anchor not in s or get_head not in s or set_head not in s:
        print("feature.c: anchors drifted, AVC compat skipped")
        return

    s = s.replace(anchor, BLOCK + anchor, 1)
    s = s.replace(get_head, get_head + GET_HOOK, 1)
    s = s.replace(set_head, set_head + SET_HOOK, 1)
    p.write_text(s)
    print("feature.c: AVC compat handler added")


def patch_susfs_key(kc: pathlib.Path) -> None:
    p = kc / "fs/susfs.c"
    if not p.exists():
        print("susfs.c: not found, skipped")
        return
    s = p.read_text()
    true_def = "DEFINE_STATIC_KEY_TRUE(susfs_is_avc_log_spoofing_enabled);"
    false_def = "DEFINE_STATIC_KEY_FALSE(susfs_is_avc_log_spoofing_enabled);"
    if true_def in s:
        print("susfs.c: AVC key already defaults on")
    elif false_def in s:
        p.write_text(s.replace(false_def, true_def, 1))
        print("susfs.c: AVC key defaults to on")
    else:
        print("susfs.c: AVC key not found")


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    patch_feature_c(pathlib.Path(sys.argv[1]))
    patch_susfs_key(pathlib.Path(sys.argv[2]))


if __name__ == "__main__":
    main()
