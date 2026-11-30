#!/usr/bin/env bash
# ============================================================================
# MAI-Home — encryption at rest for the n8n binary store
# ----------------------------------------------------------------------------
# The n8n binary store holds the raw media residents send to the Telegram bot:
# photographs of their home (image path) and voice recordings (voice path).
# Until 2026-08-08 those files sat in plaintext in
#   /data/maihomestorage/maihome/volumes/n8n/binaryData/
# on the 250 GB data disk /dev/vdb1.
#
# This script replaces that directory with a LUKS2 (dm-crypt) container:
#
#   /data/maihomestorage/maihome/volumes/n8n-binary.img   backing file (on vdb1)
#     -> /dev/mapper/maihome-n8n-binary                   dm-crypt device
#       -> /data/maihomestorage/maihome/volumes/n8n-binary  ext4 mountpoint
#         -> bind-mounted into maihome-n8n at /home/node/.n8n/binaryData
#
# The LUKS key file lives on the ROOT disk (/dev/vda1) at
#   /etc/maihome/n8n-binary.key
# deliberately NOT on /dev/vdb1. A snapshot, backup or theft of the data disk
# alone therefore yields no plaintext media.
#
# WHAT THIS DOES NOT PROTECT AGAINST (state this honestly, do not overclaim):
#   - root on the running VM, or any member of the `docker` group
#   - anyone who can log into the n8n UI (it renders the media)
#   - a snapshot that captures BOTH disks while the volume is unlocked
#
# Fail-closed property: the mountpoint directory underneath the mount is
# root-owned mode 0000. If the LUKS volume is ever not unlocked, n8n (uid 1000)
# cannot create the per-execution subdirectory, so media writes fail loudly
# instead of silently landing in plaintext.
#
# Idempotent: safe to re-run. Requires root.
# ============================================================================
set -euo pipefail

VOLUMES=/data/maihomestorage/maihome/volumes
IMG="${VOLUMES}/n8n-binary.img"
MAPPER_NAME=maihome-n8n-binary
MOUNTPOINT="${VOLUMES}/n8n-binary"
KEYDIR=/etc/maihome
KEYFILE="${KEYDIR}/n8n-binary.key"
SIZE_MB=4096          # 4 GiB — media is ~250 KB/item, 14-day retention
N8N_UID=1000          # `node` user inside the n8n container
N8N_GID=1000

if [[ $EUID -ne 0 ]]; then
  echo "Must run as root (sudo $0)" >&2
  exit 1
fi

echo "[1/7] key material -> ${KEYFILE} (root disk, mode 0400)"
install -d -m 0700 -o root -g root "${KEYDIR}"
if [[ ! -f "${KEYFILE}" ]]; then
  dd if=/dev/urandom of="${KEYFILE}" bs=4096 count=1 status=none
  chmod 0400 "${KEYFILE}"
  chown root:root "${KEYFILE}"
  echo "      created new 4096-byte key"
else
  echo "      key already exists — reusing"
fi

echo "[2/7] backing file -> ${IMG} (${SIZE_MB} MiB)"
if [[ ! -f "${IMG}" ]]; then
  truncate -s "${SIZE_MB}M" "${IMG}"
  chmod 0600 "${IMG}"
  chown root:root "${IMG}"
  echo "      created"
else
  echo "      already exists — reusing"
fi

echo "[3/7] LUKS2 format"
if ! cryptsetup isLuks "${IMG}" 2>/dev/null; then
  cryptsetup luksFormat \
    --type luks2 \
    --batch-mode \
    --key-file "${KEYFILE}" \
    "${IMG}"
  echo "      formatted"
else
  echo "      already LUKS — skipping format"
fi

echo "[4/7] unlock -> /dev/mapper/${MAPPER_NAME}"
if [[ ! -e "/dev/mapper/${MAPPER_NAME}" ]]; then
  cryptsetup open --key-file "${KEYFILE}" "${IMG}" "${MAPPER_NAME}"
  echo "      opened"
else
  echo "      already open"
fi

echo "[5/7] ext4 filesystem"
if ! blkid "/dev/mapper/${MAPPER_NAME}" | grep -q 'TYPE="ext4"'; then
  mkfs.ext4 -q -L n8n-binary "/dev/mapper/${MAPPER_NAME}"
  echo "      created"
else
  echo "      already ext4 — skipping mkfs"
fi

echo "[6/7] mountpoint ${MOUNTPOINT}"
# Created BEFORE mounting so the bare directory keeps mode 0000 root:root.
# While the volume is mounted this mode is masked by the ext4 root inode.
if [[ ! -d "${MOUNTPOINT}" ]]; then
  mkdir -p "${MOUNTPOINT}"
fi
if ! mountpoint -q "${MOUNTPOINT}"; then
  chown root:root "${MOUNTPOINT}"
  chmod 0000 "${MOUNTPOINT}"
  mount "/dev/mapper/${MAPPER_NAME}" "${MOUNTPOINT}"
  echo "      mounted"
else
  echo "      already mounted"
fi
chown "${N8N_UID}:${N8N_GID}" "${MOUNTPOINT}"
chmod 0755 "${MOUNTPOINT}"

echo "[7/7] done"
findmnt -no SOURCE,TARGET,FSTYPE "${MOUNTPOINT}"
cryptsetup status "${MAPPER_NAME}" | sed 's/^/      /'
